from __future__ import annotations

from difflib import SequenceMatcher
import re
from typing import Any

# Common English & Chinese corporate suffixes / boilerplate tokens stripped during supplier matching (2.7)
_PAREN_RX = re.compile(r"[\(（\[【][^\)）\]】]*[\)）\]】]")
_EN_SUFFIXES = (
    "corporation",
    "incorporated",
    "technologies",
    "technology",
    "electronics",
    "electronic",
    "semiconductor",
    "semiconductors",
    "components",
    "industrial",
    "industries",
    "international",
    "holdings",
    "company",
    "limited",
    "group",
    "china",
    "corp",
    "ltd",
    "inc",
    "llc",
    "gmbh",
    "pte",
    "co",
    "ag",
    "sa",
    "nv",
    "bv",
)
_ZH_SUFFIXES = (
    "股份有限公司",
    "有限责任公司",
    "有限公司",
    "电子科技",
    "科技有限公司",
    "科技",
    "电子",
    "集团",
    "公司",
    "中国",
    "苏州",
)
_NON_WORD_RX = re.compile(r"[^a-z0-9\u4e00-\u9fff]+")


def normalize_supplier_name(raw: str | None) -> str:
    """Normalize supplier name per v1.3 section 2.7."""
    if not raw:
        return ""
    s = str(raw).strip().lower()
    # Remove parenthetical content such as (Suzhou), (China), （苏州）
    s = _PAREN_RX.sub(" ", s)
    # Strip Chinese boilerplate suffixes
    for suf in _ZH_SUFFIXES:
        s = s.replace(suf, " ")
    # Replace punctuation with spaces
    s = _NON_WORD_RX.sub(" ", s)
    tokens = [t for t in s.split() if t and t not in _EN_SUFFIXES]
    if not tokens:
        # Fallback if removing suffixes emptied everything
        s2 = _NON_WORD_RX.sub("", _PAREN_RX.sub("", str(raw).strip().lower()))
        return s2
    return "".join(tokens)


def _tokenize(raw: str | None) -> set[str]:
    if not raw:
        return set()
    s = _PAREN_RX.sub(" ", str(raw).strip().lower())
    for suf in _ZH_SUFFIXES:
        s = s.replace(suf, " ")
    s = _NON_WORD_RX.sub(" ", s)
    return {t for t in s.split() if t and t not in _EN_SUFFIXES}


def supplier_similarity(a_raw: str, b_raw: str) -> float:
    """Compute combined token-overlap + edit-distance similarity in [0.0, 1.0]."""
    na = normalize_supplier_name(a_raw)
    nb = normalize_supplier_name(b_raw)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    seq_ratio = SequenceMatcher(None, na, nb).ratio()
    ta = _tokenize(a_raw)
    tb = _tokenize(b_raw)
    if ta and tb:
        tok_jaccard = len(ta & tb) / len(ta | tb)
        tok_overlap = len(ta & tb) / min(len(ta), len(tb))
        return round(max(seq_ratio, 0.5 * seq_ratio + 0.3 * tok_overlap + 0.2 * tok_jaccard), 4)
    return round(seq_ratio, 4)


def match_supplier(
    raw_vendor: str,
    canonical_suppliers: list[str],
    alias_map: dict[str, str],
    threshold: float = 0.85,
) -> dict[str, Any]:
    """Match an uploaded vendor name against confirmed aliases and 03_Open_SICR_List suppliers.

    Returns:
        status: "auto" | "suggested" | "unmatched"
        matched_supplier: canonical supplier string or ""
        score: float similarity score
        reason: "alias" | "exact" | "fuzzy" | "ambiguous" | "none"
        candidates: top candidate dicts [{supplier, score}]
    """
    raw_clean = (raw_vendor or "").strip()
    norm = normalize_supplier_name(raw_clean)
    if not norm:
        return {
            "status": "unmatched",
            "matched_supplier": "",
            "score": 0.0,
            "reason": "none",
            "candidates": [],
        }

    # 1. Exact hit against saved vendor alias table
    if norm in alias_map:
        return {
            "status": "auto",
            "matched_supplier": alias_map[norm],
            "score": 1.0,
            "reason": "alias",
            "candidates": [{"supplier": alias_map[norm], "score": 1.0}],
        }

    # 2. Exact match after normalization
    exact_hits = [s for s in canonical_suppliers if normalize_supplier_name(s) == norm]
    if len(exact_hits) == 1:
        return {
            "status": "auto",
            "matched_supplier": exact_hits[0],
            "score": 1.0,
            "reason": "exact",
            "candidates": [{"supplier": exact_hits[0], "score": 1.0}],
        }
    if len(exact_hits) > 1:
        return {
            "status": "unmatched",
            "matched_supplier": "",
            "score": 1.0,
            "reason": "ambiguous",
            "candidates": [{"supplier": s, "score": 1.0} for s in exact_hits[:5]],
        }

    # 3. Fuzzy similarity scoring: >= 0.85 and UNIQUE top match -> suggested
    scored = [
        {"supplier": s, "score": supplier_similarity(raw_clean, s)}
        for s in canonical_suppliers
    ]
    scored.sort(key=lambda x: (-x["score"], x["supplier"]))
    top = scored[:5]

    qualifying = [c for c in scored if c["score"] >= threshold]
    if len(qualifying) == 1 or (
        len(qualifying) > 1 and qualifying[0]["score"] - qualifying[1]["score"] >= 0.03
    ):
        return {
            "status": "suggested",
            "matched_supplier": qualifying[0]["supplier"],
            "score": qualifying[0]["score"],
            "reason": "fuzzy",
            "candidates": top,
        }

    return {
        "status": "unmatched",
        "matched_supplier": "",
        "score": top[0]["score"] if top else 0.0,
        "reason": "ambiguous" if len(qualifying) > 1 else "none",
        "candidates": top,
    }
