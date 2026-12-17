from __future__ import annotations

import re
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from app.auth import CurrentUser, log_change, now_str
from app.domain.dates import extract_12nc_list, extract_primary_12nc
from app.domain.status_engine import CR_NODES
from app.importers.utils import clean_date, clean_float, clean_str, find_col, read_tabular_bytes
from app.models import CrItem, ImportLog, SapMb51, SapMd04, SapStock, SicrChild, VendorOwner


def _record_import(db: Session, kind: str, filename: str, count: int, user: CurrentUser, warnings: list[str] | None = None) -> None:
    ts = now_str()
    rec = db.get(ImportLog, kind)
    if rec is None:
        db.add(
            ImportLog(
                kind=kind,
                filename=filename,
                row_count=count,
                warnings_json=warnings or [],
                imported_by=user.display_name,
                imported_at=ts,
            )
        )
    else:
        rec.filename = filename
        rec.row_count = count
        rec.warnings_json = warnings or []
        rec.imported_by = user.display_name
        rec.imported_at = ts
    log_change(db, user, "import", kind, "", f"{filename} ({count} rows)")


def import_windchill(db: Session, filename: str, content: bytes, user: CurrentUser) -> dict[str, Any]:
    headers, body = read_tabular_bytes(filename, content, r"^cr")
    ic = find_col(headers, r"^cr")
    id_col = find_col(headers, r"desc")
    is_col = find_col(headers, r"^status$")
    inc = find_col(headers, r"12nc|affected|item|part")

    node_cols = []
    for node in CR_NODES:
        nk = node.lower()
        pl = next((i for i, h in enumerate(headers) if nk in h and "plan" in h), -1)
        ac = next((i for i, h in enumerate(headers) if nk in h and "plan" not in h), -1)
        node_cols.append((node, pl, ac))

    count = 0
    for row in body:
        if ic < 0 or ic >= len(row):
            continue
        cr_id = clean_str(row[ic]).upper()
        if not cr_id:
            continue
        cr = db.get(CrItem, cr_id)
        if cr is None:
            cr = CrItem(id=cr_id, wc_desc="", wc_status="", ncs_wc_json=[], nodes_json={})
            db.add(cr)

        if 0 <= id_col < len(row) and clean_str(row[id_col]):
            cr.wc_desc = clean_str(row[id_col])
        if 0 <= is_col < len(row) and clean_str(row[is_col]):
            cr.wc_status = clean_str(row[is_col])
        if 0 <= inc < len(row):
            found = extract_12nc_list(clean_str(row[inc]))
            merged = list(dict.fromkeys([*(cr.ncs_wc_json or []), *found]))
            cr.ncs_wc_json = merged

        nodes = dict(cr.nodes_json or {})
        for node, pl, ac in node_cols:
            entry = dict(nodes.get(node) or {})
            # Preserve manually overridden dates on this node
            if entry.get("src") == "manual":
                continue
            changed = False
            if 0 <= pl < len(row):
                d = clean_date(row[pl])
                if d:
                    entry["plan"] = d
                    entry["src"] = "WC"
                    changed = True
            if 0 <= ac < len(row):
                d = clean_date(row[ac])
                if d:
                    entry["act"] = d
                    entry["src"] = "WC"
                    changed = True
            if changed:
                nodes[node] = entry
        cr.nodes_json = nodes
        count += 1

    _record_import(db, "wc", filename, count, user)
    db.commit()
    return {"imported": count}


def import_trackmaker(db: Session, filename: str, content: bytes, user: CurrentUser) -> dict[str, Any]:
    headers, body = read_tabular_bytes(filename, content, r"old|12nc|material")
    io_col = find_col(headers, r"old")
    in_col = find_col(headers, r"new")
    if io_col < 0 or in_col < 0:
        raise ValueError("Trackmaker file must include Old 12NC and New 12NC columns")

    children = list(db.scalars(select(SicrChild).options(selectinload(SicrChild.parts))).all())
    by_nc: dict[str, list[tuple[SicrChild, Any]]] = {}
    for c in children:
        for p in c.parts:
            by_nc.setdefault(extract_primary_12nc(p.nc) or p.nc, []).append((c, p))

    updated = 0
    for row in body:
        if io_col >= len(row) or in_col >= len(row):
            continue
        old_nc = extract_primary_12nc(clean_str(row[io_col]))
        new_nc = extract_primary_12nc(clean_str(row[in_col]))
        if not old_nc or not new_nc:
            continue
        for c, p in by_nc.get(old_nc, []):
            if p.new_nc != new_nc:
                log_change(db, user, c.id, f"{p.nc} new_nc", p.new_nc, new_nc, "Trackmaker import")
                p.new_nc = new_nc
                updated += 1

    _record_import(db, "tm", filename, updated, user)
    db.commit()
    return {"imported": updated}


def import_sap_stock(db: Session, filename: str, content: bytes, user: CurrentUser) -> dict[str, Any]:
    headers, body = read_tabular_bytes(filename, content, r"12nc|material")
    ic = find_col(headers, r"12nc|material")
    iq = find_col(headers, r"stock|qty|quantity|unrestricted")
    if ic < 0 or iq < 0:
        raise ValueError("SAP Stock file must include 12NC/Material and Stock/Qty columns")

    totals: dict[str, float] = {}
    for row in body:
        if ic >= len(row) or iq >= len(row):
            continue
        nc = extract_primary_12nc(clean_str(row[ic]))
        qty = clean_float(row[iq])
        if nc and qty is not None:
            totals[nc] = totals.get(nc, 0.0) + qty

    for nc, qty in totals.items():
        rec = db.get(SapStock, nc)
        if rec is None:
            db.add(SapStock(nc=nc, stock_qty=qty))
        else:
            rec.stock_qty = qty

    _record_import(db, "stock", filename, len(totals), user)
    db.commit()
    return {"imported": len(totals)}


def import_sap_md04(db: Session, filename: str, content: bytes, user: CurrentUser) -> dict[str, Any]:
    headers, body = read_tabular_bytes(filename, content, r"12nc|material")
    ic = find_col(headers, r"12nc|material")
    id_col = find_col(headers, r"date")
    iq = find_col(headers, r"qty|quantity|demand")
    if ic < 0 or id_col < 0 or iq < 0:
        raise ValueError("SAP MD04 file must include 12NC, Date, and Qty columns")

    grouped: dict[str, list[tuple[str, float]]] = {}
    for row in body:
        if max(ic, id_col, iq) >= len(row):
            continue
        nc = extract_primary_12nc(clean_str(row[ic]))
        d = clean_date(row[id_col])
        q = clean_float(row[iq])
        if nc and d and q is not None:
            grouped.setdefault(nc, []).append((d, abs(q)))

    count = 0
    for nc, items in grouped.items():
        db.execute(delete(SapMd04).where(SapMd04.nc == nc))
        for d, q in items:
            db.add(SapMd04(nc=nc, demand_date=d, qty=q))
            count += 1

    _record_import(db, "md04", filename, count, user)
    db.commit()
    return {"imported": count}


def import_sap_mb51(db: Session, filename: str, content: bytes, user: CurrentUser) -> dict[str, Any]:
    headers, body = read_tabular_bytes(filename, content, r"12nc|material")
    ic = find_col(headers, r"12nc|material")
    id_col = find_col(headers, r"date")
    iq = find_col(headers, r"qty|quantity")
    im = find_col(headers, r"movement|mvt")
    if ic < 0 or id_col < 0 or iq < 0:
        raise ValueError("SAP MB51 file must include 12NC, Date, and Qty columns")

    db.execute(delete(SapMb51))
    count = 0
    for row in body:
        if max(ic, id_col, iq) >= len(row):
            continue
        nc = extract_primary_12nc(clean_str(row[ic]))
        d = clean_date(row[id_col])
        q = clean_float(row[iq])
        mvt = clean_str(row[im]) if 0 <= im < len(row) else "101"
        if nc and d and q is not None:
            db.add(SapMb51(nc=nc, post_date=d, qty=abs(q), mvt_type=mvt or "101"))
            count += 1

    _record_import(db, "mb51", filename, count, user)
    db.commit()
    return {"imported": count}


def import_vendor_owners(db: Session, filename: str, content: bytes, user: CurrentUser) -> dict[str, Any]:
    headers, body = read_tabular_bytes(filename, content, r"vendor|supplier")
    iv = find_col(headers, r"vendor|supplier")
    is_col = find_col(headers, r"sqe")
    ib = find_col(headers, r"buyer")
    if iv < 0:
        raise ValueError("Vendor Owner file must include Vendor / Supplier column")

    vendor_rows = 0
    vendor_map: dict[str, tuple[str, str]] = {}
    for row in body:
        if iv >= len(row):
            continue
        vendor = clean_str(row[iv])
        if not vendor:
            continue
        sqe = clean_str(row[is_col]) if 0 <= is_col < len(row) else ""
        buyer = clean_str(row[ib]) if 0 <= ib < len(row) else ""
        rec = db.get(VendorOwner, vendor)
        if rec is None:
            rec = VendorOwner(vendor=vendor, sqe_owner=sqe, buyer_owner=buyer)
            db.add(rec)
        else:
            if sqe:
                rec.sqe_owner = sqe
            if buyer:
                rec.buyer_owner = buyer
        vendor_map[vendor] = (rec.sqe_owner, rec.buyer_owner)
        vendor_rows += 1

    sicr_updated = 0
    open_children = list(db.scalars(select(SicrChild).where(SicrChild.closed_at.is_(None))).all())
    for c in open_children:
        vkey = (c.supplier or "").strip()
        if vkey not in vendor_map:
            continue
        sqe, buyer = vendor_map[vkey]
        if sqe and c.sqe_owner != sqe:
            log_change(db, user, c.id, "owner sqe_owner", c.sqe_owner, sqe, "vendor upload")
            c.sqe_owner = sqe
            sicr_updated += 1
        if buyer and c.buyer_owner != buyer:
            log_change(db, user, c.id, "owner buyer_owner", c.buyer_owner, buyer, "vendor upload")
            c.buyer_owner = buyer
            sicr_updated += 1

    _record_import(db, "vendor_owner", filename, vendor_rows, user)
    db.commit()
    return {"vendor_rows": vendor_rows, "sicr_updated": sicr_updated}
