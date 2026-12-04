from __future__ import annotations

import io
import math
from pathlib import Path

import openpyxl
import pytest

from app.document_processing.bills import merge_electricity, parse_bill_text, parse_bills, parse_gas, parse_water
from app.document_processing.manual import find_building_name, parse_manual, parse_site
from app.document_processing.matrix import is_g36_workbook, read_g36_status, read_matrix
from app.document_processing.pdf_text import DocumentError, read_upload
from app.document_processing.pointlist import match_point_list, norm
from app.engines import reference as ref
from app.engines.airah import load_wb, site_status_from_wb
from app.engines.jsutil import Fmt


def xlsx(sheets: dict[str, list[list]]) -> bytes:
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, rows in sheets.items():
        ws = wb.create_sheet(name)
        for r in rows:
            ws.append(r)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_sample_bills_csv():
    r = parse_bills(ref.sample_site()["bills_csv"])
    assert r["err"] == ""
    assert len(r["rows"]) == 12
    assert all(x["kwh"] > 0 for x in r["rows"])


def test_bills_csv_errors():
    assert parse_bills("Month")["err"].startswith("Need a header")
    assert "kWh" in parse_bills("Month,Cost\nJan,5")["err"]


def test_bills_csv_time_of_use_columns():
    """D10: peak and off-peak consumption are added; rates and charges are never consumption, demand or the total."""
    r = parse_bills("Billing_Period,Utility_Type,Peak_Consumption_kWh,OffPeak_Consumption_kWh,Peak_Rate_AUD,"
                    "OffPeak_Rate_AUD,Supply_Charge_AUD,Total_Cost_AUD\n"
                    "2026-01,Electricity,85204.96,16442.73,0.28,0.12,50.0,25880.52")
    row = r["rows"][0]
    assert row["month"] == "2026-01"
    assert math.isclose(row["kwh"], 101647.69)
    assert math.isnan(row["kw"])
    assert row["cost"] == 25880.52


def test_bills_csv_column_preferences():
    total = parse_bills("Month,Peak_kWh,OffPeak_kWh,Total_kWh,Peak_Demand_kW,Rate_per_kWh,Cost\n"
                        "2024-01,60,40,100,25,0.2,20")["rows"][0]
    assert (total["kwh"], total["kw"], total["cost"]) == (100, 25, 20)
    gap = parse_bills("Month,Peak_kWh,OffPeak_kWh,Cost\n2024-01,60,,20")
    assert gap["rows"] == []
    plain = parse_bills("Month,kWh,Peak_kW,PF,Cost\n2024-01,1000,50,0.9,150")["rows"][0]
    assert (plain["kwh"], plain["kw"], plain["pf"], plain["cost"]) == (1000, 50, 0.9, 150)


def test_gas_and_water_csv_unit_conversion():
    g = parse_gas("Month,Gas_m3,Cost\n2024-01,100,50")
    assert math.isclose(g["rows"][0]["kwh"], 1055)
    w = parse_water("Month,Water_gallons,Cost\n2024-01,1000,10")
    assert math.isclose(w["rows"][0]["kl"], 3.78541)


BILL = """ACME ENERGY  Tax invoice
Billing period 01/03/2024 to 31/03/2024
Total units consumed (kWh) 48,250
Maximum demand (kVA) 210.5
Average power factor 0.93
Total amount payable 9,815.40
"""


def test_bill_pdf_text():
    b = parse_bill_text(BILL, "march.pdf")
    assert b["month"] == "2024-03"
    assert b["kwh"] == 48250
    assert b["kva"] == 210.5
    assert math.isclose(b["pf"], 0.93)
    assert math.isclose(b["cost"], 9815.4)
    assert b["miss"] == []


def test_merge_electricity_from_pdf_text():
    files = [{"name": "march.pdf", "pdf": True, "text": BILL, "pages": [BILL]}]
    out = merge_electricity("", files, ref.sample_site()["bills_csv"], Fmt("£|en-GB"))
    assert out["added"] == 1
    assert out["text"].splitlines()[0] == "Month,kWh,Peak_kW,Peak_kVA,PF,Cost"
    assert out["text"].splitlines()[1] == "2024-03,48250,,210.5,0.93,9815.4"


def _months_csv(year: int, kwh: int) -> str:
    return "Month,kWh,Cost\n" + "\n".join(f"{year}-{m:02d},{kwh + m},{(kwh + m) / 5:g}" for m in range(1, 13))


def test_merge_electricity_several_csvs():
    """D11: 24 months from two annual CSVs, then one more file that replaces a month and adds another."""
    F, sample = Fmt("£|en-GB"), ref.sample_site()["bills_csv"]
    one = merge_electricity("", [{"name": "2024.csv", "pdf": False, "text": _months_csv(2024, 1000)}], sample, F)
    assert one["replaced"] and one["text"] == _months_csv(2024, 1000)
    both = merge_electricity("", [{"name": "2024.csv", "pdf": False, "text": _months_csv(2024, 1000)},
                                  {"name": "2025.csv", "pdf": False, "text": _months_csv(2025, 2000)}], sample, F)
    rows = parse_bills(both["text"])["rows"]
    assert len(rows) == 24 and rows[0]["month"] == "2024-01" and rows[-1]["month"] == "2025-12"
    assert both["added"] == 24 and "2025.csv</b>: 12 months (2025-01 to 2025-12)" in " ".join(both["messages"])
    more = merge_electricity(both["text"], [{"name": "fix.csv", "pdf": False,
                                             "text": "Month,kWh,Cost\n2025-12,9999,99\n2026-01,3000,600"}], sample, F)
    rows = {r["month"]: r for r in parse_bills(more["text"])["rows"]}
    assert len(rows) == 25 and rows["2025-12"]["kwh"] == 9999 and rows["2024-01"]["kwh"] == 1001
    over_sample = merge_electricity(sample, [{"name": "a.csv", "pdf": False, "text": _months_csv(2024, 1000)}], sample, F)
    assert over_sample["text"] == _months_csv(2024, 1000)


def test_manual_sample_site():
    s = ref.sample_site()
    M = parse_manual(s["manual"])
    assert M["area"] == 7280
    P = parse_site(s["manual"], s.get("manual_name") or "")
    assert P["name"] == "Citadines Trafalgar Square, London"
    assert find_building_name("", "Riverside_Tower_O&M.pdf").startswith("Riverside Tower")


def test_read_upload_text():
    f = read_upload("bills.csv", "\ufeffMonth,kWh\n2024-01,5\n".encode())
    assert f == {"name": "bills.csv", "pdf": False, "text": "Month,kWh\n2024-01,5\n", "pages": ["Month,kWh\n2024-01,5\n"]}


def test_read_upload_pdf_lines():
    data = (Path(__file__).parent / "fixtures" / "sample_bill.pdf").read_bytes()
    f = read_upload("bill.pdf", data)
    assert f["pdf"] is True
    assert f["text"] == "Total units consumed 48,250 \nBilling period 01/03/2024 to 31/03/2024 \n"
    b = parse_bill_text(f["text"], "bill.pdf")
    assert b["month"] == "2024-03" and b["kwh"] == 48250


def test_read_upload_bad_pdf():
    with pytest.raises(DocumentError):
        read_upload("x.pdf", b"not a pdf")


def test_airah_matrix_roundtrip():
    d = ref.default_wb()
    head = ["Pt ID", "Tag", "Description", "Equipment", "Object type", "Units", "Direction", "Range / note",
            "Site object reference", "Device", "Verified"]
    rows = [["Points Register"], head]
    for i, p in enumerate(d["P"][:10]):
        rows.append([p["id"], p["tag"], p["desc"], p["eq"], p["obj"], p["unit"], p["dir"], p.get("note") or "",
                     f"AV-{i}" if i % 2 == 0 else None, None, "Yes" if i == 0 else None])
    data = xlsx({"Points Register": rows,
                 "Traceability": [["Strat #", "Point tag", "R/W", "Role", "Purpose"], [1, d["P"][0]["tag"], "R", "Input", "x"]]})
    assert not is_g36_workbook(data, "m.xlsx")
    from app.document_processing.matrix import is_airah_matrix_workbook
    assert is_airah_matrix_workbook(data, "m.xlsx")
    assert not is_airah_matrix_workbook(xlsx({"Sheet1": [["a"]]}), "x.xlsx")
    assert not is_airah_matrix_workbook(b"not a workbook", "x.xlsx")
    m = read_matrix(data, "m.xlsx")
    assert len(m["P"]) == 10 and m["S"] == d["S"] and m["C"] == d["C"]
    assert m["L"] == [{"s": 1, "tag": d["P"][0]["tag"], "rw": "R", "role": "Input", "why": "x"}]
    st = site_status_from_wb(load_wb(m))
    assert st[d["P"][0]["tag"]]["s"] == 2
    assert st[d["P"][1]["tag"]]["s"] == 0
    assert st[d["P"][2]["tag"]] == {"s": 1, "ref": "AV-2", "user": False}


def test_matrix_without_register():
    with pytest.raises(DocumentError, match="Points Register"):
        read_matrix(xlsx({"Sheet1": [["a"]]}), "x.xlsx")


def test_g36_status_workbook():
    g = ref.g36()
    ids = [p["id"] for p in g["P"][:3]]
    data = xlsx({
        "Point_Mapping": [["Point ID", "Project point name", "Controller / device ID", "Object instance", "Included on project?"],
                          [ids[0], "AHU1-SAT", "DEV1", "AI:1", "Yes"], [ids[1], None, None, None, "No"], [ids[2], None, None, None, None]],
        "Traceability": [["Req ID", "Status"], [g["C"][0]["id"], "Pass"]],
    })
    assert is_g36_workbook(data, "g.xlsx")
    r = read_g36_status(data, "g.xlsx")
    assert r["n"] == 3
    assert r["st"][ids[0]] == {"s": 1, "ref": "AHU1-SAT · DEV1 · AI:1", "user": True}
    assert r["st"][ids[1]]["s"] == 3
    assert r["st"][ids[2]] == {"s": 0, "ref": "", "user": False}
    assert r["cst"] == {g["C"][0]["id"]: "Pass"}


def test_point_list_match():
    W = load_wb(ref.default_wb())
    p0, p1 = W["P"][0], W["P"][1]
    st = {p["tag"]: {"s": 1, "ref": "", "user": False} for p in W["P"]}
    text = f'"Site.{p0["tag"]}",AI,1\n'
    out = match_point_list(W, st, text)
    assert out["points"] == 1
    assert out["st"][p0["tag"]] == {"s": 1, "ref": f"Site.{p0['tag']}", "user": True}
    assert out["hit"] >= 1
    if norm(p1["tag"]) not in norm("Site." + p0["tag"]):
        assert out["st"][p1["tag"]]["s"] == 0


def test_totals_block_under_the_register_is_not_read_as_points():
    """A real AIRAH matrix ends its Points Register with Totals / Points / Read-only / Write-only / Read + write / Links:
    113 points, not 119, and no "Other" group."""
    d = ref.default_wb()
    head = ["Pt ID", "Tag", "Description", "Equipment / system", "Object type", "Units", "Source", "Note", "AI direction"]
    rows = [["Points Register"], [None], [None], head]
    for p in d["P"][:5]:
        rows.append([p["id"], p["tag"], p["desc"], p["eq"], p["obj"], p["unit"], p.get("src") or "", p.get("note") or "", p["dir"]])
    rows += [[None] * 9, [None, "Totals"], [None, "Points", 5], [None, "Read-only", 3], [None, "Write-only", 2],
             [None, "Read + write", 0], [None, "Links", 12]]
    data = xlsx({"Points Register": rows, "Traceability": [["Strat #", "Point tag", "R/W", "Role", "Purpose"]]})
    m = read_matrix(data, "m.xlsx")
    assert [p["tag"] for p in m["P"]] == [p["tag"] for p in d["P"][:5]]
    assert not {"Totals", "Points", "Read-only", "Write-only", "Read + write", "Links"} & {p["tag"] for p in m["P"]}


def test_totals_differences_flags_mismatch():
    """totals_differences must flag a mismatch between parsed rows and the matrix totals (113/77/31/5, 255 links)."""
    from app.document_processing.matrix import totals_differences

    d = ref.default_wb()
    wb = {"P": d["P"][:10], "S": d["S"], "L": d["L"][:20]}
    declared = {"points": 113, "read_only": 77, "write_only": 31, "read_write": 5, "links": 255}
    diffs = totals_differences(wb, declared)
    assert diffs["points"] == {"declared": 113, "actual": 10}
    assert diffs["links"] == {"declared": 255, "actual": 20}
    assert "read_only" in diffs and "write_only" in diffs and "read_write" in diffs
    # Exact match returns empty dict
    wb_exact = {
        "P": [{"dir": "R"}] * 77 + [{"dir": "W"}] * 31 + [{"dir": "R/W"}] * 5,
        "S": d["S"],
        "L": [{}] * 255,
    }
    assert totals_differences(wb_exact, declared) == {}


def test_totals_accept_template_r_plus_w():
    """The AIRAH template writes read+write points as "R+W"; the full default workbook must match its own totals block
    (an unchanged template upload was rejected as "read_write: declared 5, parsed 0")."""
    from app.document_processing.matrix import totals_differences

    d = ref.default_wb()
    declared = {"points": 113, "read_only": 77, "write_only": 31, "read_write": 5, "links": 255}
    assert totals_differences(d, declared) == {}
