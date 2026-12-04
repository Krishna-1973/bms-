"""Detailed gap analysis (AIRAH Detailed Gap, ASHRAE G36 Detailed Gap): a compact engineering report that follows the
five effectiveness layers (design, system, subsystem, sensor, control). Each layer shows its evidence tables and its
gaps with the standard, the observed condition, the evidence, the recommendation, the value and the priority."""
from __future__ import annotations

from .render import PdfOut, render_html, render_pdf

KIND = "detailed_gap"
TEMPLATE = "gap"
TITLE = "Detailed gap analysis"
TEMPLATE_VERSION = "gap-3.0"

# the layer blocks in report order: (block id, heading); the validator checks them
GAP_LAYERS: list[tuple[str, str]] = [("D", "Design effectiveness"), ("S", "System effectiveness"),
                                     ("B", "Subsystem effectiveness"), ("N", "Sensor effectiveness"),
                                     ("C", "Control effectiveness")]
# blocks after the layers; "findings" only appears when validated AI findings exist
GAP_FINDINGS = ("findings", "Findings from documents")
GAP_CLOSING: list[tuple[str, str]] = [("facts", "Site facts, constraints and measurement"), ("method", "Method & assumptions"), ("final", "Final engineering notes")]


def gap_blocks(with_findings: bool) -> list[tuple[str, str]]:
    return GAP_LAYERS + ([GAP_FINDINGS] if with_findings else []) + GAP_CLOSING


def html(R: dict, extra: dict) -> str:
    return render_html(R, TEMPLATE, extra=extra)


def fragment(R: dict, extra: dict, asset_base: str = "/assets") -> str:
    return render_html(R, TEMPLATE, fragment=True, asset_base=asset_base, extra=extra)


def pdf(R: dict, extra: dict) -> PdfOut:
    return render_pdf(R, TEMPLATE, extra=extra)
