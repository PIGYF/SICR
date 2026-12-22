from __future__ import annotations

import io
import json
import re
from typing import Any
import xml.etree.ElementTree as ET
import zipfile

import httpx

from app.config import settings
from app.domain.dates import extract_primary_12nc

_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
# Match Philips 12NC with optional spaces/hyphens and optional revision suffix
_NC_TOKEN_RX = re.compile(r"\b(\d{4}[-\s]?\d{3}[-\s]?\d{5}(?:\s*(?:REV|Rev|rev)\.?\s*[A-Za-z0-9]+)?|\d{12})\b")
_CR_ID_RX = re.compile(r"\b(CR\d{4,})\b", re.IGNORECASE)
_SICR_ID_RX = re.compile(r"\b(SICR\d{11}[A-Za-z0-9]*)\b", re.IGNORECASE)

DEFAULT_CR_TEMPLATE_ANCHORS: list[str] = [
    "affected object",
    "affected item",
    "affected part",
    "affected 12nc",
    "affected objects",
    "resulting object",
    "part list",
    "bom impact",
]


def _extract_p_text(p_elem: ET.Element) -> str:
    return "".join(t.text or "" for t in p_elem.iter(f"{_W_NS}t")).strip()


def _is_heading_paragraph(p_elem: ET.Element) -> bool:
    p_pr = p_elem.find(f"{_W_NS}pPr")
    if p_pr is None:
        return False
    p_style = p_pr.find(f"{_W_NS}pStyle")
    if p_style is not None:
        val = (p_style.attrib.get(f"{_W_NS}val") or "").lower()
        if "heading" in val or "title" in val:
            return True
    return False


def _matches_anchor(text: str, anchors: list[str]) -> bool:
    low = re.sub(r"\s+", " ", (text or "").strip().lower())
    if not low:
        return False
    return any(a.strip().lower() in low for a in anchors if a.strip())


def extract_cr_docx(content: bytes, anchors: list[str] | None = None) -> dict[str, Any]:
    """Deterministically extract CR ID, SICR IDs, and every 12NC with section/context snippet."""
    active_anchors = anchors if anchors is not None else DEFAULT_CR_TEMPLATE_ANCHORS

    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        if "word/document.xml" not in zf.namelist():
            raise ValueError("Invalid .docx file: missing word/document.xml")
        xml_bytes = zf.read("word/document.xml")

    root = ET.fromstring(xml_bytes)
    body = root.find(f"{_W_NS}body")
    if body is None:
        raise ValueError("Invalid .docx file: missing document body")

    blocks: list[dict[str, str]] = []
    full_text_parts: list[str] = []
    current_section = "Header / Intro"
    in_affected_section = False

    for child in list(body):
        tag = child.tag
        if tag == f"{_W_NS}p":
            txt = _extract_p_text(child)
            if not txt:
                continue
            full_text_parts.append(txt)
            is_heading = _is_heading_paragraph(child) or (
                len(txt) <= 80 and txt.endswith(":") and not re.search(r"\d{12}", txt)
            )
            if is_heading:
                current_section = txt.rstrip(":").strip()
                in_affected_section = _matches_anchor(current_section, active_anchors)
            blocks.append(
                {
                    "section": current_section,
                    "text": txt,
                    "in_affected": "1" if in_affected_section else "0",
                }
            )
        elif tag == f"{_W_NS}tbl":
            rows_txt: list[list[str]] = []
            for tr in child.findall(f"{_W_NS}tr"):
                cells = [
                    " ".join(_extract_p_text(p) for p in tc.findall(f"{_W_NS}p") if _extract_p_text(p)).strip()
                    for tc in tr.findall(f"{_W_NS}tc")
                ]
                if any(cells):
                    rows_txt.append(cells)
            if not rows_txt:
                continue
            header_line = " | ".join(rows_txt[0])
            table_is_affected = in_affected_section or _matches_anchor(header_line, active_anchors)
            table_label = f"{current_section} / Table: {header_line[:60]}"
            for r_cells in rows_txt:
                line = " | ".join(c for c in r_cells if c)
                full_text_parts.append(line)
                blocks.append(
                    {
                        "section": table_label,
                        "text": line,
                        "in_affected": "1" if table_is_affected else "0",
                    }
                )

    full_text = "\n".join(full_text_parts)
    cr_ids = list(dict.fromkeys(m.upper() for m in _CR_ID_RX.findall(full_text)))
    sicr_ids = list(dict.fromkeys(m.upper() for m in _SICR_ID_RX.findall(full_text)))

    # Aggregate occurrences per normalized 12-digit 12NC
    by_nc: dict[str, dict[str, Any]] = {}
    for blk in blocks:
        txt = blk["text"]
        for m in _NC_TOKEN_RX.finditer(txt):
            raw_tok = m.group(1).strip()
            nc = extract_primary_12nc(raw_tok)
            if not nc:
                continue
            start = max(0, m.start() - 60)
            end = min(len(txt), m.end() + 80)
            snippet = txt[start:end].strip()
            is_aff = blk["in_affected"] == "1"

            rec = by_nc.get(nc)
            if rec is None:
                by_nc[nc] = {
                    "nc": nc,
                    "raw_tokens": [raw_tok],
                    "rule_role": "affected" if is_aff else "mentioned",
                    "section": blk["section"],
                    "snippet": snippet,
                    "occurrences": 1,
                    "all_snippets": [{"section": blk["section"], "snippet": snippet, "in_affected": is_aff}],
                }
            else:
                rec["occurrences"] += 1
                if raw_tok not in rec["raw_tokens"]:
                    rec["raw_tokens"].append(raw_tok)
                if is_aff and rec["rule_role"] != "affected":
                    rec["rule_role"] = "affected"
                    rec["section"] = blk["section"]
                    rec["snippet"] = snippet
                if len(rec["all_snippets"]) < 4:
                    rec["all_snippets"].append({"section": blk["section"], "snippet": snippet, "in_affected": is_aff})

    items = list(by_nc.values())
    items.sort(key=lambda x: (0 if x["rule_role"] == "affected" else 1, x["nc"]))

    return {
        "detected_cr_id": cr_ids[0] if cr_ids else "",
        "detected_cr_ids": cr_ids,
        "detected_sicr_ids": sicr_ids,
        "extracted_items": items,
        "full_text_excerpt": full_text[:3500],
    }


def classify_with_ai(
    cr_id: str,
    extracted_items: list[dict[str, Any]],
    full_text_excerpt: str,
) -> dict[str, Any]:
    """Optional AI review of rule-extracted 12NCs (strictly grounded: never invents unseen 12NCs!)."""
    if not settings.ai_base_url or not settings.ai_model:
        return {
            "ai_status": "unavailable",
            "ai_model": "",
            "ai_summary": "",
            "classifications": {},
        }
    if not extracted_items:
        return {
            "ai_status": "ok",
            "ai_model": settings.ai_model,
            "ai_summary": "No 12-digit part numbers were detected in the CR document.",
            "classifications": {},
        }

    items_payload = [
        {
            "nc": it["nc"],
            "rule_role": it["rule_role"],
            "section": it["section"],
            "snippets": [s["snippet"] for s in it.get("all_snippets", [])[:3]],
        }
        for it in extracted_items
    ]
    prompt = (
        f"You are reviewing Windchill Change Request {cr_id or '(unknown)'}.\n"
        "Classify ONLY the part numbers listed below into one role each:\n"
        '- "affected": listed as an affected/impacted item of this CR\n'
        '- "new": listed as a new/replacement part number\n'
        '- "mentioned": only referenced in prose, where-used, background, or notes\n'
        "Return STRICT JSON only with schema:\n"
        '{"summary":"one concise sentence","items":[{"nc":"12 digits","role":"affected|new|mentioned","evidence":"short verbatim quote from snippet"}]}\n'
        f"Document excerpt:\n{full_text_excerpt[:2000]}\n\n"
        f"Part numbers extracted by rule:\n{json.dumps(items_payload, ensure_ascii=False)}"
    )

    url = settings.ai_base_url
    if not url.endswith("/chat/completions"):
        if url.endswith("/v1"):
            url = f"{url}/chat/completions"
        else:
            url = f"{url}/v1/chat/completions"

    headers = {"Content-Type": "application/json"}
    if settings.ai_api_key:
        headers["Authorization"] = f"Bearer {settings.ai_api_key}"

    body = {
        "model": settings.ai_model,
        "messages": [
            {"role": "system", "content": "Respond with valid JSON only. Never invent part numbers."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.0,
    }

    try:
        with httpx.Client(timeout=settings.ai_timeout, trust_env=settings.ai_use_proxy) as client:
            resp = client.post(url, headers=headers, json=body)
            resp.raise_for_status()
            data = resp.json()
        raw_content = data["choices"][0]["message"]["content"]
        # Strip optional markdown code fences
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw_content.strip(), flags=re.IGNORECASE)
        m = re.search(r"\{.*\}", cleaned, re.DOTALL)
        parsed = json.loads(m.group(0) if m else cleaned)

        valid_ncs = {it["nc"] for it in extracted_items}
        classifications: dict[str, dict[str, str]] = {}
        for row in parsed.get("items") or []:
            nc = extract_primary_12nc(str(row.get("nc") or ""))
            # Hard rule (2.8): AI cannot invent any 12NC not extracted by deterministic rule!
            if not nc or nc not in valid_ncs:
                continue
            role = str(row.get("role") or "").strip().lower()
            if role not in {"affected", "new", "mentioned"}:
                continue
            classifications[nc] = {
                "role": role,
                "evidence": str(row.get("evidence") or "").strip()[:300],
            }
        return {
            "ai_status": "ok",
            "ai_model": settings.ai_model,
            "ai_summary": str(parsed.get("summary") or "").strip()[:400],
            "classifications": classifications,
        }
    except Exception:
        return {
            "ai_status": "error",
            "ai_model": settings.ai_model,
            "ai_summary": "",
            "classifications": {},
        }


def compare_sicr_vs_cr_doc(
    sicr_parts: list[dict[str, str]],
    extracted_items: list[dict[str, Any]],
    ai_classifications: dict[str, dict[str, str]],
) -> list[dict[str, Any]]:
    """Compare SICR 12NCs (T1, T2, new_nc) against extracted CR document 12NCs into 4 statuses.

    Statuses: affected | mentioned | missing | extra
    """
    cr_by_nc = {it["nc"]: it for it in extracted_items}
    sicr_keys_seen: set[str] = set()
    rows: list[dict[str, Any]] = []

    for sp in sicr_parts:
        nc = extract_primary_12nc(sp.get("nc") or "") or (sp.get("nc") or "").strip()
        if not nc:
            continue
        sicr_id = sp.get("sicr_id") or ""
        sicr_keys_seen.add(nc)
        cr_hit = cr_by_nc.get(nc)
        if cr_hit is None:
            rows.append(
                {
                    "sicr_id": sicr_id,
                    "nc": nc,
                    "raw_token": sp.get("raw") or nc,
                    "source_side": "sicr",
                    "compare_status": "missing",
                    "ai_role": "",
                    "section_hint": "",
                    "evidence": "",
                }
            )
        else:
            ai = ai_classifications.get(nc)
            final_role = ai["role"] if ai else cr_hit["rule_role"]
            compare_status = "affected" if final_role in {"affected", "new"} else "mentioned"
            rows.append(
                {
                    "sicr_id": sicr_id,
                    "nc": nc,
                    "raw_token": ", ".join(cr_hit.get("raw_tokens") or [nc]),
                    "source_side": "both",
                    "compare_status": compare_status,
                    "ai_role": final_role,
                    "section_hint": cr_hit.get("section") or "",
                    "evidence": (ai["evidence"] if ai and ai.get("evidence") else cr_hit.get("snippet") or ""),
                }
            )

    for nc, cr_hit in cr_by_nc.items():
        if nc in sicr_keys_seen:
            continue
        ai = ai_classifications.get(nc)
        final_role = ai["role"] if ai else cr_hit["rule_role"]
        rows.append(
            {
                "sicr_id": "",
                "nc": nc,
                "raw_token": ", ".join(cr_hit.get("raw_tokens") or [nc]),
                "source_side": "cr",
                "compare_status": "extra",
                "ai_role": final_role,
                "section_hint": cr_hit.get("section") or "",
                "evidence": (ai["evidence"] if ai and ai.get("evidence") else cr_hit.get("snippet") or ""),
            }
        )

    order = {"missing": 0, "mentioned": 1, "extra": 2, "affected": 3}
    rows.sort(key=lambda r: (order.get(r["compare_status"], 9), r["sicr_id"], r["nc"]))
    return rows
