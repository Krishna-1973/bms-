"""Match a BMS point-list export (CSV / TXT, first column = point name) to the workbook tags."""
from __future__ import annotations

import re


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", str(s).lower())


def tag_pattern(tag: str) -> re.Pattern | None:
    """Pattern for one tag (approved change D12): its letters and digits in order, with any separators (or none)
    between them, and no letter or digit touching either end. So 'CH-EN' matches 'CH-EN-1', 'CH_EN' and 'CHEN', but
    not 'Kitchen Enable'; 'HW-ST' does not match 'CH-1-CHWST'."""
    parts = re.findall(r"[a-z0-9]+", str(tag or "").lower())
    if not parts:
        return None
    return re.compile(r"(?<![a-z0-9])" + r"[^a-z0-9]*".join(parts) + r"(?![a-z0-9])", re.I)


def site_points(text: str) -> list[str]:
    out = []
    for line in re.split(r"\r?\n", text or ""):
        v = re.split(r"[,\t;]", line)[0].replace('"', "").strip()
        if v:
            out.append(v)
    return out


def match_point_list(wb: dict, st: dict[str, dict], text: str) -> dict:
    """Returns {"st": updated statuses, "hit": matched tags, "points": site point count}."""
    site = site_points(text)
    new = {t: dict(v) for t, v in st.items()}
    hit = 0
    for p in wb["P"]:
        tag = p["tag"]
        cur = new.setdefault(tag, {"s": 0, "ref": "", "user": False})
        rx = tag_pattern(re.sub(r"-n$", "", p.get("stag") or tag))
        i = next((j for j, s in enumerate(site) if rx and rx.search(s)), -1)
        if i >= 0:
            new[tag] = {**cur, "s": max(1, 1 if cur["s"] == 3 else cur["s"]), "ref": site[i], "user": True}
            hit += 1
        elif not cur.get("user") and cur["s"] != 3:
            cur["s"] = 0
    return {"st": new, "hit": hit, "points": len(site)}
