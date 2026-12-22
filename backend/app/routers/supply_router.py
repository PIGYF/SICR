from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.auth import CurrentUser, OWNER_EDIT_ROLES, log_change, now_str, resolve_current_user
from app.database import get_db
from app.domain.dates import edate, iso_date, normalize_search
from app.domain.eol_engine import compute_eol_components
from app.domain.ltb_engine import compute_ltb_row
from app.domain.status_engine import (
    collect_t2_ncs,
    compute_apqp_group_map,
    suggest_owners_for_child,
)
from app.domain.supplier_perf import compute_supplier_performance
from app.domain.vendor_match import normalize_supplier_name
from app.importers.external import apply_vendor_owners, preview_vendor_owners
from app.models import (
    ApqpGroup,
    EolMapping,
    EolSupplierStock,
    ImportLog,
    LtbBaselineHistory,
    LtbItem,
    OwnerRule,
    SapMb51,
    SapMd04,
    SapStock,
    SicrChild,
    VendorAlias,
    VendorOwner,
)
from app.routers.csv_utils import csv_response

router = APIRouter(prefix="/api", tags=["supply"])


def _load_supply_context(db: Session):
    all_children = list(db.scalars(select(SicrChild).options(selectinload(SicrChild.parts))).all())
    open_children = [c for c in all_children if not c.closed_at]
    t2_ncs = collect_t2_ncs(all_children)
    apqp_groups = {g.ref: g for g in db.scalars(select(ApqpGroup)).all()}
    apqp_group_map = compute_apqp_group_map(open_children, apqp_groups, t2_ncs)
    mappings = list(db.scalars(select(EolMapping).order_by(EolMapping.id)).all())
    supp_stocks = {s.comp_key: s for s in db.scalars(select(EolSupplierStock)).all()}
    ltb_items = list(db.scalars(select(LtbItem).order_by(LtbItem.id)).all())
    sap_stocks = {s.nc: s for s in db.scalars(select(SapStock)).all()}
    sap_md04_rows = list(db.scalars(select(SapMd04)).all())
    sap_md04: dict[str, list[SapMd04]] = {}
    for r in sap_md04_rows:
        sap_md04.setdefault(r.nc, []).append(r)
    sap_mb51 = list(db.scalars(select(SapMb51)).all())
    return (
        open_children,
        t2_ncs,
        apqp_group_map,
        mappings,
        supp_stocks,
        ltb_items,
        sap_stocks,
        sap_md04,
        sap_mb51,
    )


@router.get("/eol")
def get_eol(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    today = date.today()
    (
        open_children,
        _,
        _,
        mappings,
        supp_stocks,
        ltb_items,
        sap_stocks,
        sap_md04,
        sap_mb51,
    ) = _load_supply_context(db)

    components = compute_eol_components(
        mappings, supp_stocks, open_children, ltb_items, sap_stocks, sap_md04, sap_mb51, today
    )
    can_view_stock = user.has_any_role(("MP", "Buyer"))
    can_edit_mp = user.has_any_role(("MP", "SICR Coordinator"))
    can_apply_ld = user.has_role("MP")

    if not can_view_stock:
        for comp in components:
            comp["no_ltb"]["now"] = None
            comp["no_ltb"]["sq"] = None
            comp["no_ltb"]["cons"] = None

    three_m = iso_date(edate(today, 3)) or ""
    kpis = {
        "component_count": len(components),
        "ld_within_3m": sum(1 for c in components if c["no_ltb"]["ld"] and c["no_ltb"]["ld"] <= three_m),
        "ltb_rest_opo": sum(float(l.rest_opo or 0.0) for l in ltb_items),
        "ltb_vendor_liab": sum(float(l.vendor_liab or 0.0) for l in ltb_items),
    }

    return {
        "kpis": kpis,
        "permissions": {
            "view_stock": can_view_stock,
            "edit_stock": can_view_stock,
            "edit_mapping": can_edit_mp,
            "apply_linedown": can_apply_ld,
        },
        "components": components,
        "mappings": [
            {
                "id": m.id,
                "comp": m.comp,
                "mpn": m.mpn,
                "comp_desc": m.comp_desc,
                "bp": m.bp,
                "bp_desc": m.bp_desc,
                "usage": m.usage,
                "sicr": m.sicr,
                "source": m.source,
            }
            for m in mappings
        ],
    }


class SupplierStockPayload(BaseModel):
    comp_key: str
    qty: float
    report_date: str | None = None


@router.put("/eol/supplier-stock")
def save_eol_supplier_stock(
    payload: SupplierStockPayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_any_role(("MP", "Buyer")):
        raise HTTPException(status_code=403, detail="Only MP, Buyer, or Admin can update supplier stock")
    if payload.qty < 0:
        raise HTTPException(status_code=400, detail="Quantity must be >= 0")

    key = payload.comp_key.strip()
    rep_date = (payload.report_date or "").strip() or iso_date(date.today())
    rec = db.get(EolSupplierStock, key)
    old_qty = rec.qty if rec else None
    if rec is None:
        db.add(
            EolSupplierStock(
                comp_key=key,
                qty=payload.qty,
                report_date=rep_date,
                updated_by=user.display_name,
            )
        )
    else:
        rec.qty = payload.qty
        rec.report_date = rep_date
        rec.updated_by = user.display_name

    log_change(db, user, f"EOL {key}", "supplier stock", old_qty, f"{payload.qty} @ {rep_date}")
    db.commit()
    return {"saved": True}


class EolMappingPayload(BaseModel):
    comp: str
    mpn: str = ""
    bp: str
    usage: float
    sicr: str = ""


@router.post("/eol/mappings")
def create_eol_mapping(
    payload: EolMappingPayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_any_role(("MP", "SICR Coordinator")):
        raise HTTPException(status_code=403, detail="Only MP, Coordinator, or Admin can edit EOL mappings")
    if payload.usage <= 0:
        raise HTTPException(status_code=400, detail="Usage must be > 0")
    rec = EolMapping(
        comp=payload.comp.strip(),
        mpn=payload.mpn.strip(),
        bp=payload.bp.strip(),
        usage=payload.usage,
        sicr=payload.sicr.strip(),
        source="Manual",
    )
    db.add(rec)
    log_change(db, user, "EOL mapping", "add", "", f"{rec.comp} -> {rec.bp} (x{rec.usage})")
    db.commit()
    db.refresh(rec)
    return {"id": rec.id}


@router.put("/eol/mappings/{mapping_id}")
def update_eol_mapping(
    mapping_id: int,
    payload: EolMappingPayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_any_role(("MP", "SICR Coordinator")):
        raise HTTPException(status_code=403, detail="Only MP, Coordinator, or Admin can edit EOL mappings")
    if payload.usage <= 0:
        raise HTTPException(status_code=400, detail="Usage must be > 0")
    rec = db.get(EolMapping, mapping_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Mapping not found")
    changes = 0
    for attr, new_v in (
        ("comp", payload.comp.strip()),
        ("mpn", payload.mpn.strip()),
        ("bp", payload.bp.strip()),
        ("usage", payload.usage),
        ("sicr", payload.sicr.strip()),
    ):
        old_v = getattr(rec, attr)
        if old_v != new_v:
            log_change(db, user, "EOL mapping", f"{rec.comp or rec.bp} {attr}", old_v, new_v)
            setattr(rec, attr, new_v)
            changes += 1
    if changes and rec.source != "Manual" and "(edited)" not in rec.source:
        rec.source = f"{rec.source} (edited)"
    db.commit()
    return {"saved": changes}


@router.delete("/eol/mappings/{mapping_id}")
def delete_eol_mapping(
    mapping_id: int,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_any_role(("MP", "SICR Coordinator")):
        raise HTTPException(status_code=403, detail="Only MP, Coordinator, or Admin can delete EOL mappings")
    rec = db.get(EolMapping, mapping_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Mapping not found")
    log_change(db, user, "EOL mapping", "delete", f"{rec.comp} -> {rec.bp}", "")
    db.delete(rec)
    db.commit()
    return {"deleted": True}


@router.post("/eol/apply-linedown")
def apply_eol_linedown(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_role("MP"):
        raise HTTPException(status_code=403, detail="Only MP or Admin can apply SZ line-down suggestions")
    today = date.today()
    (
        open_children,
        _,
        _,
        mappings,
        supp_stocks,
        ltb_items,
        sap_stocks,
        sap_md04,
        sap_mb51,
    ) = _load_supply_context(db)

    components = compute_eol_components(
        mappings, supp_stocks, open_children, ltb_items, sap_stocks, sap_md04, sap_mb51, today
    )
    filled = 0
    for comp in components:
        sicr_set = set(comp["sicrs"])
        for bp_obj in comp["bps"]:
            r = bp_obj["no_ltb"]
            if r.get("skip") or not r.get("ld"):
                continue
            bp_code = bp_obj["bp"]
            ld = r["ld"]
            for c in open_children:
                if sicr_set and c.parent_uid not in sicr_set:
                    continue
                for p in c.parts:
                    if p.nc == bp_code and p.sz_imp != "N" and not p.sz_ld:
                        p.sz_imp = "Y"
                        p.sz_ld = ld
                        log_change(db, user, c.id, f"{p.nc} SZ line-down", "", ld, "EOL calculation")
                        filled += 1

    db.commit()
    return {"filled": filled}


@router.get("/ltb")
def get_ltb(
    q: str = "",
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    today = date.today()
    (
        open_children,
        t2_ncs,
        apqp_group_map,
        mappings,
        _,
        ltb_items,
        _,
        _,
        sap_mb51,
    ) = _load_supply_context(db)

    hist_rows = list(db.scalars(select(LtbBaselineHistory).order_by(LtbBaselineHistory.id.desc())).all())
    hist_by_ltb: dict[int, list[dict[str, Any]]] = {}
    for h in hist_rows:
        hist_by_ltb.setdefault(h.ltb_id, []).append(
            {
                "id": h.id,
                "baseline_qty": h.baseline_qty,
                "baseline_date": h.baseline_date,
                "note": h.note,
                "updated_by": h.updated_by,
                "updated_at": h.updated_at,
            }
        )

    all_rows = [
        compute_ltb_row(
            item,
            mappings,
            open_children,
            sap_mb51,
            t2_ncs,
            apqp_group_map,
            today,
            baseline_history=hist_by_ltb.get(item.id, []),
        )
        for item in ltb_items
    ]
    nq = normalize_search(q)
    rows = [
        r
        for r in all_rows
        if not nq or nq in normalize_search(" ".join([r["sicr"], r["supplier"], r["item_nc"], r["description"], r["po"]]))
    ]

    kpis = {
        "line_count": len(all_rows),
        "rest_opo": sum(float(r["rest_opo"] or 0.0) for r in all_rows),
        "vendor_liab": sum(float(r["vendor_liab"] or 0.0) for r in all_rows),
        "excess": sum(float(r["excess"] or 0.0) for r in all_rows),
        "runout_before_cutin": sum(1 for r in all_rows if r["short"]),
        "stale_90d": sum(1 for r in all_rows if r["stale"]),
    }

    mb51_log = db.get(ImportLog, "mb51")
    return {
        "kpis": kpis,
        "can_edit": user.has_any_role(("MP", "Buyer")),
        "mb51_import_log": (
            f"{mb51_log.imported_at} · {mb51_log.filename} · {mb51_log.row_count} row(s)"
            if mb51_log
            else None
        ),
        "rows": rows,
    }


@router.get("/ltb/export")
def export_ltb(
    q: str = "",
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    data = get_ltb(q=q, db=db, user=user)
    headers = [
        "SICR", "Supplier", "Item", "Description", "Type", "PO", "Qty", "LTB Cost",
        "Rest OPO", "Vendor Liability", "Excess", "Rest Coverage", "Redesign Risk",
        "Updated", "Baseline Qty", "Baseline Date", "Consumed", "Remaining",
        "Avg / Month", "Run-out", "Line-down", "Cut-in",
    ]
    rows = [
        [
            r["sicr"], r["supplier"], r["item_nc"], r["description"], r["item_type"], r["po"],
            r["qty"], r["cost"], r["rest_opo"], r["vendor_liab"], r["excess"],
            r["rest_coverage"], r["redesign_risk"], r["updated_date"], r["baseline_qty"],
            r["baseline_date"], r["consumed"], r["remaining"], r["avg_3m"], r["run_out"],
            r["line_down"], r["cut_in"],
        ]
        for r in data["rows"]
    ]
    return csv_response("LTB_tracking.csv", headers, rows)


class LtbBaselinePayload(BaseModel):
    baseline_qty: float | None = None
    baseline_date: str | None = None
    note: str = ""


@router.put("/ltb/{item_id}/baseline")
def save_ltb_baseline(
    item_id: int,
    payload: LtbBaselinePayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_any_role(("MP", "Buyer")):
        raise HTTPException(status_code=403, detail="Only MP, Buyer, or Admin can edit LTB baseline")
    item = db.get(LtbItem, item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="LTB item not found")
    if payload.baseline_qty is not None and payload.baseline_qty < 0:
        raise HTTPException(status_code=400, detail="Baseline quantity must be >= 0")

    old_desc = f"{item.baseline_qty} @ {item.baseline_date}"
    new_date = (payload.baseline_date or "").strip() or iso_date(date.today())
    ts = now_str()
    item.baseline_qty = payload.baseline_qty
    item.baseline_date = new_date
    item.baseline_updated_by = user.display_name

    # P1-10: Append immutable history record every time supplier stock baseline is updated
    db.add(
        LtbBaselineHistory(
            ltb_id=item.id,
            baseline_qty=payload.baseline_qty,
            baseline_date=new_date,
            note=payload.note.strip(),
            updated_by=user.display_name,
            updated_at=ts,
        )
    )
    log_change(
        db,
        user,
        f"LTB {item.item_nc}",
        "baseline",
        old_desc,
        f"{item.baseline_qty} @ {item.baseline_date}",
        payload.note.strip(),
    )
    db.commit()
    return {"saved": True}


@router.get("/supplier-performance")
def get_supplier_performance(
    db: Session = Depends(get_db),
    _user: CurrentUser = Depends(resolve_current_user),
):
    today = date.today()
    open_children, t2_ncs, apqp_group_map, *_ = _load_supply_context(db)
    rows = compute_supplier_performance(open_children, t2_ncs, apqp_group_map, today)
    return {"rows": rows}


@router.get("/supplier-performance/export")
def export_supplier_performance(
    db: Session = Depends(get_db),
    _user: CurrentUser = Depends(resolve_current_user),
):
    today = date.today()
    open_children, t2_ncs, apqp_group_map, *_ = _load_supply_context(db)
    rows = compute_supplier_performance(open_children, t2_ncs, apqp_group_map, today)
    headers = [
        "Supplier", "SICR", "12NC", "EOL", "EOL %", "Avg Notice (d)", "<90d", "<180d",
        "LTB Offered", "LTB %", "Redesign", "Redesign %", "APQP Done", "APQP On Time",
        "Critical", "Gap",
    ]
    return csv_response(
        "supplier_performance.csv",
        headers,
        [
            [
                r["supplier"], r["sicr_count"], r["part_count"], r["eol_count"], f"{r['eol_pct']}%",
                r["avg_notice_days"], r["lt_90d"], r["lt_180d"], r["ltb_count"], f"{r['ltb_pct']}%",
                r["redesign_count"], f"{r['redesign_pct']}%", r["apqp_done"], r["apqp_on_time"],
                r["critical_count"], r["gap_count"],
            ]
            for r in rows
        ],
    )


def _load_owner_rules(db: Session) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    rd: dict[str, str] = {}
    eco: dict[str, str] = {}
    prod: dict[str, str] = {}
    for r in db.scalars(select(OwnerRule)).all():
        if r.rule_type == "rd":
            rd[r.match_key] = r.owner_name
        elif r.rule_type == "eco":
            eco[r.match_key] = r.owner_name
        elif r.rule_type == "product":
            prod[r.match_key] = r.owner_name
    return rd, eco, prod


@router.get("/owners")
def get_owners(
    q: str = "",
    missing_field: str = "",
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    open_children = list(
        db.scalars(
            select(SicrChild)
            .options(selectinload(SicrChild.parts))
            .where(SicrChild.closed_at.is_(None))
            .order_by(SicrChild.id)
        ).all()
    )
    rd_rules, eco_rules, prod_rules = _load_owner_rules(db)
    vendor_owners = list(db.scalars(select(VendorOwner).order_by(VendorOwner.vendor)).all())

    owner_kpi_fields = [
        ("coord_owner", "SICR Coordinator"),
        ("mp_owner", "MP"),
        ("rd_owner", "R&D"),
        ("sqe_owner", "SQE (Tier-1)"),
        ("ppm_owner", "Procurement"),
        ("buyer_owner", "Buyer"),
        ("eco_owner", "ECO"),
    ]
    kpis = [
        {
            "field": f,
            "label": lbl,
            "missing": sum(1 for c in open_children if not getattr(c, f)),
        }
        for f, lbl in owner_kpi_fields
    ]

    nq = normalize_search(q)
    rows = []
    for c in open_children:
        if missing_field and getattr(c, missing_field, None):
            continue
        if nq:
            hay = normalize_search(
                " ".join(
                    [
                        c.id,
                        c.supplier,
                        c.function or "",
                        *(getattr(c, f) or "" for f in OWNER_EDIT_ROLES),
                    ]
                )
            )
            if nq not in hay:
                continue
        sugg = suggest_owners_for_child(c, rd_rules, eco_rules, prod_rules)
        rows.append(
            {
                "id": c.id,
                "supplier": c.supplier,
                "products": list(dict.fromkeys(p.product for p in c.parts if p.product)),
                "function": c.function or "",
                "mp_owner": c.mp_owner or "",
                "rd_owner": c.rd_owner or "",
                "eco_owner": c.eco_owner or "",
                "ppm_owner": c.ppm_owner or "",
                "sqe2_owner": c.sqe2_owner or "",
                "suggestions": sugg,
            }
        )

    sup_counts: dict[str, int] = {}
    for c in open_children:
        k = (c.supplier or "").strip()
        sup_counts[k] = sup_counts.get(k, 0) + 1

    # Include all vendors from open SICRs + VendorOwner table
    vo_map = {v.vendor: v for v in vendor_owners}
    all_vendors = sorted(set(vo_map.keys()) | {k for k in sup_counts if k})
    vendor_rows = [
        {
            "vendor": v,
            "open_sicr": sup_counts.get(v, 0),
            "sqe_owner": vo_map[v].sqe_owner if v in vo_map else "",
            "buyer_owner": vo_map[v].buyer_owner if v in vo_map else "",
        }
        for v in all_vendors
    ]

    return {
        "kpis": kpis,
        "permissions": {
            "owners": {f: user.can_edit_owner_field(f) for f in OWNER_EDIT_ROLES},
            "upload_vendor": user.has_role("SICR Coordinator"),
        },
        "rows": rows,
        "vendors": vendor_rows,
    }


class BulkOwnersPayload(BaseModel):
    updates: dict[str, dict[str, str | None]]  # sicr_id -> {field: value}


@router.put("/owners/bulk")
def bulk_update_owners(
    payload: BulkOwnersPayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    saved = 0
    for sicr_id, fields in payload.updates.items():
        c = db.get(SicrChild, sicr_id)
        if c is None:
            continue
        for field, raw_val in fields.items():
            if field not in OWNER_EDIT_ROLES or not user.can_edit_owner_field(field):
                continue
            val = raw_val.strip() if isinstance(raw_val, str) else raw_val
            val = val or None
            old_val = getattr(c, field)
            if (old_val or None) != val:
                setattr(c, field, val)
                log_change(db, user, c.id, f"owner {field}", old_val, val)
                saved += 1
    db.commit()
    return {"saved": saved}


@router.post("/owners/apply-suggestions")
def apply_owner_suggestions(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    open_children = list(
        db.scalars(
            select(SicrChild).options(selectinload(SicrChild.parts)).where(SicrChild.closed_at.is_(None))
        ).all()
    )
    rd_rules, eco_rules, prod_rules = _load_owner_rules(db)
    filled = 0
    for c in open_children:
        sugg = suggest_owners_for_child(c, rd_rules, eco_rules, prod_rules)
        for field, val in sugg.items():
            if not val or getattr(c, field):
                continue
            if not user.can_edit_owner_field(field):
                continue
            setattr(c, field, val)
            log_change(db, user, c.id, f"owner {field}", "", val, "rule suggestion")
            filled += 1
    db.commit()
    return {"filled": filled}


@router.get("/owners/vendor-template")
def download_vendor_template(
    db: Session = Depends(get_db),
    _user: CurrentUser = Depends(resolve_current_user),
):
    open_children = list(db.scalars(select(SicrChild).where(SicrChild.closed_at.is_(None))).all())
    vo_map = {v.vendor: v for v in db.scalars(select(VendorOwner)).all()}
    vendors = sorted(set(vo_map.keys()) | {(c.supplier or "").strip() for c in open_children if (c.supplier or "").strip()})
    return csv_response(
        "vendor_owner.csv",
        ["Vendor", "SQE Owner", "Buyer"],
        [
            [v, vo_map[v].sqe_owner if v in vo_map else "", vo_map[v].buyer_owner if v in vo_map else ""]
            for v in vendors
        ],
    )


@router.post("/owners/vendor-template/preview")
async def preview_vendor_owner_upload(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_role("SICR Coordinator"):
        raise HTTPException(status_code=403, detail="Only SICR Coordinator or Admin can upload vendor owners")
    content = await file.read()
    try:
        return preview_vendor_owners(db, file.filename or "vendor_owner.xlsx", content)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Preview failed: {exc}") from exc


class VendorApplyPayload(BaseModel):
    filename: str = "vendor_owner.xlsx"
    mappings: list[dict[str, Any]] = []


@router.post("/owners/vendor-template/apply")
def apply_vendor_owner_upload(
    payload: VendorApplyPayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_role("SICR Coordinator"):
        raise HTTPException(status_code=403, detail="Only SICR Coordinator or Admin can apply vendor owners")
    return apply_vendor_owners(db, payload.filename, payload.mappings, user)


@router.get("/owners/vendor-aliases")
def list_vendor_aliases(
    db: Session = Depends(get_db),
    _user: CurrentUser = Depends(resolve_current_user),
):
    rows = list(db.scalars(select(VendorAlias).order_by(VendorAlias.canonical_supplier, VendorAlias.alias_raw)).all())
    return {
        "rows": [
            {
                "id": r.id,
                "alias_raw": r.alias_raw,
                "alias_norm": r.alias_norm,
                "canonical_supplier": r.canonical_supplier,
                "confirmed_by": r.confirmed_by,
                "confirmed_at": r.confirmed_at,
            }
            for r in rows
        ]
    }


class VendorAliasPayload(BaseModel):
    alias_raw: str
    canonical_supplier: str


@router.post("/owners/vendor-aliases")
def create_vendor_alias(
    payload: VendorAliasPayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_any_role(("SICR Coordinator", "Admin")):
        raise HTTPException(status_code=403, detail="Coordinator or Admin role required")
    raw = payload.alias_raw.strip()
    canon = payload.canonical_supplier.strip()
    norm = normalize_supplier_name(raw)
    if not raw or not canon or not norm:
        raise HTTPException(status_code=400, detail="Valid alias and canonical supplier are required")
    existing = db.scalar(select(VendorAlias).where(VendorAlias.alias_norm == norm))
    ts = now_str()
    if existing is None:
        rec = VendorAlias(
            alias_raw=raw,
            alias_norm=norm,
            canonical_supplier=canon,
            confirmed_by=user.display_name,
            confirmed_at=ts,
        )
        db.add(rec)
    else:
        existing.alias_raw = raw
        existing.canonical_supplier = canon
        existing.confirmed_by = user.display_name
        existing.confirmed_at = ts
        rec = existing
    log_change(db, user, "vendor_alias", raw, "", canon)
    db.commit()
    db.refresh(rec)
    return {"id": rec.id}


@router.delete("/owners/vendor-aliases/{alias_id}")
def delete_vendor_alias(
    alias_id: int,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_any_role(("SICR Coordinator", "Admin")):
        raise HTTPException(status_code=403, detail="Coordinator or Admin role required")
    rec = db.get(VendorAlias, alias_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="Vendor alias not found")
    log_change(db, user, "vendor_alias", rec.alias_raw, rec.canonical_supplier, "")
    db.delete(rec)
    db.commit()
    return {"deleted": True}
