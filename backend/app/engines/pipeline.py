"""Full run: analysis, finance and NABERS (what run() did in the browser)."""
from __future__ import annotations

from . import reference as ref
from .core import analyse
from .financial import assumptions, finance
from .nabers import nabers


def run(inp: dict) -> dict:
    """inp: everything core.analyse needs plus `finance` settings and `nabers` {on, type, ref}."""
    R = analyse(inp)
    R["currency"] = inp["site"].get("currency") or "£|en-GB"
    R["F"] = finance(R, assumptions(inp.get("finance")))
    nab = inp.get("nabers") or {}
    R["NAB"] = nabers(R, R["F"], bool(nab.get("on", True)), nab.get("ref"), ref.nabers_label(nab.get("type")))
    return R
