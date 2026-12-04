"""Checks of the detailed gap analysis as a document: its HTML structure (the five layer blocks and the closing blocks
in order, table headers and column widths, one row per gap with the engine's IDs, every evidence register complete,
labels) and its PDF (page count, A4 portrait pages, page numbering, embedded fonts, minimum text size, blank or
clipped pages, the demonstration label).

Deterministic, like the rest of the validation; run before the files are stored and again on the stored files."""
from __future__ import annotations

import html as htmllib
import re

from .validation import Check, visible_text

MIN_FONT_PT = 7.0  # table headers, chips and small print (the PDF is printed at render.PDF_SCALE["gap"])
# Chromium margins: 17 mm top, 15 mm bottom, 12 mm left and right (pdf_chromium.MARGIN); header and footer sit in them
_TOP, _BOTTOM, _SIDE = 17 * 72 / 25.4, 15 * 72 / 25.4, 12 * 72 / 25.4
_A4 = (595.3, 841.9)
_BLOCK = re.compile(r'<section class="dimsec gblk" id="g-([A-Za-z]+)"><div class="dimsec-h"><h3>(.*?)</h3>')
_GAP_ROW = re.compile(r'<tr data-gap="([^"]+)">')
_PLACEHOLDER = re.compile(r"\bNaN\b|\bundefined\b|\bInfinity\b|\{\{|\{%|\bnan\b")


def _check(cid: str, label: str, ok: bool, detail: str = "", critical: bool = True) -> Check:
    return Check(cid, label, critical, ok, detail)


def register_rows(html: str) -> dict[str, int]:
    """Rows of each evidence register (tbody data-reg), the gap registers excluded."""
    out: dict[str, int] = {}
    for m in re.finditer(r'<tbody data-reg="([a-z]+)">(.*?)</tbody>', html, re.S):
        if m.group(1) != "gaps":
            out[m.group(1)] = out.get(m.group(1), 0) + m.group(2).count("<tr")
    return out


def html_checks(html: str, *, gap_ids: list[str], registers: dict[str, int], is_demo: bool,
                safety_open: list[str]) -> list[Check]:
    """gap_ids: the IDs of the run's gaps and validated findings; registers: the expected row count of each register
    (from the engine result)."""
    from .detailed_gap_report import TEMPLATE_VERSION, gap_blocks

    out: list[Check] = []
    text = visible_text(html)

    found = [(k, htmllib.unescape(t)) for k, t in _BLOCK.findall(html)]
    want = gap_blocks(any(not re.match(r"^[A-Z0-9]+-G\d{3}$", i) for i in gap_ids))
    ok = found == want
    out.append(_check("gap_sections", f"All {len(want)} blocks present and in order", ok,
                      "" if ok else f"found {[t for _, t in found]}"))

    tables = re.findall(r"<table\b.*?</table>", html, re.S)
    no_head = sum(1 for t in tables if "<thead>" not in t)
    bad_cols = []
    for t in tables:
        cg = re.search(r"<colgroup>(.*?)</colgroup>", t, re.S)
        if not cg:
            continue
        widths = [float(w) for w in re.findall(r"width:([\d.]+)%", cg.group(1))]
        heads = len(re.findall(r"<th\b", re.search(r"<thead>.*?</thead>", t, re.S).group(0))) if "<thead>" in t else 0
        if abs(sum(widths) - 100) > 1 or (heads and heads != len(widths)):
            bad_cols.append(f"{len(widths)} widths summing to {sum(widths):g}% for {heads} columns")
    ok = bool(tables) and not no_head and not bad_cols
    out.append(_check("gap_tables", "Every table has a header row and column widths that fit the page", ok,
                      "" if ok else "; ".join(([f"{no_head} table(s) without a header row"] if no_head else []) +
                                              bad_cols[:3])))

    rows = _GAP_ROW.findall(html)
    missing = [i for i in gap_ids if i not in rows]
    extra = sorted(set(rows) - set(gap_ids))
    dup = len(rows) != len(set(rows))
    ok = not missing and not extra and not dup
    out.append(_check("gap_register", "Every gap appears once, with its register ID", ok,
                      "" if ok else "; ".join(([f"missing {', '.join(missing[:5])}"] if missing else []) +
                                              ([f"not in the run {', '.join(extra[:5])}"] if extra else []) +
                                              (["duplicated rows"] if dup else []))))

    got = register_rows(html)
    wrong = [f"{k}: {got.get(k, 0)} rows, expected {n}" for k, n in registers.items() if got.get(k, 0) != n]
    out.append(_check("gap_points", "Evidence registers list every item of the analysis", not wrong, "; ".join(wrong[:4])))

    ok = not is_demo or "Demonstration data" in text
    out.append(_check("gap_demo_label", "Demonstration data labelled", ok,
                      "" if ok else "The building is the demonstration dataset but the report has no label"))

    ok = not (safety_open and re.search(r"Supervisory AI control: Ready\b", text))
    out.append(_check("gap_ai_readiness", "Supervisory AI not shown as ready while safety points are open", ok,
                      "" if ok else f"Safety points not verified: {', '.join(safety_open[:5])}"))

    leaks = sorted(set(_PLACEHOLDER.findall(text)))
    out.append(_check("gap_placeholders", "No placeholder or undefined values", not leaks,
                      f"found {', '.join(leaks)}" if leaks else ""))

    ok = TEMPLATE_VERSION in text
    out.append(_check("gap_template_version", "Template version shown", ok,
                      "" if ok else f"{TEMPLATE_VERSION} not in the report header"))

    missing_ev = []
    for m in re.finditer(r'<tr data-gap="([^"]+)">(.*?)</tr>', html, re.S):
        cells = re.findall(r"<td\b[^>]*>(.*?)</td>", m.group(2), re.S)
        if len(cells) < 4 or visible_text(cells[3]).strip() in ("", "—"):
            missing_ev.append(m.group(1))
    out.append(_check("gap_evidence", "Every gap names its evidence", not missing_ev,
                      f"no evidence: {', '.join(missing_ev[:5])}" if missing_ev else "", critical=False))
    return out


def pdf_checks(pdf: bytes, *, is_demo: bool, page_count: int | None = None) -> list[Check]:
    import fitz

    out: list[Check] = []
    try:
        doc = fitz.open(stream=pdf, filetype="pdf")
    except Exception as e:  # noqa: BLE001 - an unreadable file is a failed check
        return [_check("pdf_readable", "PDF can be read", False, f"{type(e).__name__}: {e}"[:200])]
    with doc:
        n = len(doc)
        ok = n > 0 and (page_count is None or page_count == n)
        out.append(_check("pdf_pages", "PDF page count", ok, f"{n} pages" + ("" if ok else f", recorded {page_count}")))

        orient = [i + 1 for i, p in enumerate(doc)
                  if abs(p.rect.width - _A4[0]) > 2 or abs(p.rect.height - _A4[1]) > 2]
        out.append(_check("pdf_orientation", "Every page is A4 portrait", not orient,
                          f"pages {orient[:6]}" if orient else ""))

        fonts = {f[3]: f[1] for p in doc for f in p.get_fonts(full=True)}
        unembedded = sorted(name for name, ext in fonts.items() if ext in ("n/a", ""))
        out.append(_check("pdf_fonts", "All fonts embedded", not unembedded, ", ".join(unembedded[:4])))

        small, blank, clipped, unlabelled, unnumbered = [], [], [], [], []
        for i, p in enumerate(doc):
            w, h = p.rect.width, p.rect.height
            size, in_band = None, False
            for b in p.get_text("dict")["blocks"]:
                for line in b.get("lines", []):
                    for s in line["spans"]:
                        if not s["text"].strip():
                            continue
                        y0, y1 = s["bbox"][1], s["bbox"][3]
                        # the running header and footer are small and sit in the margins; the minimum size is the body's
                        if y0 >= _TOP - 2 and y1 <= h - _BOTTOM + 2 and (size is None or s["size"] < size):
                            size = s["size"]
                        # large text in the margins has spilled from a page body
                        if s["size"] > 12 and (y0 < _TOP - 20 or y1 > h - _BOTTOM + 20):
                            in_band = True
            if size is not None and size < MIN_FONT_PT - 0.05:
                small.append(f"p.{i + 1} {size:.1f} pt")
            words = p.get_text("words")
            body = [x for x in words if x[1] >= _TOP - 2 and x[3] <= h - _BOTTOM + 2]
            wm = {"DEMONSTRATION", "DATA"} if is_demo else set()
            body = [x for x in body if x[4] not in wm]
            if not body and not p.get_images() and not p.get_drawings():
                blank.append(i + 1)
            if in_band or any(x[0] < _SIDE - 6 or x[2] > w - _SIDE + 6 for x in body):
                clipped.append(i + 1)
            if is_demo and "DEMONSTRATION" not in p.get_text():
                unlabelled.append(i + 1)
            if not re.search(rf"Page\s+{i + 1}\s+of\s+{n}\b", p.get_text()):
                unnumbered.append(i + 1)
        out.append(_check("pdf_numbering", "Every page numbered “Page i of N”", not unnumbered,
                          f"pages {unnumbered[:6]}" if unnumbered else ""))
        out.append(_check("pdf_min_font", f"No text smaller than {MIN_FONT_PT:g} pt", not small, "; ".join(small[:4])))
        out.append(_check("pdf_blank", "No blank pages", not blank, f"pages {blank[:6]}" if blank else ""))
        out.append(_check("pdf_clipped", "No text outside the page margins or over the running header and footer", not clipped,
                          f"pages {clipped[:6]}" if clipped else ""))
        if is_demo:
            out.append(_check("pdf_demo_label", "Demonstration label on every page", not unlabelled,
                              f"pages {unlabelled[:6]}" if unlabelled else ""))
    return out


def summary(checks: list[dict], warnings: list[dict]) -> list[dict]:
    """One row per check for the validation summary table: PASS, FAIL (critical) or WARN."""
    rows = [{"id": c["id"], "check": c["label"], "result": "PASS" if c["ok"] else "FAIL", "detail": c["detail"]}
            for c in checks]
    rows += [{"id": c["id"], "check": c["label"], "result": "PASS" if c["ok"] else "WARN", "detail": c["detail"]}
             for c in warnings]
    return rows
