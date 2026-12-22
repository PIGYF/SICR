from __future__ import annotations

from datetime import date
from pathlib import Path
import re
import sqlite3
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.auth import (
    ALL_ROLES,
    CurrentUser,
    derive_display_name,
    log_change,
    normalize_email,
    now_str,
    resolve_current_user,
)
from app.config import settings
from app.database import get_db
from app.domain.cr_doc_checker import DEFAULT_CR_TEMPLATE_ANCHORS
from app.domain.dates import iso_date
from app.importers.external import (
    import_sap_mb51,
    import_sap_md04,
    import_sap_stock,
    import_trackmaker,
    import_vendor_owners,
    import_windchill,
)
from app.importers.sicr_excel import import_sicr_workbook
from app.importers.word_intake import parse_sicr_docx
from app.models import (
    ApqpGroup,
    AppSetting,
    ChangeLog,
    CrDocument,
    CrDocumentCheck,
    CrItem,
    EolMapping,
    EolSupplierStock,
    ImportBatch,
    ImportLog,
    LtbBaselineHistory,
    LtbItem,
    OwnerRule,
    ParentStatus,
    SapMb51,
    SapMd04,
    SapStock,
    SicrChild,
    SicrPart,
    User,
    VendorAlias,
    VendorOwner,
)
from app.routers.csv_utils import csv_response

router = APIRouter(prefix="/api", tags=["imports-admin"])


@router.get("/imports/logs")
def get_import_logs(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    logs = {l.kind: l for l in db.scalars(select(ImportLog)).all()}
    return {
        "can_import": user.has_any_role(("MP", "SICR Coordinator")),
        "can_import_wc": user.has_any_role(("SICR Coordinator", "SQE", "R&D")),
        "logs": {
            k: {
                "filename": v.filename,
                "row_count": v.row_count,
                "warnings": v.warnings_json or [],
                "imported_by": v.imported_by,
                "imported_at": v.imported_at,
            }
            for k, v in logs.items()
        },
    }


@router.post("/imports/sicr-excel")
async def upload_sicr_excel(
    file: UploadFile = File(...),
    replace_existing: bool = Query(False),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_any_role(("MP", "SICR Coordinator")):
        raise HTTPException(status_code=403, detail="Only MP, Coordinator, or Admin can import SICR Excel")
    content = await file.read()
    try:
        return import_sicr_workbook(
            db, file.filename or "SICR.xlsx", content, user, replace_existing=replace_existing
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Import failed: {exc}") from exc


@router.post("/imports/windchill")
async def upload_windchill(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_any_role(("SICR Coordinator", "SQE", "R&D", "MP")):
        raise HTTPException(status_code=403, detail="Permission denied")
    content = await file.read()
    try:
        return import_windchill(db, file.filename or "windchill.xlsx", content, user)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Import failed: {exc}") from exc


@router.post("/imports/trackmaker")
async def upload_trackmaker(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_any_role(("MP", "SICR Coordinator")):
        raise HTTPException(status_code=403, detail="Permission denied")
    content = await file.read()
    try:
        return import_trackmaker(db, file.filename or "trackmaker.xlsx", content, user)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Import failed: {exc}") from exc


@router.post("/imports/stock")
async def upload_sap_stock(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_any_role(("MP", "SICR Coordinator")):
        raise HTTPException(status_code=403, detail="Permission denied")
    content = await file.read()
    try:
        return import_sap_stock(db, file.filename or "stock.xlsx", content, user)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Import failed: {exc}") from exc


@router.post("/imports/md04")
async def upload_sap_md04(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_any_role(("MP", "SICR Coordinator")):
        raise HTTPException(status_code=403, detail="Permission denied")
    content = await file.read()
    try:
        return import_sap_md04(db, file.filename or "md04.xlsx", content, user)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Import failed: {exc}") from exc


@router.post("/imports/mb51")
async def upload_sap_mb51(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_any_role(("MP", "SICR Coordinator")):
        raise HTTPException(status_code=403, detail="Permission denied")
    content = await file.read()
    try:
        return import_sap_mb51(db, file.filename or "mb51.xlsx", content, user)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Import failed: {exc}") from exc


@router.post("/imports/vendor-owner")
async def upload_vendor_owner(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_role("SICR Coordinator"):
        raise HTTPException(status_code=403, detail="Only SICR Coordinator or Admin can upload vendor owners")
    content = await file.read()
    try:
        return import_vendor_owners(db, file.filename or "vendor_owner.xlsx", content, user)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Import failed: {exc}") from exc


# ================= WORD INTAKE =================


@router.post("/word-intake/preview")
async def preview_word_intake(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_role("SICR Coordinator"):
        raise HTTPException(status_code=403, detail="Only SICR Coordinator or Admin can create SICR from Word")
    content = await file.read()
    try:
        return parse_sicr_docx(db, file.filename or "sicr.docx", content)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class WordCreatePart(BaseModel):
    nc: str
    name: str = ""


class WordCreateRel(BaseModel):
    mpn: str
    nc: str
    usage: float = 1.0


class WordCreatePayload(BaseModel):
    child_id: str
    parent_uid: str
    site: str = "SY"
    supplier: str = ""
    category: str = "Checking"
    description: str = ""
    sicr_date: str | None = None
    ltb: str = "Checking"
    ltb_due: str | None = None
    parts: list[WordCreatePart] = []
    eol_relations: list[WordCreateRel] = []


@router.post("/word-intake/create")
def create_from_word(
    payload: WordCreatePayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_role("SICR Coordinator"):
        raise HTTPException(status_code=403, detail="Only SICR Coordinator or Admin can create SICR from Word")
    cid = payload.child_id.strip()
    if not cid:
        raise HTTPException(status_code=400, detail="Child SICR Number is required")
    if db.get(SicrChild, cid) is not None:
        raise HTTPException(status_code=409, detail=f"SICR '{cid}' already exists")

    today_str = iso_date(date.today()) or ""
    vo = db.get(VendorOwner, payload.supplier.strip()) if payload.supplier.strip() else None

    child = SicrChild(
        id=cid,
        parent_uid=(payload.parent_uid or cid[:15]).strip(),
        crb_owner=payload.site,
        supplier=payload.supplier.strip(),
        category=payload.category.strip() or "Checking",
        description=payload.description.strip(),
        sicr_date=payload.sicr_date or today_str,
        coord_owner=user.display_name,
        sqe_owner=vo.sqe_owner if vo and vo.sqe_owner else None,
        buyer_owner=vo.buyer_owner if vo and vo.buyer_owner else None,
        comments=f"{today_str.replace('-', '/')} ({user.display_name}): created from Word",
        last_update=today_str,
    )
    db.add(child)

    ltb_flag = None if payload.ltb == "Checking" else payload.ltb
    for p in payload.parts:
        db.add(
            SicrPart(
                sicr_id=cid,
                nc=p.nc.strip(),
                name=p.name.strip(),
                tier="T1",
                ltb_flag=ltb_flag,
                ltb_due=payload.ltb_due,
            )
        )

    for rel in payload.eol_relations:
        db.add(
            EolMapping(
                comp=rel.mpn.strip(),
                mpn=rel.mpn.strip(),
                bp=rel.nc.strip(),
                usage=rel.usage if rel.usage > 0 else 1.0,
                sicr=child.parent_uid,
                source="SICR Word",
            )
        )

    log_change(db, user, cid, "created", "", "Word intake")
    db.commit()
    return {"id": cid}


# ================= ADMIN =================


@router.get("/admin/users")
def list_users(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    users = list(db.scalars(select(User).order_by(User.email)).all())
    return {
        "is_admin": user.has_role("Admin"),
        "all_roles": list(ALL_ROLES),
        "users": [
            {
                "id": u.id,
                "email": u.email,
                "display_name": u.display_name,
                "username": u.username,
                "department": u.department,
                "bu": u.bu,
                "roles": list(u.roles_json or []),
                "aliases": list(u.aliases_json or []),
                "is_active": u.is_active,
                "last_login_at": u.last_login_at.strftime("%Y-%m-%d %H:%M") if u.last_login_at else None,
            }
            for u in users
        ],
    }


class UserUpsertPayload(BaseModel):
    email: str
    display_name: str = ""
    roles: list[str] = ["Viewer"]
    aliases: list[str] = []
    is_active: bool = True


@router.post("/admin/users")
def create_or_preprovision_user(
    payload: UserUpsertPayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_role("Admin"):
        raise HTTPException(status_code=403, detail="Admin role required")
    email = normalize_email(payload.email)
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="Valid email address is required")
    valid_roles = [r for r in payload.roles if r in ALL_ROLES]
    if not valid_roles:
        valid_roles = ["Viewer"]

    existing = db.scalar(select(User).where(User.email == email))
    if existing is not None:
        raise HTTPException(status_code=409, detail=f"User '{email}' already exists")

    dname = derive_display_name(email, payload.display_name)
    aliases = list(dict.fromkeys([a.strip() for a in payload.aliases if a.strip()] or [dname]))
    rec = User(
        email=email,
        display_name=dname,
        username=email.split("@")[0],
        roles_json=valid_roles,
        aliases_json=aliases,
        is_active=payload.is_active,
    )
    db.add(rec)
    log_change(db, user, f"user:{email}", "created", "", ", ".join(valid_roles))
    db.commit()
    db.refresh(rec)
    return {"id": rec.id, "email": rec.email}


class UserUpdatePayload(BaseModel):
    display_name: str | None = None
    roles: list[str] | None = None
    aliases: list[str] | None = None
    is_active: bool | None = None


@router.put("/admin/users/{user_id}")
def update_user(
    user_id: int,
    payload: UserUpdatePayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_role("Admin"):
        raise HTTPException(status_code=403, detail="Admin role required")
    rec = db.get(User, user_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="User not found")

    if payload.display_name is not None and payload.display_name.strip():
        rec.display_name = payload.display_name.strip()
    if payload.roles is not None:
        valid_roles = [r for r in payload.roles if r in ALL_ROLES]
        if not valid_roles:
            valid_roles = ["Viewer"]
        if rec.email == user.email and "Admin" not in valid_roles:
            raise HTTPException(status_code=400, detail="Cannot remove Admin role from your own account")
        old_r = ", ".join(rec.roles_json or [])
        new_r = ", ".join(valid_roles)
        if old_r != new_r:
            log_change(db, user, f"user:{rec.email}", "roles", old_r, new_r)
        rec.roles_json = valid_roles
    if payload.aliases is not None:
        rec.aliases_json = list(dict.fromkeys(a.strip() for a in payload.aliases if a.strip()))
    if payload.is_active is not None:
        if rec.email == user.email and not payload.is_active:
            raise HTTPException(status_code=400, detail="Cannot disable your own account")
        if rec.is_active != payload.is_active:
            log_change(db, user, f"user:{rec.email}", "is_active", rec.is_active, payload.is_active)
        rec.is_active = payload.is_active

    db.commit()
    return {"saved": True}


@router.get("/admin/changelog")
def get_changelog(
    limit: int = Query(200, ge=1, le=2000),
    db: Session = Depends(get_db),
    _user: CurrentUser = Depends(resolve_current_user),
):
    rows = list(db.scalars(select(ChangeLog).order_by(ChangeLog.id.desc()).limit(limit)).all())
    return {
        "rows": [
            {
                "id": r.id,
                "ts": r.ts,
                "user": r.user_name,
                "email": r.user_email,
                "obj": r.obj_id,
                "field": r.field,
                "old": r.old_val,
                "new": r.new_val,
                "reason": r.reason,
            }
            for r in rows
        ]
    }


@router.get("/admin/changelog/export")
def export_changelog(
    db: Session = Depends(get_db),
    _user: CurrentUser = Depends(resolve_current_user),
):
    rows = list(db.scalars(select(ChangeLog).order_by(ChangeLog.id.desc()).limit(5000)).all())
    return csv_response(
        "change_log.csv",
        ["When", "Who", "Email", "Object", "Field", "Old", "New", "Reason"],
        [[r.ts, r.user_name, r.user_email, r.obj_id, r.field, r.old_val, r.new_val, r.reason] for r in rows],
    )


# ================= 2.6 DATA MAINTENANCE & 2.8 SETTINGS (ADMIN ONLY) =================

MAINT_CATEGORIES = ("sicr", "ltb", "eol", "cr", "apqp", "mb51", "stock", "md04")


def _get_setting(db: Session, key: str, default: Any) -> Any:
    rec = db.get(AppSetting, key)
    return rec.value_json if rec is not None else default


def _set_setting(db: Session, key: str, value: Any, user: CurrentUser) -> None:
    ts = now_str()
    rec = db.get(AppSetting, key)
    if rec is None:
        db.add(AppSetting(key=key, value_json=value, updated_by=user.display_name, updated_at=ts))
    else:
        rec.value_json = value
        rec.updated_by = user.display_name
        rec.updated_at = ts


def _create_sqlite_snapshot(reason: str) -> dict[str, Any]:
    """Create a consistent SQLite online backup snapshot under <data_dir>/snapshots/."""
    db_file = settings.db_path
    if not db_file.exists():
        raise RuntimeError(f"Database file not found: {db_file}")
    settings.snapshots_dir.mkdir(parents=True, exist_ok=True)
    safe_reason = re.sub(r"[^a-zA-Z0-9_-]+", "_", reason)[:32] or "manual"
    stamp = now_str().replace("-", "").replace(":", "").replace(" ", "_")
    snap_name = f"sicr_{stamp}_{safe_reason}.db"
    snap_path = settings.snapshots_dir / snap_name

    src = sqlite3.connect(str(db_file), timeout=30)
    dst = sqlite3.connect(str(snap_path), timeout=30)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    return {
        "name": snap_name,
        "size_bytes": snap_path.stat().st_size,
        "created_at": now_str(),
    }


def _list_snapshots() -> list[dict[str, Any]]:
    if not settings.snapshots_dir.exists():
        return []
    out = []
    for p in sorted(settings.snapshots_dir.glob("*.db"), key=lambda x: x.stat().st_mtime, reverse=True):
        st = p.stat()
        out.append(
            {
                "name": p.name,
                "size_bytes": st.st_size,
                "created_at": date.fromtimestamp(st.st_mtime).isoformat(),
            }
        )
    return out


def _category_counts(db: Session) -> dict[str, int]:
    return {
        "sicr": db.scalar(select(func.count()).select_from(SicrChild)) or 0,
        "sicr_parts": db.scalar(select(func.count()).select_from(SicrPart)) or 0,
        "ltb": db.scalar(select(func.count()).select_from(LtbItem)) or 0,
        "eol": db.scalar(select(func.count()).select_from(EolMapping)) or 0,
        "cr": db.scalar(select(func.count()).select_from(CrItem)) or 0,
        "apqp": db.scalar(select(func.count()).select_from(ApqpGroup)) or 0,
        "mb51": db.scalar(select(func.count()).select_from(SapMb51)) or 0,
        "stock": db.scalar(select(func.count()).select_from(SapStock)) or 0,
        "md04": db.scalar(select(func.count()).select_from(SapMd04)) or 0,
        "cr_docs": db.scalar(select(func.count()).select_from(CrDocument)) or 0,
        "vendor_aliases": db.scalar(select(func.count()).select_from(VendorAlias)) or 0,
    }


@router.get("/admin/maintenance/overview")
def get_maintenance_overview(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_role("Admin"):
        raise HTTPException(status_code=403, detail="Admin role required")

    init_mode = bool(_get_setting(db, "initialization_mode", True))
    anchors = _get_setting(db, "cr_template_anchors", DEFAULT_CR_TEMPLATE_ANCHORS)
    batches = list(db.scalars(select(ImportBatch).order_by(ImportBatch.imported_at.desc()).limit(100)).all())

    return {
        "init_mode": init_mode,
        "cr_template_anchors": anchors,
        "ai_configured": bool(settings.ai_base_url and settings.ai_model),
        "ai_model": settings.ai_model,
        "ai_base_url": settings.ai_base_url,
        "counts": _category_counts(db),
        "batches": [
            {
                "batch_id": b.batch_id,
                "kind": b.kind,
                "filename": b.filename,
                "row_count": b.row_count,
                "stats": b.stats_json or {},
                "imported_by": b.imported_by,
                "imported_at": b.imported_at,
                "deleted_at": b.deleted_at,
            }
            for b in batches
        ],
        "snapshots": _list_snapshots(),
    }


class MaintSettingsPayload(BaseModel):
    init_mode: bool | None = None
    cr_template_anchors: list[str] | None = None


@router.put("/admin/maintenance/settings")
def update_maintenance_settings(
    payload: MaintSettingsPayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_role("Admin"):
        raise HTTPException(status_code=403, detail="Admin role required")

    if payload.init_mode is not None:
        old_val = bool(_get_setting(db, "initialization_mode", True))
        if old_val != payload.init_mode:
            _set_setting(db, "initialization_mode", payload.init_mode, user)
            log_change(db, user, "setting:initialization_mode", "value", old_val, payload.init_mode)

    if payload.cr_template_anchors is not None:
        clean_anchors = list(dict.fromkeys(a.strip() for a in payload.cr_template_anchors if a.strip()))
        if not clean_anchors:
            clean_anchors = list(DEFAULT_CR_TEMPLATE_ANCHORS)
        old_a = _get_setting(db, "cr_template_anchors", DEFAULT_CR_TEMPLATE_ANCHORS)
        _set_setting(db, "cr_template_anchors", clean_anchors, user)
        log_change(db, user, "setting:cr_template_anchors", "value", ", ".join(old_a), ", ".join(clean_anchors))

    db.commit()
    return {"saved": True}


@router.get("/admin/maintenance/filter-candidates")
def get_filter_candidates(
    sicr_q: str = "",
    supplier_q: str = "",
    date_from: str = "",
    date_to: str = "",
    limit: int = Query(100, ge=1, le=500),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_role("Admin"):
        raise HTTPException(status_code=403, detail="Admin role required")
    stmt = select(SicrChild).order_by(SicrChild.id)
    if sicr_q.strip():
        stmt = stmt.where(SicrChild.id.ilike(f"%{sicr_q.strip()}%"))
    if supplier_q.strip():
        stmt = stmt.where(SicrChild.supplier.ilike(f"%{supplier_q.strip()}%"))
    rows = list(db.scalars(stmt.limit(limit * 2)).all())
    out = []
    for c in rows:
        imp_date = c.created_at.strftime("%Y-%m-%d") if c.created_at else ""
        if date_from and imp_date and imp_date < date_from:
            continue
        if date_to and imp_date and imp_date > date_to:
            continue
        out.append(
            {
                "id": c.id,
                "parent_uid": c.parent_uid,
                "supplier": c.supplier,
                "category": c.category,
                "import_batch_id": c.import_batch_id or "",
                "created_date": imp_date,
            }
        )
        if len(out) >= limit:
            break
    return {"rows": out}


class MaintDeletePayload(BaseModel):
    mode: str  # batch | category | filter | clear_all
    batch_id: str = ""
    categories: list[str] = []
    sicr_ids: list[str] = []
    confirm_text: str = ""


def _compute_delete_preview(db: Session, payload: MaintDeletePayload) -> dict[str, int]:
    mode = payload.mode
    if mode == "batch":
        bid = payload.batch_id.strip()
        if not bid:
            raise HTTPException(status_code=400, detail="batch_id is required")
        child_ids = list(db.scalars(select(SicrChild.id).where(SicrChild.import_batch_id == bid)).all())
        return {
            "sicr": len(child_ids),
            "sicr_parts": (
                db.scalar(select(func.count()).select_from(SicrPart).where(SicrPart.sicr_id.in_(child_ids))) or 0
                if child_ids
                else 0
            ),
            "ltb": db.scalar(select(func.count()).select_from(LtbItem).where(LtbItem.import_batch_id == bid)) or 0,
            "eol": db.scalar(select(func.count()).select_from(EolMapping).where(EolMapping.import_batch_id == bid)) or 0,
            "cr": db.scalar(select(func.count()).select_from(CrItem).where(CrItem.import_batch_id == bid)) or 0,
            "apqp": db.scalar(select(func.count()).select_from(ApqpGroup).where(ApqpGroup.import_batch_id == bid)) or 0,
            "mb51": db.scalar(select(func.count()).select_from(SapMb51).where(SapMb51.import_batch_id == bid)) or 0,
            "stock": db.scalar(select(func.count()).select_from(SapStock).where(SapStock.import_batch_id == bid)) or 0,
            "md04": db.scalar(select(func.count()).select_from(SapMd04).where(SapMd04.import_batch_id == bid)) or 0,
        }
    if mode == "category":
        all_c = _category_counts(db)
        out: dict[str, int] = {}
        for cat in payload.categories:
            if cat in MAINT_CATEGORIES:
                out[cat] = all_c.get(cat, 0)
                if cat == "sicr":
                    out["sicr_parts"] = all_c.get("sicr_parts", 0)
        return out
    if mode == "filter":
        ids = [x.strip() for x in payload.sicr_ids if x.strip()]
        if not ids:
            return {"sicr": 0, "sicr_parts": 0}
        found = list(db.scalars(select(SicrChild.id).where(SicrChild.id.in_(ids))).all())
        parts_n = (
            db.scalar(select(func.count()).select_from(SicrPart).where(SicrPart.sicr_id.in_(found))) or 0
            if found
            else 0
        )
        return {"sicr": len(found), "sicr_parts": parts_n}
    if mode == "clear_all":
        all_c = _category_counts(db)
        return {k: all_c[k] for k in (*MAINT_CATEGORIES, "sicr_parts", "cr_docs")}
    raise HTTPException(status_code=400, detail=f"Unknown mode '{mode}'")


@router.post("/admin/maintenance/preview")
def preview_maintenance_delete(
    payload: MaintDeletePayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_role("Admin"):
        raise HTTPException(status_code=403, detail="Admin role required")
    if payload.mode == "clear_all" and not bool(_get_setting(db, "initialization_mode", True)):
        raise HTTPException(
            status_code=403,
            detail="Initialization mode is disabled. Enable it first to allow Clear All.",
        )
    counts = _compute_delete_preview(db, payload)
    return {"mode": payload.mode, "counts": counts, "total": sum(counts.values())}


def _cleanup_orphan_parents(db: Session, parent_uids: set[str]) -> None:
    for uid in parent_uids:
        rem = db.scalar(select(func.count()).select_from(SicrChild).where(SicrChild.parent_uid == uid)) or 0
        if rem == 0:
            db.execute(delete(ParentStatus).where(ParentStatus.parent_uid == uid))


@router.post("/admin/maintenance/delete")
def execute_maintenance_delete(
    payload: MaintDeletePayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    """2.6: Safe batch/category/filter/clear_all deletion with auto SQLite snapshot & Change Log audit."""
    if not user.has_role("Admin"):
        raise HTTPException(status_code=403, detail="Admin role required")
    if payload.confirm_text != "DELETE":
        raise HTTPException(status_code=400, detail="Please type DELETE to confirm this operation")
    if payload.mode == "clear_all" and not bool(_get_setting(db, "initialization_mode", True)):
        raise HTTPException(
            status_code=403,
            detail="Initialization mode is disabled. Only batch/category/filter deletions are allowed.",
        )

    preview = _compute_delete_preview(db, payload)
    snapshot = _create_sqlite_snapshot(f"before_{payload.mode}")

    if payload.mode == "batch":
        bid = payload.batch_id.strip()
        children = list(db.scalars(select(SicrChild).where(SicrChild.import_batch_id == bid)).all())
        parents = {c.parent_uid for c in children}
        child_ids = [c.id for c in children]
        if child_ids:
            db.execute(delete(SicrPart).where(SicrPart.sicr_id.in_(child_ids)))
            db.execute(delete(SicrChild).where(SicrChild.id.in_(child_ids)))
            _cleanup_orphan_parents(db, parents)
        db.execute(delete(LtbItem).where(LtbItem.import_batch_id == bid))
        db.execute(delete(EolMapping).where(EolMapping.import_batch_id == bid))
        db.execute(delete(CrItem).where(CrItem.import_batch_id == bid))
        db.execute(delete(ApqpGroup).where(ApqpGroup.import_batch_id == bid))
        db.execute(delete(SapMb51).where(SapMb51.import_batch_id == bid))
        db.execute(delete(SapStock).where(SapStock.import_batch_id == bid))
        db.execute(delete(SapMd04).where(SapMd04.import_batch_id == bid))
        batch = db.get(ImportBatch, bid)
        if batch:
            batch.deleted_at = now_str()
    elif payload.mode == "category":
        for cat in payload.categories:
            if cat == "sicr":
                db.execute(delete(SicrPart))
                db.execute(delete(SicrChild))
                db.execute(delete(ParentStatus))
            elif cat == "ltb":
                db.execute(delete(LtbBaselineHistory))
                db.execute(delete(LtbItem))
            elif cat == "eol":
                db.execute(delete(EolMapping))
                db.execute(delete(EolSupplierStock))
            elif cat == "cr":
                db.execute(delete(CrDocumentCheck))
                db.execute(delete(CrDocument))
                db.execute(delete(CrItem))
            elif cat == "apqp":
                db.execute(delete(ApqpGroup))
            elif cat == "mb51":
                db.execute(delete(SapMb51))
            elif cat == "stock":
                db.execute(delete(SapStock))
            elif cat == "md04":
                db.execute(delete(SapMd04))
    elif payload.mode == "filter":
        ids = [x.strip() for x in payload.sicr_ids if x.strip()]
        children = list(db.scalars(select(SicrChild).where(SicrChild.id.in_(ids))).all())
        parents = {c.parent_uid for c in children}
        found_ids = [c.id for c in children]
        if found_ids:
            db.execute(delete(SicrPart).where(SicrPart.sicr_id.in_(found_ids)))
            db.execute(delete(SicrChild).where(SicrChild.id.in_(found_ids)))
            _cleanup_orphan_parents(db, parents)
    elif payload.mode == "clear_all":
        # Strictly NEVER deletes Users, ChangeLog, VendorAlias, or AppSetting!
        db.execute(delete(CrDocumentCheck))
        db.execute(delete(CrDocument))
        db.execute(delete(LtbBaselineHistory))
        db.execute(delete(SicrPart))
        db.execute(delete(SicrChild))
        db.execute(delete(ParentStatus))
        db.execute(delete(LtbItem))
        db.execute(delete(EolMapping))
        db.execute(delete(EolSupplierStock))
        db.execute(delete(CrItem))
        db.execute(delete(ApqpGroup))
        db.execute(delete(SapMb51))
        db.execute(delete(SapStock))
        db.execute(delete(SapMd04))
        db.execute(delete(OwnerRule))
        db.execute(delete(ImportLog))

    log_change(
        db,
        user,
        f"data_maintenance:{payload.mode}",
        "batch_delete",
        str(preview),
        f"snapshot={snapshot['name']}",
        f"mode={payload.mode}, batch={payload.batch_id}, cats={','.join(payload.categories)}",
    )
    db.commit()
    return {"deleted": preview, "snapshot": snapshot}


@router.post("/admin/maintenance/snapshots")
def create_manual_snapshot(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_role("Admin"):
        raise HTTPException(status_code=403, detail="Admin role required")
    snap = _create_sqlite_snapshot("manual")
    log_change(db, user, "snapshot", "created", "", snap["name"])
    db.commit()
    return snap


@router.post("/admin/maintenance/restore/{snapshot_name}")
def restore_snapshot(
    snapshot_name: str,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    """Restore database from a saved pre-delete snapshot using SQLite online backup API."""
    if not user.has_role("Admin"):
        raise HTTPException(status_code=403, detail="Admin role required")
    if "/" in snapshot_name or "\\" in snapshot_name or ".." in snapshot_name or not snapshot_name.endswith(".db"):
        raise HTTPException(status_code=400, detail="Invalid snapshot filename")
    snap_path = settings.snapshots_dir / snapshot_name
    if not snap_path.exists():
        raise HTTPException(status_code=404, detail="Snapshot not found")

    db.close()
    src = sqlite3.connect(str(snap_path), timeout=30)
    dst = sqlite3.connect(str(settings.db_path), timeout=30)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()

    return {"restored": snapshot_name}
