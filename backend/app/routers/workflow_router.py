from __future__ import annotations

from datetime import date
from pathlib import Path
import re
from typing import Any
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.auth import CurrentUser, FUNC_META, log_change, now_str, resolve_current_user
from app.config import settings
from app.database import get_db
from app.domain.cr_doc_checker import (
    DEFAULT_CR_TEMPLATE_ANCHORS,
    classify_with_ai,
    compare_sicr_vs_cr_doc,
    extract_cr_docx,
)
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
    priority_rank,
)
from app.models import ApqpGroup, AppSetting, CrDocument, CrDocumentCheck, CrItem, ImportLog, SicrChild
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


def _build_cr_doc_actions(db: Session, open_children: list[SicrChild]) -> list[dict[str, Any]]:
    """2.8: Pending missing/mentioned 12NCs from active CR documents appear in Actions for Coordinator (CC R&D)."""
    docs = list(db.scalars(select(CrDocument).where(CrDocument.is_current.is_(True))).all())
    if not docs:
        return []
    doc_by_id = {d.id: d for d in docs}
    checks = list(
        db.scalars(
            select(CrDocumentCheck).where(
                CrDocumentCheck.document_id.in_(list(doc_by_id.keys())),
                CrDocumentCheck.compare_status.in_(["missing", "mentioned"]),
                CrDocumentCheck.confirm_status == "pending",
            )
        ).all()
    )
    if not checks:
        return []
    child_by_id = {c.id: c for c in open_children}
    grouped: dict[tuple[str, str], list[CrDocumentCheck]] = {}
    for ch in checks:
        grouped.setdefault((ch.cr_id, ch.sicr_id), []).append(ch)
    out: list[dict[str, Any]] = []
    for (cr_id, sicr_id), items in grouped.items():
        c = child_by_id.get(sicr_id)
        miss_n = sum(1 for x in items if x.compare_status == "missing")
        ment_n = sum(1 for x in items if x.compare_status == "mentioned")
        parts_txt = []
        if miss_n:
            parts_txt.append(f"{miss_n} missing in CR")
        if ment_n:
            parts_txt.append(f"{ment_n} mentioned only")
        meta = FUNC_META["coord"]
        out.append(
            {
                "sicr_id": sicr_id or cr_id,
                "supplier": c.supplier if c else "",
                "func": "coord",
                "func_label": meta["short"],
                "func_role": meta["role"],
                "owner": (c.coord_owner if c and c.coord_owner else ""),
                "what": f"CR doc check ({cr_id}, CC R&D): {', '.join(parts_txt)}",
                "count": len(items),
                "priority": "High" if miss_n else "Medium",
                "overdue": False,
                "cr_id": cr_id,
            }
        )
    return out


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
    all_rows.extend(_build_cr_doc_actions(db, open_children))
    all_rows.sort(key=lambda r: (0 if r["overdue"] else 1, priority_rank(r["priority"]), r["sicr_id"]))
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
    all_rows.extend(_build_cr_doc_actions(db, open_children))
    all_rows.sort(key=lambda r: (0 if r["overdue"] else 1, priority_rank(r["priority"]), r["sicr_id"]))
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

    active_docs = list(db.scalars(select(CrDocument).where(CrDocument.is_current.is_(True))).all())
    doc_by_cr = {d.cr_id: d for d in active_docs}
    doc_checks_by_id: dict[int, list[CrDocumentCheck]] = {}
    if active_docs:
        for ch in db.scalars(
            select(CrDocumentCheck).where(CrDocumentCheck.document_id.in_([d.id for d in active_docs]))
        ).all():
            doc_checks_by_id.setdefault(ch.document_id, []).append(ch)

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
        adoc = doc_by_cr.get(cr.id)
        doc_summary = None
        if adoc:
            dcs = doc_checks_by_id.get(adoc.id, [])
            sicr_side = [x for x in dcs if x.source_side in ("sicr", "both")]
            covered = sum(
                1 for x in sicr_side if x.compare_status == "affected" or x.confirm_status in ("confirmed", "not_needed")
            )
            doc_summary = {
                "doc_id": adoc.id,
                "version": adoc.version,
                "filename": adoc.filename,
                "ai_status": adoc.ai_status,
                "ai_summary": adoc.ai_summary,
                "uploaded_by": adoc.uploaded_by,
                "uploaded_at": adoc.uploaded_at,
                "covered": covered,
                "total": len(sicr_side),
                "missing": sum(1 for x in sicr_side if x.compare_status == "missing" and x.confirm_status == "pending"),
                "mentioned": sum(1 for x in sicr_side if x.compare_status == "mentioned" and x.confirm_status == "pending"),
                "extra": sum(1 for x in dcs if x.compare_status == "extra"),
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
                "doc_summary": doc_summary,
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
        "can_upload_doc": user.has_any_role(("SICR Coordinator", "R&D", "SQE", "Admin")),
        "ai_configured": bool(settings.ai_base_url and settings.ai_model),
        "ai_model": settings.ai_model,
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


def _get_cr_anchors(db: Session) -> list[str]:
    rec = db.get(AppSetting, "cr_template_anchors")
    if rec and isinstance(rec.value_json, list) and rec.value_json:
        return [str(x).strip() for x in rec.value_json if str(x).strip()]
    return list(DEFAULT_CR_TEMPLATE_ANCHORS)


@router.post("/crs/upload-doc")
async def upload_cr_document(
    file: UploadFile = File(...),
    cr_id: str = Form(""),
    sicr_id: str = Form(""),
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    """2.8: Upload Windchill CR Word (.docx), extract 12NCs with template anchors, review with AI, compare vs SICR."""
    if not user.has_any_role(("SICR Coordinator", "R&D", "SQE", "Admin")):
        raise HTTPException(status_code=403, detail="Only Coordinator, R&D, SQE, or Admin can upload CR documents")

    filename = file.filename or "cr_document.docx"
    if not filename.lower().endswith(".docx"):
        raise HTTPException(status_code=400, detail="Only .docx Word files are supported")

    content = await file.read()
    anchors = _get_cr_anchors(db)
    try:
        extracted = extract_cr_docx(content, anchors=anchors)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Failed to parse CR .docx: {exc}") from exc

    resolved_cr = (cr_id or "").strip().upper() or extracted["detected_cr_id"]
    if not resolved_cr:
        raise HTTPException(
            status_code=400,
            detail="Could not auto-detect CR Number from document. Please specify CR Number manually.",
        )

    # Ensure CR record exists
    cr_obj = db.get(CrItem, resolved_cr)
    if cr_obj is None:
        cr_obj = CrItem(id=resolved_cr, wc_desc="", wc_status="Doc uploaded", ncs_wc_json=[], nodes_json={})
        db.add(cr_obj)

    # Resolve linked SICRs (explicit sicr_id > already linked via crs_json > detected in doc text)
    open_children = list(
        db.scalars(select(SicrChild).options(selectinload(SicrChild.parts)).where(SicrChild.closed_at.is_(None))).all()
    )
    linked_children: dict[str, SicrChild] = {}
    if sicr_id.strip():
        target_c = db.get(SicrChild, sicr_id.strip())
        if target_c is not None:
            # Ensure CR is linked to this SICR
            cur_crs = list(target_c.crs_json or [])
            if resolved_cr not in cur_crs:
                target_c.crs_json = [*cur_crs, resolved_cr]
            linked_children[target_c.id] = target_c
    for c in open_children:
        if resolved_cr in (c.crs_json or []) or c.id in extracted["detected_sicr_ids"]:
            linked_children[c.id] = c

    # AI classification review (graceful fallback if unavailable)
    ai_res = classify_with_ai(resolved_cr, extracted["extracted_items"], extracted["full_text_excerpt"])

    # Collect all SICR 12NCs (T1, T2, new_nc — CR does not distinguish T1/T2)
    sicr_parts_list: list[dict[str, str]] = []
    for c in linked_children.values():
        for p in c.parts:
            sicr_parts_list.append({"sicr_id": c.id, "nc": p.nc, "raw": p.nc})
            if p.new_nc:
                sicr_parts_list.append({"sicr_id": c.id, "nc": p.new_nc, "raw": f"{p.new_nc} (new)"})

    comparisons = compare_sicr_vs_cr_doc(
        sicr_parts_list,
        extracted["extracted_items"],
        ai_res["classifications"],
    )

    # Mark previous versions as historical & store uploaded file on disk
    prev_docs = list(db.scalars(select(CrDocument).where(CrDocument.cr_id == resolved_cr)).all())
    next_ver = max((d.version for d in prev_docs), default=0) + 1
    for pd in prev_docs:
        pd.is_current = False

    settings.cr_docs_dir.mkdir(parents=True, exist_ok=True)
    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", filename)
    stored_file = settings.cr_docs_dir / f"{resolved_cr}_v{next_ver}_{uuid.uuid4().hex[:6]}_{safe_name}"
    stored_file.write_bytes(content)

    # Also merge rule-extracted affected/new 12NCs into CrItem.ncs_wc_json for cross-linking
    affected_ncs = [it["nc"] for it in extracted["extracted_items"]]
    cr_obj.ncs_wc_json = list(dict.fromkeys([*(cr_obj.ncs_wc_json or []), *affected_ncs]))

    ts = now_str()
    doc = CrDocument(
        cr_id=resolved_cr,
        version=next_ver,
        is_current=True,
        filename=filename,
        stored_path=str(stored_file),
        ai_status=ai_res["ai_status"],
        ai_model=ai_res["ai_model"],
        ai_summary=ai_res["ai_summary"],
        extracted_json=extracted["extracted_items"],
        linked_sicrs_json=sorted(linked_children.keys()),
        uploaded_by=user.display_name,
        uploaded_at=ts,
    )
    db.add(doc)
    db.flush()

    for row in comparisons:
        db.add(
            CrDocumentCheck(
                document_id=doc.id,
                cr_id=resolved_cr,
                sicr_id=row["sicr_id"],
                nc=row["nc"],
                raw_token=row["raw_token"],
                source_side=row["source_side"],
                compare_status=row["compare_status"],
                ai_role=row["ai_role"],
                section_hint=row["section_hint"],
                evidence=row["evidence"],
            )
        )

    log_change(
        db,
        user,
        resolved_cr,
        "CR document uploaded",
        f"v{next_ver - 1}" if next_ver > 1 else "",
        f"v{next_ver} ({filename}, ai={ai_res['ai_status']})",
    )
    db.commit()

    return {
        "document_id": doc.id,
        "cr_id": resolved_cr,
        "version": next_ver,
        "filename": filename,
        "ai_status": doc.ai_status,
        "ai_model": doc.ai_model,
        "ai_summary": doc.ai_summary,
        "linked_sicrs": doc.linked_sicrs_json,
        "detected_cr_ids": extracted["detected_cr_ids"],
        "counts": {
            "affected": sum(1 for r in comparisons if r["compare_status"] == "affected"),
            "mentioned": sum(1 for r in comparisons if r["compare_status"] == "mentioned"),
            "missing": sum(1 for r in comparisons if r["compare_status"] == "missing"),
            "extra": sum(1 for r in comparisons if r["compare_status"] == "extra"),
        },
    }


@router.get("/crs/{cr_id}/documents")
def get_cr_documents(
    cr_id: str,
    db: Session = Depends(get_db),
    _user: CurrentUser = Depends(resolve_current_user),
):
    docs = list(
        db.scalars(select(CrDocument).where(CrDocument.cr_id == cr_id.upper()).order_by(CrDocument.version.desc())).all()
    )
    active = next((d for d in docs if d.is_current), docs[0] if docs else None)
    checks_out = []
    if active:
        checks = list(
            db.scalars(select(CrDocumentCheck).where(CrDocumentCheck.document_id == active.id).order_by(CrDocumentCheck.id)).all()
        )
        checks_out = [
            {
                "id": ch.id,
                "sicr_id": ch.sicr_id,
                "nc": ch.nc,
                "raw_token": ch.raw_token,
                "source_side": ch.source_side,
                "compare_status": ch.compare_status,
                "ai_role": ch.ai_role,
                "section_hint": ch.section_hint,
                "evidence": ch.evidence,
                "confirm_status": ch.confirm_status,
                "confirm_reason": ch.confirm_reason,
                "confirmed_by": ch.confirmed_by,
                "confirmed_at": ch.confirmed_at,
            }
            for ch in checks
        ]
    return {
        "cr_id": cr_id.upper(),
        "versions": [
            {
                "id": d.id,
                "version": d.version,
                "is_current": d.is_current,
                "filename": d.filename,
                "ai_status": d.ai_status,
                "ai_model": d.ai_model,
                "ai_summary": d.ai_summary,
                "linked_sicrs": d.linked_sicrs_json or [],
                "uploaded_by": d.uploaded_by,
                "uploaded_at": d.uploaded_at,
            }
            for d in docs
        ],
        "active_checks": checks_out,
    }


class ConfirmCheckPayload(BaseModel):
    confirm_status: str  # confirmed | not_needed | pending
    reason: str = ""


@router.post("/crs/checks/{check_id}/confirm")
def confirm_cr_check(
    check_id: int,
    payload: ConfirmCheckPayload,
    db: Session = Depends(get_db),
    user: CurrentUser = Depends(resolve_current_user),
):
    if not user.has_any_role(("SICR Coordinator", "Admin")):
        raise HTTPException(status_code=403, detail="Only SICR Coordinator or Admin can confirm CR check items")
    ch = db.get(CrDocumentCheck, check_id)
    if ch is None:
        raise HTTPException(status_code=404, detail="Check item not found")
    if payload.confirm_status not in {"confirmed", "not_needed", "pending"}:
        raise HTTPException(status_code=400, detail="Invalid confirm_status")
    if payload.confirm_status == "not_needed" and not payload.reason.strip():
        raise HTTPException(status_code=400, detail="Reason is required when marking 'Not needed in CR'")

    old_st = ch.confirm_status
    ch.confirm_status = payload.confirm_status
    ch.confirm_reason = payload.reason.strip()
    ch.confirmed_by = user.display_name
    ch.confirmed_at = now_str()
    log_change(db, user, ch.cr_id, f"CR check {ch.nc}", old_st, ch.confirm_status, ch.confirm_reason)
    db.commit()
    return {"saved": True}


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
