from __future__ import annotations

from datetime import date
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.auth import CurrentUser, FUNC_META, OWNER_EDIT_ROLES, log_change, now_str, resolve_current_user
from app.database import get_db
from app.domain.dates import extract_primary_12nc, iso_date
from app.domain.status_engine import (
    STATUS_STATEMENT_ORDER,
    child_action_owner_display,
    child_apqp_date,
    child_cut_in,
    child_gap,
    child_line_down,
    child_missing,
    child_priority,
    child_state,
    collect_t2_ncs,
    compute_apqp_group_map,
    coverage_bucket,
    effective_part,
    group_remarks,
    has_t2_parts,
    is_service_relevant,
    is_t2,
    normalize_status_statement,
    ordered_parts,
    part_close_status,
    part_cr_status,
    part_cut_in,
    part_gap,
    part_impacted,
    part_line_down,
    part_missing,
    priority_rank,
    search_match_parent,
    stage_rank,
    status_statement_rank,
    t2_parents_of,
    used_in_list,
    build_nc_to_crs,
)
from app.models import ApqpGroup, ChangeLog, CrDocument, CrDocumentCheck, CrItem, ParentStatus, SicrChild, SicrPart
from app.routers.csv_utils import csv_response

router = APIRouter(prefix="/api", tags=["sicr"])


def _load_context(db: Session, include_closed: bool = False):
    stmt = select(SicrChild).options(selectinload(SicrChild.parts))
    if not include_closed:
        stmt = stmt.where(SicrChild.closed_at.is_(None))
    children = list(db.scalars(stmt).all())
    all_children = (
        children
        if include_closed
        else list(db.scalars(select(SicrChild).options(selectinload(SicrChild.parts))).all())
    )
    open_children = [c for c in all_children if not c.closed_at]
    t2_ncs = collect_t2_ncs(all_children)
    apqp_groups = {g.ref: g for g in db.scalars(select(ApqpGroup)).all()}
    apqp_group_map = compute_apqp_group_map(open_children, apqp_groups, t2_ncs)
    cr_items = list(db.scalars(select(CrItem)).all())
    nc_to_crs = build_nc_to_crs(cr_items)
    parent_statuses = list(db.scalars(select(ParentStatus).order_by(ParentStatus.id.desc())).all())
    ps_by_parent: dict[str, list[ParentStatus]] = {}
    for ps in parent_statuses:
        ps_by_parent.setdefault(ps.parent_uid, []).append(ps)
    return children, all_children, open_children, t2_ncs, apqp_group_map, nc_to_crs, ps_by_parent


def _build_cr_doc_coverage_map(db: Session) -> dict[str, dict[str, Any]]:
    docs = list(db.scalars(select(CrDocument).where(CrDocument.is_current.is_(True))).all())
    if not docs:
        return {}
    doc_ids = [d.id for d in docs]
    checks = list(db.scalars(select(CrDocumentCheck).where(CrDocumentCheck.document_id.in_(doc_ids))).all())
    checks_by_doc: dict[int, list[CrDocumentCheck]] = {}
    for ch in checks:
        checks_by_doc.setdefault(ch.document_id, []).append(ch)
    out: dict[str, dict[str, Any]] = {}
    for d in docs:
        dcs = checks_by_doc.get(d.id, [])
        sicr_side = [c for c in dcs if c.source_side in ("sicr", "both")]
        covered = sum(1 for c in sicr_side if c.compare_status == "affected" or c.confirm_status in ("confirmed", "not_needed"))
        missing = sum(1 for c in sicr_side if c.compare_status == "missing" and c.confirm_status == "pending")
        mentioned = sum(1 for c in sicr_side if c.compare_status == "mentioned" and c.confirm_status == "pending")
        out[d.cr_id] = {
            "cr_id": d.cr_id,
            "doc_uploaded": True,
            "version": d.version,
            "ai_status": d.ai_status,
            "covered": covered,
            "total": len(sicr_side),
            "missing": missing,
            "mentioned": mentioned,
        }
    return out


def _build_parent_rows(
    children: list[SicrChild],
    t2_ncs: set[str],
    apqp_group_map: dict[str, Any],
    nc_to_crs: dict[str, list[str]],
    ps_by_parent: dict[str, list[ParentStatus]],
    today: date,
    cr_doc_cov: dict[str, dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    by_parent: dict[str, list[SicrChild]] = {}
    for c in children:
        by_parent.setdefault(c.parent_uid, []).append(c)

    groups: list[dict[str, Any]] = []
    for uid, cs in by_parent.items():
        cs.sort(key=lambda x: x.id)
        best_ld: str | None = None
        best_site: str | None = None
        na_count = 0
        for c in cs:
            d, site = child_line_down(c)
            if d == "NA":
                na_count += 1
            elif d and (best_ld is None or d < best_ld):
                best_ld = d
                best_site = site
        if not best_ld and na_count == len(cs):
            best_ld = "NA"

        pr = sorted((child_priority(c, today) for c in cs), key=priority_rank)[0]
        states = [child_state(c, t2_ncs, apqp_group_map, nc_to_crs) for c in cs]
        worst_stage = sorted((s["st"] for s in states), key=stage_rank)[0]

        stat_vals = [c.status_statement for c in cs if c.status_statement]
        worst_stat = sorted(stat_vals, key=status_statement_rank)[0] if stat_vals else None

        has_gap = any(child_gap(c, t2_ncs, apqp_group_map) for c in cs)
        remarks = group_remarks(cs, ps_by_parent.get(uid, []), uid)

        # Redesign summary across children
        impacted_pairs = [(c, p) for c in cs for p in c.parts if part_impacted(p)]
        rd_yes = [(c, p) for c, p in impacted_pairs if effective_part(c, p, t2_ncs, apqp_group_map).redesign == "Y"]
        if rd_yes:
            c0 = next(c for c in cs if any(effective_part(c, p, t2_ncs, apqp_group_map).redesign == "Y" for p in c.parts))
            cr_labels = list(
                dict.fromkeys(
                    part_cr_status(c, p, effective_part(c, p, t2_ncs, apqp_group_map), nc_to_crs)["t"].replace(" (tracker)", "")
                    for c, p in rd_yes
                    if part_cr_status(c, p, effective_part(c, p, t2_ncs, apqp_group_map), nc_to_crs)["k"] in ("ok", "trk")
                )
            )
            redesign_summary = {
                "needed": "Y",
                "date": c0.s1_act or c0.s1_plan,
                "is_actual": bool(c0.s1_act),
                "crs": cr_labels,
            }
        elif impacted_pairs and all(effective_part(c, p, t2_ncs, apqp_group_map).redesign == "N" for c, p in impacted_pairs):
            redesign_summary = {"needed": "N", "date": None, "is_actual": False, "crs": []}
        else:
            redesign_summary = {"needed": None, "date": None, "is_actual": False, "crs": []}

        # APQP summary across children
        apqp_dates = [r for r in (child_apqp_date(c, t2_ncs, apqp_group_map) for c in cs) if r]
        eff_impacted = [effective_part(c, p, t2_ncs, apqp_group_map) for c, p in impacted_pairs]
        if apqp_dates:
            all_done = all(x["done"] for x in apqp_dates)
            ds = sorted(x["d"] for x in apqp_dates if x["d"])
            refs = list(dict.fromkeys(p.apqp_ref for c in cs for p in c.parts if p.apqp_ref))
            apqp_summary = {"needed": "Y", "date": ds[-1] if ds else None, "is_actual": all_done, "refs": refs}
        elif eff_impacted and all(e.apqp == "N" for e in eff_impacted):
            apqp_summary = {"needed": "N", "date": None, "is_actual": False, "refs": []}
        else:
            apqp_summary = {"needed": None, "date": None, "is_actual": False, "refs": []}

        # Cut-in & close summary
        cut_ins = [ci for ci in (child_cut_in(c, t2_ncs, apqp_group_map) for c in cs) if ci and ci["d"]]
        cut_ins.sort(key=lambda x: x["d"], reverse=True)
        ready_all = all(
            bool(c.parts) and all(part_close_status(c, p, t2_ncs, apqp_group_map)[0] for p in c.parts)
            for c in cs
        )
        cut_summary = {
            "date": cut_ins[0]["d"] if cut_ins else None,
            "type": cut_ins[0]["t"] if cut_ins else None,
            "ready_to_close": ready_all,
        }

        products = list(dict.fromkeys(p.product for c in cs for p in c.parts if p.product))
        suppliers = list(dict.fromkeys(c.supplier for c in cs if c.supplier))
        categories = list(dict.fromkeys(c.category for c in cs if c.category))

        child_rows = []
        all_parts_summary = []
        for c, st in zip(cs, states):
            child_rows.append(
                {
                    "id": c.id,
                    "suffix": c.id[15:] if len(c.id) > 15 else c.id,
                    "stage": st["st"],
                    "action_func": st["f"],
                    "action_owner": child_action_owner_display(c, st),
                    "due": st["due"],
                    "status_statement": c.status_statement,
                    "closed_at": c.closed_at,
                }
            )
            for p in ordered_parts(c, t2_ncs):
                all_parts_summary.append(
                    {
                        "sicr_id": c.id,
                        "nc": p.nc,
                        "name": p.name,
                        "tier": "T2" if is_t2(p, t2_ncs) else "T1",
                        "product": p.product,
                    }
                )

        all_cr_ids = list(
            dict.fromkeys(
                [*(cid for c in cs for cid in (c.crs_json or [])), *(cid for cr_lbl in redesign_summary["crs"] for cid in cr_lbl.split("+") if cid)]
            )
        )
        cr_doc_status = [
            (cr_doc_cov or {}).get(
                cid,
                {"cr_id": cid, "doc_uploaded": False, "covered": 0, "total": 0, "missing": 0, "mentioned": 0},
            )
            for cid in all_cr_ids
        ]

        groups.append(
            {
                "uid": uid,
                "priority": pr,
                "stage": worst_stage,
                "status_statement": worst_stat,
                "supplier": " / ".join(suppliers),
                "category": " / ".join(categories),
                "categories": categories,
                "products": products,
                "line_down": best_ld,
                "line_down_site": best_site,
                "coverage": coverage_bucket(best_ld, today),
                "has_gap": has_gap,
                "redesign": redesign_summary,
                "cr_doc_status": cr_doc_status,
                "apqp": apqp_summary,
                "cut_in": cut_summary,
                "children": child_rows,
                "parts": all_parts_summary,
                "remarks": remarks[:20],
                "remark_count": len(remarks),
                "_cs": cs,
                "_remarks": remarks,
            }
        )

    return groups


def _filter_parent_rows(
    groups: list[dict[str, Any]],
    q: str,
    priority: str,
    category: str,
    status_statement: str,
    gap_only: bool,
) -> list[dict[str, Any]]:
    filtered = []
    for g in groups:
        ok, hit_ncs = search_match_parent(g["_cs"], g["_remarks"], q)
        if not ok:
            continue
        if priority and g["priority"] != priority:
            continue
        if category and category not in g["categories"]:
            continue
        if gap_only and not g["has_gap"]:
            continue
        if status_statement:
            if status_statement == "risky_delayed":
                if not any(c["status_statement"] in ("Risky", "Delayed") for c in g["children"]):
                    continue
            else:
                if not any(c["status_statement"] == status_statement for c in g["children"]):
                    continue
        item = {k: v for k, v in g.items() if not k.startswith("_")}
        item["hit_ncs"] = sorted(hit_ncs)
        filtered.append(item)

    filtered.sort(
        key=lambda g: (
            priority_rank(g["priority"]),
            g["line_down"] if g["line_down"] and g["line_down"] != "NA" else "9999-99-99",
            g["uid"],
        )
    )
    return filtered


@router.get("/key-view")
def get_key_view(
    q: str = "",
    priority: str = "",
    category: str = "",
    status_statement: str = "",
    gap_only: bool = False,
    include_closed: bool = False,
    db: Session = Depends(get_db),
    _user: CurrentUser = Depends(resolve_current_user),
):
    today = date.today()
    children, _, _, t2_ncs, apqp_group_map, nc_to_crs, ps_by_parent = _load_context(db, include_closed=include_closed)
    cr_doc_cov = _build_cr_doc_coverage_map(db)
    all_groups = _build_parent_rows(children, t2_ncs, apqp_group_map, nc_to_crs, ps_by_parent, today, cr_doc_cov)

    kpis = {
        "open_parents": len(all_groups),
        "critical": sum(1 for g in all_groups if g["priority"] == "Critical"),
        "high": sum(1 for g in all_groups if g["priority"] == "High"),
        "gap": sum(1 for g in all_groups if g["has_gap"]),
        "risky_delayed": sum(
            1 for g in all_groups if any(c["status_statement"] in ("Risky", "Delayed") for c in g["children"])
        ),
    }

    categories = sorted({cat for g in all_groups for cat in g["categories"]})
    rows = _filter_parent_rows(all_groups, q, priority, category, status_statement, gap_only)

    return {
        "kpis": kpis,
        "categories": categories,
        "status_statements": list(STATUS_STATEMENT_ORDER),
        "total": len(rows),
        "rows": rows,
    }


@router.get("/key-view/export")
def export_key_view(
    q: str = "",
    priority: str = "",
    category: str = "",
    status_statement: str = "",
    gap_only: bool = False,
    include_closed: bool = False,
    db: Session = Depends(get_db),
    _user: CurrentUser = Depends(resolve_current_user),
):
    today = date.today()
    children, _, _, t2_ncs, apqp_group_map, nc_to_crs, ps_by_parent = _load_context(db, include_closed=include_closed)
    all_groups = _build_parent_rows(children, t2_ncs, apqp_group_map, nc_to_crs, ps_by_parent, today)
    matched_uids = {
        g["uid"] for g in _filter_parent_rows(all_groups, q, priority, category, status_statement, gap_only)
    }
    group_map = {g["uid"]: g for g in all_groups}

    headers = [
        "Priority", "Parent SICR", "SICR", "Category", "Supplier", "Tier", "12NC", "Description",
        "Product", "Line-down", "Site", "Coverage", "Gap", "Progress", "Action Owner",
        "Status Statement", "Redesign", "CR", "Stage1", "APQP", "APQP Date", "Cut-in",
        "Cut-in Type", "Close Status", "Latest Status",
    ]
    csv_rows: list[list[Any]] = []
    for uid in matched_uids:
        g = group_map[uid]
        latest_rem = g["_remarks"][0]["t"] if g["_remarks"] else ""
        for c in g["_cs"]:
            st = child_state(c, t2_ncs, apqp_group_map, nc_to_crs)
            ci = child_cut_in(c, t2_ncs, apqp_group_map) or {}
            gap = child_gap(c, t2_ncs, apqp_group_map)
            parts = ordered_parts(c, t2_ncs)
            if not parts:
                csv_rows.append([
                    g["priority"], uid, c.id, c.category, c.supplier, "", "", "", "", "", "", "",
                    "TRUE" if gap else "FALSE", st["st"], child_action_owner_display(c, st),
                    c.status_statement or "", "", "", c.s1_act or c.s1_plan or "", "", "",
                    ci.get("d", ""), ci.get("t", ""), "", latest_rem,
                ])
                continue
            for p in parts:
                ld, site = part_line_down(p)
                eff = effective_part(c, p, t2_ncs, apqp_group_map)
                cr = part_cr_status(c, p, eff, nc_to_crs)
                cl_ok, cl_r = part_close_status(c, p, t2_ncs, apqp_group_map)
                csv_rows.append([
                    g["priority"], uid, c.id, c.category, c.supplier,
                    "T2" if is_t2(p, t2_ncs) else "T1", p.nc, p.name, p.product or "",
                    ld or "", site or "", coverage_bucket(ld, today),
                    "TRUE" if gap else "FALSE", st["st"], child_action_owner_display(c, st),
                    c.status_statement or "", eff.redesign or "", cr["t"],
                    c.s1_act or c.s1_plan or "", eff.apqp or "", eff.done or eff.plan or "",
                    ci.get("d", ""), ci.get("t", ""), cl_r if cl_ok else "open", latest_rem,
                ])
    return csv_response("SICR_key_view.csv", headers, csv_rows)


@router.get("/sicr/{sicr_id}")
def get_sicr_detail(
    sicr_id: str,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    today = date.today()
    _, all_children, open_children, t2_ncs, apqp_group_map, nc_to_crs, ps_by_parent = _load_context(
        db, include_closed=True
    )
    child = next((c for c in all_children if c.id == sicr_id), None)
    if child is None:
        raise HTTPException(status_code=404, detail=f"SICR '{sicr_id}' not found")

    st = child_state(child, t2_ncs, apqp_group_map, nc_to_crs)
    ld, ld_site = child_line_down(child)
    ci = child_cut_in(child, t2_ncs, apqp_group_map)
    gap = child_gap(child, t2_ncs, apqp_group_map)
    pr = child_priority(child, today)
    missing = child_missing(child, t2_ncs, apqp_group_map, nc_to_crs)

    missing_by_func: dict[str, list[dict[str, Any]]] = {}
    for m in missing:
        missing_by_func.setdefault(m["f"], []).append(m)

    parts_out = []
    ready_count = 0
    for p in ordered_parts(child, t2_ncs):
        eff = effective_part(child, p, t2_ncs, apqp_group_map)
        cr = part_cr_status(child, p, eff, nc_to_crs)
        cl_ok, cl_r = part_close_status(child, p, t2_ncs, apqp_group_map)
        if cl_ok:
            ready_count += 1
        pm = part_missing(child, p, t2_ncs, apqp_group_map)
        pld, pld_site = part_line_down(p)
        pci = part_cut_in(child, p, t2_ncs, apqp_group_map)
        pgap = part_gap(child, p, t2_ncs, apqp_group_map)
        t2_parents = [x.nc for x in t2_parents_of(child, p, t2_ncs)]
        parts_out.append(
            {
                "id": p.id,
                "nc": p.nc,
                "name": p.name,
                "product": p.product,
                "product_cands": list(p.product_cands_json or []),
                "tier": "T2" if is_t2(p, t2_ncs) else "T1",
                "used_in": p.used_in or "",
                "t2_supplier": p.t2_supplier or "",
                "t2_parents": t2_parents,
                "impacted": part_impacted(p),
                "site": {
                    "SZ": {"imp": p.sz_imp, "ld": p.sz_ld, "coverage": coverage_bucket(p.sz_ld, today) if p.sz_imp == "Y" and p.sz_ld else None},
                    "HFA": {"imp": p.hfa_imp, "ld": p.hfa_ld, "coverage": coverage_bucket(p.hfa_ld, today) if p.hfa_imp == "Y" and p.hfa_ld else None},
                    "Svc": {"imp": p.svc_imp, "ld": p.svc_ld, "coverage": coverage_bucket(p.svc_ld, today) if p.svc_imp == "Y" and p.svc_ld else None},
                },
                "line_down": pld,
                "line_down_site": pld_site,
                "redesign": p.redesign,
                "apqp": p.apqp,
                "apqp_ref": p.apqp_ref or "",
                "apqp_plan": p.apqp_plan,
                "apqp_done": p.apqp_done,
                "apqp_po": p.apqp_po or "",
                "new_nc": p.new_nc,
                "new_lt": p.new_lt,
                "ecn": p.ecn,
                "cut_plan": p.cut_plan,
                "cut_act": p.cut_act,
                "cut_in": pci,
                "gap": pgap,
                "ltb": {"flag": p.ltb_flag, "qty": p.ltb_qty, "due": p.ltb_due},
                "effective": {
                    "redesign": eff.redesign,
                    "apqp": eff.apqp,
                    "plan": eff.plan,
                    "done": eff.done,
                    "via_t2": eff.via_t2,
                    "group": (
                        {"ref": eff.group.ref, "plan": eff.group.plan, "done": eff.group.done, "count": eff.group.count}
                        if eff.group
                        else None
                    ),
                },
                "cr": cr,
                "close": {"ok": cl_ok, "reason": cl_r},
                "missing": pm,
            }
        )

    cr_display = list(
        dict.fromkeys(
            [*(cid for p in parts_out for cid in p["cr"].get("crs", [])), *(child.crs_json or [])]
        )
    )
    t2_suppliers = list(
        dict.fromkeys(
            [*(p["t2_supplier"] for p in parts_out if p["tier"] == "T2" and p["t2_supplier"]), *([child.tier2_supplier] if child.tier2_supplier else [])]
        )
    )
    ltb_flags = [p["ltb"]["flag"] for p in parts_out]
    if_ltb = "Y" if "Y" in ltb_flags else ("N" if ltb_flags and all(x == "N" for x in ltb_flags) else "")
    ltb_dues = sorted(p["ltb"]["due"] for p in parts_out if p["ltb"]["due"])

    apqp_ref_suggestions = sorted(
        {
            *(p.apqp_ref for c in open_children for p in c.parts if p.apqp_ref),
            *(p.new_nc for p in child.parts if p.new_nc),
        }
    )

    changelogs = list(
        db.scalars(
            select(ChangeLog).where(ChangeLog.obj_id == child.id).order_by(ChangeLog.id.desc()).limit(100)
        ).all()
    )

    siblings = sorted(c.id for c in all_children if c.parent_uid == child.parent_uid)

    return {
        "id": child.id,
        "parent_uid": child.parent_uid,
        "siblings": siblings,
        "crb_owner": child.crb_owner,
        "supplier": child.supplier,
        "category": child.category,
        "description": child.description,
        "function": child.function,
        "sicr_date": child.sicr_date,
        "tracker_stage": child.tracker_stage,
        "s1_plan": child.s1_plan,
        "s1_act": child.s1_act,
        "cut_plan": child.cut_plan,
        "cut_act": child.cut_act,
        "crs": list(child.crs_json or []),
        "cr_display": ", ".join(cr_display),
        "rfs": child.rfs or "",
        "impacted_design_authorities": child.impacted_design_authorities or "",
        "tier2_supplier": ", ".join(t2_suppliers),
        "ltb_status": child.ltb_status or "",
        "if_ltb": if_ltb,
        "ltb_due_date": ltb_dues[0] if ltb_dues else "",
        "sps_buy_part_number": child.sps_buy_part_number or "",
        "status_statement": child.status_statement,
        "closed_at": child.closed_at,
        "comments": child.comments,
        "last_update": child.last_update,
        "products": list(dict.fromkeys(p.product for p in child.parts if p.product)),
        "owners": {
            "coord_owner": child.coord_owner or "",
            "mp_owner": child.mp_owner or "",
            "rd_owner": child.rd_owner or "",
            "sqe_owner": child.sqe_owner or "",
            "sqe2_owner": child.sqe2_owner or "",
            "ppm_owner": child.ppm_owner or "",
            "buyer_owner": child.buyer_owner or "",
            "eco_owner": child.eco_owner or "",
            "svc_owner": child.svc_owner or "",
        },
        "computed": {
            "priority": pr,
            "coverage": coverage_bucket(ld, today),
            "line_down": ld,
            "line_down_site": ld_site,
            "cut_in": ci,
            "if_gap": gap,
            "state": st,
            "action_owner": child_action_owner_display(child, st),
            "ready_count": ready_count,
            "part_count": len(parts_out),
            "all_ready": bool(parts_out) and ready_count == len(parts_out),
            "has_t2": has_t2_parts(child, t2_ncs),
            "svc_relevant": is_service_relevant(child),
            "missing_by_func": missing_by_func,
        },
        "permissions": {
            "functions": {f: user.can_edit_function(child, f) for f in FUNC_META},
            "owners": {field: user.can_edit_owner_field(field) for field in OWNER_EDIT_ROLES},
            "description": not user.is_viewer_only(),
            "status_statement": user.can_edit_status_statement(child),
            "remark": not user.is_viewer_only(),
        },
        "parts": parts_out,
        "apqp_ref_suggestions": apqp_ref_suggestions,
        "parent_statuses": [
            {"id": ps.id, "ts": ps.created_at, "user": ps.user_name, "text": ps.text}
            for ps in ps_by_parent.get(child.parent_uid, [])
        ],
        "changelogs": [
            {
                "id": cl.id,
                "ts": cl.ts,
                "user": cl.user_name,
                "field": cl.field,
                "old": cl.old_val,
                "new": cl.new_val,
                "reason": cl.reason,
            }
            for cl in changelogs
        ],
    }


ALLOWED_FUNC_CHILD_FIELDS: dict[str, set[str]] = {
    "coord": {"rfs", "crs"},
    "rd": {"s1_plan", "s1_act"},
    "eco": {"cut_plan", "cut_act"},
    "svc": {"sps_buy_part_number"},
}

ALLOWED_FUNC_PART_FIELDS: dict[str, set[str]] = {
    "mp": {"product"},
    "buyer": {"sz_imp", "sz_ld", "hfa_imp", "hfa_ld", "svc_imp", "svc_ld"},
    "rd": {"tier", "used_in", "t2_supplier", "redesign"},
    "sqe": {"apqp", "apqp_ref", "apqp_plan", "apqp_done"},
    "sqe2": {"apqp", "apqp_plan", "apqp_done", "apqp_po"},
    "ppm": {"new_lt", "ecn"},
    "eco": {"cut_plan", "cut_act"},
}

PLAN_FIELDS = {"s1_plan", "cut_plan", "apqp_plan"}


class SectionSavePayload(BaseModel):
    child_fields: dict[str, Any] = {}
    parts: dict[str, dict[str, Any]] = {}  # part_id -> {field: value}
    reason: str = ""


@router.put("/sicr/{sicr_id}/section/{func_key}")
def save_sicr_section(
    sicr_id: str,
    func_key: str,
    payload: SectionSavePayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if func_key not in FUNC_META:
        raise HTTPException(status_code=400, detail=f"Unknown function '{func_key}'")
    child = db.scalar(select(SicrChild).options(selectinload(SicrChild.parts)).where(SicrChild.id == sicr_id))
    if child is None:
        raise HTTPException(status_code=404, detail="SICR not found")
    if not user.can_edit_function(child, func_key):
        raise HTTPException(status_code=403, detail=f"No edit permission for {FUNC_META[func_key]['short']}")

    allowed_child = ALLOWED_FUNC_CHILD_FIELDS.get(func_key, set())
    allowed_part = ALLOWED_FUNC_PART_FIELDS.get(func_key, set())

    changes: list[tuple[Any, str, str, Any, Any, bool]] = []

    for field, raw_val in payload.child_fields.items():
        if field not in allowed_child:
            continue
        val = raw_val.strip() if isinstance(raw_val, str) else raw_val
        if val == "":
            val = None
        if field == "crs":
            new_list = [x.upper() for x in re.split(r"[,;\s]+", str(val or "")) if x.strip()]
            old_val = ", ".join(child.crs_json or [])
            new_str = ", ".join(new_list)
            if old_val != new_str:
                changes.append((child, "crs_json", "crs", old_val, new_list, False))
        else:
            old_val = getattr(child, field)
            if (old_val or "") != (val or ""):
                changes.append((child, field, field, old_val, val, field in PLAN_FIELDS and bool(old_val)))

    part_by_id = {str(p.id): p for p in child.parts}
    t2_promoted: set[str] = set()
    for pid, pfields in payload.parts.items():
        part = part_by_id.get(str(pid))
        if part is None:
            continue
        for field, raw_val in pfields.items():
            if field not in allowed_part:
                continue
            val = raw_val.strip() if isinstance(raw_val, str) else raw_val
            if val == "":
                val = None
            if field == "new_lt" and val is not None:
                try:
                    val = float(val)
                except ValueError as exc:
                    raise HTTPException(status_code=400, detail="Invalid number for New L/T") from exc
                if val < 0:
                    raise HTTPException(status_code=400, detail="New L/T cannot be negative")
            if field == "tier" and val not in ("T1", "T2"):
                raise HTTPException(status_code=400, detail="Tier must be T1 or T2")
            old_val = getattr(part, field)
            if str(old_val if old_val is not None else "") != str(val if val is not None else ""):
                changes.append((part, field, f"{part.nc} {field}", old_val, val, field in PLAN_FIELDS and bool(old_val)))
                if field == "tier" and val == "T2":
                    t2_promoted.add(part.nc)

    if not changes:
        return {"saved": 0}

    needs_reason = any(req for *_, req in changes)
    if needs_reason and not payload.reason.strip():
        raise HTTPException(status_code=400, detail="Reason is required when modifying an existing plan date")

    for obj, attr, label, old_val, new_val, is_plan in changes:
        setattr(obj, attr, new_val)
        if attr.endswith("_imp") and new_val == "N":
            ld_attr = attr.replace("_imp", "_ld")
            setattr(obj, ld_attr, None)
        if attr == "crs_json":
            for cid in new_val:
                if db.get(CrItem, cid) is None:
                    db.add(CrItem(id=cid, wc_desc="", wc_status="", ncs_wc_json=[], nodes_json={}))
            log_change(db, user, child.id, label, old_val, ", ".join(new_val), "")
        else:
            log_change(db, user, child.id, label, old_val, new_val, payload.reason.strip() if is_plan else "")

    # Sync Tier-2 across all SICRs globally
    if t2_promoted:
        other_parts = list(db.scalars(select(SicrPart).where(SicrPart.nc.in_(t2_promoted))).all())
        for op in other_parts:
            if op.tier != "T2":
                op.tier = "T2"
                op.apqp_ref = None

    # P1-6: Keep child-level cut_plan / cut_act synced as latest across impacted 12NCs for display compatibility
    if func_key == "eco" and payload.parts:
        plans = sorted(p.cut_plan for p in child.parts if p.cut_plan)
        acts = sorted(p.cut_act for p in child.parts if p.cut_act)
        all_impacted_done = all(not part_impacted(p) or bool(p.cut_act) for p in child.parts)
        child.cut_plan = plans[-1] if plans else child.cut_plan
        child.cut_act = acts[-1] if (all_impacted_done and acts) else None

    db.commit()
    return {"saved": len(changes)}


class OwnersSavePayload(BaseModel):
    owners: dict[str, str | None]


@router.put("/sicr/{sicr_id}/owners")
def save_sicr_owners(
    sicr_id: str,
    payload: OwnersSavePayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    child = db.get(SicrChild, sicr_id)
    if child is None:
        raise HTTPException(status_code=404, detail="SICR not found")

    saved = 0
    for field, raw_val in payload.owners.items():
        if field not in OWNER_EDIT_ROLES:
            continue
        if not user.can_edit_owner_field(field):
            continue
        val = raw_val.strip() if isinstance(raw_val, str) else raw_val
        val = val or None
        old_val = getattr(child, field)
        if (old_val or None) != val:
            setattr(child, field, val)
            log_change(db, user, child.id, f"owner {field}", old_val, val)
            saved += 1

    db.commit()
    return {"saved": saved}


class InfoSavePayload(BaseModel):
    description: str | None = None
    status_statement: str | None = None
    update_description: bool = False
    update_status_statement: bool = False


@router.put("/sicr/{sicr_id}/info")
def save_sicr_info(
    sicr_id: str,
    payload: InfoSavePayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    child = db.get(SicrChild, sicr_id)
    if child is None:
        raise HTTPException(status_code=404, detail="SICR not found")

    saved = 0
    if payload.update_description:
        if user.is_viewer_only():
            raise HTTPException(status_code=403, detail="Viewer cannot edit Description_of_the_Change")
        new_desc = (payload.description or "").strip()
        if new_desc != (child.description or "").strip():
            log_change(db, user, child.id, "Description_of_the_Change", child.description, new_desc)
            child.description = new_desc
            saved += 1

    if payload.update_status_statement:
        if not user.can_edit_status_statement(child):
            raise HTTPException(status_code=403, detail="Only SICR owners, Coordinator, or Admin can edit Status_Statement")
        new_stat = normalize_status_statement(payload.status_statement) if payload.status_statement else None
        if new_stat != child.status_statement:
            log_change(db, user, child.id, "Status_Statement", child.status_statement, new_stat)
            child.status_statement = new_stat
            saved += 1

    db.commit()
    return {"saved": saved}


class AddT2Payload(BaseModel):
    nc: str
    name: str = ""
    used_in: str = ""
    t2_supplier: str = ""


@router.post("/sicr/{sicr_id}/parts/t2")
def add_t2_part(
    sicr_id: str,
    payload: AddT2Payload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    child = db.scalar(select(SicrChild).options(selectinload(SicrChild.parts)).where(SicrChild.id == sicr_id))
    if child is None:
        raise HTTPException(status_code=404, detail="SICR not found")
    if not user.can_edit_function(child, "rd"):
        raise HTTPException(status_code=403, detail="Only R&D or Admin can add Tier-2 12NC")

    nc = extract_primary_12nc(payload.nc)
    if not nc:
        raise HTTPException(status_code=400, detail="Enter a valid 12-digit 12NC")
    if any(p.nc == nc for p in child.parts):
        raise HTTPException(status_code=400, detail="12NC already exists in this SICR")

    part = SicrPart(
        sicr_id=child.id,
        nc=nc,
        name=payload.name.strip(),
        tier="T2",
        used_in=payload.used_in.strip() or None,
        t2_supplier=payload.t2_supplier.strip() or None,
    )
    db.add(part)

    # Propagate T2 status globally
    other_parts = list(db.scalars(select(SicrPart).where(SicrPart.nc == nc)).all())
    for op in other_parts:
        if op.tier != "T2":
            op.tier = "T2"
            op.apqp_ref = None

    log_change(db, user, child.id, "Tier-2 12NC added", "", f"{nc} -> {payload.used_in.strip()}")
    db.commit()
    return {"id": part.id, "nc": nc}


class CloseSicrPayload(BaseModel):
    override_reason: str = ""


@router.post("/sicr/{sicr_id}/close")
def close_sicr(
    sicr_id: str,
    payload: CloseSicrPayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    _, all_children, open_children, t2_ncs, apqp_group_map, _, _ = _load_context(db, include_closed=True)
    child = next((c for c in all_children if c.id == sicr_id), None)
    if child is None:
        raise HTTPException(status_code=404, detail="SICR not found")
    if not user.can_edit_function(child, "coord"):
        raise HTTPException(status_code=403, detail="Only SICR Coordinator or Admin can close SICR")

    all_ready = bool(child.parts) and all(
        part_close_status(child, p, t2_ncs, apqp_group_map)[0] for p in child.parts
    )
    if not all_ready and not payload.override_reason.strip():
        raise HTTPException(
            status_code=400,
            detail="Not all 12NC meet close criteria; override_reason is required",
        )

    today_str = iso_date(date.today()) or ""
    child.closed_at = today_str
    log_change(db, user, child.id, "Closed", "", today_str, payload.override_reason.strip())
    db.commit()
    return {"closed_at": today_str}


class TextPayload(BaseModel):
    text: str


@router.post("/sicr/{sicr_id}/remarks")
def add_remark(
    sicr_id: str,
    payload: TextPayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if user.is_viewer_only():
        raise HTTPException(status_code=403, detail="Viewer cannot add remarks")
    child = db.get(SicrChild, sicr_id)
    if child is None:
        raise HTTPException(status_code=404, detail="SICR not found")
    txt = payload.text.strip()
    if not txt:
        raise HTTPException(status_code=400, detail="Remark cannot be empty")
    today_iso = iso_date(date.today()) or ""
    entry = f"{today_iso.replace('-', '/')} ({user.display_name}): {txt}"
    child.comments = f"{entry}\n{child.comments}" if child.comments else entry
    child.last_update = today_iso
    log_change(db, user, child.id, "Remark", "", txt)
    db.commit()
    return {"entry": entry}


@router.post("/sicr/{sicr_id}/parent-status")
def add_parent_status(
    sicr_id: str,
    payload: TextPayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if user.is_viewer_only():
        raise HTTPException(status_code=403, detail="Viewer cannot add parent status")
    child = db.get(SicrChild, sicr_id)
    if child is None:
        raise HTTPException(status_code=404, detail="SICR not found")
    txt = payload.text.strip()
    if not txt:
        raise HTTPException(status_code=400, detail="Status text cannot be empty")
    ps = ParentStatus(
        parent_uid=child.parent_uid,
        user_name=user.display_name,
        user_email=user.email,
        text=txt,
        created_at=now_str(),
    )
    db.add(ps)
    log_change(db, user, child.id, "Parent status", "", txt)
    db.commit()
    return {"id": ps.id, "ts": ps.created_at}
