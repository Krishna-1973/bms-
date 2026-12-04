"""Excel workbook readers: the AIRAH DA28 points-traceability matrix (readMatrix) and the ASHRAE G36 point-mapping
workbook (readG36Status). Rows come back as lists with None for blank cells, like SheetJS sheet_to_json(header:1)."""
from __future__ import annotations

import io
import re
from typing import Any

from ..engines import reference as ref
from ..engines.jsutil import jsstr, rx, test
from .pdf_text import DocumentError

Rows = list[list[Any]]


def _sheets(data: bytes, name: str = "") -> dict[str, Rows]:
    if data[:4] == b"PK\x03\x04" or re.search(r"\.xls[xm]$", name or "", re.I):
        try:
            import openpyxl
            wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        except Exception as e:
            raise DocumentError(f"Could not read the workbook: {e}") from e
        out = {ws.title: [list(r) for r in ws.iter_rows(values_only=True)] for ws in wb.worksheets}
        wb.close()
        return out
    try:
        import xlrd
        book = xlrd.open_workbook(file_contents=data)
    except Exception as e:
        raise DocumentError(f"Could not read the workbook: {e}") from e
    out = {}
    for sh in book.sheets():
        rows = []
        for i in range(sh.nrows):
            row = []
            for c in sh.row(i):
                if c.ctype in (xlrd.XL_CELL_EMPTY, xlrd.XL_CELL_BLANK):
                    row.append(None)
                elif c.ctype == xlrd.XL_CELL_NUMBER and float(c.value).is_integer():
                    row.append(int(c.value))
                else:
                    row.append(c.value)
            rows.append(row)
        out[sh.name] = rows
    return out


def _at(r: list | None, i: int) -> Any:
    return r[i] if r is not None and 0 <= i < len(r) else None


def _s(v: Any) -> str:
    return "" if v is None else jsstr(v)


def _find_sheet(sheets: dict[str, Rows], pattern: str) -> str | None:
    return next((n for n in sheets if test(pattern, n)), None)


def _is_number(v: Any) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _unary_plus(v: Any) -> float | int:
    if v is None:
        return 0
    try:
        f = float(v) if _is_number(v) else float(_s(v).strip() or 0)
    except ValueError:
        return float("nan")
    return int(f) if f.is_integer() else f


def is_g36_workbook(data: bytes, name: str = "") -> bool:
    return any(test(r"point.?mapping", n) for n in _sheets(data, name))


def is_airah_matrix_workbook(data: bytes, name: str = "") -> bool:
    """A filled AIRAH DA28 traceability workbook: a Points Register sheet plus a Traceability or Matrix sheet."""
    try:
        names = list(_sheets(data, name))
    except Exception:  # noqa: BLE001 - not a readable workbook, so not a matrix
        return False
    return (any(test(r"points register", n) for n in names)
            and any(test(r"traceability|^matrix$", n) for n in names))


def _table(rows: Rows | None, key: str) -> dict | None:
    if not rows:
        return None
    hi = next((i for i, r in enumerate(rows) if r and any(_s(c).strip().lower() == key for c in r)), -1)
    if hi < 0:
        return None
    h = [_s(c).strip().lower() for c in rows[hi]]
    body = [r for r in rows[hi + 1:] if r and any(c is not None and c != "" for c in r)]
    return {"h": h, "rows": body}


def _col(t: dict, *pats: str) -> int:
    regs = [rx(p, "") for p in pats]
    return next((i for i, x in enumerate(t["h"]) if any(r.search(x) for r in regs)), -1)


def read_matrix(data: bytes, name: str = "") -> dict:
    sheets = _sheets(data, name)

    def sheet(pattern: str) -> Rows | None:
        n = _find_sheet(sheets, pattern)
        return sheets[n] if n else None

    pr = _table(sheet(r"points register"), "tag")
    if not pr:
        raise DocumentError('No "Points Register" sheet with a Tag column found.')
    c = {"id": _col(pr, r"^pt id"), "tag": _col(pr, r"^tag$"), "desc": _col(pr, r"^description"), "eq": _col(pr, r"equipment"),
         "obj": _col(pr, r"object type"), "unit": _col(pr, r"^units?"), "dir": _col(pr, r"direction"),
         "note": _col(pr, r"range|note"), "site": _col(pr, r"site object"), "dev": _col(pr, r"device"),
         "ver": _col(pr, r"verified")}
    P = []

    def is_point(x: list) -> bool:
        """A row of the register, not the totals block under it ("Totals", "Points", "Read-only", ... have a tag cell but
        no point id, description or direction). Those used to be counted as points and listed under "Other"."""
        if not _at(x, c["tag"]):
            return False
        if c["id"] >= 0:  # the totals block puts its counts under "Description", so the point id is the reliable test
            return bool(_s(_at(x, c["id"])).strip())
        return bool(_s(_at(x, c["desc"])).strip()) and not _s(_at(x, c["desc"])).strip().isdigit()

    for i, r in enumerate(x for x in pr["rows"] if is_point(x)):
        P.append({
            "id": _at(r, c["id"]) if c["id"] >= 0 else "P" + str(i + 1).zfill(3),
            "tag": _s(_at(r, c["tag"])).strip(),
            "desc": _at(r, c["desc"]) or "", "eq": _at(r, c["eq"]) or "", "obj": _at(r, c["obj"]) or "",
            "unit": _at(r, c["unit"]) or "", "dir": _s(_at(r, c["dir"]) or "R"),
            "note": _at(r, c["note"]) if c["note"] >= 0 else "",
            "site": _at(r, c["site"]) if c["site"] >= 0 else None,
            "dev": _at(r, c["dev"]) if c["dev"] >= 0 else None,
            "ver": _at(r, c["ver"]) if c["ver"] >= 0 else None,
        })
    d = ref.default_wb()
    S, L, C = d["S"], d["L"], d["C"]

    st = _table(sheet(r"^strateg"), "strategy")
    if st:
        ix = {"n": _col(st, r"^#$"), "name": _col(st, r"^strategy$"), "dom": _col(st, r"domain"), "phase": _col(st, r"phase"),
              "period": _col(st, r"period"), "save": _col(st, r"saving"), "act": _col(st, r"ai action"),
              "logic": _col(st, r"logic"), "guard": _col(st, r"guard"), "fb": _col(st, r"fallback"), "kpi": _col(st, r"kpi"),
              "cx": _col(st, r"commission")}
        s2 = [{k: (_at(r, i) if i >= 0 else "") for k, i in ix.items()} for r in st["rows"] if _is_number(_at(r, ix["n"]))]
        if s2:
            S = s2

    tr = _table(sheet(r"traceab"), "point tag")
    if tr:
        ix = {"s": _col(tr, r"strat #"), "tag": _col(tr, r"point tag"), "rw": _col(tr, r"^r\/w$"), "role": _col(tr, r"^role$"),
              "why": _col(tr, r"purpose")}
        l2 = []
        for r in tr["rows"]:
            if not _at(r, ix["tag"]):
                continue
            l2.append({"s": _unary_plus(_at(r, ix["s"])) if ix["s"] >= 0 else float("nan"), "tag": _s(_at(r, ix["tag"])).strip(), "rw": _s(_at(r, ix["rw"]) or "R"),
                       "role": _at(r, ix["role"]) or "Input", "why": _at(r, ix["why"]) or ""})
        if l2:
            L = l2

    wc = _table(sheet(r"conflict"), "tag")
    if wc:
        ix = {"tag": _col(wc, r"^tag$"), "desc": _col(wc, r"description"), "by": _col(wc, r"written by"),
              "n": _col(wc, r"# writers"), "rule": _col(wc, r"arbitration")}
        C = [{k: _at(r, i) for k, i in ix.items()} for r in wc["rows"] if _at(r, ix["tag"]) and _at(r, ix["n"])]

    totals: dict[str, int] = {}
    _tot_keys = {"points": "points", "links": "links", "read-only": "read_only",
                 "write-only": "write_only", "read + write": "read_write"}
    for r in pr["rows"]:
        if is_point(r):
            continue
        label = _s(_at(r, c["tag"])).strip().lower()
        if label in _tot_keys:
            val = _at(r, c["desc"]) if c["desc"] >= 0 else None
            if not _is_number(val):
                val = next((x for x in r[max(0, c["tag"]) + 1:] if _is_number(x)), None)
            if _is_number(val):
                totals[_tot_keys[label]] = int(float(val))
    return {"S": S, "P": P, "L": L, "C": C, "totals": totals}


def read_g36_status(data: bytes, name: str = "") -> dict:
    sheets = _sheets(data, name)
    pm = _find_sheet(sheets, r"point.?mapping")
    if not pm:
        raise DocumentError('No "Point_Mapping" sheet found.')
    rows = sheets[pm]
    hi = next((i for i, r in enumerate(rows) if r and any(test(r"^point id$", _s(c).strip()) for c in r)), -1)
    if hi < 0:
        raise DocumentError('Point_Mapping has no "Point ID" column.')
    h = [_s(c).lower().strip() for c in rows[hi]]

    def ci(p: str) -> int:
        r = rx(p, "")
        return next((i for i, x in enumerate(h) if r.search(x)), -1)

    iP, iN, iD, iO, iY = ci(r"^point id$"), ci(r"project point name"), ci(r"controller|device id"), ci(r"object instance"), ci(r"included on project")
    st: dict[str, dict] = {}
    for r in rows[hi + 1:]:
        if not r or not _at(r, iP):
            continue
        pid = _s(_at(r, iP)).strip()
        nm = _s(_at(r, iN)).strip() if iN >= 0 and _at(r, iN) else ""
        y = _s(_at(r, iY)).strip() if iY >= 0 else ""
        parts = [nm, _at(r, iD) if iD >= 0 and _at(r, iD) else "", _at(r, iO) if iO >= 0 and _at(r, iO) else ""]
        refv = " · ".join(_s(x) for x in parts if x)
        s = 3 if test(r"^n", y) else 1 if (test(r"^y", y) or nm) else 0
        st[pid] = {"s": s, "ref": refv, "user": s != 0}

    cst: dict[str, str] = {}
    tm = _find_sheet(sheets, r"traceab")
    if tm:
        tr = sheets[tm]
        th = next((i for i, r in enumerate(tr) if r and any(test(r"^req id$", _s(c).strip()) for c in r)), -1)
        if th >= 0:
            hh = [_s(c).lower().strip() for c in tr[th]]
            iI = hh.index("req id") if "req id" in hh else -1
            iS = hh.index("status") if "status" in hh else -1
            if iS >= 0:
                for r in tr[th + 1:]:
                    if r and _at(r, iI) and _at(r, iS):
                        cst[_s(_at(r, iI)).strip()] = _s(_at(r, iS)).strip()
    return {"st": st, "cst": cst, "n": len(st)}


def totals_differences(wb: dict, totals: dict) -> dict[str, dict[str, int]]:
    """Return any mismatches between a workbook's declared summary totals and its parsed P/S/L counts."""
    if not totals:
        return {}
    pts = wb.get("P") or []
    # "R+W" is how the AIRAH template (and default_wb.json) writes read+write; "R/W", "RW" and "R W" mean the same
    dirs = [re.sub(r"[^RW]", "", str(p.get("dir") or "").upper()) for p in pts]
    actual = {
        "points": len(pts),
        "strategies": len(wb.get("S") or []),
        "links": len(wb.get("L") or []),
        "read_only": dirs.count("R"),
        "write_only": dirs.count("W"),
        "read_write": dirs.count("RW"),
    }
    diffs: dict[str, dict[str, int]] = {}
    for key, actual_val in actual.items():
        if key in totals and totals[key] is not None and int(totals[key]) != actual_val:
            diffs[key] = {"declared": int(totals[key]), "actual": actual_val}
    return diffs
