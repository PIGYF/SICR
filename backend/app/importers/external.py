from __future__ import annotations

import re
from typing import Any
import uuid

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from app.auth import CurrentUser, log_change, now_str
from app.domain.dates import extract_12nc_list, extract_primary_12nc
from app.domain.status_engine import CR_NODES
from app.domain.vendor_match import match_supplier, normalize_supplier_name
from app.importers.utils import clean_date, clean_float, clean_str, find_col, read_tabular_bytes
from app.models import CrItem, ImportBatch, ImportLog, SapMb51, SapMd04, SapStock, SicrChild, VendorAlias, VendorOwner


def _new_batch_id(kind: str) -> str:
    return f"{kind}_{now_str().replace('-', '').replace(':', '').replace(' ', '_')}_{uuid.uuid4().hex[:6]}"


def _record_import(
    db: Session,
    kind: str,
    filename: str,
    count: int,
    user: CurrentUser,
    warnings: list[str] | None = None,
    batch_id: str | None = None,
    stats: dict[str, Any] | None = None,
) -> str:
    ts = now_str()
    bid = batch_id or _new_batch_id(kind)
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
    db.add(
        ImportBatch(
            batch_id=bid,
            kind=kind,
            filename=filename,
            row_count=count,
            stats_json=stats or {"imported": count},
            imported_by=user.display_name,
            imported_at=ts,
        )
    )
    log_change(db, user, "import", kind, "", f"{filename} [{bid}] ({count} rows)")
    return bid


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

    batch_id = _new_batch_id("wc")
    count = 0
    for row in body:
        if ic < 0 or ic >= len(row):
            continue
        cr_id = clean_str(row[ic]).upper()
        if not cr_id:
            continue
        cr = db.get(CrItem, cr_id)
        if cr is None:
            cr = CrItem(id=cr_id, wc_desc="", wc_status="", ncs_wc_json=[], nodes_json={}, import_batch_id=batch_id)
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

    _record_import(db, "wc", filename, count, user, batch_id=batch_id)
    db.commit()
    return {"imported": count, "batch_id": batch_id}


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

    batch_id = _new_batch_id("stock")
    for nc, qty in totals.items():
        rec = db.get(SapStock, nc)
        if rec is None:
            db.add(SapStock(nc=nc, stock_qty=qty, import_batch_id=batch_id))
        else:
            rec.stock_qty = qty
            rec.import_batch_id = batch_id

    _record_import(db, "stock", filename, len(totals), user, batch_id=batch_id)
    db.commit()
    return {"imported": len(totals), "batch_id": batch_id}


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

    batch_id = _new_batch_id("md04")
    count = 0
    for nc, items in grouped.items():
        db.execute(delete(SapMd04).where(SapMd04.nc == nc))
        for d, q in items:
            db.add(SapMd04(nc=nc, demand_date=d, qty=q, import_batch_id=batch_id))
            count += 1

    _record_import(db, "md04", filename, count, user, batch_id=batch_id)
    db.commit()
    return {"imported": count, "batch_id": batch_id}


def import_sap_mb51(db: Session, filename: str, content: bytes, user: CurrentUser) -> dict[str, Any]:
    headers, body = read_tabular_bytes(filename, content, r"12nc|material")
    ic = find_col(headers, r"12nc|material")
    id_col = find_col(headers, r"date")
    iq = find_col(headers, r"qty|quantity")
    im = find_col(headers, r"movement|mvt")
    if ic < 0 or id_col < 0 or iq < 0:
        raise ValueError("SAP MB51 file must include 12NC, Date, and Qty columns")

    # P1-9 ②: MB51 strictly imports movement types 101 (+) / 102 (−) only
    batch_id = _new_batch_id("mb51")
    db.execute(delete(SapMb51))
    count = 0
    skipped_mvt = 0
    for row in body:
        if max(ic, id_col, iq) >= len(row):
            continue
        nc = extract_primary_12nc(clean_str(row[ic]))
        d = clean_date(row[id_col])
        q = clean_float(row[iq])
        mvt = (clean_str(row[im]) if 0 <= im < len(row) else "101") or "101"
        if mvt not in {"101", "102"}:
            skipped_mvt += 1
            continue
        if nc and d and q is not None:
            db.add(SapMb51(nc=nc, post_date=d, qty=abs(q), mvt_type=mvt, import_batch_id=batch_id))
            count += 1

    warnings = [f"Skipped {skipped_mvt} row(s) with movement type outside 101/102"] if skipped_mvt else []
    _record_import(
        db,
        "mb51",
        filename,
        count,
        user,
        warnings=warnings,
        batch_id=batch_id,
        stats={"imported": count, "skipped_other_mvt": skipped_mvt},
    )
    db.commit()
    return {"imported": count, "skipped_other_mvt": skipped_mvt, "batch_id": batch_id, "warnings": warnings}


def _canonical_suppliers_and_aliases(db: Session) -> tuple[list[str], dict[str, str]]:
    open_children = list(db.scalars(select(SicrChild).where(SicrChild.closed_at.is_(None))).all())
    all_suppliers = sorted({(c.supplier or "").strip() for c in open_children if (c.supplier or "").strip()})
    alias_rows = list(db.scalars(select(VendorAlias)).all())
    alias_map = {a.alias_norm: a.canonical_supplier for a in alias_rows}
    return all_suppliers, alias_map


def preview_vendor_owners(db: Session, filename: str, content: bytes) -> dict[str, Any]:
    """2.7: Preview vendor owner upload with exact/alias/fuzzy supplier matching."""
    headers, body = read_tabular_bytes(filename, content, r"vendor|supplier")
    iv = find_col(headers, r"vendor|supplier")
    is_col = find_col(headers, r"sqe")
    ib = find_col(headers, r"buyer")
    if iv < 0:
        raise ValueError("Vendor Owner file must include Vendor / Supplier column")

    canonical, alias_map = _canonical_suppliers_and_aliases(db)
    auto_rows: list[dict[str, Any]] = []
    suggested_rows: list[dict[str, Any]] = []
    unmatched_rows: list[dict[str, Any]] = []

    for row in body:
        if iv >= len(row):
            continue
        vendor = clean_str(row[iv])
        if not vendor:
            continue
        sqe = clean_str(row[is_col]) if 0 <= is_col < len(row) else ""
        buyer = clean_str(row[ib]) if 0 <= ib < len(row) else ""
        m = match_supplier(vendor, canonical, alias_map, threshold=0.85)
        entry = {
            "raw_vendor": vendor,
            "sqe_owner": sqe,
            "buyer_owner": buyer,
            "status": m["status"],
            "matched_supplier": m["matched_supplier"],
            "score": m["score"],
            "reason": m["reason"],
            "candidates": m["candidates"],
        }
        if m["status"] == "auto":
            auto_rows.append(entry)
        elif m["status"] == "suggested":
            suggested_rows.append(entry)
        else:
            unmatched_rows.append(entry)

    return {
        "filename": filename,
        "canonical_suppliers": canonical,
        "auto": auto_rows,
        "suggested": suggested_rows,
        "unmatched": unmatched_rows,
        "counts": {
            "auto": len(auto_rows),
            "suggested": len(suggested_rows),
            "unmatched": len(unmatched_rows),
        },
    }


def apply_vendor_owners(
    db: Session,
    filename: str,
    mappings: list[dict[str, Any]],
    user: CurrentUser,
) -> dict[str, Any]:
    """2.7: Save confirmed vendor aliases and apply owners (preserving manual overrides)."""
    ts = now_str()
    vendor_rows = 0
    aliases_saved = 0
    vendor_map: dict[str, tuple[str, str]] = {}

    for m in mappings:
        raw_vendor = clean_str(m.get("raw_vendor"))
        target = clean_str(m.get("matched_supplier")) or raw_vendor
        sqe = clean_str(m.get("sqe_owner"))
        buyer = clean_str(m.get("buyer_owner"))
        save_alias = bool(m.get("save_alias", True))
        if not target:
            continue

        # Remember confirmed alias when raw name differs from canonical supplier
        if save_alias and raw_vendor and raw_vendor != target:
            norm = normalize_supplier_name(raw_vendor)
            if norm:
                existing_alias = db.scalar(select(VendorAlias).where(VendorAlias.alias_norm == norm))
                if existing_alias is None:
                    db.add(
                        VendorAlias(
                            alias_raw=raw_vendor,
                            alias_norm=norm,
                            canonical_supplier=target,
                            confirmed_by=user.display_name,
                            confirmed_at=ts,
                        )
                    )
                    aliases_saved += 1
                elif existing_alias.canonical_supplier != target:
                    existing_alias.alias_raw = raw_vendor
                    existing_alias.canonical_supplier = target
                    existing_alias.confirmed_by = user.display_name
                    existing_alias.confirmed_at = ts
                    aliases_saved += 1

        rec = db.get(VendorOwner, target)
        if rec is None:
            rec = VendorOwner(vendor=target, sqe_owner=sqe, buyer_owner=buyer, is_manual_override=False)
            db.add(rec)
        elif not rec.is_manual_override:
            if sqe:
                rec.sqe_owner = sqe
            if buyer:
                rec.buyer_owner = buyer
        vendor_map[target] = (rec.sqe_owner, rec.buyer_owner)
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

    _record_import(
        db,
        "vendor_owner",
        filename,
        vendor_rows,
        user,
        stats={"vendor_rows": vendor_rows, "sicr_updated": sicr_updated, "aliases_saved": aliases_saved},
    )
    db.commit()
    return {"vendor_rows": vendor_rows, "sicr_updated": sicr_updated, "aliases_saved": aliases_saved}


def import_vendor_owners(db: Session, filename: str, content: bytes, user: CurrentUser) -> dict[str, Any]:
    """Direct upload convenience wrapper: applies auto-matched and exact rows (plus unmatched as-is)."""
    prev = preview_vendor_owners(db, filename, content)
    to_apply = [
        *prev["auto"],
        *[{**r, "matched_supplier": r["raw_vendor"], "save_alias": False} for r in prev["unmatched"]],
    ]
    res = apply_vendor_owners(db, filename, to_apply, user)
    res["suggested_skipped"] = len(prev["suggested"])
    return res
