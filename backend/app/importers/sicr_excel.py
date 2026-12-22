from __future__ import annotations

import io
import re
from typing import Any

import openpyxl
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.auth import CurrentUser, log_change, now_str
from app.domain.dates import extract_12nc_list
from app.domain.status_engine import normalize_status_statement
from app.importers.utils import (
    clean_date,
    clean_float,
    clean_optional,
    clean_raw_optional,
    clean_str,
    clean_yn,
)
from app.models import (
    CrItem,
    EolMapping,
    ImportBatch,
    ImportLog,
    LtbItem,
    OwnerRule,
    SicrChild,
    SicrPart,
)
import uuid


def _cell(row: tuple[Any, ...], idx: int | None) -> Any:
    if idx is None or idx < 0 or idx >= len(row):
        return None
    return row[idx]


def _header_map(row: tuple[Any, ...]) -> dict[str, int]:
    out: dict[str, int] = {}
    for i, val in enumerate(row):
        k = re.sub(r"\s+", " ", clean_str(val)).strip().lower()
        if k and k not in out:
            out[k] = i
    return out


def _pick_col(hmap: dict[str, int], *candidates: str) -> int | None:
    for cand in candidates:
        c = cand.lower()
        if c in hmap:
            return hmap[c]
    for cand in candidates:
        c = cand.lower()
        for k, idx in hmap.items():
            if c in k:
                return idx
    return None


def _derive_sicr_date(parent_uid: str, informed_date: Any) -> str | None:
    m = re.match(r"^SICR(\d{4})(\d{2})(\d{2})", parent_uid or "")
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return clean_date(informed_date)


def _normalize_products(raw: str | None) -> list[str]:
    if not raw:
        return []
    parts = [p.strip() for p in re.split(r"[,;/\n]+", raw) if p.strip()]
    norm_map = {
        "bb": "Big Bore",
        "incisivie": "Incisive",
        "varida": "Verida",
    }
    out: list[str] = []
    for p in parts:
        cleaned = norm_map.get(p.lower(), p)
        if cleaned.upper() not in {"NA", "N/A", "TBD", "ALL"} and cleaned not in out:
            out.append(cleaned)
    return out


def _parse_site_impact(buy_part_val: Any, date_val: Any, only_service: str | None = None, site: str = "SZ") -> tuple[str | None, str | None]:
    dt = clean_date(date_val)
    raw_d = clean_str(date_val).upper()
    raw_bp = clean_str(buy_part_val).upper()
    if dt:
        return "Y", dt
    if site == "SZ" and only_service == "Y":
        return "N", None
    if raw_d in {"NA", "N/A", "NO IMPACT", "N"} or raw_bp in {"NA", "N/A", "N"}:
        return "N", None
    if raw_bp and raw_bp not in {"TBD", "?"}:
        return "Y", None
    return None, None


def import_sicr_workbook(
    db: Session,
    filename: str,
    content: bytes,
    user: CurrentUser,
    replace_existing: bool = False,
) -> dict[str, Any]:
    wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    batch_id = f"sicr_{now_str().replace('-', '').replace(':', '').replace(' ', '_')}_{uuid.uuid4().hex[:6]}"
    warnings: list[str] = []
    stats = {
        "batch_id": batch_id,
        "sicr_children": 0,
        "sicr_parts": 0,
        "eol_mappings": 0,
        "ltb_upserted": 0,
        "ltb_skipped_non_sz": 0,
        "owner_rules": 0,
        "crs_discovered": 0,
    }

    try:
        # 1. Sheet 03_Open_SICR_List
        sheet03 = next((s for s in wb.sheetnames if "03_open" in s.lower() or "open_sicr" in s.lower()), None)
        if sheet03:
            if replace_existing:
                db.execute(delete(SicrPart))
                db.execute(delete(SicrChild))
                db.flush()

            ws = wb[sheet03]
            hmap: dict[str, int] = {}
            header_found = False

            existing_ids = set(db.scalars(select(SicrChild.id)).all())
            existing_cr_ids = set(db.scalars(select(CrItem.id)).all())

            for row_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
                if not header_found:
                    cand = _header_map(row)
                    if any("sicr_number" in k for k in cand):
                        hmap = cand
                        header_found = True
                    continue

                raw_sicr = clean_str(_cell(row, _pick_col(hmap, "sicr_number")))
                if not raw_sicr:
                    continue

                # Handle dirty cell containing multiple SICR IDs
                sicr_matches = re.findall(r"SICR[A-Za-z0-9]+", raw_sicr)
                if not sicr_matches:
                    warnings.append(f"03 row {row_idx}: skipped unrecognized SICR '{raw_sicr[:40]}'")
                    continue
                if len(sicr_matches) > 1:
                    warnings.append(f"03 row {row_idx}: multiple SICR IDs in one cell ({', '.join(sicr_matches)}); using primary {sicr_matches[0]}")

                child_id = sicr_matches[0]
                raw_parent = clean_str(_cell(row, _pick_col(hmap, "sicr_number_all")))
                pm = re.match(r"^(SICR\d{11})", raw_parent or child_id)
                parent_uid = pm.group(1) if pm else child_id[:15]

                if child_id in existing_ids:
                    warnings.append(f"03 row {row_idx}: duplicate SICR {child_id} skipped")
                    continue

                cr_raw = clean_str(_cell(row, _pick_col(hmap, "cr_number")))
                crs = list(dict.fromkeys(re.findall(r"CR\d+", cr_raw, re.IGNORECASE)))
                crs = [c.upper() for c in crs]
                for cr_id in crs:
                    if cr_id not in existing_cr_ids:
                        db.add(CrItem(id=cr_id, wc_desc="", wc_status="", ncs_wc_json=[], nodes_json={}, import_batch_id=batch_id))
                        existing_cr_ids.add(cr_id)
                        stats["crs_discovered"] += 1

                only_svc = clean_yn(_cell(row, _pick_col(hmap, "if_only_impact_service")))
                sz_imp, sz_ld = _parse_site_impact(
                    _cell(row, _pick_col(hmap, "sz_buy_part")),
                    _cell(row, _pick_col(hmap, "production_line_down_date")),
                    only_service=only_svc,
                    site="SZ",
                )
                hfa_imp, hfa_ld = _parse_site_impact(
                    _cell(row, _pick_col(hmap, "hfa_buy_part")),
                    _cell(row, _pick_col(hmap, "hfa_request_cut_in_date")),
                    site="HFA",
                )
                svc_bp = clean_raw_optional(_cell(row, _pick_col(hmap, "sps_buy_part_number")))
                svc_imp, svc_ld = _parse_site_impact(
                    svc_bp,
                    _cell(row, _pick_col(hmap, "sps_request_cut_in_date2", "sps_request_cut_in")),
                    site="Svc",
                )
                if only_svc == "Y" and svc_imp is None:
                    svc_imp = "Y"

                prod_cands = _normalize_products(clean_raw_optional(_cell(row, _pick_col(hmap, "product"))))
                single_prod = prod_cands[0] if len(prod_cands) == 1 else None

                comments_raw = clean_str(_cell(row, _pick_col(hmap, "comments")))
                last_upd = None
                cm = re.search(r"(20\d{2})[/.-](\d{1,2})[/.-](\d{1,2})", comments_raw)
                if cm:
                    last_upd = f"{cm.group(1)}-{int(cm.group(2)):02d}-{int(cm.group(3)):02d}"

                mat_lt_val = _cell(row, _pick_col(hmap, "material_lt"))
                mat_lt = clean_raw_optional(mat_lt_val)

                child = SicrChild(
                    id=child_id,
                    parent_uid=parent_uid,
                    crb_owner=clean_optional(_cell(row, _pick_col(hmap, "crb_owner"))),
                    supplier=clean_str(_cell(row, _pick_col(hmap, "supplier_legal_name"))),
                    category=clean_str(_cell(row, _pick_col(hmap, "category"))) or "Checking",
                    description=clean_str(_cell(row, _pick_col(hmap, "description_of_the_change"))),
                    function=clean_optional(_cell(row, _pick_col(hmap, "function"))),
                    sicr_date=_derive_sicr_date(parent_uid, _cell(row, _pick_col(hmap, "r&d_be_informed_date"))),
                    tracker_stage=clean_optional(_cell(row, _pick_col(hmap, "current_status"))),
                    coord_owner=clean_optional(_cell(row, _pick_col(hmap, "sicr_sqe-owner"))),
                    mp_owner="Feng Feng",
                    rd_owner=clean_optional(_cell(row, _pick_col(hmap, "rd_owner"))),
                    sqe_owner=clean_optional(_cell(row, _pick_col(hmap, "sqe_owner"))),
                    eco_owner=clean_optional(_cell(row, _pick_col(hmap, "stage2"))),
                    s1_plan=clean_date(_cell(row, _pick_col(hmap, "stage1_plan"))),
                    s1_act=clean_date(_cell(row, _pick_col(hmap, "stage1_actual"))),
                    cut_plan=clean_date(_cell(row, _pick_col(hmap, "prodcution_cut_in", "production_cut_in"))),
                    cut_act=clean_date(_cell(row, _pick_col(hmap, "prodcution_cut_in2", "production_cut_in2"))),
                    crs_json=crs,
                    comments=comments_raw,
                    last_update=last_upd,
                    material_lt=mat_lt,
                    closed_at=clean_date(_cell(row, _pick_col(hmap, "closed"))),
                    rfs=clean_optional(_cell(row, _pick_col(hmap, "rfs"))),
                    impacted_design_authorities=clean_optional(_cell(row, _pick_col(hmap, "impacted_design_authorities"))),
                    tier2_supplier=clean_optional(_cell(row, _pick_col(hmap, "tier2_supplier"))),
                    ltb_status=clean_raw_optional(_cell(row, _pick_col(hmap, "ltb_status"))),
                    sps_buy_part_number=svc_bp,
                    status_statement=normalize_status_statement(clean_str(_cell(row, _pick_col(hmap, "status_statement")))),
                    import_batch_id=batch_id,
                )
                db.add(child)
                existing_ids.add(child_id)
                stats["sicr_children"] += 1

                raw_ncs = clean_str(_cell(row, _pick_col(hmap, "philips_purchased_part number")))
                part_name = clean_str(_cell(row, _pick_col(hmap, "philips_purchased_part_name")))
                ncs = extract_12nc_list(raw_ncs)
                if not ncs and raw_ncs:
                    warnings.append(f"03 row {row_idx} ({child_id}): no 12-digit 12NC found in '{raw_ncs[:40]}'")

                redesign_yn = clean_yn(_cell(row, _pick_col(hmap, "design_change")))
                apqp_plan = clean_date(_cell(row, _pick_col(hmap, "apqp_plan")))
                apqp_done = clean_date(_cell(row, _pick_col(hmap, "apqp_actual")))
                apqp_yn = "Y" if (apqp_plan or apqp_done) else None
                ltb_flag = clean_yn(_cell(row, _pick_col(hmap, "if_ltb")))
                ltb_due = clean_date(_cell(row, _pick_col(hmap, "ltb_due_date")))

                for nc in ncs:
                    db.add(
                        SicrPart(
                            sicr_id=child_id,
                            nc=nc,
                            name=part_name,
                            product=single_prod,
                            product_cands_json=prod_cands,
                            tier="T1",
                            sz_imp=sz_imp,
                            sz_ld=sz_ld,
                            hfa_imp=hfa_imp,
                            hfa_ld=hfa_ld,
                            svc_imp=svc_imp,
                            svc_ld=svc_ld,
                            redesign=redesign_yn,
                            apqp=apqp_yn,
                            apqp_plan=apqp_plan,
                            apqp_done=apqp_done,
                            ltb_flag=ltb_flag,
                            ltb_due=ltb_due,
                            # P1-6: seed per-12NC cut-in dates from 03_Open_SICR_List row
                            cut_plan=child.cut_plan,
                            cut_act=child.cut_act,
                        )
                    )
                    stats["sicr_parts"] += 1

        # 2. Sheet 05_EOL Inventory Tracking
        sheet05 = next((s for s in wb.sheetnames if "05_eol" in s.lower()), None)
        if sheet05:
            ws = wb[sheet05]
            if replace_existing:
                db.execute(delete(EolMapping).where(EolMapping.source == "05 sheet"))
                db.flush()
            hmap05: dict[str, int] = {}
            found05 = False
            for row in ws.iter_rows(values_only=True):
                if not found05:
                    cand = _header_map(row)
                    if "buy_part" in cand or "eol_components" in cand:
                        hmap05 = cand
                        found05 = True
                    continue
                bp = clean_str(_cell(row, _pick_col(hmap05, "buy_part")))
                comp = clean_str(_cell(row, _pick_col(hmap05, "eol_components")))
                if not bp and not comp:
                    continue
                usage = clean_float(_cell(row, _pick_col(hmap05, "usage"))) or 1.0
                if usage <= 0:
                    usage = 1.0
                db.add(
                    EolMapping(
                        comp=comp or bp,
                        mpn=clean_str(_cell(row, _pick_col(hmap05, "eol_mpn"))),
                        comp_desc=clean_str(_cell(row, _pick_col(hmap05, "eol_desc"))),
                        bp=bp or comp,
                        bp_desc=clean_str(_cell(row, _pick_col(hmap05, "buy_part_desc"))),
                        usage=usage,
                        sicr=clean_str(_cell(row, _pick_col(hmap05, "sicr"))),
                        inv=clean_float(_cell(row, _pick_col(hmap05, "inventory"))),
                        demand=clean_float(_cell(row, _pick_col(hmap05, "demand"))),
                        supp_stock=clean_float(_cell(row, _pick_col(hmap05, "supplier stock"))),
                        updated_date=clean_date(_cell(row, _pick_col(hmap05, "updating date"))),
                        source="05 sheet",
                        import_batch_id=batch_id,
                    )
                )
                stats["eol_mappings"] += 1

        # 3. Sheet 06_LTB_Tracking — Upsert by (SICR, Item, PO), SZ only, preserve manual baselines!
        sheet06 = next((s for s in wb.sheetnames if "06_ltb" in s.lower()), None)
        if sheet06:
            ws = wb[sheet06]
            hmap06: dict[str, int] = {}
            found06 = False
            for row in ws.iter_rows(values_only=True):
                if not found06:
                    cand = _header_map(row)
                    if "ltb site" in cand or "ltb 12nc" in cand:
                        hmap06 = cand
                        found06 = True
                    continue

                site = clean_str(_cell(row, _pick_col(hmap06, "ltb site")))
                sicr_raw = clean_str(_cell(row, _pick_col(hmap06, "sicr")))
                item_nc = clean_str(_cell(row, _pick_col(hmap06, "ltb 12nc")))
                if not sicr_raw and not item_nc:
                    continue
                if site.upper() != "SZ":
                    stats["ltb_skipped_non_sz"] += 1
                    continue

                po = clean_str(_cell(row, _pick_col(hmap06, "ltb po")))
                dedup_key = f"{sicr_raw}|{item_nc}|{po}"
                uids = list(dict.fromkeys(re.findall(r"SICR\d{11}", sicr_raw)))
                if not uids and sicr_raw:
                    uids = [sicr_raw[:15]]

                existing = db.scalar(select(LtbItem).where(LtbItem.dedup_key == dedup_key))
                rest_cov_raw = _cell(row, _pick_col(hmap06, "rest coverage"))
                rest_cov = clean_date(rest_cov_raw) or clean_raw_optional(rest_cov_raw)

                fields = {
                    "sicr": sicr_raw,
                    "uids_json": uids,
                    "supplier": clean_str(_cell(row, _pick_col(hmap06, "ltb supplier"))),
                    "item_nc": item_nc,
                    "description": clean_str(_cell(row, _pick_col(hmap06, "ltb description"))),
                    "item_type": clean_str(_cell(row, _pick_col(hmap06, "type"))),
                    "ltb_type": clean_str(_cell(row, _pick_col(hmap06, "ltb type"))),
                    "po": po,
                    "site": "SZ",
                    "unit_price": clean_float(_cell(row, _pick_col(hmap06, "unit price"))),
                    "qty": clean_float(_cell(row, _pick_col(hmap06, "ltb qty"))),
                    "cost": clean_float(_cell(row, _pick_col(hmap06, "ltb cost"))),
                    "already_consumed": clean_float(_cell(row, _pick_col(hmap06, "already consumed"))),
                    "rest_opo": clean_float(_cell(row, _pick_col(hmap06, "rest opo"))),
                    "vendor_liab": clean_float(_cell(row, _pick_col(hmap06, "vendor liability"))),
                    "excess": clean_float(_cell(row, _pick_col(hmap06, "excess risk"))),
                    "ltb_date": clean_date(_cell(row, _pick_col(hmap06, "ltb date"))),
                    "ltb_coverage": clean_date(_cell(row, _pick_col(hmap06, "ltb coverage"))),
                    "rest_coverage": rest_cov,
                    "redesign_risk": clean_raw_optional(_cell(row, _pick_col(hmap06, "redesign risk"))),
                    "updated_date": clean_date(_cell(row, _pick_col(hmap06, "update date"))),
                    "opo_stock": clean_float(_cell(row, _pick_col(hmap06, "ltb opo + stock"))),
                }

                if existing is None:
                    db.add(LtbItem(dedup_key=dedup_key, import_batch_id=batch_id, **fields))
                else:
                    # Update tracker metrics while STRICTLY preserving baseline_qty / baseline_date!
                    for k, v in fields.items():
                        setattr(existing, k, v)
                stats["ltb_upserted"] += 1

        # 4. Sheet 10_Function_Owner
        sheet10 = next((s for s in wb.sheetnames if "10_function" in s.lower()), None)
        if sheet10:
            ws = wb[sheet10]
            db.execute(delete(OwnerRule))
            db.flush()
            hmap10: dict[str, int] = {}
            found10 = False
            for row in ws.iter_rows(values_only=True):
                if not found10:
                    cand = _header_map(row)
                    if "department" in cand and "owner" in cand:
                        hmap10 = cand
                        found10 = True
                    continue
                dept = clean_str(_cell(row, _pick_col(hmap10, "department"))).upper()
                fn = clean_str(_cell(row, _pick_col(hmap10, "function")))
                own = clean_str(_cell(row, _pick_col(hmap10, "owner")))
                if not dept or not fn or not own:
                    continue
                if "RD" in dept or "R&D" in dept:
                    rtype = "rd"
                elif "ECO" in dept:
                    rtype = "eco"
                elif "PPM" in dept or "PROC" in dept:
                    rtype = "product"
                else:
                    continue
                db.add(OwnerRule(rule_type=rtype, match_key=fn, owner_name=own))
                stats["owner_rules"] += 1

    finally:
        wb.close()

    total_rows = stats["sicr_children"] + stats["eol_mappings"] + stats["ltb_upserted"]
    log = db.get(ImportLog, "sicr_excel")
    ts = now_str()
    if log is None:
        db.add(
            ImportLog(
                kind="sicr_excel",
                filename=filename,
                row_count=total_rows,
                warnings_json=warnings[:100],
                imported_by=user.display_name,
                imported_at=ts,
            )
        )
    else:
        log.filename = filename
        log.row_count = total_rows
        log.warnings_json = warnings[:100]
        log.imported_by = user.display_name
        log.imported_at = ts

    db.add(
        ImportBatch(
            batch_id=batch_id,
            kind="sicr_excel",
            filename=filename,
            row_count=total_rows,
            stats_json=stats,
            imported_by=user.display_name,
            imported_at=ts,
        )
    )
    log_change(db, user, "import", "sicr_excel", "", f"{filename} [{batch_id}] ({stats['sicr_children']} SICRs, {stats['ltb_upserted']} LTB)")
    db.commit()
    return {"batch_id": batch_id, "stats": stats, "warnings": warnings[:100], "warning_count": len(warnings)}
