from __future__ import annotations

import csv
from datetime import date, datetime, time, timedelta
import io
import re
from typing import Any

import openpyxl

EXCEL_ERRORS = {"#REF!", "#N/A", "#VALUE!", "#NAME?", "#DIV/0!", "#NUM!", "#NULL!"}
MONTH_MAP = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


def clean_str(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, time) and not isinstance(val, datetime):
        return ""
    if isinstance(val, float) and val.is_integer():
        s = str(int(val))
    else:
        s = str(val)
    s = s.replace("\u00a0", " ").strip()
    if s.upper() in EXCEL_ERRORS:
        return ""
    return s


def clean_optional(val: Any) -> str | None:
    s = clean_str(val)
    if not s or s.upper() in {"NA", "N/A", "NONE", "-"}:
        return None
    return s


def clean_raw_optional(val: Any) -> str | None:
    s = clean_str(val)
    return s if s else None


def clean_date(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, time) and not isinstance(val, datetime):
        return None
    if isinstance(val, datetime):
        d = val.date()
        return d.strftime("%Y-%m-%d") if d.year >= 2000 else None
    if isinstance(val, date):
        return val.strftime("%Y-%m-%d") if val.year >= 2000 else None
    if isinstance(val, (int, float)):
        # Excel date serial number (2000-01-01 is 36526)
        if 36526 <= val <= 80000:
            d = date(1899, 12, 30) + timedelta(days=int(round(val)))
            return d.strftime("%Y-%m-%d") if d.year >= 2000 else None
        return None

    s = clean_str(val)
    if not s or s.upper() in {"NA", "N/A", "TBD", "NO IMPACT"}:
        return None

    # Numeric string serial
    if re.fullmatch(r"\d{5}(\.\d+)?", s):
        num = float(s)
        if 36526 <= num <= 80000:
            d = date(1899, 12, 30) + timedelta(days=int(round(num)))
            return d.strftime("%Y-%m-%d")

    # YYYY-MM-DD or YYYY/MM/DD or YYYY.MM.DD
    m = re.search(r"(20\d{2})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
            return d.strftime("%Y-%m-%d")
        except ValueError:
            pass

    # DD-Mon-YYYY or DD Mon YY
    m = re.search(r"(\d{1,2})[-\s/.]([A-Za-z]{3})[a-z]*[-\s/.,]+(\d{2,4})", s)
    if m and m.group(2).lower() in MONTH_MAP:
        y = int("20" + m.group(3)) if len(m.group(3)) == 2 else int(m.group(3))
        if y >= 2000:
            try:
                return date(y, MONTH_MAP[m.group(2).lower()], int(m.group(1))).strftime("%Y-%m-%d")
            except ValueError:
                pass

    # Mon DD, YYYY
    m = re.search(r"([A-Za-z]{3})[a-z]*\.?\s+(\d{1,2}),?\s+(20\d{2})", s)
    if m and m.group(1).lower() in MONTH_MAP:
        try:
            return date(int(m.group(3)), MONTH_MAP[m.group(1).lower()], int(m.group(2))).strftime("%Y-%m-%d")
        except ValueError:
            pass

    return None


def clean_float(val: Any) -> float | None:
    if val is None or val == "":
        return None
    if isinstance(val, bool):
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = clean_str(val)
    if not s or s.upper() in {"NA", "N/A", "TBD", "-"}:
        return None
    m = re.search(r"-?\d+(?:,\d{3})*(?:\.\d+)?", s)
    if not m:
        return None
    num = float(m.group(0).replace(",", ""))
    if re.search(r"year", s, re.IGNORECASE):
        num /= 12.0
    return num


def clean_yn(val: Any) -> str | None:
    s = clean_str(val).upper()
    if s in {"Y", "YES", "TRUE"}:
        return "Y"
    if s in {"N", "NO", "FALSE"}:
        return "N"
    return None


def read_tabular_bytes(
    filename: str,
    content: bytes,
    header_regex: str,
) -> tuple[list[str], list[list[Any]]]:
    rx = re.compile(header_regex, re.IGNORECASE)
    rows: list[list[Any]] = []
    if filename.lower().endswith(".xlsx"):
        wb = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        try:
            for name in wb.sheetnames:
                ws = wb[name]
                candidate = [list(r) for r in ws.iter_rows(values_only=True)]
                if any(any(rx.search(clean_str(c)) for c in r) for r in candidate[:15]):
                    rows = candidate
                    break
            if not rows and wb.sheetnames:
                ws = wb[wb.sheetnames[0]]
                rows = [list(r) for r in ws.iter_rows(values_only=True)]
        finally:
            wb.close()
    else:
        text = None
        for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
            try:
                text = content.decode(enc)
                break
            except UnicodeDecodeError:
                continue
        if text is None:
            raise ValueError("Unable to decode CSV/text file")
        # Sniff delimiter safely
        sample = text[:4096]
        delim = "\t" if "\t" in sample and "," not in sample else (";" if sample.count(";") > sample.count(",") else ",")
        reader = csv.reader(io.StringIO(text), delimiter=delim)
        rows = [r for r in reader if any(clean_str(c) for c in r)]

    header_idx = -1
    for i, r in enumerate(rows[:20]):
        if any(rx.search(clean_str(c)) for c in r):
            header_idx = i
            break
    if header_idx < 0:
        raise ValueError(f"Header row matching /{header_regex}/ not found in {filename}")

    headers = [clean_str(c).lower() for c in rows[header_idx]]
    body = [r for r in rows[header_idx + 1 :] if any(clean_str(c) for c in r)]
    return headers, body


def find_col(headers: list[str], pattern: str) -> int:
    rx = re.compile(pattern, re.IGNORECASE)
    for i, h in enumerate(headers):
        if rx.search(h):
            return i
    return -1
