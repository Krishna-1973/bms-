"""Management overview (framework BOTH): the AIRAH and ASHRAE G36 assessments of the same building side by side.
Their scores, gaps and savings are shown separately and never added together."""
from __future__ import annotations

from .render import PdfOut, render_html, render_pdf

KIND = "overview"
TEMPLATE = "overview"
TITLE = "Management overview"


def html(R: dict, extra: dict) -> str:
    return render_html(R, TEMPLATE, extra=extra)


def fragment(R: dict, extra: dict, asset_base: str = "/assets") -> str:
    return render_html(R, TEMPLATE, fragment=True, asset_base=asset_base, extra=extra)


def pdf(R: dict, extra: dict) -> PdfOut:
    return render_pdf(R, TEMPLATE, extra=extra)
