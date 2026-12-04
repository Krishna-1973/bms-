"""Executive report (AIRAH Executive, ASHRAE G36 Executive): the one-page decision summary of an analysis run."""
from __future__ import annotations

from .render import PdfOut, render_html, render_pdf

KIND = "executive"
TEMPLATE = "exec"
TITLE = "Executive report"


def html(R: dict, extra: dict) -> str:
    return render_html(R, TEMPLATE, extra=extra)


def fragment(R: dict, extra: dict, asset_base: str = "/assets") -> str:
    return render_html(R, TEMPLATE, fragment=True, asset_base=asset_base, extra=extra)


def pdf(R: dict, extra: dict) -> PdfOut:
    return render_pdf(R, TEMPLATE, extra=extra)
