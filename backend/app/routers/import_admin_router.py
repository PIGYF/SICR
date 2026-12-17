from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import (
    ALL_ROLES,
    CurrentUser,
    derive_display_name,
    log_change,
    normalize_email,
    resolve_current_user,
)
from app.database import get_db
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
from app.models import ChangeLog, EolMapping, ImportLog, SicrChild, SicrPart, User, VendorOwner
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
