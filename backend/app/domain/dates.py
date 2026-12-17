from __future__ import annotations

import calendar
from datetime import date, timedelta
import re


def parse_iso_date(value: str | None) -> date | None:
    if not value:
        return None
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", str(value).strip())
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def iso_date(d: date | None) -> str | None:
    return d.strftime("%Y-%m-%d") if d else None


def edate(d: date, months: int) -> date:
    total = (d.year * 12 + (d.month - 1)) + months
    year = total // 12
    month = (total % 12) + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def end_of_month(d: date, offset_months: int = 0) -> date:
    total = (d.year * 12 + (d.month - 1)) + offset_months
    year = total // 12
    month = (total % 12) + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, last_day)


def add_days(d: date, days: int) -> date:
    return d + timedelta(days=days)


def diff_days(a: date, b: date) -> int:
    return (a - b).days


def normalize_search(text: str | None) -> str:
    if not text:
        return ""
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", str(text).lower())


def extract_12nc_list(text: str | None) -> list[str]:
    if not text:
        return []
    cleaned = re.sub(r"[-.\s]", "", str(text))
    # Prefer direct 12-digit extraction from original text first, fallback to stripped hyphens
    direct = re.findall(r"\d{12}", str(text))
    if direct:
        return list(dict.fromkeys(direct))
    return list(dict.fromkeys(re.findall(r"\d{12}", cleaned)))


def extract_primary_12nc(text: str | None) -> str | None:
    found = extract_12nc_list(text)
    return found[0] if found else None
