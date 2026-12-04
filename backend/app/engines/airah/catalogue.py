"""AIRAH DA28 workbook: catalogue loading, the default workbook, matrix and sample statuses."""
from __future__ import annotations

from .. import reference as ref
from ..ashrae_g36.catalogue import build_g36_wb, sample_status_g36
from ..jsutil import jsstr, test


def _uniq(xs):
    return list(dict.fromkeys(xs))


def load_wb(wb: dict) -> dict:
    P = [{**p, "sub": p.get("subOverride") or ref.SUBMAP.get(p.get("eq") or "") or p.get("eq") or "Other"} for p in wb["P"]]
    W = {"S": wb["S"], "P": P, "L": wb["L"], "C": wb.get("C") or []}
    W["byTag"] = {p["tag"]: p for p in P}
    W["linksByS"], W["linksByTag"] = {}, {}
    for l in W["L"]:
        W["linksByS"].setdefault(l["s"], []).append(l)
        W["linksByTag"].setdefault(l["tag"], []).append(l)
    # Catalogue directions when a filled matrix left Direction blank (parser defaults every row to R).
    cat_dir = {p["tag"]: p.get("dir") for p in (ref.default_wb().get("P") or [])}
    for p in P:
        ls = W["linksByTag"].get(p["tag"], [])
        p["nR"] = len({l["s"] for l in ls if "R" in str(l["rw"])})
        p["nW"] = len({l["s"] for l in ls if "W" in str(l["rw"])})
        p["uses"] = len({l["s"] for l in ls})
        declared = str(p.get("dir") or "").upper()
        if "W" not in declared and (p["nW"] or "W" in str(cat_dir.get(p["tag"]) or "").upper()):
            p["dir"] = cat_dir.get(p["tag"]) or ("R+W" if p["nR"] and p["nW"] else "W" if p["nW"] else "R")
    return W


def default_workbook(basis: str) -> dict:
    return build_g36_wb() if basis == "G36" else ref.default_wb()


def sample_status(wb: dict) -> dict[str, dict]:
    s = ref.sample_site()
    return {p["tag"]: {"s": 0 if p["tag"] in s["unmapped"] else 2 if p["tag"] in s["verified"] else 1, "ref": "",
                       "user": False} for p in wb["P"]}


def site_status_from_wb(wb: dict) -> dict[str, dict]:
    st = {}
    for p in wb["P"]:
        ver = test(r"^y", jsstr(p.get("ver") or ""))
        site = p.get("site")
        has = bool(site) and bool(str(site).strip())
        st[p["tag"]] = {"s": 2 if ver else 1 if has else 0, "ref": str(site) if has else "", "user": False}
    return st


def fresh_status(basis: str, wb: dict) -> dict[str, dict]:
    return sample_status_g36(wb) if basis == "G36" else sample_status(wb)
