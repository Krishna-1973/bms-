"""Record JavaScript baselines for the regression scenarios.

Opens legacy/original.html in headless Chromium (Playwright), injects scripts/js_harness.js and runs every scenario in
tests/fixtures/scenarios/scenarios.json through the original browser engine. Each result is written to
tests/fixtures/scenarios/<name>.json and compared by tests/test_scenarios_parity.py against the Python engines.

    python scripts/js_baselines.py            # regenerate scenarios.json and record all baselines
    python scripts/js_baselines.py --check    # also compare with baseline_airah/g36.json, the unmodified original's
                                              # output (differences come only from APPROVED_CHANGES)

The original page loads its PDF / Excel libraries from a CDN; the analysis itself does not need them.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ROOT = BACKEND.parent
sys.path.insert(0, str(BACKEND))

from app.engines.ashrae_g36.catalogue import build_g36_wb, g36_clauses_prepped  # noqa: E402

LEGACY = ROOT / "legacy" / "original.html"
HARNESS = Path(__file__).with_name("js_harness.js")
OUT = BACKEND / "tests" / "fixtures" / "scenarios"

# Methodology changes approved after the migration (docs/VALIDATION.md). They are applied to an in-memory copy of the
# original page so the baselines describe the approved methodology; legacy/original.html itself is never modified.
APPROVED_CHANGES = [
    ("D1", "const r=(totCost-demCharges)/annual;if(r>0.5)rate=r", "const r=(totCost-demCharges)/annual;if(r>0)rate=r"),
    ("D2", "grid:v('fGrid',0.71)", "grid:v('fGrid',0.208)"),
    ("D12", r"""const k=norm((p.stag||p.tag).replace(/-n$/,''));const i=sn.findIndex(s=>s===k||s.endsWith(k)||s.includes(k));""",
     r"""const q=(p.stag||p.tag).replace(/-n$/,'').toLowerCase().match(/[a-z0-9]+/g);const rx=q?new RegExp('(?<![a-z0-9])'+q.join('[^a-z0-9]*')+'(?![a-z0-9])','i'):null;const i=rx?site.findIndex(s=>rx.test(s)):-1;"""),
]


def approved_page() -> str:
    html = LEGACY.read_text(encoding="utf-8")
    for ref_id, old, new in APPROVED_CHANGES:
        if html.count(old) != 1:
            raise SystemExit(f"approved change {ref_id}: expected exactly one occurrence of {old!r} in {LEGACY.name}")
        html = html.replace(old, new)
    return html

GAS = "Month,Gas_kWh,Cost\n" + "\n".join(
    f"2023-{m:02d},{k},{round(k * 0.071)}" for m, k in
    enumerate([52000, 48500, 41000, 30500, 21000, 14500, 12000, 12500, 18500, 29000, 40500, 50500], 1))
WATER = "Month,Water_kL,Cost\n" + "\n".join(
    f"2023-{m:02d},{k},{round(k * 3.4)}" for m, k in enumerate([820, 790, 860, 900, 960, 1040, 1110, 1090, 990, 910, 850, 830], 1))
POINT_LIST = "\n".join(["Point Name", "AHU-1-SAT", "AHU-1 SATSP", "OA-T", "ZN-T-L3", "ZN-CSP", "CH-1-CHWST", "CHWP-1-VSD",
                        "AHU-1-SF-CMD", "AHU-1-SF-STS", "AHU-1-DSP", "FIRE-ALARM", "SCHED-OCC", "EM-MAIN-KWH"])
OFFICE_MANUAL = """Building description — Harbour Point office tower (base building)
Seven-storey office with a net lettable area of 12,400 m2. Occupied hours 07:00 to 19:00 Monday to Friday (60 hours per week).
Heating is provided by two gas-fired boilers serving a heating hot water loop; cooling by two water-cooled centrifugal chillers
with a cooling tower. Air handling units with VSD supply fans serve VAV boxes with reheat. Basement carpark exhaust fans run on
a fixed time schedule.
The building used 2,150,000 kWh of electricity in the last year at an average cost of 0.24 per kWh. HVAC accounts for about
52% of site electricity. The BMS controls plant to fixed set-points; there is no optimum start, no economy cycle and no
chilled water reset. Zone set-point 22.5 °C with a 1 °C deadband."""


def g36_status_fixture() -> dict:
    """A deterministic filled G36 workbook: statuses for part of the point list and clause test results."""
    wb = build_g36_wb()
    st = {}
    for i, p in enumerate(wb["P"]):
        r = i % 7
        if r in (0, 1, 2):
            st[p["tag"]] = {"s": 1, "ref": f"DEV-{100 + i} · AV-{i}", "user": True}
        elif r == 3:
            st[p["tag"]] = {"s": 3, "ref": "", "user": True}
        elif r == 4:
            st[p["tag"]] = {"s": 0, "ref": "", "user": False}
    cst = {}
    for i, c in enumerate(g36_clauses_prepped()):
        cst[c["id"]] = ["Pass", "Fail", "Not started", "Pre-functional OK", ""][i % 5]
    return {"st": st, "cst": {k: v for k, v in cst.items() if v}}


def scenarios() -> list[dict]:
    return [
        {"name": "airah_sample", "basis": "AIRAH"},
        {"name": "g36_sample", "basis": "G36"},
        {"name": "airah_manual_only", "basis": "AIRAH", "texts": {"bills": ""}},
        {"name": "airah_capex", "basis": "AIRAH", "finance": {"no_capex": False}},
        {"name": "airah_capex_custom_finance", "basis": "AIRAH",
         "finance": {"no_capex": False, "pt": 850, "cx": 6000, "plat": 2.2, "tar": 0, "esc": 3, "disc": 7, "yrs": 15, "grid": 0.68}},
        {"name": "airah_no_area_no_nabers", "basis": "AIRAH", "site": {"area": None}, "nabers": {"on": False}},
        {"name": "airah_inr_hotel", "basis": "AIRAH", "site": {"currency": "₹|en-IN", "rate": 8.5, "dem": 350, "hours": 120},
         "nabers": {"type": "180", "ref": 180}},
        {"name": "airah_gas_water", "basis": "AIRAH", "texts": {"gas": GAS, "water": WATER},
         "site": {"gas_heat": 70, "tower_w": 40}},
        {"name": "airah_unmapped", "basis": "AIRAH", "status": "unmapped"},
        {"name": "airah_pointlist_edits", "basis": "AIRAH", "status": "unmapped", "pointlist": POINT_LIST,
         "edits": {"ZN-OCC": {"s": 2, "ref": "AV-301"}, "CHW-RT": {"s": 3}, "AHU-SAT": {"s": 2}}},
        {"name": "airah_office_manual", "basis": "AIRAH", "texts": {"bills": "", "manual": OFFICE_MANUAL}, "status": "unmapped",
         "pointlist": POINT_LIST},
        {"name": "g36_unmapped", "basis": "G36", "status": "unmapped"},
        {"name": "g36_clause_status", "basis": "G36", "g36_status": g36_status_fixture()},
        {"name": "g36_office_capex", "basis": "G36", "texts": {"manual": OFFICE_MANUAL}, "finance": {"no_capex": False}},
    ]


def record(specs: list[dict], check: bool) -> None:
    from playwright.sync_api import sync_playwright

    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp, sync_playwright() as pw:
        page_file = Path(tmp) / "original_approved.html"
        page_file.write_text(approved_page(), encoding="utf-8")
        browser = pw.chromium.launch()
        page = browser.new_page()
        errors: list[str] = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(page_file.as_uri(), wait_until="load", timeout=120_000)
        page.add_script_tag(path=str(HARNESS))
        for spec in specs:
            res = page.evaluate("s => bvdScenario(s)", spec)
            (OUT / f"{spec['name']}.json").write_text(json.dumps(res, ensure_ascii=False, indent=0), encoding="utf-8")
            print(f"{spec['name']}: overall {res['overall']}, {len(res['gaps'])} gaps")
        if check:
            for basis in ("AIRAH", "G36"):
                old = json.loads((BACKEND / "tests" / "fixtures" / f"baseline_{basis.lower()}.json").read_text(encoding="utf-8"))
                new = json.loads((OUT / f"{basis.lower()}_sample.json").read_text(encoding="utf-8"))
                diff = [k for k in old if k in new and old[k] != new[k]]
                print(f"{basis}: harness vs recorded baseline differs in {diff or 'nothing'}")
        if errors:
            print("page errors:", *errors, sep="\n  ")
        browser.close()


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--only", nargs="*")
    args = ap.parse_args()
    specs = scenarios()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "scenarios.json").write_text(json.dumps(specs, ensure_ascii=False, indent=1), encoding="utf-8")
    if args.only:
        specs = [s for s in specs if s["name"] in args.only]
    record(specs, args.check)


if __name__ == "__main__":
    main()
