from __future__ import annotations

from dataclasses import dataclass
from datetime import date
import re
from typing import Any

from app.auth import FUNC_META
from app.domain.dates import (
    add_days,
    diff_days,
    edate,
    extract_12nc_list,
    extract_primary_12nc,
    iso_date,
    normalize_search,
    parse_iso_date,
)
from app.models import ApqpGroup, CrItem, ParentStatus, SicrChild, SicrPart

PRIORITY_ORDER: tuple[str, ...] = ("Critical", "High", "Medium", "Checking", "Low", "No impact", "Closed")
STAGE_ORDER: tuple[str, ...] = (
    "CR release",
    "Assessment",
    "Stage1 – redesign",
    "T2 APQP",
    "APQP",
    "Cut-in",
    "Ready to close",
    "Closed",
)
STATUS_STATEMENT_ORDER: tuple[str, ...] = ("Delayed", "Risky", "On track", "Not Start")
SITES: tuple[tuple[str, str, str, str], ...] = (
    ("SZ", "SZ", "sz_imp", "sz_ld"),
    ("HFA", "HFA", "hfa_imp", "hfa_ld"),
    ("Svc", "Service", "svc_imp", "svc_ld"),
)
CR_NODES: tuple[str, ...] = (
    "Open",
    "Under review",
    "CCB approved",
    "ECN created",
    "Change tasks",
    "Implementation",
    "Resolved",
)

_REMARK_DATE_RX = re.compile(r"^(20\d{2})[/.-](\d{1,2})[/.-](\d{1,2})")


def normalize_status_statement(raw: str | None) -> str | None:
    if not raw:
        return None
    v = raw.strip().lower()
    if "delay" in v:
        return "Delayed"
    if "risk" in v:
        return "Risky"
    if "track" in v:
        return "On track"
    if "start" in v:
        return "Not Start"
    return None


def priority_rank(p: str) -> int:
    try:
        return PRIORITY_ORDER.index(p)
    except ValueError:
        return len(PRIORITY_ORDER)


def stage_rank(s: str) -> int:
    try:
        return STAGE_ORDER.index(s)
    except ValueError:
        return len(STAGE_ORDER)


def status_statement_rank(s: str | None) -> int:
    if not s:
        return len(STATUS_STATEMENT_ORDER)
    try:
        return STATUS_STATEMENT_ORDER.index(s)
    except ValueError:
        return len(STATUS_STATEMENT_ORDER)


def collect_t2_ncs(children: list[SicrChild]) -> set[str]:
    return {p.nc for c in children for p in c.parts if p.tier == "T2"}


def is_t2(part: SicrPart, t2_ncs: set[str]) -> bool:
    return part.tier == "T2" or part.nc in t2_ncs


def used_in_list(part: SicrPart) -> list[str]:
    return extract_12nc_list(part.used_in)


def t1_children_of(child: SicrChild, part: SicrPart, t2_ncs: set[str]) -> list[SicrPart]:
    used = set(used_in_list(part))
    return [x for x in child.parts if not is_t2(x, t2_ncs) and (x.nc in used or extract_primary_12nc(x.nc) in used)]


def t2_parents_of(child: SicrChild, part: SicrPart, t2_ncs: set[str]) -> list[SicrPart]:
    p_key = extract_primary_12nc(part.nc) or part.nc
    return [
        x
        for x in child.parts
        if is_t2(x, t2_ncs) and (part.nc in used_in_list(x) or p_key in used_in_list(x))
    ]


def ordered_parts(child: SicrChild, t2_ncs: set[str]) -> list[SicrPart]:
    out: list[SicrPart] = []
    seen: set[int] = set()
    for t2 in [p for p in child.parts if is_t2(p, t2_ncs)]:
        out.append(t2)
        seen.add(t2.id)
        for t1 in t1_children_of(child, t2, t2_ncs):
            if t1.id not in seen:
                out.append(t1)
                seen.add(t1.id)
    for p in child.parts:
        if p.id not in seen:
            out.append(p)
            seen.add(p.id)
    return out


def part_impacted(part: SicrPart) -> bool:
    return any(getattr(part, imp_col) != "N" for _, _, imp_col, _ in SITES)


def part_all_not_impacted(part: SicrPart) -> bool:
    return all(getattr(part, imp_col) == "N" for _, _, imp_col, _ in SITES)


def part_line_down(part: SicrPart) -> tuple[str | None, str | None]:
    best_d: str | None = None
    best_site: str | None = None
    for _, label, imp_col, ld_col in SITES:
        imp = getattr(part, imp_col)
        ld = getattr(part, ld_col)
        if imp != "N" and ld and parse_iso_date(ld):
            if best_d is None or ld < best_d:
                best_d = ld
                best_site = label
    if best_d:
        return best_d, best_site
    if part_all_not_impacted(part):
        return "NA", None
    return None, None


def child_line_down(child: SicrChild) -> tuple[str | None, str | None]:
    best_d: str | None = None
    best_site: str | None = None
    na_count = 0
    for p in child.parts:
        d, site = part_line_down(p)
        if d == "NA":
            na_count += 1
        elif d and (best_d is None or d < best_d):
            best_d = d
            best_site = site
    if best_d:
        return best_d, best_site
    if child.parts and na_count == len(child.parts):
        return "NA", None
    return None, None


def coverage_bucket(ld: str | None, today: date) -> str:
    if ld == "NA":
        return "No impact"
    d = parse_iso_date(ld)
    if d is None:
        return "To confirm"
    if d < today:
        return "Expired"
    if d <= edate(today, 1):
        return "< 1M"
    if d <= edate(today, 3):
        return "1–3M"
    if d <= edate(today, 6):
        return "3–6M"
    if d <= edate(today, 12):
        return "6–12M"
    return "> 12M"


def child_priority(child: SicrChild, today: date) -> str:
    if child.closed_at:
        return "Closed"
    ld, _ = child_line_down(child)
    if ld == "NA":
        return "No impact"
    d = parse_iso_date(ld)
    if d is None:
        return "Checking"
    if d <= edate(today, 1):
        return "Critical"
    if d <= edate(today, 3):
        return "High"
    if d <= edate(today, 6):
        return "Medium"
    return "Low"


@dataclass(frozen=True)
class ApqpGroupSummary:
    ref: str
    plan: str | None
    done: str | None
    count: int


def compute_apqp_group_map(
    open_children: list[SicrChild],
    apqp_groups: dict[str, ApqpGroup],
    t2_ncs: set[str],
) -> dict[str, ApqpGroupSummary]:
    members: dict[str, list[SicrPart]] = {}
    for c in open_children:
        for p in c.parts:
            if not is_t2(p, t2_ncs) and p.apqp_ref:
                members.setdefault(p.apqp_ref, []).append(p)

    out: dict[str, ApqpGroupSummary] = {}
    for ref, parts in members.items():
        g = apqp_groups.get(ref)
        plans = sorted(p.apqp_plan for p in parts if p.apqp_plan)
        dones = [p.apqp_done for p in parts]
        all_done = bool(parts) and all(bool(d) for d in dones)
        derived_plan = plans[-1] if plans else None
        derived_done = sorted(d for d in dones if d)[-1] if all_done else None
        out[ref] = ApqpGroupSummary(
            ref=ref,
            plan=(g.plan_date if g and g.plan_date else derived_plan),
            done=(g.done_date if g and g.done_date else derived_done),
            count=len(parts),
        )
    return out


@dataclass(frozen=True)
class EffectivePart:
    redesign: str | None
    apqp: str | None
    plan: str | None
    done: str | None
    group: ApqpGroupSummary | None
    via_t2: bool


def effective_part(
    child: SicrChild,
    part: SicrPart,
    t2_ncs: set[str],
    apqp_group_map: dict[str, ApqpGroupSummary],
) -> EffectivePart:
    if is_t2(part, t2_ncs):
        return EffectivePart(
            redesign=part.redesign,
            apqp=part.apqp,
            plan=part.apqp_plan,
            done=part.apqp_done,
            group=None,
            via_t2=False,
        )

    t2s = t2_parents_of(child, part, t2_ncs)
    rd = part.redesign
    if any(x.redesign == "Y" for x in t2s):
        rd = "Y"
    elif not rd and t2s and all(x.redesign == "N" for x in t2s):
        rd = "N"

    grp = apqp_group_map.get(part.apqp_ref) if part.apqp_ref else None
    return EffectivePart(
        redesign=rd,
        apqp="Y" if grp else part.apqp,
        plan=grp.plan if grp else part.apqp_plan,
        done=grp.done if grp else part.apqp_done,
        group=grp,
        via_t2=bool(t2s),
    )


def build_nc_to_crs(cr_items: list[CrItem]) -> dict[str, list[str]]:
    mapping: dict[str, list[str]] = {}
    for cr in cr_items:
        for raw_nc in cr.ncs_wc_json or []:
            key = extract_primary_12nc(raw_nc) or str(raw_nc).strip()
            if not key:
                continue
            bucket = mapping.setdefault(key, [])
            if cr.id not in bucket:
                bucket.append(cr.id)
    for k in mapping:
        mapping[k].sort()
    return mapping


def part_cr_status(
    child: SicrChild,
    part: SicrPart,
    eff: EffectivePart,
    nc_to_crs: dict[str, list[str]],
) -> dict[str, Any]:
    if eff.redesign != "Y":
        return {"k": "nr", "t": "–", "crs": []}
    keys = []
    p1 = extract_primary_12nc(part.nc) or part.nc
    if p1:
        keys.append(p1)
    if part.new_nc:
        p2 = extract_primary_12nc(part.new_nc) or part.new_nc
        if p2 and p2 not in keys:
            keys.append(p2)
    wc_crs: list[str] = []
    for k in keys:
        for cid in nc_to_crs.get(k, []):
            if cid not in wc_crs:
                wc_crs.append(cid)
    if wc_crs:
        return {"k": "ok", "t": "+".join(wc_crs), "crs": wc_crs}
    trk = [x for x in (child.crs_json or []) if x]
    if trk:
        return {"k": "trk", "t": "+".join(trk) + " (tracker)", "crs": []}
    return {"k": "gap", "t": "no CR", "crs": []}


def part_close_status(
    child: SicrChild,
    part: SicrPart,
    t2_ncs: set[str],
    apqp_group_map: dict[str, ApqpGroupSummary],
) -> tuple[bool, str]:
    # P1-6: Close condition ② is strictly per-12NC (part.cut_act)
    p_cut_act = part.cut_act
    if is_t2(part, t2_ncs):
        t1s = t1_children_of(child, part, t2_ncs)
        if t1s:
            if all(part_close_status(child, t1, t2_ncs, apqp_group_map)[0] for t1 in t1s):
                return True, "all T1 closed"
            return False, "open"
        if part.redesign == "N":
            return True, "③ no change"
        if p_cut_act:
            return True, "② Stage2 closed"
        return False, "open"

    if not part_impacted(part):
        return True, "① no demand"
    if p_cut_act:
        return True, "② Stage2 closed"
    eff = effective_part(child, part, t2_ncs, apqp_group_map)
    if eff.redesign == "N" and eff.apqp == "N":
        return True, "③ direct use"
    return False, "open"


def part_missing(
    child: SicrChild,
    part: SicrPart,
    t2_ncs: set[str],
    apqp_group_map: dict[str, ApqpGroupSummary],
) -> list[dict[str, Any]]:
    missing: list[dict[str, Any]] = []
    if is_t2(part, t2_ncs):
        if not used_in_list(part):
            missing.append({"f": "rd", "t": "T2 used in which T1?", "dec": False})
        if not part.redesign:
            missing.append({"f": "rd", "t": "T2 redesign?", "dec": True})
        if part.redesign == "Y":
            if not part.apqp:
                missing.append({"f": "sqe2", "t": "T2 APQP?", "dec": True})
            if part.apqp == "Y" and not part.apqp_plan and not part.apqp_done:
                missing.append({"f": "sqe2", "t": "T2 APQP plan", "dec": False})
        return missing

    if part_all_not_impacted(part):
        return missing

    eff = effective_part(child, part, t2_ncs, apqp_group_map)
    for site_key, label, imp_col, ld_col in SITES:
        imp = getattr(part, imp_col)
        ld = getattr(part, ld_col)
        if not imp:
            missing.append({"f": "buyer", "t": f"{label} impact?", "dec": site_key == "SZ"})
        elif imp == "Y" and not ld:
            missing.append({"f": "buyer", "t": f"{label} line-down", "dec": False})

    if not part.product:
        missing.append({"f": "mp", "t": "Product", "dec": False})
    if not eff.redesign:
        missing.append({"f": "rd", "t": "Redesign?", "dec": True})
    if not eff.apqp:
        missing.append({"f": "sqe", "t": "APQP?", "dec": True})
    if eff.apqp == "Y" and not eff.plan and not eff.done:
        missing.append({"f": "sqe", "t": "APQP plan", "dec": False})
    if (part.new_nc or eff.redesign == "Y") and part.new_lt is None:
        missing.append({"f": "ppm", "t": "New L/T", "dec": False})
    if (eff.redesign == "Y" or eff.apqp == "Y") and not part.cut_plan and not part.cut_act:
        missing.append({"f": "eco", "t": "Cut-in plan", "dec": False})
    return missing


def child_missing(
    child: SicrChild,
    t2_ncs: set[str],
    apqp_group_map: dict[str, ApqpGroupSummary],
    nc_to_crs: dict[str, list[str]],
) -> list[dict[str, Any]]:
    if child.closed_at:
        return []
    out: list[dict[str, Any]] = []
    for p in child.parts:
        for m in part_missing(child, p, t2_ncs, apqp_group_map):
            out.append({"nc": p.nc, **m})

    active = [p for p in child.parts if not part_close_status(child, p, t2_ncs, apqp_group_map)[0]]
    if any(effective_part(child, p, t2_ncs, apqp_group_map).redesign == "Y" for p in active) and not child.s1_plan and not child.s1_act:
        out.append({"f": "rd", "t": "Stage1 plan", "dec": False})
    if any(
        part_cr_status(child, p, effective_part(child, p, t2_ncs, apqp_group_map), nc_to_crs)["k"] == "gap"
        for p in active
    ):
        out.append({"f": "coord", "t": "CR for redesign 12NC", "dec": False})
    if not child.parts:
        out.append({"f": "coord", "t": "Add 12NC", "dec": False})
    if any(p.svc_imp == "Y" for p in child.parts) and not (child.sps_buy_part_number or "").strip():
        out.append({"f": "svc", "t": "SPS buy part number", "dec": False})
    return out


def child_state(
    child: SicrChild,
    t2_ncs: set[str],
    apqp_group_map: dict[str, ApqpGroupSummary],
    nc_to_crs: dict[str, list[str]],
) -> dict[str, Any]:
    if child.closed_at:
        return {"st": "Closed", "f": None, "due": None}
    ps = child.parts
    if not ps:
        return {"st": "Assessment", "f": "coord", "due": None}
    if all(part_close_status(child, p, t2_ncs, apqp_group_map)[0] for p in ps):
        return {"st": "Ready to close", "f": "coord", "due": None}

    missing = child_missing(child, t2_ncs, apqp_group_map, nc_to_crs)
    dec = [m for m in missing if m.get("dec")]
    if dec:
        return {"st": "Assessment", "f": dec[0]["f"], "due": None}

    active = [p for p in ps if not part_close_status(child, p, t2_ncs, apqp_group_map)[0]]
    if any(
        part_cr_status(child, p, effective_part(child, p, t2_ncs, apqp_group_map), nc_to_crs)["k"] == "gap"
        for p in active
    ):
        return {"st": "CR release", "f": "coord", "due": None}
    if any(effective_part(child, p, t2_ncs, apqp_group_map).redesign == "Y" for p in active) and not child.s1_act:
        return {"st": "Stage1 – redesign", "f": "rd", "due": child.s1_plan}

    a2 = [p for p in active if is_t2(p, t2_ncs) and p.apqp == "Y" and not p.apqp_done]
    if a2:
        plans = sorted(p.apqp_plan for p in a2 if p.apqp_plan)
        return {"st": "T2 APQP", "f": "sqe2", "due": plans[-1] if plans else None}

    a1 = [
        effective_part(child, p, t2_ncs, apqp_group_map)
        for p in active
        if not is_t2(p, t2_ncs)
    ]
    a1_open = [e for e in a1 if e.apqp == "Y" and not e.done]
    if a1_open:
        plans = sorted(e.plan for e in a1_open if e.plan)
        return {"st": "APQP", "f": "sqe", "due": plans[-1] if plans else None}

    if any(not p.cut_act for p in active):
        plans = sorted(p.cut_plan for p in active if not p.cut_act and p.cut_plan)
        return {"st": "Cut-in", "f": "eco", "due": plans[-1] if plans else child.cut_plan}
    return {"st": "Ready to close", "f": "coord", "due": None}


def child_apqp_date(
    child: SicrChild,
    t2_ncs: set[str],
    apqp_group_map: dict[str, ApqpGroupSummary],
) -> dict[str, Any] | None:
    latest: str | None = None
    all_done = True
    any_apqp = False
    for p in child.parts:
        if is_t2(p, t2_ncs) or not part_impacted(p):
            continue
        eff = effective_part(child, p, t2_ncs, apqp_group_map)
        if eff.apqp != "Y":
            continue
        any_apqp = True
        dt = eff.done or eff.plan
        if not eff.done:
            all_done = False
        if dt and (latest is None or dt > latest):
            latest = dt
    return {"d": latest, "done": all_done} if any_apqp else None


def part_cut_in(
    child: SicrChild,
    part: SicrPart,
    t2_ncs: set[str],
    apqp_group_map: dict[str, ApqpGroupSummary],
) -> dict[str, str] | None:
    """P1-5/P1-6: Per-12NC cut-in = cut_act > cut_plan > (APQP done??plan) + 14 days."""
    if part.cut_act:
        return {"d": part.cut_act, "t": "act"}
    if part.cut_plan:
        return {"d": part.cut_plan, "t": "plan"}
    eff = effective_part(child, part, t2_ncs, apqp_group_map)
    if eff.apqp == "Y":
        apqp_d = eff.done or eff.plan
        dt = parse_iso_date(apqp_d) if apqp_d else None
        if dt:
            return {"d": iso_date(add_days(dt, 14)) or "", "t": "apqp"}
    return None


def part_gap(
    child: SicrChild,
    part: SicrPart,
    t2_ncs: set[str],
    apqp_group_map: dict[str, ApqpGroupSummary],
) -> bool:
    """P1-6: Per-12NC gap = not closeable && valid line-down && part cut-in > line-down."""
    if part_close_status(child, part, t2_ncs, apqp_group_map)[0]:
        return False
    ld, _ = part_line_down(part)
    if not ld or ld == "NA":
        return False
    ci = part_cut_in(child, part, t2_ncs, apqp_group_map)
    if not ci or not ci["d"]:
        return False
    return ci["d"] > ld


def child_cut_in(
    child: SicrChild,
    t2_ncs: set[str],
    apqp_group_map: dict[str, ApqpGroupSummary],
) -> dict[str, str] | None:
    """P1-6: Child SICR cut-in = latest across impacted 12NCs (with fallback to child dates/APQP)."""
    candidates: list[dict[str, str]] = []
    for p in child.parts:
        if not part_impacted(p):
            continue
        ci = part_cut_in(child, p, t2_ncs, apqp_group_map)
        if ci and ci["d"]:
            candidates.append(ci)
    if candidates:
        candidates.sort(key=lambda x: x["d"], reverse=True)
        return candidates[0]
    if child.cut_act:
        return {"d": child.cut_act, "t": "act"}
    if child.cut_plan:
        return {"d": child.cut_plan, "t": "plan"}
    a = child_apqp_date(child, t2_ncs, apqp_group_map)
    if a and a["d"]:
        dt = parse_iso_date(a["d"])
        if dt:
            return {"d": iso_date(add_days(dt, 14)) or "", "t": "apqp"}
    return None


def child_gap(
    child: SicrChild,
    t2_ncs: set[str],
    apqp_group_map: dict[str, ApqpGroupSummary],
) -> bool:
    """P1-6: Aggregate per-12NC gap across the child SICR."""
    if not child.parts:
        return False
    if all(part_close_status(child, p, t2_ncs, apqp_group_map)[0] for p in child.parts):
        return False
    return any(part_gap(child, p, t2_ncs, apqp_group_map) for p in child.parts)


def parse_remarks(comments: str | None, child_id: str) -> list[dict[str, str]]:
    text = (comments or "").strip()
    if not text:
        return []
    chunks = re.split(r"\n+|(?=20\d{2}[/.-]\d{1,2}[/.-]\d{1,2})", text)
    out: list[dict[str, str]] = []
    for raw in chunks:
        line = raw.strip()
        if not line:
            continue
        m = _REMARK_DATE_RX.match(line)
        d = f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}" if m else ""
        out.append({"d": d, "t": line, "c": child_id})
    return out


def group_remarks(children: list[SicrChild], parent_statuses: list[ParentStatus], parent_uid: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for c in children:
        out.extend(parse_remarks(c.comments, c.id))
    for ps in parent_statuses:
        d = (ps.created_at or "")[:10]
        d_disp = d.replace("-", "/")
        out.append({"d": d, "t": f"{d_disp} ({ps.user_name}): {ps.text}", "c": parent_uid})
    out.sort(key=lambda x: x["d"], reverse=True)
    return out


def has_t2_parts(child: SicrChild, t2_ncs: set[str]) -> bool:
    return any(is_t2(p, t2_ncs) for p in child.parts)


def is_service_relevant(child: SicrChild) -> bool:
    if any(p.svc_imp == "Y" for p in child.parts):
        return True
    if (child.sps_buy_part_number or "").strip():
        return True
    if re.search(r"sps|service", child.impacted_design_authorities or "", re.IGNORECASE):
        return True
    return False


def cr_current_node(cr: CrItem) -> str:
    nodes = cr.nodes_json or {}
    any_act = any(bool((nodes.get(n) or {}).get("act")) for n in CR_NODES)
    if not any_act:
        ws = (cr.wc_status or "").lower()
        if ws:
            for n in CR_NODES:
                if ws in n.lower() or n.lower() in ws:
                    return n
        return "Open"
    last_idx = -1
    for i, n in enumerate(CR_NODES):
        if (nodes.get(n) or {}).get("act"):
            last_idx = i
    if last_idx + 1 < len(CR_NODES):
        return CR_NODES[last_idx + 1]
    return "Resolved"


def search_match_parent(
    children: list[SicrChild],
    remarks: list[dict[str, str]],
    query: str,
) -> tuple[bool, set[str]]:
    if not query or not query.strip():
        return True, set()
    nq = normalize_search(query)
    if not nq:
        return True, set()
    hit_ncs: set[str] = set()
    matched = False
    for c in children:
        fields = [
            c.id,
            c.parent_uid,
            c.supplier,
            c.category,
            c.description,
            c.comments,
            c.rfs,
            c.tier2_supplier,
            c.sps_buy_part_number,
            c.impacted_design_authorities,
            *(c.crs_json or []),
            *(getattr(c, meta["owner_field"], None) for meta in FUNC_META.values()),
        ]
        if any(nq in normalize_search(v) for v in fields if v):
            matched = True
        for p in c.parts:
            if any(nq in normalize_search(v) for v in (p.nc, p.name, p.product, p.new_nc) if v):
                hit_ncs.add(p.nc)
                matched = True
    if not matched and any(nq in normalize_search(r["t"]) for r in remarks):
        matched = True
    return matched, hit_ncs


def child_action_owner_display(child: SicrChild, state: dict[str, Any]) -> str:
    f = state.get("f")
    if not f:
        return ""
    meta = FUNC_META.get(f)
    if not meta:
        return f
    owner = getattr(child, meta["owner_field"], None)
    return owner or meta["short"]


def build_actions(
    open_children: list[SicrChild],
    t2_ncs: set[str],
    apqp_group_map: dict[str, ApqpGroupSummary],
    nc_to_crs: dict[str, list[str]],
    today: date,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for c in open_children:
        st = child_state(c, t2_ncs, apqp_group_map, nc_to_crs)
        pr = child_priority(c, today)
        grouped: dict[str, list[str]] = {}
        for m in child_missing(c, t2_ncs, apqp_group_map, nc_to_crs):
            grouped.setdefault(m["f"], []).append(m["t"])
        for f, items in grouped.items():
            meta = FUNC_META[f]
            rows.append(
                {
                    "sicr_id": c.id,
                    "supplier": c.supplier,
                    "func": f,
                    "func_label": meta["short"],
                    "func_role": meta["role"],
                    "owner": getattr(c, meta["owner_field"], None) or "",
                    "what": ", ".join(dict.fromkeys(items)),
                    "count": len(items),
                    "priority": pr,
                    "overdue": False,
                }
            )
        due = st.get("due")
        due_d = parse_iso_date(due)
        if due_d and due_d < today and st.get("f"):
            f = st["f"]
            meta = FUNC_META[f]
            rows.append(
                {
                    "sicr_id": c.id,
                    "supplier": c.supplier,
                    "func": f,
                    "func_label": meta["short"],
                    "func_role": meta["role"],
                    "owner": getattr(c, meta["owner_field"], None) or "",
                    "what": f"{st['st']} overdue (due {due})",
                    "count": 1,
                    "priority": pr,
                    "overdue": True,
                }
            )
    rows.sort(key=lambda r: (0 if r["overdue"] else 1, priority_rank(r["priority"]), r["sicr_id"]))
    return rows


def suggest_owners_for_child(
    child: SicrChild,
    rd_rules: dict[str, str],
    eco_rules: dict[str, str],
    product_rules: dict[str, str],
) -> dict[str, str | None]:
    rd = None
    eco = None
    ppm = None
    fn = (child.function or "").strip().lower()
    if fn:
        for k, v in rd_rules.items():
            kl = k.strip().lower()
            if kl.startswith(fn[:5]) or fn.startswith(kl[:5]):
                rd = v
                break

    prods = {(p.product or "").strip().lower() for p in child.parts if p.product}
    if prods:
        for k, v in eco_rules.items():
            norm_k = (
                k.lower()
                .replace("incisivie", "incisive")
                .replace("varida", "verida")
                .replace("bb", "big bore")
            )
            tokens = [t.strip() for t in re.split(r"[/,;]+", norm_k) if t.strip()]
            if any(t in prods for t in tokens):
                eco = v
                break

        for k, v in product_rules.items():
            norm_k = k.lower().replace("incisivie", "incisive").replace("varida", "verida").replace("bb", "big bore")
            tokens = [t.strip() for t in re.split(r"[/,;]+", norm_k) if t.strip()]
            if any(t in prods for t in tokens):
                ppm = v
                break

    return {"rd_owner": rd, "eco_owner": eco, "ppm_owner": ppm}
