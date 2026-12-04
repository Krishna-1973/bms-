"""Server-side SVG charts for the reports (they render the same in the browser and in WeasyPrint). Every chart takes
numbers already calculated by the engines; nothing is computed here except the drawing."""
from __future__ import annotations

import math
from collections.abc import Callable, Sequence

from markupsafe import Markup, escape

from ..engines.jsutil import isfin

C = {"line": "#DCDFE8", "muted": "#5B5F75", "ink": "#1B1E2E", "blue": "#2444D0", "good": "#1F8A5B", "warn": "#C77700",
     "crit": "#B4373A", "accent": "#722AD4", "na": "#9AA0B4", "info": "#2B7BB9"}
STATUS_COLOR = {"VERIFIED": C["good"], "MAPPED_UNVERIFIED": C["info"], "INFERRED": C["accent"], "MISSING": C["crit"],
                "CONFLICTING": C["warn"], "NOT_APPLICABLE": C["na"]}
CATEGORY_COLOR = {"Critical": C["crit"], "High": "#D9534F", "Medium": C["warn"], "Low": C["info"], "Informational": C["na"]}


def _n(x: float) -> str:
    return f"{x:.1f}".rstrip("0").rstrip(".")


def _fs(size: float, fill: str | None = None, weight: int | None = None) -> str:
    """Inline text style: the stylesheets set a default `svg text` font size, which beats presentation attributes."""
    s = f"font-size:{_n(size)}px"
    if weight:
        s += f";font-weight:{weight}"
    if fill:
        s += f";fill:{fill}"
    return f'style="{s}"'


def score_color(s: float) -> str:
    return C["good"] if s >= 75 else C["warn"] if s >= 55 else C["crit"]


def gauge(score: float, label: str, size: int = 120) -> Markup:
    """Donut gauge 0-100."""
    s = max(0.0, min(100.0, float(score) if isfin(score) else 0.0))
    r, cx = size * 0.38, size / 2
    circ = 2 * math.pi * r
    col = score_color(s)
    return Markup(
        f'<svg viewBox="0 0 {size} {size}" width="{size}" height="{size}" role="img" aria-label="{escape(label)} {s:.0f} of 100">'
        f'<circle cx="{_n(cx)}" cy="{_n(cx)}" r="{_n(r)}" fill="none" stroke="{C["line"]}" stroke-width="{_n(size * .1)}"/>'
        f'<circle cx="{_n(cx)}" cy="{_n(cx)}" r="{_n(r)}" fill="none" stroke="{col}" stroke-width="{_n(size * .1)}" '
        f'stroke-dasharray="{_n(circ * s / 100)} {_n(circ)}" transform="rotate(-90 {_n(cx)} {_n(cx)})" stroke-linecap="round"/>'
        f'<text x="{_n(cx)}" y="{_n(cx + size * .07)}" text-anchor="middle" {_fs(size * .24, col, 700)}>{s:.0f}</text>'
        f'<text x="{_n(cx)}" y="{_n(cx + size * .25)}" text-anchor="middle" {_fs(size * .09, C["muted"])}>'
        f'{escape(label)}</text></svg>')


def hbars(rows: Sequence[tuple[str, float, str | None]], fmt: Callable[[float], str], width: int = 720,
          label_w: int = 270, aria: str = "Bar chart", max_v: float | None = None) -> Markup:
    """Horizontal bars: rows of (label, value, colour or None)."""
    rows = [(lab, v if isfin(v) else 0.0, col) for lab, v, col in rows]
    if not rows:
        return Markup('<p class="meta">No data to chart.</p>')
    bh, gap = 18, 8
    h = len(rows) * (bh + gap) + 6
    top = max_v or max((v for _, v, _ in rows), default=0) or 1
    w = width - label_w - 80
    g = [f'<svg class="rchart" viewBox="0 0 {width} {h}" width="100%" role="img" aria-label="{escape(aria)}">']
    for i, (lab, v, col) in enumerate(rows):
        y = 3 + i * (bh + gap)
        bw = max(1.0, w * max(v, 0) / top)
        g.append(f'<text x="{label_w - 8}" y="{_n(y + bh * .72)}" text-anchor="end" {_fs(12, C["ink"])}>'
                 f'{escape(lab[:42])}</text>'
                 f'<rect x="{label_w}" y="{y}" width="{_n(bw)}" height="{bh}" rx="3" fill="{col or C["blue"]}"/>'
                 f'<text x="{_n(label_w + bw + 6)}" y="{_n(y + bh * .72)}" {_fs(11.5, C["muted"], 600)}>'
                 f'{escape(fmt(v))}</text>')
    g.append("</svg>")
    return Markup("".join(g))


def stacked(counts: dict[str, int], colors: dict[str, str], labels: dict[str, str] | None = None,
            aria: str = "Distribution") -> Markup:
    """One full-width bar split by share, with a wrapping legend (HTML, so it never overflows or stretches)."""
    total = sum(v for v in counts.values() if v) or 0
    if not total:
        return Markup('<p class="meta">Nothing to show.</p>')
    labels = labels or {}
    parts = [(labels.get(k, k), v, colors.get(k, C["na"])) for k, v in counts.items() if v]
    bar = "".join(f'<span style="width:{v * 100 / total:.3f}%;background:{col}" title="{escape(lab)}: {v}"></span>'
                  for lab, v, col in parts)
    legend = "".join(f'<span><i style="background:{col}"></i>{escape(lab)} <b>{v}</b></span>' for lab, v, col in parts)
    return Markup(f'<div class="hstack" role="img" aria-label="{escape(aria)}"><div class="hstack-bar">{bar}</div>'
                  f'<div class="legend">{legend}</div></div>')


def monthly(labels: Sequence[str], values: Sequence[float | None], fmt: Callable[[float], str], unit: str,
            missing: Sequence[str] = (), width: int = 720, height: int = 210) -> Markup:
    """Monthly bars. A None value is a month without data and is drawn as a hatched gap, never as zero."""
    if not labels:
        return Markup('<p class="meta">No monthly data.</p>')
    L, Rr, T, B = 58, 8, 12, 26
    w, h = width - L - Rr, height - T - B
    vals = [v for v in values if v is not None and isfin(v)]
    top = max(vals) if vals else 1
    p = 10 ** math.floor(math.log10(top)) if top > 0 else 1
    top = math.ceil(top / p) * p if top > 0 else 1
    bw = w / len(labels)
    g = [f'<svg class="rchart" viewBox="0 0 {width} {height}" width="100%" role="img" aria-label="Monthly {escape(unit)}">',
         '<defs><pattern id="hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
         f'<line x1="0" y1="0" x2="0" y2="6" stroke="{C["na"]}" stroke-width="2"/></pattern></defs>']
    for i in range(5):
        v = top * i / 4
        y = T + h - h * i / 4
        g.append(f'<line x1="{L}" x2="{width - Rr}" y1="{_n(y)}" y2="{_n(y)}" stroke="{C["line"]}"/>'
                 f'<text x="{L - 6}" y="{_n(y + 4)}" text-anchor="end" {_fs(11, C["muted"])}>{escape(fmt(v))}</text>')
    step = max(1, math.ceil(len(labels) / 12))
    for i, (lab, v) in enumerate(zip(labels, values, strict=False)):
        x = L + i * bw + bw * .15
        if v is None or not isfin(v):
            g.append(f'<rect x="{_n(x)}" y="{T}" width="{_n(bw * .7)}" height="{h}" fill="url(#hatch)" opacity=".5">'
                     f'<title>{escape(lab)}: no data</title></rect>')
        else:
            bh = h * max(v, 0) / top
            g.append(f'<rect x="{_n(x)}" y="{_n(T + h - bh)}" width="{_n(bw * .7)}" height="{_n(max(bh, .5))}" rx="2" '
                     f'fill="{C["blue"]}"><title>{escape(lab)}: {escape(fmt(v))} {escape(unit)}</title></rect>')
        if i % step == 0:
            g.append(f'<text x="{_n(x + bw * .35)}" y="{height - 8}" text-anchor="middle" {_fs(11, C["muted"])}>'
                     f'{escape(str(lab)[:8])}</text>')
    g.append("</svg>")
    if missing:
        g.append(f'<p class="meta rchart-note" style="color:{C["crit"]}">Missing months (no bill, not zero): '
                 f'{escape(", ".join(missing[:8]))}{"…" if len(missing) > 8 else ""}</p>')
    return Markup("".join(g))


def compare(items: Sequence[tuple[str, float | None, str]], fmt: Callable[[float], str], unit: str,
            width: int = 420) -> Markup:
    """Vertical comparison bars (e.g. EUI today / benchmark / after measures). None is drawn as an empty
    dashed slot marked 'Not available', never as zero."""
    height, T, B = 200, 22, 30
    h = height - T - B
    vals = [v for _, v, _ in items if v is not None and isfin(v)]
    top = (max(vals) * 1.1) if vals else 1
    bw = width / max(len(items), 1)
    g = [f'<svg class="rchart rchart-sm" viewBox="0 0 {width} {height}" width="100%" role="img" '
         f'aria-label="Comparison in {escape(unit)}">',
         f'<line x1="0" x2="{width}" y1="{T + h}" y2="{T + h}" stroke="{C["line"]}"/>']
    for i, (lab, v, col) in enumerate(items):
        x, cw, mid = i * bw + bw * .2, bw * .6, i * bw + bw / 2
        if v is None or not isfin(v):
            g.append(f'<rect x="{_n(x)}" y="{T + h * .35:.1f}" width="{_n(cw)}" height="{h * .65:.1f}" rx="4" fill="none" '
                     f'stroke="{C["na"]}" stroke-dasharray="4 3"/>'
                     f'<text x="{_n(mid)}" y="{T + h * .7:.1f}" text-anchor="middle" {_fs(11, C["muted"])}>Not available</text>')
        else:
            bh = h * max(v, 0) / top
            g.append(f'<rect x="{_n(x)}" y="{_n(T + h - bh)}" width="{_n(cw)}" height="{_n(max(bh, .5))}" rx="4" fill="{col}"/>'
                     f'<text x="{_n(mid)}" y="{_n(T + h - bh - 6)}" text-anchor="middle" {_fs(13, C["ink"], 700)}>'
                     f'{escape(fmt(v))}</text>')
        g.append(f'<text x="{_n(mid)}" y="{height - 9}" text-anchor="middle" {_fs(12, C["ink"], 600)}>{escape(lab)}</text>')
    g.append("</svg>")
    return Markup(f'<div class="rchart-box">{"".join(g)}<p class="meta rchart-note">{escape(unit)}</p></div>')


def timeline(phases: Sequence[dict]) -> Markup:
    """Roadmap: one lane per phase, in order (durations are indicative sequence, not dates). HTML rather than SVG so
    long phase names wrap instead of being clipped."""
    if not phases:
        return Markup('<p class="meta">No roadmap phases.</p>')
    n = len(phases)
    seg = 100 / n
    cols = [C["crit"], C["warn"], C["blue"], C["accent"], C["good"], C["info"]]
    rows = []
    for i, p in enumerate(phases):
        left = seg * i
        width = min(seg * 1.6, 100 - left) if i < n - 1 else seg
        rows.append(f'<div class="rmap-r"><div class="rmap-l">{escape(str(p.get("label", "")))}</div>'
                    f'<div class="rmap-t"><span style="left:{left:.2f}%;width:{width:.2f}%;background:{cols[i % len(cols)]}">'
                    f'{escape(str(p.get("note", "")))}</span></div></div>')
    return Markup(f'<div class="rmap" role="img" aria-label="Implementation roadmap">{"".join(rows)}</div>'
                  '<p class="meta rchart-note">Sequence of phases, not dates; overlapping bars show phases that can start '
                  'before the previous one ends.</p>')
