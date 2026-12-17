from __future__ import annotations

from datetime import date
import io
import re
from typing import Any
import xml.etree.ElementTree as ET
import zipfile

from sqlalchemy.orm import Session

from app.importers.utils import clean_date
from app.models import SicrChild

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
W_TAG = f"{{{W_NS}}}"

SITE_MAP = {
    "CT-Shenyang": "SY",
    "CT-AMI-Suzhou": "SZ",
    "CT-AMI-Haifa": "HFA",
}

REASON_CATEGORY_MAP = {
    "End Of Life": "EOL",
    "Master Data Change": "Address/Name change",
    "Quality/Compliance Improvement": "Improvement",
    "Cost Savings": "Productivity",
    "Capacity/Supply Shortage": "Derisk",
    "Other": "Checking",
}

NEG_LTB_RX = re.compile(r"\b(no|not|without)\b[^.;]{0,25}\b(ltb|last[- ]time[- ]buy)\b", re.IGNORECASE)
POS_LTB_RX = re.compile(r"\b(ltb|last[- ]time[- ]buy|final buy|last order date)\b", re.IGNORECASE)
MPN_RX = re.compile(r"(\d{12})[^0-9]{0,25}?\b(?:MPN|P/N|PN)\s*[#:]?\s*([A-Za-z0-9][A-Za-z0-9\-_./]{2,40})", re.IGNORECASE)


def _node_text(el: ET.Element) -> str:
    parts: list[str] = []

    def walk(node: ET.Element) -> None:
        for child in node:
            tag = child.tag
            if tag == f"{W_TAG}t":
                if child.text:
                    parts.append(child.text)
            elif tag in (f"{W_TAG}tab", f"{W_TAG}br"):
                parts.append(" ")
            else:
                walk(child)
                if tag == f"{W_TAG}p":
                    parts.append(" ")

    walk(el)
    return re.sub(r"\s+", " ", "".join(parts).replace("\u00a0", " ")).strip()


def _cells_of_row(tr: ET.Element) -> list[ET.Element]:
    out: list[ET.Element] = []

    def walk(node: ET.Element) -> None:
        for child in node:
            if child.tag == f"{W_TAG}tc":
                out.append(child)
            elif child.tag in (f"{W_TAG}sdt", f"{W_TAG}sdtContent", f"{W_TAG}customXml"):
                walk(child)

    walk(tr)
    return out


def parse_sicr_docx(db: Session, filename: str, content: bytes) -> dict[str, Any]:
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            xml_bytes = zf.read("word/document.xml")
    except Exception as exc:
        raise ValueError(f"Invalid .docx file: {exc}") from exc

    root = ET.fromstring(xml_bytes)

    parent_map = {c: p for p in root.iter() for c in p}
    pairs: list[tuple[str, list[str]]] = []
    tables: list[list[list[str]]] = []

    for tbl in root.iter(f"{W_TAG}tbl"):
        direct_rows: list[list[str]] = []
        for tr in tbl.iter(f"{W_TAG}tr"):
            p = parent_map.get(tr)
            while p is not None and p.tag != f"{W_TAG}tbl":
                p = parent_map.get(p)
            if p is tbl:
                cells = [_node_text(tc) for tc in _cells_of_row(tr)]
                direct_rows.append(cells)
                if len(cells) >= 2 and cells[0]:
                    pairs.append((cells[0], cells[1:]))
        tables.append(direct_rows)

    def find(keyword: str, idx: int = 0) -> str:
        kl = keyword.lower()
        for label, vals in pairs:
            if kl in label.lower():
                return vals[idx] if idx < len(vals) else ""
        return ""

    raw_child = find("Child SICR Number") or filename
    m_child = re.search(r"SICR\d{11}[A-Za-z0-9]*", raw_child) or re.search(r"SICR-\d{4}-\d+(?:-\d+)?", raw_child)
    child_id = m_child.group(0) if m_child else ""

    raw_uid = find("Philips SICR UID") or child_id
    m_uid = re.search(r"SICR\d{11}", raw_uid) or re.search(r"SICR-\d{4}-\d+", raw_uid)
    parent_uid = m_uid.group(0) if m_uid else child_id[:15]

    org = find("Organization Name")
    site = SITE_MAP.get(org, "SY")
    supplier = find("Supplier Legal Name") or find("Supplier Name")
    desc = find("Short Description") or find("Detailed description")

    category = None
    for label, vals in pairs:
        for txt in [label, *vals]:
            if txt.startswith("\u2612"):
                for k, cat_val in REASON_CATEGORY_MAP.items():
                    if k.lower() in txt.lower():
                        category = cat_val
                        break
            if category:
                break
        if category:
            break
    category = category or "Checking"

    reason = ""
    for rows in tables:
        flat = [" ".join(dict.fromkeys(r)) for r in rows]
        det_idx = next((i for i, x in enumerate(flat) if re.search(r"Detailed Description of Change", x, re.I)), -1)
        if det_idx > 0 and any(re.search(r"Reason for Change", x, re.I) for x in flat):
            reason = flat[det_idx - 1]
            break

    parts: list[dict[str, str]] = []
    for rows in tables:
        h_idx = next(
            (i for i, r in enumerate(rows) if r and ("Philips Purchased (Buy Level)" in r[0] or "Philips 12NC" in r[0])),
            -1,
        )
        if h_idx < 0:
            continue
        for r in rows[h_idx + 1 :]:
            if not r:
                continue
            digits = re.sub(r"\D+", "", r[0])
            nm = re.search(r"\d{12}", digits)
            if nm:
                parts.append(
                    {
                        "nc": nm.group(0),
                        "name": r[1] if len(r) > 1 else "",
                        "sup_pn": r[2] if len(r) > 2 else "",
                        "sub": r[3] if len(r) > 3 else "",
                        "aos": r[4] if len(r) > 4 else "",
                    }
                )

    dm = re.match(r"^SICR(\d{4})(\d{2})(\d{2})", parent_uid)
    sicr_date = f"{dm.group(1)}-{dm.group(2)}-{dm.group(3)}" if dm else (clean_date(find("Date of Notification")) or date.today().strftime("%Y-%m-%d"))

    ltb_row = find("Last Time Buy")
    ltb_flag: str | None = None
    ltb_due: str | None = None
    ltb_ev = ""
    sources = [("Description", desc), ("Reason", reason), ("LTB Field", ltb_row), *((f"AoS {p['nc']}", p["aos"]) for p in parts)]
    for src_name, txt in sources:
        for sent in re.split(r"(?<=[.;])\s+", txt or ""):
            if NEG_LTB_RX.search(sent):
                ltb_flag = ltb_flag or "N"
                ltb_ev = ltb_ev or f"{src_name}: {sent[:140]}"
            elif POS_LTB_RX.search(sent):
                ltb_flag = "Y"
                ltb_ev = f"{src_name}: {sent[:140]}"
                pos_m = POS_LTB_RX.search(sent)
                if pos_m and not ltb_due:
                    ltb_due = clean_date(sent[pos_m.start() :])
                    if not ltb_due:
                        dm_ltb = re.search(r"\d{4}[-/]\d{1,2}[-/]\d{1,2}", sent)
                        if dm_ltb:
                            ltb_due = clean_date(dm_ltb.group(0))
    ltb_flag = ltb_flag or "Checking"

    relations: list[dict[str, Any]] = []

    def add_rel(mpn: str, nc: str, tier: str) -> None:
        m_clean = (mpn or "").strip()
        if not m_clean or re.fullmatch(r"(na|n/a|-)", m_clean, re.I):
            return
        for tok in re.split(r"[;,]|\s/\s", m_clean):
            tok = tok.strip()
            if tok and not any(o["mpn"] == tok and o["nc"] == nc for o in relations):
                relations.append({"mpn": tok, "nc": nc, "tier": tier, "usage": 1.0})

    for p in parts:
        if p["sub"]:
            add_rel(p["sub"], p["nc"], "Tier-2")

    filtered_text = " ".join(
        s
        for s in re.split(r"(?<=[.;])\s+", f"{desc} {reason}")
        if not re.search(r"replace|suggest|alternative|instead", s, re.I)
    )
    for mm in MPN_RX.finditer(filtered_text):
        nc_hit, mpn_hit = mm.group(1), mm.group(2).rstrip(".,")
        p_match = next((p for p in parts if p["nc"] == nc_hit), None)
        if p_match and not p_match["sub"]:
            add_rel(mpn_hit, nc_hit, "Tier-1" if p_match["sup_pn"].strip() == mpn_hit else "Tier-2")

    if category == "EOL":
        for p in parts:
            if not any(o["nc"] == p["nc"] for o in relations):
                add_rel(p["sup_pn"], p["nc"], "Tier-1")

    flags: list[str] = []
    if not child_id:
        flags.append("Missing Child SICR Number")
    if not parts:
        flags.append("No 12NC in part table")
    if ltb_flag == "Y" and not ltb_due:
        flags.append("LTB mentioned, no due date")
    if child_id and db.get(SicrChild, child_id) is not None:
        flags.append("DUPLICATE")

    return {
        "filename": filename,
        "child_id": child_id,
        "parent_uid": parent_uid,
        "site": site,
        "supplier": supplier,
        "category": category,
        "description": desc,
        "reason": reason,
        "sicr_date": sicr_date,
        "ltb": ltb_flag,
        "ltb_due": ltb_due,
        "ltb_evidence": ltb_ev,
        "parts": parts,
        "eol_relations": relations,
        "flags": flags,
    }
