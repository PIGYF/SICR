from __future__ import annotations

from datetime import date
from typing import Any

from app.domain.dates import diff_days, parse_iso_date
from app.domain.status_engine import (
    ApqpGroupSummary,
    child_gap,
    child_line_down,
    child_priority,
    effective_part,
)
from app.models import SicrChild


def compute_supplier_performance(
    open_children: list[SicrChild],
    t2_ncs: set[str],
    apqp_group_map: dict[str, ApqpGroupSummary],
    today: date,
) -> list[dict[str, Any]]:
    by_supplier: dict[str, list[SicrChild]] = {}
    for c in open_children:
        sup = (c.supplier or "(blank)").strip() or "(blank)"
        by_supplier.setdefault(sup, []).append(c)

    rows: list[dict[str, Any]] = []
    for sup, cs in by_supplier.items():
        notices: list[int] = []
        apqp_done = 0
        apqp_on_time = 0
        eol_count = 0
        ltb_count = 0
        rd_count = 0
        crit_count = 0
        gap_count = 0
        part_count = 0

        for c in cs:
            part_count += len(c.parts)
            if (c.category or "").strip().lower() == "eol":
                eol_count += 1
            ld, _ = child_line_down(c)
            if ld and ld != "NA" and c.sicr_date:
                d_ld = parse_iso_date(ld)
                d_s = parse_iso_date(c.sicr_date)
                if d_ld and d_s:
                    notices.append(diff_days(d_ld, d_s))

            if any(p.ltb_flag == "Y" for p in c.parts):
                ltb_count += 1
            if any(effective_part(c, p, t2_ncs, apqp_group_map).redesign == "Y" for p in c.parts):
                rd_count += 1
            if child_priority(c, today) == "Critical":
                crit_count += 1
            if child_gap(c, t2_ncs, apqp_group_map):
                gap_count += 1

            for p in c.parts:
                e = effective_part(c, p, t2_ncs, apqp_group_map)
                if e.apqp == "Y" and e.done:
                    apqp_done += 1
                    if not e.plan or e.done <= e.plan:
                        apqp_on_time += 1

        n = len(cs)
        avg_notice = round(sum(notices) / len(notices)) if notices else None
        rows.append(
            {
                "supplier": sup,
                "sicr_count": n,
                "part_count": part_count,
                "eol_count": eol_count,
                "eol_pct": round(eol_count / n * 100) if n else 0,
                "avg_notice_days": avg_notice,
                "lt_90d": sum(1 for x in notices if x < 90),
                "lt_180d": sum(1 for x in notices if x < 180),
                "ltb_count": ltb_count,
                "ltb_pct": round(ltb_count / n * 100) if n else 0,
                "redesign_count": rd_count,
                "redesign_pct": round(rd_count / n * 100) if n else 0,
                "apqp_done": apqp_done,
                "apqp_on_time": apqp_on_time,
                "critical_count": crit_count,
                "gap_count": gap_count,
            }
        )

    rows.sort(key=lambda r: (-r["sicr_count"], r["supplier"]))
    return rows
