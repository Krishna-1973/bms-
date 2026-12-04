"""JavaScript-compatible primitives used by the ported engines.

The engines were ported from browser JavaScript. Regex flavour, number parsing, rounding and
locale formatting all differ between JS and Python, so these helpers reproduce the JS behaviour
the original app relied on.
"""
from __future__ import annotations

import math
import re
from collections.abc import Iterable
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from typing import Any

NAN = float("nan")
INF = float("inf")

# ---------------------------------------------------------------- regex

_WS = r"\t\n\x0b\f\r \u00a0\u1680\u2000-\u200a\u2028\u2029\u202f\u205f\u3000\ufeff"
_DOT = r"[^\n\r\u2028\u2029]"


def _translate(src: str, multiline: bool) -> str:
    out: list[str] = []
    i, n, in_class = 0, len(src), False
    while i < n:
        c = src[i]
        if c == "\\" and i + 1 < n:
            c2 = src[i + 1]
            if c2 == "s":
                out.append(_WS if in_class else f"[{_WS}]")
            elif c2 == "S":
                if in_class:
                    raise ValueError(r"\S inside a character class is not supported")
                out.append(f"[^{_WS}]")
            else:
                out.append(c + c2)
            i += 2
            continue
        if in_class:
            if c == "]":
                in_class = False
            out.append(c)
        elif c == "[":
            in_class = True
            out.append(c)
            if i + 1 < n and src[i + 1] == "^":
                out.append("^")
                i += 1
            if i + 1 < n and src[i + 1] == "]":
                out.append(r"\]")
                i += 1
        elif c == ".":
            out.append(_DOT)
        elif c == "$" and not multiline:
            out.append(r"\Z")
        else:
            out.append(c)
        i += 1
    return "".join(out)


@lru_cache(maxsize=2048)
def rx(pattern: str, flags: str = "i") -> re.Pattern:
    """Compile a JavaScript regex source with JS semantics (ASCII \\w \\b \\d, Unicode \\s)."""
    f = re.ASCII
    if "i" in flags:
        f |= re.IGNORECASE
    if "m" in flags:
        f |= re.MULTILINE
    return re.compile(_translate(pattern, "m" in flags), f)


def test(pattern: str, s: Any, flags: str = "i") -> bool:
    return rx(pattern, flags).search("" if s is None else str(s)) is not None


def search(pattern: str, s: Any, flags: str = "i") -> re.Match | None:
    return rx(pattern, flags).search("" if s is None else str(s))


def count(pattern: str, s: str, flags: str = "i") -> int:
    return sum(1 for _ in rx(pattern, flags).finditer(s or ""))


def grp(m: re.Match | None, i: int) -> str | None:
    """JS match[i]: None when the group did not take part."""
    if m is None:
        return None
    try:
        return m.group(i)
    except IndexError:
        return None


# ---------------------------------------------------------------- numbers

_LEAD = re.compile(r"^[+-]?(\d+\.?\d*|\.\d+)")


def num(v: Any) -> float:
    """JS: parseFloat(String(v).replace(/[^\\d.\\-]/g,'')); null/undefined -> NaN."""
    if v is None:
        return NAN
    if isinstance(v, bool):
        v = "true" if v else "false"
    if isinstance(v, (int, float)):
        if isinstance(v, float) and not math.isfinite(v):
            return NAN
        v = jsstr(v)
    s = re.sub(r"[^\d.\-]", "", str(v))
    m = _LEAD.match(s)
    return float(m.group(0)) if m else NAN


def isfin(x: Any) -> bool:
    return isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x)


def isnan(x: Any) -> bool:
    return isinstance(x, float) and math.isnan(x)


def truthy(x: Any) -> bool:
    """JS truthiness."""
    if x is None:
        return False
    if isinstance(x, float) and math.isnan(x):
        return False
    return bool(x)


def or_(x: Any, d: Any) -> Any:
    """JS `x || d`."""
    return x if truthy(x) else d


def jsround(x: float) -> float:
    if not isfin(x):
        return x
    return float(math.floor(x + 0.5))


def jmax(*vals: float) -> float:
    if not vals:
        return -INF
    if any(isnan(v) for v in vals):
        return NAN
    return max(vals)


def jmin(*vals: float) -> float:
    if not vals:
        return INF
    if any(isnan(v) for v in vals):
        return NAN
    return min(vals)


def clamp(v: float, a: float = 0, b: float = 100) -> float:
    return jmax(a, jmin(b, v))


def div(a: float, b: float) -> float:
    """JS division (x/0 -> ±Infinity, 0/0 -> NaN)."""
    try:
        return a / b
    except ZeroDivisionError:
        if a == 0 or isnan(a):
            return NAN
        return INF if (a > 0) == (math.copysign(1, b) > 0) else -INF


def jsstr(v: Any) -> str:
    """JS String(v) for the value types the app interpolates."""
    if v is None:
        return "null"
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, float):
        if math.isnan(v):
            return "NaN"
        if math.isinf(v):
            return "Infinity" if v > 0 else "-Infinity"
        if v.is_integer() and abs(v) < 1e21:
            return str(int(v))
        return repr(v)
    return str(v)


def safe_sum(vals: Iterable[float]) -> float:
    t = 0.0
    for v in vals:
        t += v
    return t


def jsum(vals: Iterable[Any]) -> Any:
    """arr.reduce((a, x) => a + x, 0). Python's sum() compensates float rounding since 3.12; JS does not, and the
    last-bit difference changes sort order on ties."""
    t: Any = 0
    for v in vals:
        t += v
    return t


# ---------------------------------------------------------------- locale formatting


def _group(int_digits: str, loc: str) -> str:
    if loc == "en-IN" and len(int_digits) > 3:
        head, tail = int_digits[:-3], int_digits[-3:]
        parts = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        if head:
            parts.insert(0, head)
        return ",".join(parts + [tail])
    parts = []
    while len(int_digits) > 3:
        parts.insert(0, int_digits[-3:])
        int_digits = int_digits[:-3]
    parts.insert(0, int_digits)
    return ",".join(parts)


def fmt_number(n: Any, d: int = 0, loc: str = "en-GB") -> str:
    """JS n.toLocaleString(loc,{minimumFractionDigits:d,maximumFractionDigits:d}); '—' when not finite."""
    if not isfin(n):
        return "—"
    q = Decimal(n).quantize(Decimal(1).scaleb(-d), rounding=ROUND_HALF_UP)
    neg = q < 0 or (q == 0 and math.copysign(1, n) < 0)
    s = format(abs(q), "f")
    ip, _, fp = s.partition(".")
    out = _group(ip, loc) + ("." + fp if d > 0 else "")
    return ("-" if neg else "") + out


_MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
           "November", "December"]


class Fmt:
    """Formatting bound to a currency symbol and locale, as the CUR / LOC globals were in the app."""

    def __init__(self, currency: str = "£|en-GB"):
        cur, _, loc = (currency or "£|en-GB").partition("|")
        self.cur = cur or "£"
        self.loc = loc or "en-GB"

    def fmt(self, n: Any, d: int = 0) -> str:
        return fmt_number(n, d, self.loc)

    def money(self, n: Any) -> str:
        return self.cur + self.fmt(jsround(n)) if isfin(n) else "—"

    def short(self, n: Any) -> str:
        if not isfin(n):
            return "—"
        a = abs(n)
        if self.loc == "en-IN":
            if a >= 1e7:
                return self.cur + self.fmt(n / 1e7, 2) + " Cr"
            if a >= 1e5:
                return self.cur + self.fmt(n / 1e5, 1) + " L"
        else:
            if a >= 1e6:
                return self.cur + self.fmt(n / 1e6, 2) + "M"
            if a >= 1e3:
                return self.cur + self.fmt(n / 1e3, 0) + "k"
        return self.money(n)

    def short_n(self, n: Any) -> str:
        if not isfin(n):
            return "—"
        a = abs(n)
        if self.loc == "en-IN":
            if a >= 1e7:
                return self.fmt(n / 1e7, 1) + "Cr"
            if a >= 1e5:
                return self.fmt(n / 1e5, 0) + "L"
        if a >= 1e6:
            return self.fmt(n / 1e6, 1) + "M"
        if a >= 1e3:
            return self.fmt(n / 1e3, 0) + "k"
        return self.fmt(n)

    def pct(self, n: Any) -> str:
        return self.fmt(n * 100) + "%" if isfin(n) else "—"

    def date_long(self, ts: datetime) -> str:
        if self.loc == "en-US":
            return f"{_MONTHS[ts.month - 1]} {ts.day}, {ts.year}"
        return f"{ts.day} {_MONTHS[ts.month - 1]} {ts.year}"

    def date_short(self, ts: datetime) -> str:
        m = _MONTHS[ts.month - 1][:3]
        if self.loc == "en-US":
            return f"{m} {ts.day}, {ts.year}"
        return f"{ts.day} {m} {ts.year}"

    def datetime_full(self, ts: datetime) -> str:
        h12 = ts.hour % 12 or 12
        ampm = "AM" if ts.hour < 12 else "PM"
        if self.loc == "en-US":
            return f"{ts.month}/{ts.day}/{ts.year}, {h12}:{ts.minute:02d}:{ts.second:02d} {ampm}"
        if self.loc == "en-IN":
            return f"{ts.day}/{ts.month}/{ts.year}, {h12}:{ts.minute:02d}:{ts.second:02d} {ampm.lower()}"
        if self.loc == "en-AU":
            return f"{ts.day:02d}/{ts.month:02d}/{ts.year}, {h12}:{ts.minute:02d}:{ts.second:02d} {ampm.lower()}"
        return f"{ts.day:02d}/{ts.month:02d}/{ts.year}, {ts.hour:02d}:{ts.minute:02d}:{ts.second:02d}"

    def time_hm(self, ts: datetime) -> str:
        if self.loc in ("en-US", "en-IN", "en-AU"):
            h12 = ts.hour % 12 or 12
            ampm = "AM" if ts.hour < 12 else "PM"
            return f"{h12:02d}:{ts.minute:02d} {ampm.lower() if self.loc != 'en-US' else ampm}"
        return f"{ts.hour:02d}:{ts.minute:02d}"


# ---------------------------------------------------------------- JSON with non-finite numbers

def encode_nonfinite(o: Any) -> Any:
    """Make a structure JSON(B)-safe while keeping NaN / Infinity recoverable."""
    if isinstance(o, float):
        if math.isnan(o):
            return "NaN"
        if math.isinf(o):
            return "Infinity" if o > 0 else "-Infinity"
        return o
    if isinstance(o, dict):
        return {str(k): encode_nonfinite(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [encode_nonfinite(v) for v in o]
    if isinstance(o, (set, frozenset)):
        return [encode_nonfinite(v) for v in o]
    if isinstance(o, datetime):
        return o.isoformat()
    return o


_NONFINITE = {"NaN": NAN, "Infinity": INF, "-Infinity": -INF}


def decode_nonfinite(o: Any) -> Any:
    if isinstance(o, str):
        return _NONFINITE.get(o, o)
    if isinstance(o, dict):
        return {k: decode_nonfinite(v) for k, v in o.items()}
    if isinstance(o, list):
        return [decode_nonfinite(v) for v in o]
    return o


def nonfinite_to_none(o: Any) -> Any:
    """JSON.stringify semantics for API responses: NaN / Infinity become null."""
    if isinstance(o, float) and not math.isfinite(o):
        return None
    if isinstance(o, dict):
        return {str(k): nonfinite_to_none(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, set, frozenset)):
        return [nonfinite_to_none(v) for v in o]
    if isinstance(o, datetime):
        return o.isoformat()
    return o
