from __future__ import annotations

from datetime import date
import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.auth import CurrentUser, FUNC_META, log_change, resolve_current_user
from app.database import get_db
from app.domain.dates import extract_primary_12nc, normalize_search, parse_iso_date
from app.domain.status_engine import (
    CR_NODES,
    build_actions,
    build_nc_to_crs,
    collect_t2_ncs,
    compute_apqp_group_map,
    cr_current_node,
    effective_part,
    is_t2,
    part_close_status,
    part_cr_status,
    part_impacted,
)
from app.models import ApqpGroup, CrItem, ImportLog, SicrChild
from app.routers.csv_utils import csv_response

router = APIRouter(prefix="/api", tags=["workflow"])


def _workflow_context(db: Session):
    all_children = list(db.scalars(select(SicrChild).options(selectinload(SicrChild.parts))).all())
    open_children = [c for c in all_children if not c.closed_at]
    t2_ncs = collect_t2_ncs(all_children)
    apqp_groups = {g.ref: g for g in db.scalars(select(ApqpGroup)).all()}
    apqp_group_map = compute_apqp_group_map(open_children, apqp_groups, t2_ncs)
    cr_items = list(db.scalars(select(CrItem).order_by(CrItem.id)).all())
    nc_to_crs = build_nc_to_crs(cr_items)
    return open_children, t2_ncs, apqp_groups, apqp_group_map, cr_items, nc_to_crs


def _filter_actions_for_user(
    rows: list[dict[str, Any]],
    user: CurrentUser,
    only_mine: bool,
    func: str,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    mine_rows = rows
    if only_mine:
        mine_rows = [
            r
            for r in rows
            if user.matches_owner_name(r["owner"])
            or (not r["owner"] and r["func_role"] in user.roles)
        ]
    counts_by_func: dict[str, int] = {k: 0 for k in FUNC_META}
    for r in mine_rows:
        counts_by_func[r["func"]] = counts_by_func.get(r["func"], 0) + 1
    if func:
        mine_rows = [r for r in mine_rows if r["func"] == func]
    return mine_rows, counts_by_func


@router.get("/actions")
def get_actions(
    only_mine: bool = True,
    func: str = "",
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    today = date.today()
    open_children, t2_ncs, _, apqp_group_map, _, nc_to_crs = _workflow_context(db)
    all_rows = build_actions(open_children, t2_ncs, apqp_group_map, nc_to_crs, today)
    rows, counts_by_func = _filter_actions_for_user(all_rows, user, only_mine, func)
    return {
        "counts_by_func": counts_by_func,
        "total": len(rows),
        "rows": rows,
    }


@router.get("/actions/export")
def export_actions(
    only_mine: bool = True,
    func: str = "",
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    today = date.today()
    open_children, t2_ncs, _, apqp_group_map, _, nc_to_crs = _workflow_context(db)
    all_rows = build_actions(open_children, t2_ncs, apqp_group_map, nc_to_crs, today)
    rows, _ = _filter_actions_for_user(all_rows, user, only_mine, func)
    return csv_response(
        "SICR_actions.csv",
        ["Priority", "Overdue", "SICR", "Supplier", "Function", "Owner", "To Do", "Count"],
        [
            [
                r["priority"],
                "Y" if r["overdue"] else "",
                r["sicr_id"],
                r["supplier"],
                r["func_label"],
                r["owner"],
                r["what"],
                r["count"],
            ]
            for r in rows
        ],
    )


@router.get("/crs")
def get_crs(
    q: str = "",
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    today = date.today()
    open_children, t2_ncs, _, apqp_group_map, cr_items, nc_to_crs = _workflow_context(db)
    nq = normalize_search(q)

    all_open_12nc: dict[str, list[str]] = {}
    for c in open_children:
        for p in c.parts:
            k1 = extract_primary_12nc(p.nc) or p.nc
            all_open_12nc.setdefault(k1, []).append(c.id)
            if p.new_nc:
                k2 = extract_primary_12nc(p.new_nc) or p.new_nc
                all_open_12nc.setdefault(k2, []).append(c.id)

    cr_rows = []
    for cr in cr_items:
        wc_ncs = [extract_primary_12nc(n) or str(n) for n in (cr.ncs_wc_json or [])]
        linked_sicrs = sorted(
            {
                *(c.id for c in open_children if cr.id in (c.crs_json or [])),
                *(sid for nc in wc_ncs for sid in all_open_12nc.get(nc, [])),
            }
        )
        if nq:
            hay = normalize_search(" ".join([cr.id, cr.wc_desc, " ".join(linked_sicrs), " ".join(wc_ncs)]))
            if nq not in hay:
                continue
        cur = cr_current_node(cr)
        nodes_out = {}
        for node in CR_NODES:
            nd = (cr.nodes_json or {}).get(node) or {}
            plan = nd.get("plan")
            act = nd.get("act")
            pd = parse_iso_date(plan)
            nodes_out[node] = {
                "plan": plan,
                "act": act,
                "src": nd.get("src"),
                "overdue": bool(not act and pd and pd < today),
            }
        cr_rows.append(
            {
                "id": cr.id,
                "wc_desc": cr.wc_desc,
                "wc_status": cr.wc_status,
                "ncs_wc": wc_ncs,
                "current_node": cur,
                "nodes": nodes_out,
                "linked_sicrs": linked_sicrs,
            }
        )

    # 3-way check
    g1 = []
    g3 = []
    cr_by_id = {cr.id: cr for cr in cr_items}
    for c in open_children:
        for p in c.parts:
            eff = effective_part(c, p, t2_ncs, apqp_group_map)
            cr_st = part_cr_status(c, p, eff, nc_to_crs)
            if not part_close_status(c, p, t2_ncs, apqp_group_map)[0] and eff.redesign == "Y" and cr_st["k"] != "ok":
                g1.append(
                    {
                        "sicr_id": c.id,
                        "nc": p.nc,
                        "name": p.name,
                        "status_kind": cr_st["k"],
                        "status_text": cr_st["t"],
                    }
                )
            if p.new_nc and cr_st["crs"]:
                new_key = extract_primary_12nc(p.new_nc) or p.new_nc
                if not any(new_key in (cr_by_id[cid].ncs_wc_json or []) for cid in cr_st["crs"] if cid in cr_by_id):
                    g3.append(
                        {
                            "sicr_id": c.id,
                            "nc": p.nc,
                            "new_nc": p.new_nc,
                            "cr": cr_st["t"],
                        }
                    )

    g2 = []
    for cr in cr_items:
        for nc in cr.ncs_wc_json or []:
            key = extract_primary_12nc(nc) or str(nc)
            if key not in all_open_12nc:
                g2.append({"cr_id": cr.id, "nc": key, "wc_desc": cr.wc_desc})

    wc_log = db.get(ImportLog, "wc")
    return {
        "nodes": list(CR_NODES),
        "can_edit": user.has_any_role(("SICR Coordinator", "SQE", "R&D")),
        "wc_import_log": (
            f"{wc_log.imported_at} · {wc_log.filename} · {wc_log.row_count} row(s)"
            if wc_log
            else None
        ),
        "crs": cr_rows,
        "checks": {
            "redesign_without_wc_cr": g1,
            "wc_cr_nc_not_in_open_sicr": g2,
            "new_nc_not_in_linked_cr": g3,
            "total_issues": len(g1) + len(g2) + len(g3),
        },
    }


class CrNodesPayload(BaseModel):
    nodes: dict[str, dict[str, str | None]]  # node -> {plan, act}


@router.put("/crs/{cr_id}/nodes")
def update_cr_nodes(
    cr_id: str,
    payload: CrNodesPayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_any_role(("SICR Coordinator", "SQE", "R&D")):
        raise HTTPException(status_code=403, detail="No permission to edit CR nodes")
    cr = db.get(CrItem, cr_id)
    if cr is None:
        raise HTTPException(status_code=404, detail="CR not found")

    nodes = dict(cr.nodes_json or {})
    saved = 0
    for node in CR_NODES:
        if node not in payload.nodes:
            continue
        incoming = payload.nodes[node] or {}
        entry = dict(nodes.get(node) or {})
        for k in ("plan", "act"):
            if k not in incoming:
                continue
            v = (incoming[k] or "").strip() or None
            if (entry.get(k) or None) != v:
                log_change(db, user, cr.id, f"{node} {k}", entry.get(k), v)
                entry[k] = v
                entry["src"] = "manual"
                saved += 1
        nodes[node] = entry

    cr.nodes_json = nodes
    db.commit()
    return {"saved": saved}


@router.get("/apqp")
def get_apqp(
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    today = date.today()
    open_children, t2_ncs, apqp_groups, apqp_group_map, _, nc_to_crs = _workflow_context(db)

    by_ref: dict[str, list[tuple[SicrChild, Any]]] = {}
    unassigned = []
    for c in open_children:
        for p in c.parts:
            if is_t2(p, t2_ncs):
                continue
            if p.apqp_ref:
                by_ref.setdefault(p.apqp_ref, []).append((c, p))
            elif part_impacted(p) and p.apqp == "Y" and not p.apqp_done:
                eff = effective_part(c, p, t2_ncs, apqp_group_map)
                unassigned.append(
                    {
                        "sicr_id": c.id,
                        "nc": p.nc,
                        "name": p.name,
                        "new_nc": p.new_nc or "",
                        "cr": part_cr_status(c, p, eff, nc_to_crs)["t"],
                        "plan": p.apqp_plan or "",
                    }
                )

    groups_out = []
    for ref, members in sorted(by_ref.items()):
        gsum = apqp_group_map[ref]
        override = apqp_groups.get(ref)
        sicrs = list(dict.fromkeys(c.id for c, _ in members))
        ncs = list(dict.fromkeys(p.nc for _, p in members))
        sqes = list(dict.fromkeys(c.sqe_owner for c, _ in members if c.sqe_owner))
        crs = list(
            dict.fromkeys(
                cid
                for c, p in members
                for cid in (
                    part_cr_status(c, p, effective_part(c, p, t2_ncs, apqp_group_map), nc_to_crs)["crs"]
                    or (c.crs_json or [])
                )
            )
        )
        pd = parse_iso_date(gsum.plan)
        if gsum.done:
            status_label = "done"
        elif pd and pd < today:
            status_label = "Overdue"
        else:
            status_label = "open"

        groups_out.append(
            {
                "ref": ref,
                "ref_type": "New 12NC" if re.match(r"^\d{12}", ref) else "APQP PO",
                "ncs": ncs,
                "sicrs": sicrs,
                "cross_sicr": len(sicrs) > 1,
                "crs": crs,
                "sqes": sqes,
                "effective_plan": gsum.plan,
                "effective_done": gsum.done,
                "override_plan": override.plan_date if override else None,
                "override_done": override.done_date if override else None,
                "status": status_label,
            }
        )

    return {
        "can_edit": user.has_any_role(("SQE", "SICR Coordinator")),
        "groups": groups_out,
        "unassigned": unassigned,
    }


class ApqpGroupPayload(BaseModel):
    plan_date: str | None = None
    done_date: str | None = None


@router.put("/apqp/{ref:path}")
def update_apqp_group(
    ref: str,
    payload: ApqpGroupPayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_any_role(("SQE", "SICR Coordinator")):
        raise HTTPException(status_code=403, detail="Only SQE, Coordinator, or Admin can edit APQP groups")
    grp = db.get(ApqpGroup, ref)
    if grp is None:
        grp = ApqpGroup(ref=ref, plan_date=None, done_date=None)
        db.add(grp)

    saved = 0
    new_plan = (payload.plan_date or "").strip() or None
    new_done = (payload.done_date or "").strip() or None
    if grp.plan_date != new_plan:
        log_change(db, user, f"APQP {ref}", "plan", grp.plan_date, new_plan)
        grp.plan_date = new_plan
        saved += 1
    if grp.done_date != new_done:
        log_change(db, user, f"APQP {ref}", "done", grp.done_date, new_done)
        grp.done_date = new_done
        saved += 1

    db.commit()
    return {"saved": saved}
