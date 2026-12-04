"""Executive report and detailed gap analysis, rendered on the server from a stored analysis result.

The view model below carries the calculations renderOne / renderGap / qaBlock did in the browser; the Jinja2 templates
carry the markup. The same HTML is used three ways: as a fragment the frontend inserts, as a standalone download,
and as the WeasyPrint source for the PDF.
"""
from __future__ import annotations

import base64
import math
import re
from dataclasses import dataclass
from datetime import datetime
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Any, Literal

from jinja2 import Environment, FileSystemLoader, select_autoescape
from markupsafe import Markup, escape

from ..core.config import get_settings
from ..engines import evidence_status as ev
from ..engines import reference as ref
from ..engines.jsutil import Fmt, div, isfin, jsround, jsstr, jsum, test
from ..services.evidence import DOMAIN_DISCIPLINE
from ..services.quantification import NOT_QUANTIFIED, TARIFF_NEEDED
from . import charts, pdf_chromium


class MaskedFmt(Fmt):
    """Fmt for a run with no real tariff: an amount of money is never shown, only TARIFF NEEDED."""

    def money(self, n: Any) -> str:
        return TARIFF_NEEDED

    def short(self, n: Any) -> str:
        return TARIFF_NEEDED

    def short_n(self, n: Any) -> str:
        return TARIFF_NEEDED

HERE = Path(__file__).resolve().parent
STATIC = HERE / "static"

Kind = Literal["exec", "gap", "overview"]
TITLES = {"exec": "Executive report", "gap": "Detailed gap analysis", "overview": "Management overview"}
PAGE_ZOOM = {"exec": 0.7, "gap": 0.7, "overview": 0.7}
# Chromium lays the screen layout out at (A4 content width / scale) CSS pixels; the detailed gap analysis raises its
# small print to 12.5 px (pdf-gap.css) so nothing prints below 7 pt at this scale
PDF_SCALE = {"exec": 0.76, "gap": 0.75, "overview": 0.72}

BRAND_COLORS = {"line": "#DCDFE8", "muted": "#5B5F75", "blue": "#2444D0", "crit": "#B4373A", "accent": "#722AD4"}


class ReportUnavailable(RuntimeError):
    """PDF rendering is not possible in this environment (neither Chromium nor WeasyPrint can run)."""


class _Extra(dict):
    """Report context beyond the engine result (evidence basis, gap register, demo flag, version); missing keys are
    None so the templates render the same without it."""

    def __getattr__(self, k: str) -> Any:
        return self.get(k)


# ---------------------------------------------------------------- small helpers (as in the app)

def sev_color(s: float) -> str:
    return "var(--good)" if s >= 75 else "var(--warn)" if s >= 55 else "var(--crit)"


def sev_chip(s: float) -> str:
    return "ok" if s >= 75 else "warn" if s >= 55 else "crit"


def prio_chip(p: str) -> str:
    return "crit" if p == "High" else "warn" if p == "Medium" else "ok"


def st_chip(s: str) -> str:
    return {"active": "ok", "unverified": "ok", "ready": "info", "partial": "warn", "blocked": "crit", "na": "na",
            "out": "na"}.get(s, "")


def star_txt(v: Any) -> str:
    return f"{v:.1f}★" if isfin(v) else "—"


def star_row(v: Any) -> Markup:
    h = ""
    for k in range(1, 7):
        cls = "on" if isfin(v) and v >= k else "half" if isfin(v) and v >= k - 0.5 else ""
        h += f'<i class="{cls}">★</i>'
    return Markup(f'<span class="xstars" aria-label="{jsstr(v) if isfin(v) else 0} stars">{h}</span>')


def chip(cls: str, text: str) -> Markup:
    return Markup('<span class="chip {}">{}</span>').format(cls, text)


def nice_top(v: float) -> float:
    if not (v > 0):
        return 1
    p = 10 ** math.floor(math.log10(v))
    m = v / p
    return (1 if m <= 1 else 2 if m <= 2 else 2.5 if m <= 2.5 else 5 if m <= 5 else 10) * p


def _n(x: float) -> str:
    return f"{x:.2f}".rstrip("0").rstrip(".")


def _ts(v: Any) -> datetime:
    return datetime.fromisoformat(v) if isinstance(v, str) else v


def safe_filename(R: dict, kind: Kind, ext: str) -> str:
    name = f"{TITLES[kind]} - {R['S']['name']} - {_ts(R['ts']).date().isoformat()}"
    return re.sub(r'[\\/:*?"<>|]+', "-", name) + "." + ext


@lru_cache
def _data_uri(fname: str) -> str:
    return "data:image/png;base64," + base64.b64encode((STATIC / fname).read_bytes()).decode()


@lru_cache
def stylesheet(kind: str = "") -> str:
    files = ("base.css", "report.css", "sections.css") + (("gap.css",) if kind == "gap" else ())
    return "\n".join((STATIC / f).read_text(encoding="utf-8") for f in files)


@lru_cache
def pdf_stylesheet(kind: str = "") -> str:
    files = ("fonts.css", "pdf.css") + (("pdf-gap.css",) if kind == "gap" else ())
    return "\n".join((STATIC / f).read_text(encoding="utf-8") for f in files)


# ---------------------------------------------------------------- view model

class View:
    def __init__(self, R: dict, asset_base: str | None, extra: dict | None = None):
        self.R = R
        self.x = _Extra(extra or {})
        q = self.x.quant
        # no real tariff: every amount of money in the report reads TARIFF NEEDED rather than a figure built on the
        # engine's built-in rate (D13, docs/VALIDATION.md). kWh and carbon figures are untouched.
        self.f = (MaskedFmt if q is not None and q.get("quantified") and not q.get("priced", True) else Fmt)(
            R.get("currency") or "£|en-GB")
        self.cur = self.f.cur
        self.F = R["F"]
        self.A = self.F["A"]
        self.basis = R["basis"]
        self.g3 = self.basis == "G36"
        self.B = ref.BASES[self.basis]
        self.ts = _ts(R["ts"])
        self.layers = ref.LAYERS
        self.lay = ref.LAY
        self.status = ref.STATUS
        self.stname = ref.STNAME
        self.brand = ref.brand()
        self.strat = {s["n"]: s for s in R["strat"]}
        self.app_s = [self.strat[n] for n in R["appS"]]
        self.ctrl = [self.strat[n] for n in R["ctrl"]]
        self.closed = [self.strat[n] for n in R["closed"]]
        if asset_base is None:
            self.logo_w, self.logo_d, self.mark = (_data_uri("logo-white.png"), _data_uri("logo-dark.png"),
                                                   _data_uri("mark.png"))
        else:
            self.logo_w, self.logo_d, self.mark = (f"{asset_base}/logo-white.png", f"{asset_base}/logo-dark.png",
                                                   f"{asset_base}/mark.png")

    # formatting shortcuts used by the templates
    def fmt(self, n: Any, d: int = 0) -> str:
        return self.f.fmt(n, d)

    def money(self, n: Any) -> str:
        return self.f.money(n)

    def short(self, n: Any) -> str:
        return self.f.short(n)

    def pct(self, n: Any) -> str:
        return self.f.pct(n)

    def clip(self, text: Any, n: int = 60) -> str:
        """Shorten a manual quote for a table cell without cutting mid-word."""
        s = re.sub(r"\s+", " ", jsstr(text or "")).strip()
        if len(s) <= n:
            return s
        cut = s[: n + 1].rsplit(" ", 1)[0].rstrip(" ,;:.-")
        return (cut or s[:n]).rstrip() + "…"

    def cap(self, n: Any) -> str:
        """An amount that does not depend on the tariff (capital, platform fee): shown even when the tariff is missing."""
        return Fmt(self.R.get("currency") or "£|en-GB").short(n)

    @property
    def date_long(self) -> str:
        return self.f.date_long(self.ts)

    @property
    def date_short(self) -> str:
        return self.f.date_short(self.ts)

    @property
    def datetime_full(self) -> str:
        return self.f.datetime_full(self.ts)

    def src_txt(self) -> str:
        R = self.R
        if R["billSrc"] == "none":
            return "no energy data (add bills or manual energy figures)"
        if R["billSrc"] == "manual":
            flat = R.get("EX") and R["EX"].get("flat")
            return "energy figures from the building manual" + (" (annual total, monthly profile estimated)" if flat else "")
        return f"{len(R['rows'])} months of bills"

    @property
    def active(self) -> int:
        return sum(1 for s in self.app_s if s["status"] in ("active", "unverified"))

    def why(self) -> dict[str, str]:
        R, pct, fmt = self.R, self.pct, self.fmt
        cov = [g for g in R["subArr"] if g["cov"] is not None]
        return {
            "D": f"Logic {pct(R['roleComp'])} complete · {len(R['conf'])} write conflicts · {pct(R['align'])} manual alignment"
                 + (f" · {pct(R['clauseReady'])} G36 clauses point-ready" if R.get("g36") else ""),
            "S": f"{self.active}/{len(self.app_s)} strategies active · "
                 + (f"EUI {fmt(R['EUI'])} vs {fmt(R['S']['bench'])}" if isfin(R["EUI"]) else "EUI not calculated (no floor area)"),
            "B": f"{sum(1 for g in cov if g['cov'] >= 0.7)}/{len(cov)} subsystems ≥ 70% covered",
            "N": f"{R['senMapped']}/{R['rPtsN']} read points mapped · {R['senVer']} verified",
            "C": f"{pct(R['outCov'])} outputs · {len(self.closed)}/{len(self.ctrl)} closed loop · "
                 f"safety {len(R['safeMapped'])}/{len(R['safeOk'])}",
        }

    def score(self, k: str) -> str:
        return jsstr(self.R["scores"][k])

    def overall(self) -> str:
        return jsstr(self.R["overall"])

    # ------------------------------------------------------------ executive report

    @property
    def no_cap(self) -> bool:
        return not (self.F["capex"] > 0)

    @property
    def np(self) -> float:
        return self.F["cum"][-1]

    @property
    def gross_sav(self) -> float:
        return jsum(c + self.F["opex"] for c in self.F["cf"][1:])

    @property
    def fee_tot(self) -> float:
        return self.F["opex"] * self.A["yrs"]

    @property
    def priced(self) -> bool:
        """Money figures rest on a real tariff (always True when the run carries no quantification block)."""
        q = self.x.quant
        return True if q is None else bool(q.get("priced", q.get("quantified")))

    @property
    def pay_txt(self) -> str:
        if not self.priced:
            return TARIFF_NEEDED
        pay = self.F["payYr"]
        return ("immediate" if pay == 0 else self.fmt(pay, 1) + " yrs") if isfin(pay) else "not reached"

    def rec(self) -> dict:
        F, pay = self.F, self.F["payYr"]
        # Without a tariff the money saving is 0 even when kWh savings were found: say the tariff is missing, not
        # that nothing was quantified (the bottom line on the same page states the kWh saving).
        if not self.priced and ((self.R.get("totK") or 0) + (self.R.get("totG") or 0)) > 0:
            return {"t": "Tariff needed", "c": "warn", "d": "Electricity tariff is not supplied; money savings and payback cannot be stated."}
        if not (F["sav"] > 0):
            return {"t": "Review scope", "c": "warn", "d": "No quantified savings yet — complete the points register and bills, then re-run."}
        if not self.priced:
            return {"t": "Tariff needed", "c": "warn", "d": "Electricity tariff is not supplied; money savings and payback cannot be stated."}
        if self.no_cap:
            return {"t": "Capex needed", "c": "warn", "d": "Capital costs are excluded; confirm project capex before a funding decision."}
        if isfin(pay) and pay <= 3:
            return {"t": "Recommend: proceed", "c": "ok", "d": "Strong return; approve the full programme."}
        if isfin(pay) and pay <= 6:
            return {"t": "Proceed in phases", "c": "info", "d": "Fund quick wins first and let their savings carry later phases."}
        return {"t": "Quick wins only", "c": "warn", "d": "Full programme does not pay back within the horizon; fund low-cost phases only."}

    def profit_chart(self) -> Markup:
        F, C = self.F, BRAND_COLORS
        W, H, L, Rr, T, Bm = 520, 190, 50, 8, 14, 24
        w, h = W - L - Rr, H - T - Bm
        cf, cum = F["cf"], F["cum"]
        vals = cf + cum + [0]
        mx, mn = max(vals), min(vals)
        st = nice_top(((mx - min(0, mn)) or 1) / 4)
        lo = -math.ceil(-mn / st) * st if mn < 0 else 0
        hi = lo + st * 4
        while hi < mx * 1.06:
            hi += st
        n_t = int(jsround((hi - lo) / st))
        bw = w / len(cf)

        def y(v: float) -> float:
            return T + h - h * (v - lo) / (hi - lo)

        def cx(i: int) -> float:
            return L + bw * i + bw / 2

        txt = f'style="font-size:11px;fill:{C["muted"]}"'
        g = [f'<svg class="rchart" viewBox="0 0 {W} {H}" width="100%" role="img" aria-label="Annual net cash flow and cumulative net profit by year">']
        for i in range(n_t + 1):
            v = lo + st * i
            g.append(f'<line x1="{L}" x2="{W - Rr}" y1="{_n(y(v))}" y2="{_n(y(v))}" stroke="{C["line"]}"/>'
                     f'<text x="{L - 5}" y="{_n(y(v) + 3)}" text-anchor="end" {txt}>{escape(self.f.short_n(v))}</text>')
        g.append(f'<line x1="{L}" x2="{W - Rr}" y1="{_n(y(0))}" y2="{_n(y(0))}" stroke="{C["muted"]}"/>')
        for i, c in enumerate(cf):
            top, bot = y(max(0, c)), y(min(0, c))
            g.append(f'<rect x="{_n(cx(i) - bw * .3)}" y="{_n(top)}" width="{_n(bw * .6)}" height="{_n(max(1, bot - top))}" '
                     f'fill="{C["blue"] if c >= 0 else C["crit"]}" opacity=".85"><title>Year {i}: {escape(self.money(c))}</title></rect>'
                     f'<text x="{_n(cx(i))}" y="{H - 8}" text-anchor="middle" {txt}>Y{i}</text>')
        pts = " ".join(f"{_n(cx(i))},{_n(y(v))}" for i, v in enumerate(cum))
        g.append(f'<polyline fill="none" stroke="{C["accent"]}" stroke-width="2.5" points="{pts}"/>')
        for i, v in enumerate(cum):
            g.append(f'<circle cx="{_n(cx(i))}" cy="{_n(y(v))}" r="3" fill="{C["accent"]}"><title>Cumulative year {i}: {escape(self.money(v))}</title></circle>')
        last = len(cum) - 1
        g.append(f'<text x="{_n(cx(last) - 6)}" y="{_n(y(cum[last]) - 8)}" text-anchor="end" '
                 f'style="font-size:12px;font-weight:700;fill:{C["accent"]}">{escape(self.f.short_n(cum[last]))}</text>')
        g.append("</svg>")
        return Markup("".join(g))

    # ------------------------------------------------------------ savings basis (labels only; no figure changes)

    @property
    def quantified(self) -> bool:
        q = self.x.quant
        return True if q is None else bool(q.get("quantified"))

    def qmoney(self, n: Any) -> str:
        return self.short(n) if self.quantified and isfin(n) else NOT_QUANTIFIED

    def kpis_q(self) -> list[dict]:
        """The KPI cards; without an energy baseline every figure is NOT QUANTIFIED rather than zero."""
        if self.quantified:
            return self.kpis()
        return [{"lab": k["lab"], "v": NOT_QUANTIFIED, "s": "no energy baseline", "nq": True} for k in self.kpis()]

    def stands_q(self) -> list[Markup]:
        out = self.stands()
        if self.quantified:
            return out
        return [Markup("Energy spend, savings and carbon are <b>NOT QUANTIFIED</b>: {}").format(self.x.quant["reason"]),
                *out[1:]]

    def strategy_savings(self) -> Markup:
        rows = sorted(((f"#{s['n']} {s['name']}", s.get("cost") or 0, None) for s in self.app_s if (s.get("cost") or 0) > 0),
                      key=lambda r: -r[1])[:12]
        return charts.hbars(rows, self.short, aria="Annual value by strategy")

    def status_bar(self, counts: dict) -> Markup:
        return charts.stacked({k: counts.get(k, 0) for k in charts.STATUS_COLOR}, charts.STATUS_COLOR, ev.LABEL,
                              aria="Evidence status")

    def category_bar(self, counts: dict) -> Markup:
        return charts.stacked(counts, charts.CATEGORY_COLOR, aria="Gaps by category")

    def gauges(self) -> Markup:
        out = [charts.gauge(self.R["overall"], "Overall", 132)]
        out += [charts.gauge(self.R["scores"][lay["k"]], lay["name"], 104) for lay in self.layers]
        return Markup("".join(str(g) for g in out))

    def eui_chart(self) -> Markup:
        R = self.R
        bench = (R.get("S") or {}).get("bench")
        after = self.F.get("projEUI") if self.quantified else None
        return charts.compare([("Today", R["EUI"] if isfin(R.get("EUI")) else None, charts.C["blue"]),
                               ("Benchmark", bench if isfin(bench) else None, charts.C["na"]),
                               ("After measures", after if isfin(after) else None, charts.C["good"])],
                              lambda n: self.fmt(n), "kWh/m²·yr")

    def monthly_chart(self, utility: str) -> Markup:
        s = (self.x.bills or {}).get(utility) or {}
        if utility == "electricity" and self.R.get("billSrc") == "bills":
            labels = [str(r["month"]) for r in self.R["rows"]]
            return charts.monthly(labels, [r.get("kwh") for r in self.R["rows"]], self.f.short_n, "kWh",
                                  s.get("missing") or [])
        return charts.monthly(s.get("labels") or [], s.get("values") or [], self.f.short_n, s.get("unit") or "",
                              s.get("missing") or [])

    def roadmap_chart(self) -> Markup:
        return charts.timeline([{"label": p["label"], "note": (self.qmoney(p["sav"]) + "/yr") if p["sav"] > 0 else "enabler"}
                                for p in self.phases()])

    def point_register(self) -> list[dict]:
        """Every point the run's strategies and applicable clauses reference, with the requirements that use it."""
        E = self.x.run_evidence or {}
        reg: dict[str, dict] = {}
        for s in E.get("strategies", []):
            for p in s["points"]:
                r = reg.setdefault(p["tag"], {**p, "uses": []})
                r["uses"].append(f"#{s['n']}")
        for c in E.get("clauses", []):
            if c.get("applicable"):
                for p in c.get("inputs", []) + c.get("outputs", []):
                    r = reg.setdefault(p["tag"], {"tag": p["tag"], "desc": "", "role": None, "rw": None, "status": p["status"],
                                                  "auto_mapped": p.get("auto_mapped", False),
                                                  "safety": p.get("safety", False), "uses": []})
                    r["uses"].append(c["ref"])
        return sorted(reg.values(), key=lambda r: (not r.get("safety"), r["tag"]))

    def verification_rows(self) -> list[dict]:
        """One verification procedure per gap: action, test procedure, acceptance criteria, evidence required, the recorded
        test result ("Not tested" without a record) and the evidence status. Nothing counts as tested without a record."""
        E = self.x.run_evidence or {}
        tests: dict[str, dict] = {}
        for c in E.get("clauses", []):
            if c.get("test") and c["test"] != "none":
                rec = {"test": c["test"], "record": c.get("test_record") or ""}
                for k in (c.get("ref"), c.get("id")):
                    if k:
                        tests[str(k)] = rec
        need = {ev.MISSING: "BMS object reference and a point-to-point check record",
                ev.MAPPED_UNVERIFIED: "Site verification record (live value or witnessed command) for each mapped point",
                ev.INFERRED: "Document or site evidence confirming the inferred condition",
                ev.CONFLICTING: "Resolution of the conflicting sources, then a site check",
                ev.VERIFIED: "The recorded test, kept with the register",
                ev.NOT_APPLICABLE: "Confirmation that the plant is not installed"}
        label = {"pass": "Passed", "fail": "Failed", "in_progress": "In progress"}
        out = []
        for g in self.x.gap_rows or []:
            t = tests.get(str(g.get("ref")))
            pts = g.get("missing") or g.get("required") or []
            ptxt = f" ({', '.join(pts[:6])}{'…' if len(pts) > 6 else ''})" if pts else ""
            out.append({"id": g["id"], "title": g["title"], "action": g.get("action") or "—",
                        "procedure": g.get("verification") or "—",
                        "accept": g.get("expected") or "Requirement met on site and the referenced points marked Verified",
                        "evidence": need.get(g.get("status") or "", "Site check record") + ptxt,
                        "result": (label.get(t["test"], t["test"]) + (f" — {t['record']}" if t["record"] else "")) if t
                        else "Not tested",
                        "status": g.get("status") or ""})
        return out

    def evidence_rows(self) -> list[dict]:
        """The evidence register: every cited excerpt and every equipment record read from a document, numbered E-001…,
        with the related points, gap and verification status."""
        out: list[dict] = []
        for f in self.x.findings or []:
            for e in f["evidence"]:
                loc = " ".join(x for x in (f"p.{e['page']}" if e.get("page") else "",
                                           (f"{e['sheet']}!{e['cell_range']}" if e.get("cell_range") else e.get("sheet") or ""))
                               if x) or (e.get("section") or "")[:60]
                out.append({"kind": "Cited excerpt", "doc": e.get("document") or "—", "loc": loc or "—",
                            "quote": e.get("quote") or "", "points": f.get("points") or [], "gap": f["id"],
                            "ref": f.get("ref") or "", "status": f.get("status") or ""})
        for q in self.x.equipment or []:
            if q.get("quote") or q.get("page") or q.get("sheet"):
                out.append({"kind": "Equipment record", "doc": q.get("source") or "—",
                            "loc": " ".join(x for x in (f"p.{q['page']}" if q.get("page") else "", q.get("sheet") or "") if x)
                            or "—", "quote": q.get("quote") or q.get("name") or "", "points": q.get("tags") or [],
                            "gap": "—", "ref": q.get("name") or "", "status": q.get("status") or ""})
        for i, r in enumerate(out, 1):
            r["eid"] = f"E-{i:03d}"
        return out

    def status_label(self, s: str) -> str:
        return ev.LABEL.get(s, s or "—")

    def status_chip(self, s: str) -> Markup:
        cls = {"VERIFIED": "ok", "MAPPED_UNVERIFIED": "info", "INFERRED": "warn", "MISSING": "crit", "CONFLICTING": "warn",
               "NOT_APPLICABLE": "na"}.get(s, "")
        return chip(cls, self.status_label(s))

    def cat_chip(self, c: str) -> Markup:
        return chip({"Critical": "crit", "High": "crit", "Medium": "warn", "Low": "info", "Informational": "na"}.get(c, ""),
                    c or "—")

    def safe_missing(self) -> list[str]:
        return [x["tag"] for x in self.R["safe"] if x["s"] == 0]

    def risks(self) -> list[Markup]:
        R = self.R
        sm = self.safe_missing()
        out: list[Markup] = []
        n = len(sm)
        if n:
            s = "s" if n > 1 else ""
            if self.g3:
                out.append(Markup(f"<b>{n} G36 safety and alarm point{s} missing.</b> Protective sequences cannot be verified until these are added (Phase 0)."))
            else:
                out.append(Markup(f"<b>{n} AI safety point{s} missing.</b> Supervisory control cannot be switched on safely until these are added (Phase 0)."))
        if R["conf"]:
            out.append(Markup(f"<b>{len(R['conf'])} control points are written by more than one strategy.</b> Arbitration must be confirmed in the BMS before go-live."))

        def keep(g: dict) -> bool:
            if g["priority"] != "High" or g["cost"] > 0:
                return False
            if sm and (test(r"safety", g["title"]) or any(t in g["title"] for t in sm)):
                return False
            if R["conf"] and test(r"written by more than one", g["title"]):
                return False
            return True

        for g in [g for g in R["gaps"] if keep(g)][:3 - min(2, len(out))]:
            out.append(Markup("<b>{}.</b> {}").format(g["title"], g["action"]))
        out.append(Markup("<b>Savings are indicative.</b> They rest on OEH guide maxima and must be confirmed by an HVAC "
                          "specialist and measured to ASHRAE Guideline 14."))
        return out

    def phases(self) -> list[dict]:
        rows = []
        for P in self.F["phases"]:
            rows.append({"label": re.sub(r"^(\d+)\s*-\s*", r"Phase \1 · ", str(P["ph"]), count=1),
                         "capex": P["capex"], "sav": P["sav"], "pay": P["pay"]})
        return rows

    def first_phases(self) -> tuple[float, float]:
        first = [P for P in self.F["phases"] if re.match(r"^\s*[01]\b", str(P["ph"]))]
        return jsum(P["capex"] for P in first), jsum(P["sav"] for P in first)

    def kpis(self) -> list[dict]:
        R, F, A, f = self.R, self.F, self.A, self
        c = R["costSrc"]
        if not self.priced:
            sub = f"{f.fmt(c['kwh'])} kWh/yr; needs the electricity tariff"
        elif c["manual"]:
            sub = "from building manual" if c["bills"] else f"manual kWh × {self.cur}{f.fmt(c['rate'], 3 if c['rate'] < 1 else 1)}"
        elif c["bills"]:
            sub = f"sum of {c['months']} months of bills" + (", annualised" if c["months"] < 12 else "")
        else:
            sub = f"estimated: kWh × {self.cur}{f.fmt(c['rate'], 3 if c['rate'] < 1 else 2)} + demand"
        src = ("From energy figures in the building manual (no utility bills supplied)" if c["manual"]
               else "From the Cost column of the utility bills" if c["bills"] else "Estimated (bills have no Cost column)")
        tip = f"{src}: energy ≈ {f.short(c['energy'])} ({f.fmt(c['kwh'])} kWh/yr) + demand ≈ {f.short(c['demand'])}"
        good, warn, crit = "var(--good)", "var(--warn)", "var(--crit)"
        pay = F["payYr"]
        k = [
            {"lab": "Utility spend" if (R["gas"]["annual"] or R["water"]["annual"]) else "Energy spend",
             "v": f.short(R["cost"]), "s": sub, "tip": tip},
            {"lab": "Savings identified", "v": f.short(F["sav"]),
             "s": f.pct(div(F["sav"], R["cost"]) if self.priced else div(R["totK"], R["annual"])) + (" of spend / yr" if self.priced else " of energy / yr"), "col": good},
        ]
        if self.no_cap:
            tot_g = R.get("totG") or 0
            k.append({"lab": "Net saving / yr", "v": f.short(F["sav"] - F["opex"]), "s": "after platform fee", "col": good})
            k.append({"lab": "Energy saved", "v": f.fmt(R["totK"] + tot_g) + " kWh",
                      "s": f"elec {f.fmt(R['totK'])} + gas {f.fmt(R['totG'])} / yr" if R.get("totG") else "per year"})
        else:
            k.append({"lab": "Investment", "v": self.cap(F["capex"]), "s": f"{F['ptsTotal']} points + commissioning"})
            k.append({"lab": "Payback", "v": self.pay_txt, "s": "incl. 60% year-1 ramp",
                      "col": good if isfin(pay) and pay <= 4 else warn})
        k.append({"lab": f"{jsstr(A['yrs'])}-yr NPV", "v": f.short(F["npv"]), "s": "at " + f.fmt(A["disc"] * 100) + "% discount",
                  "col": good if F["npv"] >= 0 else crit})
        k.append({"lab": "Forecast net saving" if self.no_cap else "Forecast net profit", "v": f.short(self.np),
                  "s": f"{jsstr(A['yrs'])} yrs, after all costs", "col": good if self.np >= 0 else crit})
        k.append({"lab": "Carbon avoided", "v": f.fmt(F["co2Sav"]) + " t", "s": "CO₂e per year"})
        return k

    def bottom_line(self) -> Markup:
        R, F, A, f = self.R, self.F, self.A, self
        yrs = jsstr(A["yrs"])
        share = f.pct(div(F["sav"], R["cost"]))
        if (R["totK"] + (R.get("totG") or 0)) > 0 and not self.priced:
            return Markup("The identified measures can save about <b>{} kWh a year</b> ({} of site energy) and avoid <b>{} t CO₂e</b>. "
                          "<b>TARIFF NEEDED</b>: spend, savings in money, payback and NPV cannot be stated until the electricity "
                          "tariff and demand charges are supplied.").format(
                f.fmt(R["totK"] + (R.get("totG") or 0)), f.pct(div(R["totK"], R["annual"])), f.fmt(F["co2Sav"]))
        if F["sav"] > 0 and self.no_cap:
            fee = (Markup(", or <b>{} a year</b> after the {} platform fee").format(f.short(F["sav"] - F["opex"]), f.short(F["opex"]))
                   if F["opex"] > 0 else "")
            return Markup("The identified measures save <b>{} a year</b> ({} of energy spend){}. Over {} years that is <b>{}</b> "
                          "net present value and a forecast net saving of <b>{}</b>. Capital costs are excluded from this report."
                          ).format(f.short(F["sav"]), share, fee, yrs, f.short(F["npv"]), f.short(self.np))
        if F["sav"] > 0:
            irr = f" (IRR {f.fmt(F['irr'] * 100)}%)" if isfin(F["irr"]) else ""
            return Markup("Invest <b>{}</b> to save <b>{} a year</b> ({} of energy spend). The programme pays back in <b>{}</b> and "
                          "returns <b>{}</b> net present value over {} years{}, with a forecast net profit of <b>{}</b> after all costs."
                          ).format(f.short(F["capex"]), f.short(F["sav"]), share, self.pay_txt, f.short(F["npv"]), yrs, irr,
                                   f.short(self.np))
        return Markup("The current inputs do not yet show quantified savings. Complete the points register and bills, then re-run the analysis.")

    def stands(self) -> list[Markup]:
        R, F, f, cur = self.R, self.F, self, self.cur
        c = R["costSrc"]
        out: list[Markup] = []
        if c["bills"]:
            basis = f"is the total of the Cost column across {c['months']} months of utility bills" + (" (annualised)" if c["months"] < 12 else "")
        else:
            basis = "is estimated from kWh × energy rate plus demand charges (no Cost column in the bills)"
        extra = Markup("")
        if R["gas"]["annual"]:
            extra += Markup(", plus <b>{}</b> of gas").format(f.short(R["gas"]["cost"]))
        if R["water"]["annual"]:
            extra += Markup(", plus <b>{}</b> of water").format(f.short(R["water"]["cost"]))
        if self.priced:
            out.append(Markup("Energy spend of <b>{}</b> a year {}: about {} energy charges and {} demand charges for {} kWh{}.").format(
                f.short(R["cost"]), basis, f.short(c["energy"]), f.short(c["demand"]), f.fmt(c["kwh"]), extra))
        else:
            out.append(Markup("Electricity use is <b>{} kWh</b> a year. <b>TARIFF NEEDED</b>: the annual spend is not stated "
                              "because no electricity tariff or demand charge was supplied{}.").format(f.fmt(c["kwh"]), extra))
        W = R["water"]
        if W["annual"]:
            months = W["months"]
            unit = "" if W["hasCost"] else (f" × {cur}{jsstr(R['S']['watRate'])}/kL" if R["S"].get("watRate")
                                           else " — no water cost given, so water savings are shown in kL only")
            if W["share"] > 0:
                wc = jsum(s.get("wcost") or 0 for s in R["strat"])
                tail = Markup("About {} goes to cooling-tower make-up; lower chiller load can save <b>{} kL</b>{}.").format(
                    f.pct(W["share"]), f.fmt(R["totW"]), f" ({f.short(wc)}/yr)" if W["cost"] else "")
            else:
                tail = "Chillers are air-cooled, so the HVAC strategies do not change water use."
            out.append(Markup("Water use is <b>{} kL</b> a year from {} month{} of water bills{}{}. {}").format(
                f.fmt(W["annual"]), months, "s" if months > 1 else "", " (annualised)" if months < 12 else "", unit, tail))
        G = R["gas"]
        if G["annual"]:
            months = G["months"]
            unit = "" if G["hasCost"] else (f" × {cur}{jsstr(R['S']['gasRate'])}/kWh" if R["S"].get("gasRate")
                                           else " — no gas cost given, so gas savings are shown in kWh only")
            gc = jsum(s.get("gcost") or 0 for s in R["strat"])
            out.append(Markup("Gas use is <b>{} kWh</b> a year from {} month{} of gas bills{}{}. Heating strategies can cut it by "
                              "<b>{} kWh</b>{}.").format(f.fmt(G["annual"]), months, "s" if months > 1 else "",
                                                          " (annualised)" if months < 12 else "", unit, f.fmt(R["totG"]),
                                                          f" ({f.short(gc)}/yr)" if G["cost"] else ""))
        N = R.get("NAB")
        if N:
            if N["area"] > 0:
                out.append(Markup("Indicative <b>NABERS Energy rating {}</b> today ({} kWhe/m²·yr, {}), rising to <b>{}</b> after the "
                                  "identified measures ({} kWhe/m²·yr). <span class=\"meta\">Estimate against a 5-star reference of "
                                  "{} kWhe/m²·yr; an official rating needs a NABERS assessor.</span>").format(
                    star_txt(N["b"]), f.fmt(N["beforeI"]), N["type"].lower(), star_txt(N["a"]), f.fmt(N["afterI"]), f.fmt(N["ref"])))
            else:
                out.append(Markup("NABERS rating not estimated: the floor area is not stated."))
        if not isfin(R["EUI"]):
            out.append(Markup("Energy intensity is not calculated: the floor area is not stated in the building manual."))
        else:
            bench = R["S"]["bench"]
            if R["EUI"] > bench:
                cmp_ = Markup('<b style="color:var(--crit)">{}% above</b>').format(f.fmt((R["EUI"] / bench - 1) * 100))
            else:
                cmp_ = Markup('<b style="color:var(--good)">{}% below</b>').format(f.fmt((1 - R["EUI"] / bench) * 100))
            out.append(Markup("Energy intensity is <b>{} kWh/m²·yr</b>, {} the {} benchmark. Optimisation brings it to <b>{}</b>.").format(
                f.fmt(R["EUI"]), cmp_, f.fmt(bench), f.fmt(F["projEUI"])))
        out.append(Markup("Only <b>{} of {}</b> applicable optimisation strategies are running today.").format(self.active, len(self.app_s)))
        g36 = (Markup(" <b>{}</b> of {} applicable G36 sequence clauses are point-ready.").format(R["g36"]["ready"], R["g36"]["tot"])
               if R.get("g36") else "")
        out.append(Markup("<b>{}</b> of {} BMS points required under {} are missing and block further savings.{}").format(
            R["missN"], R["reqN"], self.B["short"], g36))
        return out

    def decision(self) -> Markup:
        capex, sav = self.first_phases()
        if capex > 0:
            worth = Markup(", worth <b>{} a year</b>").format(self.short(sav)) if sav > 0 and self.priced else ""
            return Markup("Approve <b>{}</b> for the safety enablers and quick wins (Phase 0–1){}.").format(self.cap(capex), worth)
        return Markup("Approve the Phase 0–1 safety enablers and quick wins.")

    def note(self) -> Markup:
        R, A = self.R, self.A
        s = Markup("{} Savings: OEH 2015/0317 indicative maxima × realisation (35% control, 8% management), combined "
                   "multiplicatively and capped at 30% of site energy. Tariff escalation {}%/yr.").format(
            self.B["method"], self.fmt(A["esc"] * 100))
        if R["billSrc"] == "manual":
            ex = R.get("EX") or {}
            s += Markup(" Energy baseline taken from the building manual because no utility bills were supplied ({}){}.").format(
                ", ".join(ex.get("found") or []),
                "; monthly profile assumed flat, so seasonal and demand indicators are not assessed" if ex.get("flat") else "")
        if A.get("noCap"):
            s += " No-capex mode: capital costs are excluded."
        return s + " Full evidence in the Detailed gap analysis."

    # ------------------------------------------------------------ executive layout helpers (reformat engine output only)

    def _site_class(self, label: str) -> str | None:
        return next((r["class"] for r in (self.x.evidence or {}).get("site") or [] if r["input"] == label), None)

    def kpi_cards(self) -> list[dict]:
        """The seven KPI cards with their calculation basis and a confidence qualifier (Measured, Stated, Derived,
        Assumed, Indicative), or NOT QUANTIFIED with the reason."""
        R, F, A, f = self.R, self.F, self.A, self
        c = R["costSrc"]
        cards = self.kpis()
        if not self.quantified:
            return [{**k, "v": NOT_QUANTIFIED, "s": "", "nq": True, "col": None,
                     "basis": "Needs an energy baseline (see Bottom line)", "conf": ("na", "Not quantified")}
                    for k in cards]
        if c["bills"]:
            spend_conf = ("ok", "Measured")
        elif c["manual"]:
            spend_conf = ("info", "Stated")
        else:
            spend_conf = ("warn", "Assumed" if self._site_class("Energy rate") == "assumed" else "Derived")
        base_ind = ("warn", "Indicative") if spend_conf[1] in ("Measured", "Stated") else ("warn", "Assumed")
        cap_conf = ("info", "Assumed") if not self.no_cap else ("na", "Excluded")
        grid = f.fmt(A["grid"], 3)
        basis = {
            "Utility spend": f"{f.short(c['energy'])} energy + {f.short(c['demand'])} demand for {f.fmt(c['kwh'])} kWh/yr"
                             + (" + gas and water" if (R["gas"]["annual"] or R["water"]["annual"]) else ""),
            "Savings identified": "Σ strategy values: OEH 2015/0317 maxima × realisation, capped at 30% of site energy",
            "Net saving / yr": f"savings − platform fee {f.short(F['opex'])}/yr",
            "Energy saved": f"electricity {f.fmt(R['totK'])} + gas {f.fmt(R.get('totG') or 0)} kWh/yr from the strategies",
            "Investment": f"{F['ptsTotal']} new points × {self.cur}{f.fmt(A['pt'])} + {self.cur}{f.fmt(A['cx'])} "
                          "commissioning per strategy",
            "Payback": "year the cumulative cash flow turns positive; year 1 at 60% during rollout",
            "NPV": f"{jsstr(A['yrs'])} years at {f.fmt(A['disc'] * 100)}% discount, savings +{f.fmt(A['esc'] * 100)}%/yr",
            "Forecast": f"sum of annual net cash over {jsstr(A['yrs'])} years",
            "Carbon avoided": f"kWh saved × {grid} kg CO₂e/kWh grid factor"
                              + (f" + gas × {f.fmt(A['gasCo2'], 3)}" if R.get("totG") else ""),
        }
        conf = {"Utility spend": spend_conf, "Savings identified": base_ind, "Net saving / yr": base_ind,
                "Energy saved": base_ind, "Investment": cap_conf, "Payback": cap_conf, "NPV": base_ind,
                "Forecast": base_ind, "Carbon avoided": base_ind}
        out = []
        for k in cards:
            key = ("Utility spend" if k["lab"] in ("Utility spend", "Energy spend") else
                   "NPV" if k["lab"].endswith("NPV") else "Forecast" if k["lab"].startswith("Forecast") else k["lab"])
            card = {**k, "basis": basis.get(key, ""), "conf": conf.get(key, base_ind)}
            if not self.priced and key in ("Utility spend", "Savings identified", "Net saving / yr", "Payback", "NPV", "Forecast"):
                card.update(v=TARIFF_NEEDED, nq=True, col=None, tip=None,
                            basis="Needs the electricity tariff and demand charges (Site settings or bills with a Cost column)",
                            conf=("na", "Tariff needed"))
            out.append(card)
        return out

    def top_actions(self) -> list[dict]:
        """Gaps with a value, for the Top 5 actions: by money when a tariff is supplied, else by kWh (without a tariff
        every money value is 0, which used to leave the list saying "No quantified actions yet")."""
        gaps = self.R.get("gaps") or []
        if self.priced:
            return [g for g in gaps if (g.get("cost") or 0) > 0]
        return sorted((g for g in gaps if (g.get("kwh") or 0) > 0), key=lambda g: -(g.get("kwh") or 0))

    def roadmap_rows(self) -> list[dict]:
        """Phase | Activities | Saves/yr | Dependencies, from the engine's phases (no new figures)."""
        R, F = self.R, self.F
        sm = self.safe_missing()
        conf_by = [(c.get("tag"), str(c.get("by") or "")) for c in R["conf"]]
        rows = []
        for P in F["phases"]:
            label = re.sub(r"^(\d+)\s*-\s*", r"Phase \1 · ", str(P["ph"]), count=1)
            deps: list[str] = []
            if P["list"]:
                acts = [f"#{n} {self.strat[n]['name']}" for n in P["list"] if n in self.strat]
                if sm:
                    deps.append("Phase 0 safety points")
                if P["pts"]:
                    deps.append(f"{P['pts']} new BMS point{'s' if P['pts'] != 1 else ''}")
                tags = sorted({t for t, by in conf_by for n in P["list"] if re.search(rf"#{n}\b", by)})
                if tags:
                    deps.append("arbitration of " + ", ".join(tags[:4]) + ("…" if len(tags) > 4 else ""))
                deps.append("setpoint bands agreed with the operator")
            elif P.get("items"):
                acts = list(P["items"])
                deps.append("electrical survey" if P["capex"] > 0 else "tariff review with the retailer")
            else:
                acts = [f"Add {P['pts']} safety point{'s' if P['pts'] != 1 else ''}: " + ", ".join(sm[:8])
                        + ("…" if len(sm) > 8 else "")]
                deps.append("none — first step")
            doms = [self.strat[n]["dom"] for n in P["list"] if n in self.strat]
            rows.append({"label": label, "acts": acts, "sav": P["sav"], "kwh": P.get("kwh") or 0, "capex": P["capex"], "pay": P["pay"],
                         "deps": deps, "ph": str(P["ph"]), "doms": doms})
        # applicable strategies with no value of their own (for example #6 without a gas baseline) still belong in the
        # plan: they are listed under their phase, marked "value not quantified"
        # Skip active/unverified here too — they already appear in the Check row (Fix 14).
        unvalued = [s for s in self.app_s
                    if s["status"] not in ("active", "unverified")
                    and not ((s.get("kwh") or 0) > 0 or (s.get("cost") or 0) > 0)]
        for s in unvalued:
            ph = str(s.get("phase") or "Unphased")
            act = f"#{s['n']} {s['name']} (value not quantified)"
            row = next((r for r in rows if r["ph"] == ph), None)
            if row is None:
                row = {"label": re.sub(r"^(\d+)\s*-\s*", r"Phase \1 · ", ph, count=1), "acts": [], "sav": 0, "kwh": 0, "capex": 0,
                       "pay": math.nan, "deps": ["setpoint bands agreed with the operator"], "ph": ph, "doms": []}
                at = next((i for i, r in enumerate(rows) if r["ph"][:1].isdigit() and r["ph"] > ph), len(rows))
                rows.insert(at, row)
            row["acts"].append(act)
            row["doms"].append(s["dom"])
        for r in rows:
            r["owner"], r["when"] = self._phase_owner(r)
        active = [s for s in self.app_s if s["status"] in ("active", "unverified")]
        if active:
            rows.insert(next((i for i, r in enumerate(rows) if not r["ph"].startswith("0")), 0), {
                "label": "Check · strategies already running", "ph": "check", "sav": 0, "capex": 0, "pay": math.nan,
                "note": "protects savings", "doms": [], "owner": "BMS contractor with the operator", "when": "Month 1–2 (before any change)",
                "acts": [f"#{s['n']} {s['name']}" for s in active],
                "deps": ["trend each strategy for two weeks and run its commissioning test; confirm it still does what the "
                         "manual describes, so that nothing already saving is overwritten"]})
        return rows

    def site_rows(self) -> list[tuple]:
        return list(self.x.site_rows or [])

    def needed_rows(self) -> list[tuple[str, str, str]]:
        """Inputs nobody has supplied, and what each one holds back (item, status, what it blocks). Only blanks are listed."""
        R, S = self.R, self.R["S"]
        out: list[tuple[str, str, str]] = []
        if not (S.get("area") or 0) > 0:
            out.append(("Floor area", "Not supplied", "Energy use intensity, energy cost intensity, the NABERS estimate, the "
                        "benchmark gap and the platform fee"))
        if self.quantified and not self.priced:
            out.append(("Energy tariff", "Not supplied", "Every money figure: annual spend, savings, NPV and the roadmap values"))
        if not (S.get("dem") or 0) > 0:
            out.append(("Demand charge", "Not supplied", "The demand part of the cost, and the value of power factor and "
                        "contract demand actions"))
        if not (R.get("M") or {}).get("contract"):
            out.append(("Contract demand", "Not stated in the bills or the manual", "The contract demand check"))
        if not isfin(R.get("avgPF")):
            out.append(("Power factor", "Not in the bills", "The power factor check (kW is converted to kVA at an assumed 0.95)"))
        if not (R["gas"].get("annual") or 0) > 0:
            out.append(("Gas use and rate", "Not supplied", "Heating strategies (#6) are not valued in energy or money"))
        if not (R["water"].get("annual") or 0) > 0:
            out.append(("Water rate and cooling tower water share", "Not supplied", "Water savings from the tower strategies"))
        pts = (self.x.evidence or {}).get("points")
        if pts is not None and sum(pts.get(k, 0) for k in ("verified", "mapped", "auto_mapped")) == 0:
            kinds = {d.get("kind") for d in (self.x.documents or [])}
            loaded = sorted(kinds & {"matrix_airah", "matrix_g36", "pointlist", "bms_export"})
            # an uploaded matrix or list whose site columns are empty is loaded, just not mapped: say so
            status = ("Loaded, but no site mapping: 0 points mapped, 0 verified (fill the Site object reference and "
                      "Verified columns)" if loaded else "None loaded: 0 points mapped, 0 verified")
            out.append(("Current BMS point list", status,
                        "Which points exist, so the 4 AI safety points (AI-EN, AI-HB, BMS-PRI, FIRE) and every write "
                        "cannot be checked; AI control cannot start"))
        return out

    def constraint_rows(self) -> list[dict]:
        """Constraints the manual states (see document_processing.constraints), each with the strategies it affects."""
        out = []
        for c in self.x.constraints or []:
            names = ", ".join(f"#{n} {self.strat[n]['name']}" for n in c["strategies"] if n in self.strat)
            fallback = {"fire_hardwired": "AI release of control", "dated": "All findings"}.get(c["key"], "—")
            out.append({**c, "affects": names or fallback})
        return out

    def guard_rows(self) -> list[dict]:
        """Guard-rail, fallback and success measure of each applicable strategy, and the next step for it."""
        from ..document_processing.manual import sat_reset_bands

        _GENERIC = "generic – engineer to confirm"
        manual_by_s: dict[int, list[str]] = {}
        for c in self.x.constraints or []:
            for n in c.get("strategies") or []:
                manual_by_s.setdefault(n, []).append(c.get("title") or c.get("detail") or "")
        sp = (self.R.get("corr") or [])
        comfort = next((c for c in sp if c.get("key") == "comfort"), None)
        if comfort and comfort.get("manual") and comfort["manual"] != "Not stated":
            manual_by_s.setdefault(2, []).append(f"Manual: {comfort['manual']}")
        bands = sat_reset_bands(self.R.get("manText") or "")
        if bands:
            parts = []
            if "cooling" in bands:
                lo, hi = bands["cooling"]
                parts.append(f"cooling SAT {lo:g}–{hi:g} °C")
            if "heating" in bands:
                lo, hi = bands["heating"]
                parts.append(f"heating SAT {lo:g}–{hi:g} °C")
            if parts:
                manual_by_s.setdefault(3, []).append("Manual: " + "; ".join(parts))
        chw_blocked = any(c.get("key") == "chw_setpoint" for c in (self.x.constraints or []))
        out = []
        for s in self.app_s:
            running = s["status"] in ("active", "unverified")
            man_notes = list(manual_by_s.get(s["n"]) or [])
            g_txt = s.get("guard") or ""
            # #7: never imply the BMS can write CHW-STSP when the manual forbids it (Fix 8).
            if s["n"] == 7 and chw_blocked:
                g_txt = ""
                if not any("cannot be changed" in (n or "").lower() or "chw" in (n or "").lower() for n in man_notes):
                    man_notes.insert(0, "Chilled water setpoint cannot be changed from the BMS")
            if man_notes and g_txt:
                guard = f"{'; '.join(man_notes)} ({_GENERIC}: {g_txt})"
            elif man_notes:
                guard = "; ".join(man_notes)
            elif g_txt:
                guard = f"{_GENERIC}: {g_txt}"
            else:
                guard = "—"
            fb = f"{_GENERIC}: {s['fb']}" if s.get("fb") else "—"
            kpi = f"{_GENERIC}: {s['kpi']}" if s.get("kpi") else "—"
            out.append({"n": s["n"], "name": s["name"], "guard": guard, "fb": fb, "kpi": kpi,
                        "next": ("Check it runs as described, then keep it" if running else "Build, commission and verify")})
        return out

    def measurement_rows(self) -> list[tuple[str, str]]:
        """The measurement and verification plan: baseline, meters, adjustments, existing metering."""
        f = self.x.energy_facts or {}
        if f.get("period") and f.get("annual_kwh"):
            base = (f"{f['period'].replace(' – ', ' to ')}: {self.fmt(f['annual_kwh'])} kWh from 15-minute interval readings"
                    + (f" (meter {f['meter']})" if f.get("meter") else "") + ". Freeze this period as the baseline before the first change.")
        else:
            base = f"{self.src_txt()}. Freeze the baseline before the first change."
        meters = ["Main electricity meter" + (f" {f['meter']}" if f.get("meter") else "")
                  + ": confirm which loads it supplies before it is used to verify HVAC savings."]
        rows = [("Baseline period", base), ("Meters for verification", meters[0])]
        if self.x.metering:
            rows.append(("Metering already in the BMS (from the manual)",
                         "; ".join(self.x.metering) + ". Confirm what each point covers and that it is trended."))
        else:
            rows.append(("Metering already in the BMS", "None found in the manual; HVAC sub-metering would be needed to verify "
                                                         "savings by strategy."))
        adj = ["weather (heating and cooling degree days)", "operating hours and occupancy", "any non-routine event"]
        if (f.get("gap") or {}).get("dates"):
            adj.append("the missing readings (" + ", ".join(d.rsplit(" ", 1)[0] for d in f["gap"]["dates"]) + f" {f['gap']['dates'][0][-4:]})")
        rows.append(("Adjustments", "Normalise the baseline for " + "; ".join(adj) + ". Log changes after the baseline is frozen."))
        rows.append(("Method", "ASHRAE Guideline 14: model the baseline, check it against its fit limits, then compare the "
                               "adjusted baseline with measured use after each strategy goes live."))
        return rows

    _TIMING = {"0": "Weeks 0–4", "1": "Months 1–3", "2": "Months 3–6", "3": "Months 6–12", "4": "From month 1, continuing"}

    def _phase_owner(self, row: dict) -> tuple[str, str]:
        """Owner (by discipline) and indicative timing of a roadmap phase. Timing is a planning assumption, not data."""
        ph = row["ph"]
        if ph.startswith("0"):
            return "Controls engineer", self._TIMING["0"]
        if ph.startswith("Tariff"):
            return "Electrical engineer / energy retailer", "Months 1–3"
        owners = list(dict.fromkeys(DOMAIN_DISCIPLINE.get(d, "BMS controls") for d in row.get("doms") or []))
        return " · ".join(owners) or "BMS controls", self._TIMING.get(ph[:1], "To be agreed")

    def safety_rows(self) -> list[dict]:
        return [x for x in self.R["safe"] if x["s"] == 0]

    def approvals(self) -> list[tuple[str, str]]:
        """Engineering approvals the findings call for (discipline, what to approve)."""
        R = self.R
        out: list[tuple[str, str]] = []
        sm = self.safe_missing()
        if sm:
            out.append(("Controls engineer", f"Design and installation of {len(sm)} safety point{'s' if len(sm) != 1 else ''} "
                                             "(Phase 0) before any supervisory write"))
        if R["conf"]:
            out.append(("Controls engineer", f"Arbitration rules for {len(R['conf'])} point{'s' if len(R['conf']) != 1 else ''} "
                                             "written by more than one strategy"))
        if self.app_s:
            out.append(("Mechanical engineer / OEM", "Setpoint bands, reset limits and plant constraints for the "
                                                     f"{len(self.app_s)} applicable strategies"))
        na_ids: list[int] = []
        if 14 in self.strat and self.strat[14].get("status") != "na" and any(
            c.get("key") == "chw_setpoint" for c in (self.x.constraints or [])
        ):
            na_ids.append(14)
        if 15 in self.strat and self.strat[15].get("status") != "na" and any(
            c.get("key") == "tower_plc" for c in (self.x.constraints or [])
        ):
            na_ids.append(15)
        if na_ids:
            na_check = [f"#{n} {self.strat[n]['name']}" for n in na_ids]
            out.append(("Mechanical engineer", f"Confirm N/A status for {', '.join(na_check)} against as-built plant"))
        if any(P.get("items") and P["capex"] > 0 for P in self.F["phases"]):
            out.append(("Electrical engineer", "Power factor correction and metering at the main switchboard"))
        out.append(("Facility manager / owner", "Operating schedule, comfort bands and the change-control procedure"))
        out.append(("M&V lead", "Baseline and measurement plan to ASHRAE Guideline 14 before go-live"))
        return out

    def fin_assumptions(self) -> list[tuple[str, str, str]]:
        """Financial assumptions behind the forecast (assumption, value, source)."""
        R, F, A, f = self.R, self.F, self.A, self
        c = R["costSrc"]
        tariff = ("Cost column of the utility bills" if c["bills"] else "building manual" if c["manual"]
                  else "energy rate entered in Site settings (no Cost column in the bills)"
                  if self._site_class("Energy rate") == "entered"
                  else "estimated from the energy rate (no Cost column)")
        rate = f"{self.cur}{f.fmt(R['rate'], 3)}/kWh blended" if isfin(R.get("rate")) else "—"
        if not c["bills"] and not c["manual"] and (self._site_class("Energy rate") == "assumed" or not self.priced):
            rate, tariff = "Not supplied", "TARIFF NEEDED — enter the tariff and demand charges, or upload bills with a Cost column"
        area = R["S"]["area"] or 0
        rows = [
            ("Tariff source", rate, tariff),
            ("Tariff escalation", f"{f.fmt(A['esc'] * 100, 1)}% a year", "Project assumptions"),
            ("Discount rate", f"{f.fmt(A['disc'] * 100, 1)}%", "Project assumptions"),
            ("Analysis period", f"{jsstr(A['yrs'])} years", "Project assumptions"),
            ("Year-1 savings", "60% while the phases roll out", "Engine rule"),
            ("Platform fee", (f"{self.cur}{f.fmt(A['plat'], 2)}/m²·yr = {self.cap(F['opex'])}/yr" if area > 0
                              else f"{self.cur}{f.fmt(A['plat'], 2)}/m²·yr (floor area not stated)"), "Project assumptions"),
            ("Grid emission factor", f"{f.fmt(A['grid'], 3)} kg CO₂e/kWh",
             "NSW grid electricity (Scope 2); change it in the project assumptions" if abs(A["grid"] - 0.64) < 1e-9
             else "Indian grid electricity (CEA); change it in the project assumptions" if abs(A["grid"] - 0.71) < 1e-9
             else "UK grid electricity; change it in the project assumptions" if abs(A["grid"] - 0.208) < 1e-9
             else "Project assumptions"),
        ]
        if R.get("totG"):
            rows.append(("Gas emission factor", f"{f.fmt(A['gasCo2'], 3)} kg CO₂e/kWh", "Project assumptions"))
        if self.no_cap:
            rows.append(("Capital costs", "Excluded (no-capex mode)", "Project assumptions"))
        else:
            rows.append(("Capital costs", f"{self.cur}{f.fmt(A['pt'])} per point, {self.cur}{f.fmt(A['cx'])} commissioning "
                                          f"per strategy, {self.cur}{f.fmt(A['tar'])} tariff works", "Project assumptions"))
        rows.append(("Savings cap", "30% of site energy; strategy values combine multiplicatively", "Engine rule"))
        return rows

    def conclusion(self) -> Markup:
        R, rec, qa = self.R, self.rec(), self.qa()
        sm = self.safe_missing()
        s = Markup("{} scores <b>{}/100</b> under {} with a {} operating maturity. ").format(
            R["S"]["name"], jsstr(R["overall"]), self.B["short"], qa["mat"][1].lower())
        if self.quantified and not self.priced:
            s += Markup("Savings in money are <b>TARIFF NEEDED</b> (the electricity tariff has not been supplied); ")
        elif self.quantified and (self.R["totK"] + (self.R.get("totG") or 0)) > 0 and not self.priced:
            s += Markup("The identified measures can save about <b>{} kWh a year</b>; ").format(
                self.fmt(self.R["totK"] + (self.R.get("totG") or 0)))
        elif self.quantified and self.F["sav"] > 0:
            s += Markup("The identified measures are worth <b>{} a year</b>; ").format(self.short(self.F["sav"]))
        elif not self.quantified:
            s += Markup("Savings are <b>NOT QUANTIFIED</b> until an energy baseline is supplied; ")
        s += Markup("{} of {} required BMS points are missing").format(R["missN"], R["reqN"])
        if sm:
            s += Markup(" and {} safety point{} must be added before any supervisory write").format(
                len(sm), "s" if len(sm) != 1 else "")
        s += Markup(". Recommendation: <b>{}</b> — {}").format(rec["t"].replace("Recommend: ", ""), rec["d"])
        return s

    def evidence_summary(self) -> str:
        E = self.x.evidence or {}
        P = E.get("points") or {}
        if not P:
            return ""
        assumed = [r["input"] for r in E.get("site") or [] if r["class"] == "assumed"]
        return (f"Points: {P.get('verified', 0)} verified, {P.get('mapped', 0)} mapped, {P.get('auto_mapped', 0)} auto-mapped, "
                f"{P.get('missing', 0)} missing. Energy baseline: {(E.get('energy') or {}).get('class', '—')}"
                f" ({(E.get('energy') or {}).get('note', '')}). "
                + (f"Assumed defaults: {', '.join(assumed)}." if assumed else "No input rests on an assumed default."))

    def energy_rows(self) -> list[tuple]:
        """The energy and tariff table plus gas and expenditure rows."""
        R, F, f = self.R, self.F, self
        rows = list(self.qa()["energy"])
        G = R["gas"]
        if G["annual"]:
            rows.insert(1, ("Gas consumption", f.fmt(G["annual"]) + " kWh",
                            f.fmt(G["annual"] - (R.get("totG") or 0)) + " kWh after",
                            chip("info", f.pct(div(R.get("totG") or 0, G["annual"])) + " reducible")))
        if not self.priced:
            rows.append(("Annual expenditure", TARIFF_NEEDED, "—", chip("na", "Tariff needed")))
            return rows
        rows.append(("Annual expenditure", f.short(R["cost"]), f.short(R["cost"] - F["sav"]) + " after",
                     chip("info", "−" + f.short(F["sav"]) + "/yr")))
        return rows

    def bms_rows(self) -> list[tuple]:
        """The BMS table (it has read and write coverage) plus the missing points."""
        R = self.R
        rows = list(self.qa()["bms"])
        rows.insert(2, ("Points missing", f"{R['missN']} of {R['reqN']}", "0",
                        chip("ok", "None") if not R["missN"] else chip("crit", "Gap") if R["missN"] / max(1, R["reqN"]) > 0.1
                        else chip("warn", "Watch")))
        return rows

    def qa(self) -> dict:
        R, F, B, f = self.R, self.F, self.B, self
        cnt = R["cnt"]
        req = cnt[0] + cnt[1] + cnt[2]

        def st(k: str) -> int:
            return sum(1 for s in self.app_s if s["status"] == k)

        act = st("active") + st("unverified")

        def rate(good: Any, mid: Any) -> Markup:
            return chip("ok", "On target") if good else chip("warn", "Watch") if mid else chip("crit", "Gap")

        bench = R["S"]["bench"]
        eui_r = R["EUI"] / bench if isfin(R["EUI"]) else math.nan
        lf_d = R["LF"] - R["expLF"] if isfin(R["LF"]) else math.nan
        contract = R["M"].get("contract")
        cd = R["maxKva"] / contract if contract and R["maxKva"] > 0 else math.nan
        area = R["S"]["area"] or 0
        rows_ = R.get("rows") or []
        kws = [r["kw"] for r in rows_ if isfin(r.get("kw", math.nan))]
        if kws and not any(isfin(r.get("kva", math.nan)) for r in rows_):
            # the source gives kW only: show the metered kW, not the engine's kW ÷ 0.95 estimate of kVA
            peak = f"{f.fmt(max(kws), 1)} kW"
        elif isfin(cd):
            peak = f"{f.fmt(R['maxKva'])} / {f.fmt(contract)} kVA"
        else:
            peak = f.fmt(R["maxKva"]) + " kVA" if R["maxKva"] > 0 else "—"
        energy = [
            ("Annual consumption", f.fmt(R["annual"]) + " kWh", f.fmt(F["projAnnual"]) + " kWh after",
             chip("info", f.pct(F["stratK"] / R["annual"] if R["annual"] else 0) + " reducible")),
            ("Energy use intensity", f.fmt(R["EUI"]) + " kWh/m²" if isfin(R["EUI"]) else "—", "≤ " + f.fmt(bench),
             rate(eui_r <= 1, eui_r <= 1.1) if isfin(eui_r) else chip("na", "No area")),
            ("Load factor (24 h)", f.fmt(R["LF"], 2) if isfin(R["LF"]) else "—", "≈ " + f.fmt(R["expLF"], 2),
             rate(lf_d <= 0.03, lf_d <= 0.08) if isfin(lf_d) else chip("na", "No demand")),
            ("Average power factor", f.fmt(R["avgPF"], 2) if isfin(R["avgPF"]) else "—", "≥ 0.98",
             rate(R["avgPF"] >= 0.98, R["avgPF"] >= 0.95) if isfin(R["avgPF"]) else chip("na", "No PF data")),
            ("Peak demand vs contract", peak, "80–95% of contract",
             rate(0.8 <= cd <= 0.95, cd >= 0.7) if isfin(cd) else chip("na", "No contract")),
            ("Seasonal swing", f.pct(R["swing"]) if isfin(R["swing"]) else "—", "≤ 30%",
             rate(R["swing"] <= 0.3, R["swing"] <= 0.45) if isfin(R["swing"]) else chip("na", "—")),
            # without a tariff or a floor area there is no cost intensity: say which is missing, not "−0%"
            ("Energy cost intensity", self.cur + f.fmt(R["cost"] / area) + "/m²" if area > 0 and self.priced else "—",
             self.cur + f.fmt((R["cost"] - F["sav"]) / area) + "/m² after" if area > 0 and self.priced else "—",
             chip("info", "−" + f.pct(F["sav"] / R["cost"] if R["cost"] else 0)) if area > 0 and self.priced
             else chip("na", "Tariff needed") if not self.priced else chip("na", "No area")),
        ]
        mapped = cnt[1] + cnt[2]
        rp = R["rPtsN"]
        n_ctrl, n_closed = len(self.ctrl), len(self.closed)
        n_safe, n_safe_m = len(R["safeOk"]), len(R["safeMapped"])
        n_app = len(self.app_s)
        bms = [
            (f"Required points ({B['short']})", f.fmt(req), "—", chip("info", f"{cnt[3]} N/A")),
            ("Points mapped", f"{mapped} ({f.pct(mapped / req if req else 0)})", "≥ 90%",
             rate(req and mapped / req >= 0.9, req and mapped / req >= 0.7)),
            ("Points verified", f"{cnt[2]} ({f.pct(cnt[2] / req if req else 0)})", "100% before writes",
             rate(req and cnt[2] / req >= 0.9, req and cnt[2] / req >= 0.5)),
            ("Read points mapped", f"{R['senMapped']} / {rp}", "all",
             rate(rp and R["senMapped"] / rp >= 0.9, rp and R["senMapped"] / rp >= 0.7)),
            ("Write coverage (weighted)", f.pct(R["outCov"]), "≥ 90%", rate(R["outCov"] >= 0.9, R["outCov"] >= 0.7)),
            ("Closed-loop strategies", f"{n_closed} / {n_ctrl}", "all",
             rate(n_ctrl and n_closed == n_ctrl, n_ctrl and n_closed / n_ctrl >= 0.6)),
            ("G36 safety & alarm points" if self.g3 else "AI safety points", f"{n_safe_m} / {n_safe}", "all",
             rate(n_safe_m == n_safe, False)),
            ("Strategies running", f"{act} / {n_app}", f"{st('ready')} ready · {st('partial')} partial · {st('blocked')} blocked",
             rate(n_app and act / n_app >= 0.75, n_app and act / n_app >= 0.5)),
        ]
        if R.get("g36"):
            bms.append(("G36 §5 clauses point-ready", f"{R['g36']['ready']} / {R['g36']['tot']}", "≥ 90%",
                        rate(R["clauseReady"] >= 0.9, R["clauseReady"] >= 0.6)))

        corr = {c["key"]: c for c in R["corr"]}
        Q = []
        h = corr["hours"]
        Q.append({"th": "Operating regime", "lv": ("ok", "Strong") if h["ok"] else ("crit", "Weak"), "f": h["verdict"],
                  "e": f"Manual: {h['manual']}. Bills: {h['data']}. Points: {h['points']}."})
        cf = corr["comfort"]
        # a reset range outside the design band is Weak, not Strong or "within design band"
        if cf.get("band") and not cf["ok"]:
            cf_lv = ("crit", "Weak")
        else:
            cf_lv = ("ok", "Strong") if cf["ok"] else ("warn", "Partial")
        Q.append({"th": "Comfort setpoint policy", "lv": cf_lv, "f": cf["verdict"],
                  "e": f"Manual: {cf['manual']}. Reference: {B['zoneStd']}."})
        sq = corr["seq"]
        fixed = sq.get("fixed") or []
        Q.append({"th": "Sequences vs G36 intent" if self.g3 else "Sequences vs design intent",
                  "lv": ("ok", "Strong") if not fixed else ("warn", "Partial") if sq.get("ready") else ("crit", "Weak"),
                  "f": (f"{len(fixed)} of {n_ctrl} control strategies run on fixed values ({', '.join('#' + jsstr(n) for n in fixed)}). "
                        f"{sq['verdict']}") if fixed else "Documented sequences match the design.",
                  "e": f"Reference: {B['resetStd']}."})
        conf = R["conf"]
        conf_def = sum(1 for c in conf if str(c.get("rule") or "").strip())
        if conf:
            detail = ("arbitration rules are defined but not yet confirmed in the BMS" if conf_def == len(conf)
                      else f"{len(conf) - conf_def} have no arbitration rule")
            gov = f"{len(conf)} points have more than one writer; {detail}."
        else:
            gov = "Every write point has a single owner."
        Q.append({"th": "Control governance",
                  "lv": ("ok", "Strong") if not conf else ("warn", "Partial") if conf_def == len(conf) else ("crit", "Weak"),
                  "f": gov, "e": "G36 assigns each output to one sequence." if self.g3 else "Write Conflicts sheet of the AIRAH matrix."})
        sf_r = n_safe_m / n_safe if n_safe else 0
        if sf_r >= 1:
            sf = ("All protective and alarm inputs referenced by §5 sequences are mapped." if self.g3
                  else "Enable, hand-back and priority points are in place for supervised AI writes.")
        else:
            if self.g3:
                sf = f"Protective sequences cannot be verified: {n_safe - n_safe_m} safety or alarm points missing."
            else:
                miss = [f"{x['tag']} {x.get('detail') or 'listed, not mapped'}"
                        for x in R["safe"] if x["s"] == 0]
                sf = ("Supervisory control cannot start safely: "
                      + (", ".join(miss) if miss else f"{n_safe - n_safe_m} safety points missing") + ".")
        Q.append({"th": "Protection & alarms" if self.g3 else "AI safety layer",
                  "lv": ("ok", "Strong") if sf_r >= 1 else ("warn", "Partial") if sf_r >= 0.6 else ("crit", "Weak"), "f": sf,
                  "e": "G36 §4 protective inputs; §5 alarms." if self.g3 else "Matrix write rule: priority 13, release on heartbeat loss."})
        vr = cnt[2] / req if req else 0
        Q.append({"th": "Data quality & verification",
                  "lv": ("ok", "Strong") if vr >= 0.9 else ("warn", "Partial") if vr >= 0.5 else ("crit", "Weak"),
                  "f": f"{f.pct(vr)} of required points are verified end to end; {cnt[1]} are mapped but unchecked and {cnt[0]} are missing.",
                  "e": f"Reference: {B['verifyStd']}."})
        mt = corr["maint"]
        Q.append({"th": "Maintenance regime", "lv": ("ok", "Strong") if mt["ok"] else ("warn", "Partial"),
                  "f": f"{mt['manual']}. {mt['verdict']}", "e": mt["points"] + "."})
        man = R.get("manText") or ""
        # an energy target, not the word "target" in general ("to target a variety of applications" is not one): D13
        tgt = test(r"energy[^.\n]{0,40}target|target[^.\n]{0,40}(energy|kWh|consumption)|NABERS|star rating|energy KPI", man) \
            and not test(r"no (energy )?targets?", man)
        # NaN comparisons are false in both languages, so a missing EUI falls through to "Weak" as it did in the app
        Q.append({"th": "Energy management & M&V",
                  "lv": ("ok", "Strong") if tgt and eui_r <= 1 else ("warn", "Partial") if tgt or eui_r <= 1.1 else ("crit", "Weak"),
                  "f": ("Energy targets are documented." if tgt else "No energy targets are set in the manual.") + " Intensity is "
                       + (f.fmt(abs(eui_r - 1) * 100) + "% " + ("above" if eui_r > 1 else "below") if isfin(eui_r) else "not comparable to")
                       + " the benchmark.",
                  "e": "Savings to be measured to ASHRAE Guideline 14."})
        sc = {"Strong": 2, "Partial": 1, "Weak": 0}
        qs = sum(sc[q["lv"][1]] for q in Q) / (len(Q) * 2)
        mat = ("ok", "Managed") if qs >= 0.75 else ("warn", "Developing") if qs >= 0.45 else ("crit", "Reactive")
        weak = [q["th"].lower() for q in Q if q["lv"][1] == "Weak"]
        strong = sum(1 for q in Q if q["lv"][1] == "Strong")
        summary = f"{strong} of {len(Q)} areas are strong" + (f"; the weakest are {', '.join(weak)}" if weak else "") + ". " + (
            "The building is run on fixed schedules and setpoints, so most savings depend on enabling sequences rather than new plant."
            if mat[1] == "Reactive" else
            "The control foundations exist but sequences, verification and governance need to be completed before optimisation can be trusted."
            if mat[1] == "Developing" else
            "Operations are well documented and verified; optimisation can proceed with normal commissioning.")
        return {"energy": energy, "bms": bms, "Q": Q, "mat": mat, "summary": summary}

    # ------------------------------------------------------------ gap analysis

    @property
    def rs(self) -> list[dict]:
        return [s for s in self.R["strat"] if s["status"] != "out"]

    @property
    def out_s(self) -> list[dict]:
        return [s for s in self.R["strat"] if s["status"] == "out"]

    def gaps_for(self, k: str) -> list[dict]:
        return [g for g in self.R["gaps"] if g["layer"] == k]

    def gap_info(self, g: dict) -> dict:
        """Discipline and verification requirement of a gap (from the stored gap register), matched by position."""
        meta = self.x.gap_meta or []
        i = next((i for i, x in enumerate(self.R["gaps"]) if x is g), -1)
        return meta[i] if 0 <= i < len(meta) else {"discipline": "", "verification": ""}

    def gap_value(self, g: dict) -> Markup:
        f = self
        if g.get("cost", 0) > 0:
            if self.priced:
                s = Markup(escape(f.money(g["cost"]))) + "/yr"
                if g.get("kwh"):
                    s += Markup('<br><span class="meta">{} kWh{}</span>').format(f.fmt(g["kwh"]), " elec" if g.get("gkwh") else "")
            elif g.get("kwh"):  # no tariff: the energy is real, the money is not
                s = Markup("{} kWh/yr{}").format(f.fmt(g["kwh"]), " elec" if g.get("gkwh") else "")
            else:
                s = Markup(escape(f.money(g["cost"])))
            if g.get("gkwh"):
                s += Markup('<br><span class="meta">{} kWh gas</span>').format(f.fmt(g["gkwh"]))
            if g.get("wkl"):
                s += Markup('<br><span class="meta">{} kL water</span>').format(f.fmt(g["wkl"]))
            return s
        if (g.get("unlock") or 0) > 0:
            return Markup('<span class="meta">unlocks<br>{}</span>').format(f.short(g["unlock"]))
        return Markup('<span class="meta">{}</span>').format(g.get("note") or "enabler")

    def domains(self) -> list[tuple[str, float, int]]:
        order: list[str] = []
        for s in self.R["strat"]:
            if s["dom"] not in order:
                order.append(s["dom"])
        ds = self.R["domScore"]
        keys = [d for d in order if d in ds] + [d for d in ds if d not in order]
        return [(d, ds[d], sum(1 for s in self.app_s if s["dom"] == d)) for d in keys]

    def write_points(self) -> list[dict]:
        return sorted(self.R["wPts"], key=lambda p: (p["s"], -p["nW"]))

    # ------------------------------------------------------------ detailed gap analysis layout (engine output only)

    @property
    def gfw(self) -> str:
        return (self.x.run_evidence or {}).get("framework") or self.basis

    @cached_property
    def gap_reg(self) -> dict[str, dict]:
        return {r["id"]: r for r in self.x.gap_rows or []}

    def gap_id(self, g: dict) -> str:
        """Register ID of an engine gap: the stored gaps are numbered by their position in the engine result."""
        i = next((i for i, x in enumerate(self.R["gaps"]) if x is g), -1)
        return f"{self.gfw}-G{i + 1:03d}" if i >= 0 else "—"

    def gap_row(self, g: dict) -> dict:
        return self.gap_reg.get(self.gap_id(g)) or {}

    @staticmethod
    def layer_status(s: float) -> tuple[str, str]:
        return ("ok", "Effective") if s >= 75 else ("warn", "Partial") if s >= 55 else ("crit", "Ineffective")

    def layer_cards(self) -> list[dict]:
        """Scorecard per layer: the engine score and its explanation, a coverage figure and two counts, each named for
        what it counts. Nothing here is scored; the counts come from the engine result."""
        R, why = self.R, self.why()
        app = [s for s in self.rs if s.get("app")]
        cov = [g for g in R["subArr"] if g["cov"] is not None]
        w = jsum(g["w"] for g in cov)
        n_app, n_ctrl = len(self.app_s), len(self.ctrl)
        figs = {
            "D": (R["roleComp"], "strategy logic complete",
                  sum(1 for s in app if not s.get("missingRoles") and not s.get("docMissing")),
                  f"of {len(app)} strategies fully specified", sum(len(s.get("missingRoles") or []) for s in app),
                  "required roles missing"),
            "S": (self.active / n_app if n_app else None, "applicable strategies running", self.active,
                  f"of {n_app} strategies active", sum(1 for s in self.app_s if s["status"] == "blocked"), "strategies blocked"),
            "B": (jsum(g["v"] for g in cov) / w if w else None, "weighted point coverage", sum(g["ver"] for g in R["subArr"]),
                  "points verified", sum(len(g["missing"]) for g in R["subArr"]), "points missing"),
            "N": (R["senMapped"] / R["rPtsN"] if R["rPtsN"] else None, "read points mapped", R["senVer"],
                  f"of {R['rPtsN']} read points verified", R["rPtsN"] - R["senMapped"], "read points not mapped"),
            "C": (R["outCov"], "write coverage (weighted)", len(self.closed), f"of {n_ctrl} control loops closed",
                  sum(1 for p in R["wPts"] if p["s"] == 0), "write points not mapped"),
        }
        out = []
        for lay in self.layers:
            k = lay["k"]
            s = R["scores"][k]
            c, cl, ok, okl, miss, missl = figs[k]
            out.append({"k": k, "name": lay["name"], "sub": lay["sub"], "score": s, "status": self.layer_status(s),
                        "why": why[k], "cov": c, "cov_lab": cl, "ok": ok, "ok_lab": okl, "miss": miss, "miss_lab": missl,
                        "gaps": len(self.gaps_for(k))})
        return out

    def ai_readiness(self) -> tuple[str, str, str]:
        """Supervisory AI writes are never shown as ready while a mandatory safety point is missing or unverified."""
        safe = [x for x in self.R["safe"] if x["s"] != 3]
        miss = [x["tag"] for x in safe if x["s"] == 0]
        unver = [x["tag"] for x in safe if x["s"] == 1]
        what = "G36 safety and alarm points" if self.g3 else "AI safety points"
        if miss:
            return ("crit", "Not ready", f"{len(miss)} of {len(safe)} {what} missing ({', '.join(miss)}); no supervisory "
                                         "write until they are mapped and verified.")
        if unver:
            are = "is" if len(unver) == 1 else "are"
            return ("warn", "Conditional", f"All {what} are mapped, but {len(unver)} {are} not verified on site "
                                           f"({', '.join(unver)}); verify before enabling supervisory writes.")
        return ("ok", "Safety layer verified", f"All {len(safe)} {what} are verified; enable writes under the "
                                               "commissioning procedure.")

    def engineering_summary(self) -> list[Markup]:
        R, f = self.R, self
        cards = self.layer_cards()
        lo, hi = min(cards, key=lambda c: c["score"]), max(cards, key=lambda c: c["score"])
        P = (self.x.run_evidence or {}).get("points") or {}
        cats = self.x.categories or {}
        out = [Markup("{} scores <b>{}/100</b> under {}. The weakest layer is {} ({}/100) and the strongest is {} "
                      "({}/100).").format(R["S"]["name"], jsstr(R["overall"]), self.B["short"], lo["name"],
                                          jsstr(lo["score"]), hi["name"], jsstr(hi["score"])),
               Markup("<b>{}</b> of {} required BMS points are missing; {} are verified and {} are mapped but not "
                      "verified.").format(R["missN"], R["reqN"], P.get(ev.VERIFIED, 0), P.get(ev.MAPPED_UNVERIFIED, 0))]
        cls, lab, det = self.ai_readiness()
        out.append(Markup("Supervisory AI control: <b>{}</b>. {}").format(lab, det))
        n = len(self.x.gap_rows or [])
        sev = ", ".join(f"{cats[k]} {k}" for k in ("Critical", "High", "Medium", "Low", "Informational") if cats.get(k))
        val = (Markup("an indicative annual opportunity of <b>{}</b>").format(f.money(R["totC"])) if self.quantified and self.priced
               else Markup("an indicative saving of <b>{} kWh a year</b>; the money value is <b>TARIFF NEEDED</b>").format(f.fmt(R["totK"]))
               if self.quantified
               else Markup("savings <b>{}</b> ({})").format(NOT_QUANTIFIED, (self.x.quant or {}).get("label", "")))
        out.append(Markup("{} gaps and findings ({}), with {}.").format(n, sev or "none", val))
        return out

    def subsystem_rows(self) -> list[dict]:
        out = []
        for g in self.R["subArr"]:
            mapped = g["map"] - g["ver"]
            out.append({"name": g["name"], "n": g["n"], "ver": g["ver"], "mapped": mapped, "missing": len(g["missing"]),
                        "na": g["na"], "cov": g["cov"],
                        "top": [m["tag"] for m in sorted(g["missing"], key=lambda m: -m["uses"])[:4]]})
        return out

    def subsystem_chart(self) -> Markup:
        rows = self.subsystem_rows()
        if not rows:
            return Markup('<p class="meta">No subsystems in this analysis.</p>')
        seg = (("ver", ev.VERIFIED, "Verified"), ("mapped", ev.MAPPED_UNVERIFIED, "Mapped, not verified"),
               ("missing", ev.MISSING, "Missing"), ("na", ev.NOT_APPLICABLE, "N/A"))
        h = ['<div class="gcov" role="img" aria-label="Point coverage by subsystem">']
        for r in rows:
            n = r["n"] or 1
            bar = "".join(f'<span style="width:{r[k] * 100 / n:.3f}%;background:{charts.STATUS_COLOR[s]}" '
                          f'title="{lab}: {r[k]}">{r[k] if r[k] * 100 / n >= 7 else ""}</span>' for k, s, lab in seg if r[k])
            pct = self.pct(r["cov"]) if r["cov"] is not None else "N/A"
            h.append(f'<div class="gcov-r"><div class="gcov-l">{escape(r["name"])}</div><div class="gcov-b">{bar}</div>'
                     f'<div class="gcov-v">{pct}</div></div>')
        h.append('<div class="legend">' + "".join(f'<span><i style="background:{charts.STATUS_COLOR[s]}"></i>{lab}</span>'
                                                 for _, s, lab in seg) + '<span>· weighted coverage on the right</span></div>')
        h.append("</div>")
        return Markup("".join(h))

    def domain_chart(self) -> Markup:
        rows = [(f"{d} ({n})", val, charts.score_color(val * 100)) for d, val, n in self.domains()]
        return charts.hbars(rows, lambda v: self.pct(v), width=640, label_w=230, aria="Weighted delivery by domain",
                            max_v=1)

    def sensor_rows(self) -> list[dict]:
        """Read points of applicable strategies that are not verified: what is missing as evidence and what to do."""
        E, meta = self.x.run_evidence or {}, self.x.point_meta or {}
        reg: dict[str, dict] = {}
        for s in E.get("strategies", []):
            if not s.get("applicable"):
                continue
            for p in s["points"]:
                if p.get("rw") != "R" or p["status"] in (ev.VERIFIED, ev.NOT_APPLICABLE):
                    continue
                r = reg.setdefault(p["tag"], {"tag": p["tag"], "desc": p.get("desc") or "", "status": p["status"],
                                              "auto": p.get("auto_mapped"), "site_ref": p.get("ref") or "",
                                              "safety": p.get("safety"), "roles": [], "uses": []})
                if p.get("role") and p["role"] not in r["roles"]:
                    r["roles"].append(p["role"])
                r["uses"].append(s["n"])
        need = {ev.MISSING: "BMS object and a live value", ev.MAPPED_UNVERIFIED: "Site check of the live value",
                ev.INFERRED: "Register entry or site check", ev.CONFLICTING: "Resolution of the conflicting sources"}
        act = {ev.MISSING: "Map to the BACnet object; install the sensor if absent.",
               ev.MAPPED_UNVERIFIED: "Check the live value against a reference instrument; mark Verified.",
               ev.INFERRED: "Confirm in the BMS point list, then verify on site.",
               ev.CONFLICTING: "Resolve the conflict, then verify on site."}
        order = {ev.MISSING: 0, ev.CONFLICTING: 1, ev.INFERRED: 2, ev.MAPPED_UNVERIFIED: 3}
        out = []
        for r in reg.values():
            m = meta.get(r["tag"]) or {}
            st = r["status"]
            mapping = ("Not mapped" if st == ev.MISSING else "Auto-mapped" if r["auto"] else
                       "Mapped" if st == ev.MAPPED_UNVERIFIED else self.status_label(st))
            action = act.get(st, "Verify on site.")
            if st == ev.MISSING and (m.get("obj") or "") in ("API", "Data object"):
                action = "Set up the data integration."
            out.append({**r, "sub": m.get("sub") or "—", "obj": m.get("obj") or "", "mapping": mapping,
                        "verification": "Not verified", "need": need.get(st, "Site check"), "action": action})
        return sorted(out, key=lambda r: (order.get(r["status"], 9), -len(r["uses"]), r["tag"]))

    def control_summary(self) -> dict:
        R = self.R
        w = R["wPts"]
        applicable = [p for p in w if p["s"] != 3]
        conf = R["conf"]
        open_loops = [{"n": s["n"], "name": s["name"],
                       "why": ", ".join(x for x, ok in (("outputs not mapped", s["outsMapped"]),
                                                        ("feedback not mapped", s["fbMapped"])) if not ok)}
                      for s in self.ctrl if not (s["outsMapped"] and s["fbMapped"])]
        return {"write_total": len(applicable), "write_mapped": sum(1 for p in applicable if p["s"] >= 1),
                "write_verified": sum(1 for p in applicable if p["s"] == 2),
                "write_missing": [p for p in applicable if p["s"] == 0],
                "conf": len(conf), "conf_defined": sum(1 for c in conf if str(c.get("rule") or "").strip()),
                "loops": len(self.ctrl), "closed": len(self.closed), "open": open_loops,
                "out_mapped": sum(1 for s in self.ctrl if s["outsMapped"]),
                "fb_mapped": sum(1 for s in self.ctrl if s["fbMapped"]),
                "conflicts": (self.x.run_evidence or {}).get("conflicts") or [], "ai": self.ai_readiness()}

    HORIZONS = ("Immediate", "Short term", "Medium term", "Long term")

    def action_rows(self) -> list[dict]:
        """The corrective-action register: every gap and finding with its action, horizon and dependencies. A
        dependency is derived from the data: safety points come before any strategy or write, and a missing point's
        own gap comes before the strategy that needs it."""
        rows = self.x.gap_rows or []
        safety = [r["id"] for r in rows if str(r.get("rule") or "").startswith("G1")]
        tag_gap = {r["tag"]: r["id"] for r in rows if r.get("tag")}
        out = []
        for r in rows:
            is_safe = r["id"] in safety or r.get("severity") == "Critical"
            deps: list[str] = []
            if not is_safe and safety and (r.get("strategy") or r.get("layer") == "C"):
                deps += [x for x in safety if x != r["id"]]
            if r.get("strategy"):
                deps += [tag_gap[t] for t in (r.get("missing") or []) if t in tag_gap and tag_gap[t] != r["id"]]
            deps = list(dict.fromkeys(deps))
            if r.get("value") and r["value"] > 0:
                val = self.qmoney(r["value"]) + "/yr"
            elif r.get("unlock") and r["unlock"] > 0:
                val = "unlocks " + self.qmoney(r["unlock"])
            else:
                val = "enabler"
            out.append({"id": r["id"], "title": r["title"], "action": r.get("action") or "—",
                        "horizon": r.get("priority") if r.get("priority") in self.HORIZONS else "Long term",
                        "severity": r.get("severity") or "", "discipline": r.get("discipline") or "—",
                        "verification": r.get("verification") or "—", "deps": deps, "safety": is_safe, "value": val,
                        "status": r.get("status") or "", "source": r.get("source")})
        return out

    def action_groups(self) -> list[dict]:
        rows = self.action_rows()
        return [{"horizon": h, "rows": [r for r in rows if r["horizon"] == h]} for h in self.HORIZONS]

    def energy_baseline_rows(self) -> list[tuple[str, str, Markup]]:
        """Energy baseline (item, value, basis). Basis: Measured (bills), Stated (manual), Calculated (from those),
        Assumed (engine default) or Not supplied; never a zero for missing data."""
        R, f = self.R, self
        c = R["costSrc"]
        src = ("ok", "Measured") if R["billSrc"] == "bills" else ("info", "Stated") if R["billSrc"] == "manual" else None
        rows: list[tuple[str, str, Markup]] = []
        if src:
            rows.append(("Electricity consumption", f.fmt(R["annual"]) + " kWh/yr" +
                         (f" ({c['months']} months{', annualised' if c['months'] < 12 else ''})" if c["bills"] else ""),
                         chip(*src)))
        else:
            rows.append(("Electricity consumption", "Not supplied", chip("na", NOT_QUANTIFIED)))
        G, Wt = R["gas"], R["water"]
        rows.append(("Gas consumption", f.fmt(G["annual"]) + " kWh/yr" if G["annual"] else "Not supplied",
                     chip("ok", "Measured") if G["annual"] else chip("na", "Not supplied")))
        rows.append(("Water consumption", f.fmt(Wt["annual"]) + " kL/yr" if Wt["annual"] else "Not supplied",
                     chip("ok", "Measured") if Wt["annual"] else chip("na", "Not supplied")))
        if self.quantified:
            spend = (("ok", "Measured") if c["bills"] else ("info", "Stated") if c["manual"] else
                     ("warn", "Assumed tariff") if self._site_class("Energy rate") == "assumed" else ("info", "Calculated"))
            if not self.priced:
                spend = ("na", "Tariff needed")
            rows.append(("Annual energy cost", f.money(R["cost"]), chip(*spend)))
            rows.append(("Energy charges / demand charges", f"{f.short(c['energy'])} / {f.short(c['demand'])}",
                         chip("info", "Calculated")))
        else:
            rows.append(("Annual energy cost", NOT_QUANTIFIED, chip("na", "No baseline")))
        tariff = self.fin_assumptions()[0]
        tcls = (("warn", "Not supplied") if tariff[1] == "Not supplied" else ("warn", "Assumed") if tariff[2].startswith("Assumed")
                else ("info", "Calculated") if c["bills"] else ("info", "Stated"))
        rows.append(("Tariff (blended)", tariff[1], chip(*tcls)))
        area = R["S"]["area"] or 0
        rows.append(("Floor area", f.fmt(area) + " m²" if area > 0 else "Not stated",
                     chip("info", "Stated") if area > 0 else chip("na", "Not stated")))
        bench_cls = self._site_class("Benchmark EUI")
        rows.append(("Benchmark intensity", f.fmt(R["S"]["bench"]) + " kWh/m²·yr",
                     chip("warn", "Assumed default") if bench_cls == "assumed" else chip("info", "Stated")))
        rows.append(("Energy use intensity (EUI)", f.fmt(R["EUI"]) + " kWh/m²·yr" if isfin(R["EUI"]) else "Not calculated",
                     chip("info", "Calculated") if isfin(R["EUI"]) else chip("na", "No floor area")))
        return rows

    def finance_rows(self) -> list[tuple[str, str, Markup, str]]:
        """Financial opportunity (item, value, basis, how it is calculated); NOT QUANTIFIED without a baseline."""
        F, A, f, R = self.F, self.A, self, self.R
        if not self.quantified:
            nq = chip("na", "No baseline")
            return [(lab, NOT_QUANTIFIED, nq, "needs an energy baseline (see the note above)") for lab in
                    ("Gross savings identified", "Platform fee", "Net saving", "Investment", "Payback",
                     f"{jsstr(A['yrs'])}-year NPV", "Energy saved", "Carbon avoided")]
        ind = chip("warn", "Indicative") if self.priced else chip("na", "Tariff needed")
        yrs = jsstr(A["yrs"])
        area = R["S"]["area"] or 0
        cmoney = Fmt(R.get("currency") or "£|en-GB").money  # tariff-independent amounts: platform fee, investment
        rows = [("Gross savings identified", f.money(F["sav"]) + ("/yr" if self.priced else ""), ind,
                 "Σ strategy values: OEH 2015/0317 maxima × realisation, combined multiplicatively, capped at 30% of site energy"),
                ("Platform fee", (cmoney(F["opex"]) + "/yr") if area > 0 else "Not calculated (no floor area)",
                 chip("info", "Assumed") if area > 0 else chip("na", "Not stated"),
                 f"{self.cur}{f.fmt(A['plat'], 2)}/m²·yr × floor area (project assumption)"),
                ("Net saving", f.money(F["sav"] - F["opex"]) + ("/yr" if self.priced else ""), ind, "gross savings − platform fee")]
        if self.no_cap:
            rows += [("Investment", "Excluded (no-capex mode)", chip("na", "Excluded"), "project setting"),
                     ("Payback", "Not applicable (no capital cost)", chip("na", "Excluded"), "project setting")]
        else:
            rows += [("Investment", cmoney(F["capex"]), chip("info", "Assumed"),
                      f"{F['ptsTotal']} new points × {self.cur}{f.fmt(A['pt'])} + commissioning per strategy"),
                     ("Payback", self.pay_txt, ind, "year the cumulative cash flow turns positive; year 1 at 60%")]
        ind_e = chip("warn", "Indicative")  # kWh and carbon do not depend on the tariff
        rows += [(f"{yrs}-year NPV", f.money(F["npv"]), ind,
                  f"{f.fmt(A['disc'] * 100)}% discount, savings +{f.fmt(A['esc'] * 100)}%/yr"),
                 (f"Forecast net over {yrs} years", f.money(self.np), ind, "sum of annual net cash after all costs"),
                 ("Energy saved", f.fmt((R.get("totK") or 0) + (R.get("totG") or 0)) + " kWh/yr", ind_e,
                  "electricity" + (" + gas" if R.get("totG") else "") + " from the strategies"),
                 ("Carbon avoided", f.fmt(F["co2Sav"]) + " t CO₂e/yr", ind_e,
                  f"kWh saved × {f.fmt(A['grid'], 3)} kg CO₂e/kWh (assumed grid factor)")]
        return rows

    def final_assessment(self) -> dict:
        R = self.R
        qa = self.qa()
        acts = self.action_rows()
        top = [a for h in self.HORIZONS for a in acts if a["horizon"] == h][:5]
        P = (self.x.run_evidence or {}).get("points") or {}
        sm = self.safe_missing()
        steps: list[str] = []
        if sm:
            steps.append(f"Add and map the {len(sm)} safety point{'s' if len(sm) != 1 else ''} ({', '.join(sm)}) before "
                         "any supervisory write (Phase 0).")
        if R["missN"]:
            steps.append(f"Map the {R['missN']} missing BMS points, starting with those used by the most strategies.")
        if P.get(ev.MAPPED_UNVERIFIED):
            steps.append(f"Verify the {P[ev.MAPPED_UNVERIFIED]} mapped points on site (live value or witnessed command).")
        if R["conf"]:
            steps.append(f"Confirm the arbitration of the {len(R['conf'])} points written by more than one strategy in the BMS.")
        if not self.quantified:
            steps.append("Supply 12 months of utility bills so savings, cost and carbon can be quantified.")
        elif not self.priced:
            steps.append("Supply the electricity tariff (energy rate and demand charges, or bills with a Cost column) so "
                         "spend, savings, payback and NPV can be stated in money.")
        steps.append("Re-run the analysis and regenerate the executive and detailed reports from the same run.")
        return {"overall": R["overall"], "maturity": qa["mat"], "summary": qa["summary"], "layers": self.layer_cards(),
                "ai": self.ai_readiness(), "quantified": self.quantified, "quant": self.x.quant or {},
                "value": R.get("totC"), "top": top, "steps": steps, "gaps": len(acts)}

    def sources(self) -> str:
        R, wb = self.R, self.R["wbInfo"]
        if self.g3:
            src = (f"ASHRAE G36-2021 workbook ({wb['g36P']} points, {wb['g36C']} clauses) traced to the {len(self.rs)} OEH "
                   f"strategies that have a G36 §5 sequence ({wb['P']} points, {wb['L']} links)")
        else:
            src = f"AIRAH traceability matrix ({wb['S']} strategies, {wb['P']} points, {wb['L']} links)"
        bills = "energy figures from the building manual (no bills)" if R["billSrc"] == "manual" else f"{len(R['rows'])} months of bills"
        return f"{src}, {bills}, building user manual · {self.datetime_full}"


# ---------------------------------------------------------------- rendering

@lru_cache
def _env() -> Environment:
    env = Environment(loader=FileSystemLoader(HERE / "templates"), autoescape=select_autoescape(["html"]),
                      trim_blocks=True, lstrip_blocks=True)
    env.globals.update(sev_color=sev_color, sev_chip=sev_chip, prio_chip=prio_chip, st_chip=st_chip, star_txt=star_txt,
                       star_row=star_row, chip=chip, isfin=isfin, js=jsstr, req_ctrl=ref.REQ_CTRL, charts=charts,
                       NOT_QUANTIFIED=NOT_QUANTIFIED, STATUSES=ev.STATUSES)
    return env


def render_html(R: dict, kind: Kind = "exec", *, fragment: bool = False, asset_base: str = "/assets",
                pdf: bool = False, extra: dict | None = None) -> str:
    """fragment=True returns the <article> only, with logo URLs under asset_base; otherwise a self-contained document."""
    v = View(R, asset_base if fragment else None, extra)
    env = _env()
    views = [View(p["R"], asset_base if fragment else None, p["x"]) for p in (extra or {}).get("parts") or []]
    ctx: dict[str, Any] = {}
    if kind == "gap":
        from . import detailed_gap_report as dg
        with_findings = any(r.get("source") == "ai" for r in v.x.get("gap_rows") or [])
        ctx = {"gap_blocks": dg.gap_blocks(with_findings), "template_version": dg.TEMPLATE_VERSION}
    article = env.get_template(f"{kind}.html").render(v=v, R=R, F=v.F, A=v.A, kind=kind, title=TITLES[kind], views=views,
                                                      **ctx)
    if fragment:
        return article
    return env.get_template("document.html").render(
        article=Markup(article), kind=kind, title=safe_filename(R, kind, "x")[:-2], css=Markup(stylesheet(kind)),
        pdf_css=Markup(pdf_stylesheet(kind)) if pdf else None)


def kpi_snapshot(R: dict, extra: dict | None = None) -> dict:
    """Headline figures exactly as the executive and detailed reports show them; compared across the report pair."""
    v = View(R, "/assets", extra)
    F = v.F

    def r2(n: Any) -> float | None:
        return round(float(n), 2) if isfin(n) else None

    return {"quantified": v.quantified, "overall": r2(R["overall"]), "scores": {k: r2(s) for k, s in R["scores"].items()},
            "energy_spend": r2(R["cost"]), "savings": r2(F["sav"]), "net_saving": r2(F["sav"] - F["opex"]),
            "kwh_saved": r2((R.get("totK") or 0) + (R.get("totG") or 0)), "npv": r2(F["npv"]), "forecast_net": r2(v.np),
            "carbon_t": r2(F["co2Sav"]), "gap_count": len(R["gaps"])}


@dataclass(frozen=True)
class PdfOut:
    data: bytes
    engine: str
    pages: int


@lru_cache(maxsize=1)
def weasyprint_available() -> bool:
    """Whether WeasyPrint and its system libraries load on this server."""
    try:
        import weasyprint  # noqa: F401
    except (ImportError, OSError):  # OSError when pango / gobject are missing
        return False
    return True


def _engine_order() -> list[str]:
    pref = get_settings().pdf_engine
    if pref == "off":
        return []
    return ["chromium", "weasyprint"] if pref in ("auto", "chromium") else ["weasyprint", "chromium"]


def pdf_engine() -> str | None:
    """The PDF engine in use: Chromium (Playwright) first, WeasyPrint as the fallback, None when neither works."""
    for e in _engine_order():
        if (e == "chromium" and pdf_chromium.available()) or (e == "weasyprint" and weasyprint_available()):
            return e
    return None


def pdf_available() -> bool:
    return pdf_engine() is not None


def _weasy(html: str, kind: Kind) -> bytes:
    try:
        from weasyprint import HTML
    except Exception as e:  # ImportError, or OSError when pango / gobject are missing
        raise ReportUnavailable(f"WeasyPrint is not available: {e}") from e
    css = (STATIC / "pdf-weasy.css").read_text(encoding="utf-8")
    try:
        return HTML(string=html.replace("</style>", css + "</style>", 1), base_url=str(STATIC)) \
            .write_pdf(zoom=PAGE_ZOOM[kind])
    except OSError as e:
        raise ReportUnavailable(f"WeasyPrint could not render: {e}") from e


def render_pdf(R: dict, kind: Kind = "exec", extra: dict | None = None) -> PdfOut:
    """A4 PDF with real text. Tries the engines in order; ReportUnavailable when none can render here."""
    html = render_html(R, kind, pdf=True, extra=extra)
    x = extra or {}
    fw = "AIRAH DA28 and ASHRAE G36" if kind == "overview" else (x.get("framework_label") or "")
    errors = []
    for engine in _engine_order():
        if engine == "chromium":
            if not pdf_chromium.available():
                errors.append("Chromium (Playwright) is not installed")
                continue
            head, foot = pdf_chromium.header_footer(R["S"]["name"], TITLES[kind], fw,
                                                    str(x["version"]) if x.get("version") else None)
            try:
                data = pdf_chromium.render(html, static=STATIC, header=head, footer=foot, scale=PDF_SCALE[kind],
                                           timeout_s=get_settings().pdf_timeout_s)
            except pdf_chromium.ChromiumUnavailable as e:
                errors.append(f"Chromium: {e}")
                continue
        else:
            try:
                data = _weasy(html, kind)
            except ReportUnavailable as e:
                errors.append(str(e))
                continue
        return PdfOut(data, engine, pdf_chromium.page_count(data))
    raise ReportUnavailable("; ".join(errors) or "No PDF engine")
