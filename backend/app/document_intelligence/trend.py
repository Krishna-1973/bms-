"""Summary of a trend log (time-stamped readings): the time range, the interval and per-column statistics, read from the
document's largest table. Descriptive only: trend data is shown as evidence and is never fed into the engines."""
from __future__ import annotations

import re
import statistics
from datetime import datetime

from .extract import Table

_TIME = re.compile(r"time|date|stamp|^ts$", re.I)
FORMATS = ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%d/%m/%Y %H:%M:%S",
           "%d/%m/%Y %H:%M", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M", "%Y-%m-%d", "%d/%m/%Y")
MAX_COLUMNS = 40


def _time(v: object) -> datetime | None:
    if isinstance(v, datetime):
        return v
    s = str(v or "").strip()[:25]
    for f in FORMATS:
        try:
            return datetime.strptime(s, f)
        except ValueError:
            continue
    return None


def _num(v: object) -> float | None:
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    try:
        return float(str(v).replace(",", "").strip())
    except ValueError:
        return None


def summarise(tables: list[Table]) -> dict | None:
    t = max(tables, key=lambda x: len(x.rows), default=None)
    if t is None or len(t.rows) < 3:
        return None
    header = [str(h or "").strip() for h in t.rows[0]]
    ti = next((i for i, h in enumerate(header) if _TIME.search(h)), None)
    if ti is None:
        return None
    body = t.rows[1:]
    times = [x for x in (_time(r[ti]) if ti < len(r) else None for r in body) if x is not None]
    if len(times) < 2:
        return None
    times.sort()
    gaps = [(b - a).total_seconds() for a, b in zip(times, times[1:], strict=False) if b > a]
    interval = statistics.median(gaps) if gaps else None
    cols = []
    for i, h in enumerate(header):
        if i == ti or not h:
            continue
        vals = [v for v in (_num(r[i]) if i < len(r) else None for r in body) if v is not None]
        if len(vals) < max(2, len(body) // 4):
            continue
        cols.append({"name": h[:80], "count": len(vals), "missing": len(body) - len(vals), "min": min(vals),
                     "max": max(vals), "mean": round(statistics.fmean(vals), 4)})
        if len(cols) >= MAX_COLUMNS:
            break
    return {"sheet": t.sheet, "rows": len(body), "start": times[0].isoformat(), "end": times[-1].isoformat(),
            "interval_s": interval, "time_column": header[ti][:80], "columns": cols}
