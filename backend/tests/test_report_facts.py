"""D13 (docs/VALIDATION.md): report facts read from the documents, and money shown only when a real tariff exists."""
from __future__ import annotations

import re
import uuid

from app.document_processing.constraints import existing_metering, manual_constraints
from app.document_processing.energy_report import display_rows, energy_report_facts
from app.document_processing.manual import file_spelling, schedule_text, setpoint_text
from app.models import GeneratedReport
from app.reports import validation
from app.services import quantification
from app.services.storage import get_storage

ELEC = """133 Castlereagh Street · Electricity consolidated report · Jul 2025 – Jun 2026 Page 1
12-Month Consolidated Electricity Report
133 Castlereagh Street (BID0055) · Meter NCCCNREB65 (ID 5484) · 1 July 2025 – 30 June 2026
185.2 kW
Peak demand · 24 Feb 2026
10:15
• Weekends are almost as busy as weekdays: an average weekday uses 2,484 kWh against 2,306
kWh on a weekend day (93% of a weekday), and the gap narrowed further from October onward.
• Overnight base load is steady at about 48 kW every month; running around the clock this equals
roughly 424,334 kWh a year (48% of the total).
Jan 2026 80,757 31 2,605 2,600 2,617 176.8 08 Jan 11:45 50 61% 46%
Mar 2026 81,572 31 2,631 2,724 2,404 176.4 24 Mar 12:45 50 62% 48%
Jun 2026 62,076 30 2,069 2,187 1,744 167.6 12 Jun 14:30 48 51% 53%
Total / year 888,216 365 2,433 2,484 2,306 185.2 24 Feb 10:15 48 55% 48%
• Missing data: 96 intervals (one full day) have no reading — 27 Oct 2025 (91), 28 Oct 2025 (5).
Totals above are measured values only. Filling the gap adds an estimated ~1,983 kWh.
• The export column was empty. No tariff data was supplied, so costs are not included.
"""


def test_energy_report_facts_are_read_as_stated():
    f = energy_report_facts(ELEC)
    assert f["address"] == "133 Castlereagh Street" and f["meter"] == "NCCCNREB65"
    assert (f["peak_kw"], f["peak_time"], f["peak_date"]) == (185.2, "10:15", "24 Feb 2026")
    assert (f["avg_daily_kwh"], f["base_kw"], f["base_share"], f["weekend_vs_weekday"]) == (2433, 48, 0.48, 0.93)
    assert (f["month_high"], f["month_low"]) == ("Mar 2026", "Jun 2026")
    assert f["gap"]["dates"] == ["27 Oct 2025", "28 Oct 2025"] and f["gap"]["estimated_kwh"] == 1983
    assert f["tariff_stated_absent"] is True
    rows = {r[0]: r[1] for r in display_rows(f)}
    assert rows["Peak demand"] == "185.2 kW, 24 Feb 2026 at 10:15"
    assert "To confirm" in rows["Meter coverage"]


def test_energy_report_facts_empty_for_other_text():
    assert energy_report_facts("Total units consumed 48,250 kWh. Billing period 01/03/2024 to 31/03/2024") == {}
    assert display_rows({}) == []


MANUAL = """Revision History Rev Date 0.0 22/11/2006 JT Initial Issue 1.0 27/11/2006 JT Revision 1.0
The system connects over the N2 Bus, integrating its point information.
The leaving water temperature of the chiller is controlled through the chillers own internal controls to maintain the chilled
water setpoint. This setpoint can not be changed from the BMS.
There are two sets of cooling towers that are controlled from stand-alone PLC controller.
The BMS does not control any of the plant in fire mode. All control is done (by others) via hard-wired points in the MCC.
5.0 Energy Monitor The following points are monitored by the BMCS system: \uf076 Electrical Consumption High level Plant A/C Normal
\uf076 Chilled Water Flow Level 29 \uf076 Hot Water Flow Level 29 6.0 Hydraulics
"""


def test_constraints_come_from_the_manuals_own_words():
    c = {x["key"]: x for x in manual_constraints(MANUAL)}
    assert set(c) == {"chw_setpoint", "tower_plc", "n2_bus", "fire_hardwired", "dated"}
    assert c["chw_setpoint"]["strategies"] == [7] and c["tower_plc"]["strategies"] == [8, 16]
    assert "can not be changed from the BMS" in c["chw_setpoint"]["quote"]
    assert c["dated"]["title"] == "The manual is dated 2006"
    # BACnet mentioned: the N2 constraint goes away
    assert "n2_bus" not in {x["key"] for x in manual_constraints(MANUAL + " The BMS speaks BACnet/IP.")}
    assert manual_constraints("") == []


def test_existing_metering_is_the_manuals_energy_monitor_list():
    assert existing_metering(MANUAL) == ["Electrical Consumption High level Plant A/C Normal", "Chilled Water Flow Level 29",
                                         "Hot Water Flow Level 29"]
    assert existing_metering("nothing here") == []


def test_schedule_and_setpoint_evidence_text():
    t = ("The units will be initially set to run the units from 7:00am to 6:00pm (adj.). Night purge between 4:00am to 6:00am. "
         "The set point is rescheduled between 19oC and 24oC (adj.), in respect to the outside air temperature. "
         "Use a constant pre-defined room set point of 22oC (adj.) for all floors.")
    assert schedule_text(t) == "7:00am to 6:00pm (units, adjustable)"
    assert setpoint_text(t) == "19–24 °C reset with outside air; 22 °C fixed (flag from the graphic)"
    assert schedule_text("no times here") == "" and setpoint_text("none") == ""


def test_typo_in_the_manual_text_takes_the_file_names_spelling():
    assert file_spelling("Picadily Tower", "2006_ JCI_ Piccadilly Tower (3).pdf") == "Piccadilly Tower"
    assert file_spelling("Park Tower", "Park Plaza.pdf") == "Park Tower"  # different name: left alone
    assert file_spelling("Picadily Tower", "manual.pdf") == "Picadily Tower"


def _R(bills: bool, manual: bool, months: int = 12) -> dict:
    return {"billSrc": "bills" if months else "none", "rows": [{}] * months, "costSrc": {"bills": bills, "manual": manual}}


def test_money_needs_a_real_tariff():
    assumed = {"site": [{"input": "Energy rate", "class": "assumed"}]}
    entered = {"site": [{"input": "Energy rate", "class": "entered"}]}
    q = quantification.basis(_R(False, False), assumed)
    assert q["quantified"] and not q["priced"] and "tariff" in q["tariff_reason"]
    assert quantification.basis(_R(False, False), entered)["priced"]          # the user entered a rate
    assert quantification.basis(_R(True, False), assumed)["priced"]           # bills carry a Cost column
    assert quantification.basis(_R(False, True), assumed)["priced"]           # the manual states the cost
    assert quantification.basis(_R(False, False))["priced"]                   # no evidence block: cannot tell
    nq = quantification.basis(_R(False, False, months=0), assumed)
    assert not nq["quantified"] and not nq["priced"] and nq["tariff_reason"] == ""


API = "/api/v1"
_CSV = "Month,kWh\n" + "\n".join(f"2024-{m:02d},{40000 + m * 500}" for m in range(1, 13))


def _reports(client, bid: str) -> dict:
    assert client.post(f"{API}/buildings/{bid}/analysis/airah", json={}).json()["status"] == "succeeded"
    r = client.post(f"{API}/buildings/{bid}/reports/pair", json={"framework": "airah", "formats": ["html"], "ai_summary": False})
    assert r.status_code == 201, r.text
    out = {k: client.get(f"{API}/reports/{r.json()[k]['id']}/download", params={"format": "html"}).text
           for k in ("executive", "detailed_gap")}
    return {**out, "ids": {k: r.json()[k]["id"] for k in out}, "failed": {k: r.json()[k]["validation"]["failed"] for k in out}}


def test_both_reports_say_tariff_needed_until_a_tariff_is_given(client):
    bid = client.post(f"{API}/buildings", json={"name": "Tariffless Tower"}).json()["id"]
    assert client.put(f"{API}/buildings/{bid}/bills/electricity", json={"text": _CSV}).status_code == 200
    assert client.put(f"{API}/buildings/{bid}/profile", json={"currency": "A$|en-AU"}).status_code == 200
    r = _reports(client, bid)
    for kind in ("executive", "detailed_gap"):
        html = r[kind]
        assert "TARIFF NEEDED" in html, kind
        assert r["failed"][kind] == [], r["failed"][kind]                        # every stop gate passes
        assert "Inputs still needed" in html and "Floor area" in html, kind
        assert "A$8" not in html and "× A$8" not in html, kind  # the engine's built-in rate is never shown as a tariff
    assert "kWh a year" in r["executive"] and "t CO₂e" in r["executive"]  # the energy and carbon figures stay
    assert "0.640 kg CO₂e/kWh" in r["executive"]                         # Australian dollars: NSW grid factor
    # a rate the user entered is a tariff: money is shown again
    assert client.put(f"{API}/buildings/{bid}/profile", json={"rate": 0.25}).status_code == 200
    r2 = _reports(client, bid)
    assert "TARIFF NEEDED" not in r2["executive"] and "A$" in r2["executive"]


def test_stop_gates_catch_money_without_a_tariff_and_a_hidden_location(client, db):
    bid = client.post(f"{API}/buildings", json={"name": "Gate Tower"}).json()["id"]
    assert client.put(f"{API}/buildings/{bid}/bills/electricity", json={"text": _CSV}).status_code == 200
    r = _reports(client, bid)
    rep = db.get(GeneratedReport, uuid.UUID(r["ids"]["executive"]))
    html = get_storage().get(rep.html_key).decode("utf-8")
    assert validation.run(db, rep, html)["failed"] == []
    for bad, gate in ((html.replace("</article>", "<p>Annual saving A$744k</p></article>", 1), "tariff_gate"),
                      (html.replace("</article>", "<p>Spend A$7,110,000</p></article>", 1), "tariff_gate")):
        assert bad != html
        assert gate in validation.run(db, rep, bad)["failed"]
    # a per-m² rate is a project assumption, not a tariff-derived figure
    ok = html.replace("</article>", "<p>Platform fee A$1.50/m²·yr</p></article>", 1)
    assert "tariff_gate" not in validation.run(db, rep, ok)["failed"]


def test_partial_strategy_shows_clause_and_page():
    """Fix 1: a partial strategy (#1 OSS without stop) must show the manual clause and page, never 'Not described'."""
    from app.engines.airah import default_workbook, fresh_status
    from app.engines.pipeline import run as run_pipeline
    from datetime import datetime, timezone

    pages = [
        "Cover page.",
        "Associated with the air handling units an optimum start sequence, that can be enabled when required. "
        "The units start based on the schedule only.",
        "Other plant.",
    ]
    man = "\n".join(pages)
    wb = default_workbook("AIRAH")
    st = fresh_status("AIRAH", wb)
    R = run_pipeline({
        "basis": "AIRAH", "wb": wb, "st": st, "cst": {},
        "site": {"name": "T", "currency": "A$|en-AU"},
        "texts": {"bills": "", "gas": "", "water": "", "manual": man},
        "finance": {"no_capex": True}, "nabers": {"on": False},
        "ts": datetime.now(timezone.utc),
        "_manual_pages": pages,
        "_matrix": {"id": None, "source": "default", "custom": False},
    })
    s1 = next(x for x in R["strat"] if x["n"] == 1)
    assert s1["status"] == "partial" or s1["mf"]["state"] == "partial"
    assert s1["mf"]["quote"] and s1["mf"]["quote"] != "not found"
    assert "optimum start" in s1["mf"]["quote"].lower()
    assert s1["mf"].get("page") == 2
    gap = next(g for g in R["gaps"] if g.get("strat") == 1)
    assert "Not described" not in gap["observed"]
    assert "optimum start" in gap["observed"].lower()
    assert "p.2" in gap["observed"]


def test_comfort_reset_range_outside_design_band():
    """Fix 2: a 19–24 °C room reset is outside 21–25 °C; comfort must not be Strong or 'within design band'."""
    from datetime import datetime, timezone

    from app.engines.airah import default_workbook, fresh_status
    from app.engines.pipeline import run as run_pipeline
    from app.reports.render import View

    man = ("The set point is rescheduled between 19oC and 24oC (adj.), in respect to the outside air temperature. "
           "Use a constant pre-defined room set point of 22oC (adj.) for all floors.")
    wb = default_workbook("AIRAH")
    R = run_pipeline({
        "basis": "AIRAH", "wb": wb, "st": fresh_status("AIRAH", wb), "cst": {},
        "site": {"name": "T", "currency": "A$|en-AU"},
        "texts": {"bills": "", "gas": "", "water": "", "manual": man},
        "finance": {"no_capex": True}, "nabers": {"on": False},
        "ts": datetime.now(timezone.utc), "_matrix": {"id": None, "source": "default", "custom": False},
    })
    cf = next(c for c in R["corr"] if c["key"] == "comfort")
    assert cf["ok"] is False
    assert "outside" in cf["verdict"].lower()
    assert "Strong" not in cf["verdict"]
    card = next(q for q in View(R, None).qa()["Q"] if q["th"] == "Comfort setpoint policy")
    assert card["lv"][1] != "Strong"
    assert "outside" in card["f"].lower()


def test_fire_constraint_mentions_unmapped_fire_point():
    """Fix 3: FIRE is in the points register; constraint text must say it is not mapped."""
    from app.document_processing.constraints import manual_constraints

    man = "The BMS does not control any of the plant in fire mode. All control is done (by others) via hard-wired points."
    cs = manual_constraints(man)
    fire = next(c for c in cs if c["key"] == "fire_hardwired")
    assert "FIRE is in the points register but is not mapped" in fire["detail"]
    assert "none is listed" not in fire["detail"]


def test_no_default_rate_eight(client):
    """Fix 4 / D15: 12 months kWh, no cost, no profile rate → never rate 8; TARIFF NEEDED; priced false."""
    from datetime import datetime, timezone

    from app.engines.airah import default_workbook, fresh_status
    from app.engines.pipeline import run as run_pipeline
    from app.services import evidence as ev

    wb = default_workbook("AIRAH")
    R = run_pipeline({
        "basis": "AIRAH", "wb": wb, "st": fresh_status("AIRAH", wb),
        "cst": {}, "site": {"name": "NoRate", "currency": "A$|en-AU"},
        "texts": {"bills": _CSV, "gas": "", "water": "", "manual": ""},
        "finance": {"no_capex": True}, "nabers": {"on": False}, "ts": datetime.now(timezone.utc),
        "_matrix": {"id": None, "source": "default", "custom": False},
    })
    assert R["S"]["rate"] == 0
    assert R["rate"] == 0
    assert R["cost"] == 0
    assert R["costSrc"]["rate"] == 0
    assert not R["costSrc"]["bills"]
    E = ev.evidence_basis({"site": {"name": "NoRate", "currency": "A$|en-AU"}}, R, {}, [])
    rate_row = next(r for r in E["site"] if r["input"] == "Energy rate")
    assert rate_row["class"] == "missing"
    assert "8" not in rate_row["value"]
    assert "TARIFF NEEDED" in rate_row["note"]
    assert "assumes 8" not in rate_row["note"]
    q = quantification.basis(R, E)
    assert q["quantified"] and not q["priced"]

    bid = client.post(f"{API}/buildings", json={"name": "NoRate Eight"}).json()["id"]
    assert client.put(f"{API}/buildings/{bid}/bills/electricity", json={"text": _CSV}).status_code == 200
    assert client.put(f"{API}/buildings/{bid}/profile", json={"currency": "A$|en-AU"}).status_code == 200
    r = _reports(client, bid)
    for kind in ("executive", "detailed_gap"):
        html = r[kind]
        assert "TARIFF NEEDED" in html, kind
        assert "assumes 8" not in html
        assert re.search(r"(?<![\d.])8(?:\.0+)?\s*/\s*kWh", html) is None, kind
    ex = r["executive"]
    # kWh savings exist, so the verdict is the missing tariff, never "nothing quantified"; no zero-rate or −0% rows
    assert "No quantified savings yet" not in ex
    assert "Tariff needed" in ex
    assert "0.000/kWh blended" not in ex
    assert "−0%" not in ex
    assert "No quantified actions yet" not in ex


def test_exec_top_actions_tolerate_gaps_without_kwh():
    """Unpriced Top 5 actions rank by kWh; a gap with no kwh key must not break the executive report."""
    from app.reports.render import View

    v = View.__new__(View)
    v.R = {"gaps": [{"title": "a", "kwh": 5, "cost": 0}, {"title": "b"}, {"title": "c", "kwh": 9}]}
    v.x = type("X", (), {"quant": {"quantified": True, "priced": False}})()
    assert [g["title"] for g in v.top_actions()] == ["c", "a"]


def test_strategy_evidence_must_support_strategy():
    """Fix 5: quotes must be about that strategy's control action, else absent / not found."""
    from app.engines.core.features import feature
    from app.engines.patterns import FEAT

    tower = "The cooling tower pump is enabled when the chiller is running."
    assert feature(tower, FEAT[8])["quote"] == "not found"
    assert feature(tower, FEAT[16])["quote"] == "not found"

    oos = "Each VAV box has an out of service flag on the graphic for maintenance."
    assert feature(oos, FEAT[19])["state"] == "absent"
    assert feature(oos, FEAT[19])["quote"] == "not found"

    static = "The duct static pressure sensor is displayed on the AHU graphic."
    assert feature(static, FEAT[5])["quote"] == "not found"

    hhw = "Operators to monitor the performance of the boiler system and override certain functions."
    assert feature(hhw, FEAT[6])["state"] == "absent"
    assert feature(hhw, FEAT[6])["quote"] == "not found"

    dp = "A differential pressure sensor is fitted across the secondary pump."
    assert feature(dp, FEAT[14])["quote"] == "not found"

    good = "Condenser water temperature is reset based on outdoor wet bulb approach."
    assert feature(good, FEAT[8])["state"] == "yes"
    assert "reset" in feature(good, FEAT[8])["quote"].lower()


def test_sat_partial_uses_only_matched_clause():
    """Fix 6: #3 partial/absent decides from the matched SAT clause only, not unrelated supply-air text."""
    from datetime import datetime, timezone

    from app.engines.airah import default_workbook, fresh_status
    from app.engines.core.features import feature
    from app.engines.patterns import FEAT
    from app.engines.pipeline import run as run_pipeline

    fig = ("Figure 12 Supply air temperature reset band 13–20 °C cooling.\n"
           "Supply air alarm label SA-ALM is shown on the graphic.")
    assert feature(fig, FEAT[3])["state"] == "yes"
    assert "Figure" in (feature(fig, FEAT[3])["quote"] or "")

    alarm_only = "Supply air alarm label SA-ALM is shown on the graphic."
    assert feature(alarm_only, FEAT[3])["quote"] == "not found"

    wb = default_workbook("AIRAH")
    R = run_pipeline({
        "basis": "AIRAH", "wb": wb, "st": fresh_status("AIRAH", wb), "cst": {},
        "site": {"name": "T", "currency": "A$|en-AU"},
        "texts": {"bills": "", "gas": "", "water": "", "manual": fig},
        "finance": {"no_capex": True}, "nabers": {"on": False},
        "ts": datetime.now(timezone.utc), "_matrix": {"id": None, "source": "default", "custom": False},
    })
    s3 = next(x for x in R["strat"] if x["n"] == 3)
    assert s3["mf"]["state"] == "partial"
    assert s3["status"] == "partial"

    full = ("The supply air temperature setpoint is reset based on zone cooling demand.\n"
            "VAV boxes have a graphic override flag for after-hours use.")
    R2 = run_pipeline({
        "basis": "AIRAH", "wb": wb, "st": fresh_status("AIRAH", wb), "cst": {},
        "site": {"name": "T", "currency": "A$|en-AU"},
        "texts": {"bills": "", "gas": "", "water": "", "manual": full},
        "finance": {"no_capex": True}, "nabers": {"on": False},
        "ts": datetime.now(timezone.utc), "_matrix": {"id": None, "source": "default", "custom": False},
    })
    s3b = next(x for x in R2["strat"] if x["n"] == 3)
    assert s3b["mf"]["state"] == "yes"
    assert s3b["status"] != "partial"


def test_guard_rails_prefer_manual_sat_bands():
    """Fix 8: #3 guard prefers manual SAT bands; generics are labelled; #7 never implies BMS can set CHW."""
    from datetime import datetime, timezone

    from app.document_processing.constraints import manual_constraints
    from app.engines.airah import default_workbook, fresh_status
    from app.engines.pipeline import run as run_pipeline
    from app.reports.render import View

    man = (
        "The set point is rescheduled between 19oC and 24oC (adj.), in respect to the outside air temperature. "
        "Cooling SAT reset band 13–20 °C. Heating SAT reset band 22–30 °C. "
        "The chilled water setpoint. This setpoint cannot be changed from the BMS under normal operation."
    )
    wb = default_workbook("AIRAH")
    R = run_pipeline({
        "basis": "AIRAH", "wb": wb, "st": fresh_status("AIRAH", wb), "cst": {},
        "site": {"name": "T", "currency": "A$|en-AU"},
        "texts": {"bills": "", "gas": "", "water": "", "manual": man},
        "finance": {"no_capex": True}, "nabers": {"on": False},
        "ts": datetime.now(timezone.utc), "_matrix": {"id": None, "source": "default", "custom": False},
    })
    cons = manual_constraints(man)
    rows = {r["n"]: r for r in View(R, None, {"constraints": cons}).guard_rows()}
    assert "13" in rows[3]["guard"] and "20" in rows[3]["guard"]
    assert "22" in rows[3]["guard"] and "30" in rows[3]["guard"]
    assert "generic – engineer to confirm" in rows[1]["guard"]
    g7 = rows[7]["guard"].lower()
    assert "cannot be changed from the bms" in g7
    assert "chw-stsp 6-10" not in g7


def test_pdf_meaning_per_strategy_row(client):
    """Fix 10: verify the rendered gap PDF strategy rows carry accurate status, manual clause, and tariff state."""
    import io
    import pdfplumber
    import pytest
    from app.reports import render

    if render.pdf_engine() is None:
        pytest.skip("No PDF engine")
    bid = client.post(f"{API}/buildings", json={"name": "Row Meaning Tower", "currency": "A$|en-AU"}).json()["id"]
    assert client.put(f"{API}/buildings/{bid}/bills/electricity", json={"text": _CSV}).status_code == 200
    man = ("Associated with the air handling units an optimum start sequence, that can be enabled when required.\n"
           "The leaving water temperature of the chiller is controlled through the chillers own internal controller.")
    assert client.put(f"{API}/buildings/{bid}/manuals", json={"text": man}).status_code == 200
    assert client.post(f"{API}/buildings/{bid}/analysis/airah", json={}).json()["status"] == "succeeded"
    pr = client.post(f"{API}/buildings/{bid}/reports/pair", json={"framework": "airah", "formats": ["pdf"], "ai_summary": False})
    assert pr.status_code == 201
    gap_id = pr.json()["detailed_gap"]["id"]
    pdf_bytes = client.get(f"{API}/reports/{gap_id}/download", params={"format": "pdf"}).content
    with pdfplumber.open(io.BytesIO(pdf_bytes)) as doc:
        txt = "\n".join(p.extract_text() or "" for p in doc.pages)
    # Strategy #1 row: Partial, shows manual clause (not "Not documented" / "Not described")
    s1_line = next(ln for ln in txt.splitlines() if ln.strip().startswith("1 Optimum start/stop"))
    assert "Partial" in s1_line
    assert "Not documented" not in s1_line and "Not described" not in s1_line
    # Strategy #7 row: Fixed / disabled (internal controller)
    s7_line = next(ln for ln in txt.splitlines() if ln.strip().startswith("7 Chilled water"))
    assert "Fixed" in s7_line or "Blocked" in s7_line
    assert "TARIFF NEEDED" in txt or "A$8" not in txt


def test_fire_listed_not_mapped():
    """Fix 3: FIRE in the default register with status 0 is 'listed, not mapped', not merely 'not mapped'."""
    from datetime import datetime, timezone

    from app.engines.airah import default_workbook, fresh_status
    from app.engines.pipeline import run as run_pipeline

    wb = default_workbook("AIRAH")
    assert any(p["tag"] == "FIRE" for p in wb["P"])
    st = fresh_status("AIRAH", wb)
    st["FIRE"] = {"s": 0, "ref": "", "user": False}
    R = run_pipeline({
        "basis": "AIRAH", "wb": wb, "st": st, "cst": {},
        "site": {"name": "T", "currency": "A$|en-AU"},
        "texts": {"bills": "", "gas": "", "water": "", "manual": ""},
        "finance": {"no_capex": True}, "nabers": {"on": False},
        "ts": datetime.now(timezone.utc), "_matrix": {"id": None, "source": "default", "custom": False},
    })
    fire = next(x for x in R["safe"] if x["tag"] == "FIRE")
    assert fire["detail"] == "listed, not mapped"
    gap = next(g for g in R["gaps"] if "safety" in g["title"].lower() or "FIRE" in g.get("observed", ""))
    blob = gap["title"] + " " + gap["observed"]
    assert "FIRE" in blob
    assert "listed, not mapped" in blob


def test_each_strategy_row_meaning():
    """Fix 10: per-strategy status / manual label / observed meaning on a synthetic workbook+manual."""
    from datetime import datetime, timezone

    from app.engines.airah import default_workbook, fresh_status
    from app.engines.pipeline import run as run_pipeline

    man = (
        "Associated with the air handling units an optimum start sequence, that can be enabled when required.\n"
        "The duct static pressure sensor is displayed on the AHU graphic.\n"
        "Condenser water temperature is reset based on outdoor wet bulb approach."
    )
    wb = default_workbook("AIRAH")
    R = run_pipeline({
        "basis": "AIRAH", "wb": wb, "st": fresh_status("AIRAH", wb), "cst": {},
        "site": {"name": "Meaning Tower", "currency": "A$|en-AU"},
        "texts": {"bills": "", "gas": "", "water": "", "manual": man},
        "finance": {"no_capex": True}, "nabers": {"on": False},
        "ts": datetime.now(timezone.utc), "_matrix": {"id": None, "source": "default", "custom": False},
    })
    by = {s["n"]: s for s in R["strat"]}
    assert by[1]["mf"]["state"] in ("yes", "partial")
    assert by[1]["mf"]["quote"] and by[1]["mf"]["quote"] != "not found"
    assert by[5]["mf"]["quote"] == "not found"
    assert by[8]["mf"]["state"] == "yes"
    assert "reset" in by[8]["mf"]["quote"].lower()


def test_chat_returns_ai_busy_when_extraction_queued(client, monkeypatch):
    """Fix 11: chat returns 409 ai_busy when extraction occupies the AI lane."""
    from app.workers import tasks as worker_tasks

    monkeypatch.setattr(worker_tasks, "ai_lane_busy_with_extraction", lambda: True)
    bid = client.post(f"{API}/buildings", json={"name": "Busy AI"}).json()["id"]
    r = client.post(f"{API}/ai/chat", json={"building_id": bid, "question": "What is the SAT reset band?"})
    assert r.status_code == 409
    body = r.json()
    err = body.get("error") or body
    assert err.get("code") == "ai_busy" or "ai_busy" in str(body)


def test_report_notes_extraction_still_running(client, monkeypatch):
    """Fix 12: both report HTMLs stamp 'document extraction still running' when docs are processing."""
    from app.reports import context as ctx

    bid = client.post(f"{API}/buildings", json={"name": "Extracting Tower"}).json()["id"]
    assert client.put(f"{API}/buildings/{bid}/bills/electricity", json={"text": _CSV}).status_code == 200
    orig = ctx.build

    def _build(*a, **k):
        x = orig(*a, **k)
        x["extraction_still_running"] = True
        return x

    monkeypatch.setattr(ctx, "build", _build)
    r = _reports(client, bid)
    for kind in ("executive", "detailed_gap"):
        assert "document extraction still running" in r[kind]


def test_annual_energy_matches_report_total():
    """Fix 13: prefer the electricity report's stated Total/year over a rounded monthly sum."""
    from datetime import datetime, timezone

    from app.engines.airah import default_workbook, fresh_status
    from app.engines.pipeline import run as run_pipeline

    bills = "Month,kWh\n" + "\n".join(f"2024-{m:02d},74018.05" for m in range(1, 13))
    bills += "\nTotal / year 888,216\n"
    wb = default_workbook("AIRAH")
    R = run_pipeline({
        "basis": "AIRAH", "wb": wb, "st": fresh_status("AIRAH", wb), "cst": {},
        "site": {"name": "Annual", "currency": "A$|en-AU"},
        "texts": {"bills": bills, "gas": "", "water": "", "manual": ""},
        "finance": {"no_capex": True}, "nabers": {"on": False},
        "ts": datetime.now(timezone.utc), "_matrix": {"id": None, "source": "default", "custom": False},
    })
    assert R["annual"] == 888216


def test_active_strategies_not_duplicated_in_roadmap():
    """Fix 14: active strategies appear in Check only, not later valued phases."""
    from datetime import datetime, timezone

    from app.engines.airah import default_workbook, fresh_status
    from app.engines.financial.finance import assumptions, finance
    from app.engines.pipeline import run as run_pipeline
    from app.reports.render import View

    man = (
        "The set point is rescheduled between 21oC and 24oC (adj.), in respect to the outside air temperature. "
        "Use a constant pre-defined room set point of 22oC (adj.) for all floors."
    )
    wb = default_workbook("AIRAH")
    R = run_pipeline({
        "basis": "AIRAH", "wb": wb, "st": fresh_status("AIRAH", wb), "cst": {},
        "site": {"name": "Roadmap", "currency": "A$|en-AU", "rate": 0.25, "user_fields": ["rate"]},
        "texts": {"bills": _CSV, "gas": "", "water": "", "manual": man},
        "finance": {"no_capex": True}, "nabers": {"on": False},
        "ts": datetime.now(timezone.utc), "_matrix": {"id": None, "source": "default", "custom": False},
    })
    for s in R["strat"]:
        if s["n"] == 2:
            s["status"] = "active"
            s["kwh"] = max(float(s.get("kwh") or 0), 1000.0)
            s["cost"] = max(float(s.get("cost") or 0), 100.0)
    R["F"] = finance(R, assumptions({"no_capex": True, "grid": 0.64}))
    rows = View(R, None).roadmap_rows()
    check = next(r for r in rows if r["ph"] == "check")
    assert any("#2" in a for a in check["acts"])
    for r in rows:
        if r["ph"] == "check":
            continue
        assert not any(str(a).startswith("#2 ") for a in r.get("acts") or []), r
