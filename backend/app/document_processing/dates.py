"""Date detection in bill text (port of findDates / monthKey)."""
from __future__ import annotations

from datetime import datetime, timedelta

from ..engines.jsutil import rx

MONS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]

_DATE_RE = (
    r"(\d{1,2})[\/\-.](\d{1,2})[\/\-.](\d{4}|\d{2})(?!\d)"
    r"|(\d{1,2})(?:st|nd|rd|th)?[\s\-.\/]*(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?[\s\-,.\/']*(\d{4}|\d{2})(?!\d)"
    r"|(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?[\s\-,.\/']*(\d{1,2})?(?:st|nd|rd|th)?[\s,\-]*(\d{4}|'?\d{2})(?!\d)"
    r"|(20\d\d)[\-\/.](\d{1,2})(?:[\-\/.](\d{1,2}))?(?!\d)"
)


def js_date(y: int, month_index: int, day: int) -> datetime | None:
    """JS new Date(y, m, d) with month/day overflow rolling into the next month or year."""
    if 0 <= y < 100:
        y += 1900
    y += month_index // 12
    month_index %= 12
    try:
        return datetime(y, month_index + 1, 1) + timedelta(days=day - 1)
    except (ValueError, OverflowError):
        return None


def ym(d: datetime) -> str:
    return f"{d.year}-{d.month:02d}"


def midpoint(a: datetime, b: datetime) -> datetime:
    return a + (b - a) / 2


def find_dates(s: str) -> list[datetime]:
    out: list[datetime] = []

    def Y(y: str) -> int:
        v = int(y)
        return 2000 + v if v < 100 else v

    for m in rx(_DATE_RE, "i").finditer(s or ""):
        d = None
        g = m.group
        if g(1):
            a, b = int(g(1)), int(g(2))
            d = js_date(Y(g(3)), b - 1, a) if b <= 12 else js_date(Y(g(3)), a - 1, b) if a <= 12 else None
        elif g(5):
            d = js_date(Y(g(6)), MONS.index(g(5).lower()), int(g(4)))
        elif g(7):
            d = js_date(Y(g(9).replace("'", "")), MONS.index(g(7).lower()), int(g(8)) if g(8) else 15)
        elif g(10) and 1 <= int(g(11)) <= 12:
            d = js_date(int(g(10)), int(g(11)) - 1, int(g(12)) if g(12) else 15)
        if d and 1990 < d.year < 2100:
            out.append(d)
    return out


def month_key(s) -> str:
    text = str(s or "")
    d = find_dates(text)
    return ym(d[0]) if d else text.strip()
