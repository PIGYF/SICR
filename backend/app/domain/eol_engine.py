from __future__ import annotations

from datetime import date
import re
from typing import Any

from app.domain.dates import end_of_month, iso_date
from app.domain.status_engine import child_priority, coverage_bucket, priority_rank
from app.models import EolMapping, EolSupplierStock, LtbItem, SapMb51, SapMd04, SapStock, SicrChild

# P1-9 ②: MB51 strictly takes 101 (+) / 102 (−) for supplier-side stock simulation
ALLOWED_MVTS = {"101", "102"}
REVERSAL_MVTS = {"102"}


def component_key(m: EolMapping) -> str:
    return (m.comp or m.mpn or m.bp or "").strip()


def _bp_priority_map(open_children: list[SicrChild], today: date) -> tuple[dict[str, int], dict[str, bool]]:
    """Return (best priority rank per buy part, whether SZ is impacted per buy part)."""
    bp_prio: dict[str, int] = {}
    bp_seen: set[str] = set()
    bp_sz_imp: dict[str, bool] = {}

    for c in open_children:
        rank = priority_rank(child_priority(c, today))
        for p in c.parts:
            bp_seen.add(p.nc)
            if p.nc not in bp_prio or rank < bp_prio[p.nc]:
                bp_prio[p.nc] = rank
            if p.sz_imp != "N":
                bp_sz_imp[p.nc] = True
            else:
                bp_sz_imp.setdefault(p.nc, False)

    # Buy parts not in any open SICR default to SZ impacted=True
    return bp_prio, {nc: bp_sz_imp.get(nc, True) for nc in bp_seen}


def compute_eol_components(
    mappings: list[EolMapping],
    supplier_stocks: dict[str, EolSupplierStock],
    open_children: list[SicrChild],
    ltb_items: list[LtbItem],
    sap_stocks: dict[str, SapStock],
    sap_md04: dict[str, list[SapMd04]],
    sap_mb51: list[SapMb51],
    today: date,
) -> list[dict[str, Any]]:
    today_iso = iso_date(today) or ""
    bp_prio, bp_sz_map = _bp_priority_map(open_children, today)

    grouped: dict[str, dict[str, Any]] = {}
    for m in mappings:
        k = component_key(m)
        if not k:
            continue
        o = grouped.setdefault(
            k,
            {
                "key": k,
                "mpn": m.mpn or "",
                "desc": m.comp_desc or "",
                "sicrs": set(),
                "bps": {},
                "supp05": 0.0,
                "supp_date": None,
            },
        )
        if m.mpn and not o["mpn"]:
            o["mpn"] = m.mpn
        if m.comp_desc and not o["desc"]:
            o["desc"] = m.comp_desc
        if m.sicr:
            for uid in re.findall(r"SICR\d{11}", m.sicr):
                o["sicrs"].add(uid)
            if not re.findall(r"SICR\d{11}", m.sicr):
                o["sicrs"].add(m.sicr[:15])

        bp_entry = o["bps"].setdefault(
            m.bp,
            {
                "bp": m.bp,
                "usage": float(m.usage or 1.0),
                "desc": m.bp_desc or "",
                "inv": None,
                "dem": None,
            },
        )
        if m.inv is not None:
            bp_entry["inv"] = max(bp_entry["inv"] or 0.0, float(m.inv))
        if m.demand is not None:
            bp_entry["dem"] = max(bp_entry["dem"] or 0.0, float(m.demand))
        if m.supp_stock is not None:
            o["supp05"] = max(o["supp05"], float(m.supp_stock))
        if m.updated_date and (o["supp_date"] is None or m.updated_date > o["supp_date"]):
            o["supp_date"] = m.updated_date

    def run_scenario(comp_obj: dict[str, Any], with_ltb: bool) -> dict[str, Any]:
        sup_override = supplier_stocks.get(comp_obj["key"])
        sq = float(sup_override.qty) if sup_override else float(comp_obj["supp05"])
        sd = sup_override.report_date if sup_override else comp_obj["supp_date"]

        cons = 0.0
        if sd:
            for r in sap_mb51:
                mvt = str(r.mvt_type).strip()
                if mvt not in ALLOWED_MVTS:
                    continue
                bp_info = comp_obj["bps"].get(r.nc)
                if bp_info and r.post_date and sd <= r.post_date <= today_iso:
                    sign = -1.0 if mvt in REVERSAL_MVTS else 1.0
                    cons += sign * float(r.qty or 0.0) * float(bp_info["usage"])

        now_qty = max(0.0, sq - cons)

        ltb_entries: list[dict[str, Any]] = []
        if with_ltb:
            sicr_set = comp_obj["sicrs"]
            for l in ltb_items:
                l_uids = set(l.uids_json or [])
                item_nc = (l.item_nc or "").strip()
                if not (l_uids & sicr_set):
                    continue
                if item_nc != comp_obj["key"] and item_nc not in comp_obj["bps"]:
                    continue
                rem = (
                    float(l.opo_stock)
                    if l.opo_stock is not None
                    else (round(l.rest_opo / l.unit_price) if l.unit_price and l.rest_opo else 0.0)
                )
                is_bp = bool(re.search(r"buy\s*part", l.item_type or "", re.IGNORECASE)) and item_nc in comp_obj["bps"]
                ltb_entries.append({"rem": max(0.0, rem), "bp": item_nc if is_bp else None})

        bp_results: dict[str, dict[str, Any]] = {}
        shortages: list[dict[str, Any]] = []

        for bp_code, b in comp_obj["bps"].items():
            if bp_code in bp_sz_map and not bp_sz_map[bp_code]:
                bp_results[bp_code] = {"skip": True}
                continue

            sap_rec = sap_stocks.get(bp_code)
            base_stock = float(sap_rec.stock_qty) if sap_rec else float(b["inv"] or 0.0)
            bp_ltb_add = sum(x["rem"] for x in ltb_entries if x["bp"] == bp_code)
            st = base_stock + bp_ltb_add

            md_rows = sap_md04.get(bp_code) or []
            if md_rows:
                events = sorted(
                    ({"date": e.demand_date, "qty": float(e.qty or 0.0)} for e in md_rows if e.demand_date >= today_iso),
                    key=lambda x: x["date"],
                )
                dsrc = "MD04"
            elif b["dem"] and b["dem"] > 0:
                events = [
                    {"date": iso_date(end_of_month(today, i)) or "", "qty": float(b["dem"])}
                    for i in range(24)
                ]
                dsrc = "05 avg"
            else:
                events = []
                dsrc = "none"

            own_ld: str | None = None
            for ev in events:
                q = ev["qty"]
                if st >= q:
                    st -= q
                else:
                    short = q - st
                    st = 0.0
                    if own_ld is None:
                        own_ld = ev["date"]
                    shortages.append(
                        {
                            "date": ev["date"],
                            "bp": bp_code,
                            "need": short * float(b["usage"]),
                            "prio": bp_prio.get(bp_code, 99),
                        }
                    )

            bp_results[bp_code] = {
                "skip": False,
                "src": "SAP" if sap_rec else "05",
                "stock": round(base_stock, 2),
                "dsrc": dsrc,
                "own": own_ld,
                "ld": None,
                "used": 0.0,
            }

        pool = now_qty + sum(x["rem"] for x in ltb_entries if x["bp"] is None)
        # Deterministic same-day allocation: demand date -> Priority severity -> 12NC
        shortages.sort(key=lambda s: (s["date"], s["prio"], s["bp"]))
        for s in shortages:
            r = bp_results[s["bp"]]
            alloc = min(s["need"], pool)
            pool -= alloc
            r["used"] += alloc
            if alloc + 1e-9 < s["need"] and r["ld"] is None:
                r["ld"] = s["date"]

        lds = sorted(r["ld"] for r in bp_results.values() if not r.get("skip") and r.get("ld"))
        earliest_ld = lds[0] if lds else None
        return {
            "sq": round(sq, 2),
            "sd": sd,
            "cons": round(cons, 2),
            "now": round(now_qty, 2),
            "ld": earliest_ld,
            "coverage": coverage_bucket(earliest_ld, today) if earliest_ld else "> 24M",
            "bps": bp_results,
        }

    results: list[dict[str, Any]] = []
    for o in grouped.values():
        no_ltb = run_scenario(o, False)
        with_ltb = run_scenario(o, True)
        results.append(
            {
                "key": o["key"],
                "mpn": o["mpn"],
                "desc": o["desc"],
                "sicrs": sorted(o["sicrs"]),
                "bps": [
                    {
                        "bp": b["bp"],
                        "usage": b["usage"],
                        "desc": b["desc"],
                        "no_ltb": no_ltb["bps"].get(b["bp"], {}),
                        "with_ltb": with_ltb["bps"].get(b["bp"], {}),
                    }
                    for b in o["bps"].values()
                ],
                "no_ltb": {k: v for k, v in no_ltb.items() if k != "bps"},
                "with_ltb": {k: v for k, v in with_ltb.items() if k != "bps"},
            }
        )

    results.sort(key=lambda r: (r["no_ltb"]["ld"] or "9999-99-99", r["key"]))
    return results
