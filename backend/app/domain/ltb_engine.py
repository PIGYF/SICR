from __future__ import annotations

from datetime import date
import re
from typing import Any

from app.domain.dates import add_days, diff_days, edate, iso_date, parse_iso_date
from app.domain.status_engine import (
    ApqpGroupSummary,
    child_cut_in,
    child_line_down,
    is_t2,
)
from app.models import EolMapping, LtbItem, SapMb51, SicrChild

# P1-9 ②: MB51 strictly takes 101 (+) / 102 (−) for supplier-side stock simulation
ALLOWED_MVTS = {"101", "102"}
REVERSAL_MVTS = {"102"}


def ltb_linked_buy_parts(
    item: LtbItem,
    eol_mappings: list[EolMapping],
    open_children: list[SicrChild],
    t2_ncs: set[str],
) -> list[dict[str, Any]]:
    nc = (item.item_nc or "").strip()
    is_12 = bool(re.fullmatch(r"\d{12}", nc))
    if re.search(r"buy\s*part", item.item_type or "", re.IGNORECASE) and is_12:
        return [{"bp": nc, "usage": 1.0, "src": "LTB item = buy part"}]

    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for m in eol_mappings:
        if (m.comp or "").strip() == nc and re.fullmatch(r"\d{12}", (m.bp or "").strip()):
            bp = m.bp.strip()
            if bp not in seen:
                out.append({"bp": bp, "usage": float(m.usage or 1.0), "src": "EOL mapping"})
                seen.add(bp)

    if not out and is_12:
        out.append({"bp": nc, "usage": 1.0, "src": "LTB item"})
        seen.add(nc)

    if not out:
        uids = set(item.uids_json or [])
        for c in open_children:
            if c.parent_uid in uids:
                for p in c.parts:
                    if not is_t2(p, t2_ncs) and p.nc not in seen:
                        out.append({"bp": p.nc, "usage": 1.0, "src": "SICR 12NC – usage 1 assumed"})
                        seen.add(p.nc)

    return out


def compute_ltb_row(
    item: LtbItem,
    eol_mappings: list[EolMapping],
    open_children: list[SicrChild],
    sap_mb51: list[SapMb51],
    t2_ncs: set[str],
    apqp_group_map: dict[str, ApqpGroupSummary],
    today: date,
    baseline_history: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    today_iso = iso_date(today) or ""
    qty = float(item.baseline_qty) if item.baseline_qty is not None else (
        float(item.opo_stock) if item.opo_stock is not None else None
    )
    bdate = item.baseline_date or item.updated_date

    bps = ltb_linked_buy_parts(item, eol_mappings, open_children, t2_ncs)
    usage_by_bp = {b["bp"]: b["usage"] for b in bps}

    # Build 12 calendar months ending with current month
    first_of_this_month = date(today.year, today.month, 1)
    months: list[dict[str, Any]] = []
    for i in range(11, -1, -1):
        md = edate(first_of_this_month, -i)
        months.append({"month": md.strftime("%Y-%m"), "consumed": 0.0, "remaining": None})
    month_idx = {m["month"]: m for m in months}

    consumed_since_base = 0.0
    has_mb51 = False
    for r in sap_mb51:
        mvt = str(r.mvt_type).strip()
        if mvt not in ALLOWED_MVTS:
            continue
        u = usage_by_bp.get(r.nc)
        if u is None or not r.post_date:
            continue
        has_mb51 = True
        sign = -1.0 if mvt in REVERSAL_MVTS else 1.0
        q = sign * float(r.qty or 0.0) * u
        ym = r.post_date[:7]
        if ym in month_idx:
            month_idx[ym]["consumed"] += q
        if bdate and bdate <= r.post_date <= today_iso:
            consumed_since_base += q

    remaining = max(0.0, qty - consumed_since_base) if qty is not None else None

    # Deviation between latest supplier-reported baseline qty and calculated remaining qty
    reported_vs_calc_diff: float | None = None
    if qty is not None and remaining is not None:
        reported_vs_calc_diff = round(qty - remaining, 2)

    # Last 3 COMPLETED calendar months prior to current month: months[-4:-1]
    avg_3m = sum(m["consumed"] for m in months[-4:-1]) / 3.0

    running = qty
    bmonth = bdate[:7] if bdate else None
    for m in months:
        m["consumed"] = round(m["consumed"], 2)
        if running is not None and bmonth and m["month"] >= bmonth:
            running -= m["consumed"]
            m["remaining"] = round(max(0.0, running), 2)
        else:
            m["remaining"] = None

    run_out: str | None = None
    if remaining is not None and avg_3m > 0:
        days_left = round((remaining / avg_3m) * 30.4)
        run_out = iso_date(add_days(today, days_left))

    uids = set(item.uids_json or [])
    if not uids and item.sicr:
        uids.add(item.sicr.strip())
    linked_children = [c for c in open_children if c.parent_uid in uids or c.id in uids]
    lds = sorted(
        d for c in linked_children for d, _ in [child_line_down(c)] if d and d != "NA"
    )
    earliest_ld = lds[0] if lds else None

    cut_ins = sorted(
        ci["d"]
        for c in linked_children
        for ci in [child_cut_in(c, t2_ncs, apqp_group_map)]
        if ci and ci["d"]
    )
    latest_cut = cut_ins[-1] if cut_ins else None

    upd_d = parse_iso_date(item.updated_date)
    stale = bool(upd_d and diff_days(today, upd_d) > 90)
    short = bool(run_out and latest_cut and run_out < latest_cut)

    return {
        "id": item.id,
        "sicr": item.sicr,
        "uids": item.uids_json or [],
        "supplier": item.supplier,
        "item_nc": item.item_nc,
        "description": item.description,
        "item_type": item.item_type,
        "ltb_type": item.ltb_type,
        "po": item.po,
        "site": item.site,
        "unit_price": item.unit_price,
        "qty": item.qty,
        "cost": item.cost,
        "already_consumed": item.already_consumed,
        "rest_opo": item.rest_opo,
        "vendor_liab": item.vendor_liab,
        "excess": item.excess,
        "rest_coverage": item.rest_coverage,
        "redesign_risk": item.redesign_risk,
        "updated_date": item.updated_date,
        "opo_stock": item.opo_stock,
        "baseline_qty": qty,
        "baseline_date": bdate,
        "baseline_is_manual": item.baseline_qty is not None or item.baseline_date is not None,
        "baseline_history": baseline_history or [],
        "reported_qty": round(qty, 2) if qty is not None else None,
        "reported_vs_calc_diff": reported_vs_calc_diff,
        "consumed": round(consumed_since_base, 2),
        "remaining": round(remaining, 2) if remaining is not None else None,
        "avg_3m": round(avg_3m, 2),
        "run_out": run_out,
        "line_down": earliest_ld,
        "cut_in": latest_cut,
        "short": short,
        "stale": stale,
        "has_mb51": has_mb51,
        "linked_bps": bps,
        "months": months,
    }
