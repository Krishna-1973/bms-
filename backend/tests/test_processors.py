from __future__ import annotations

import uuid

import pytest

from app.core.errors import PayloadTooLarge, UnsupportedMedia, ValidationFailed
from app.engines import reference as ref
from app.processors import csv_processor, manual_processor, pdf_processor, point_import, validation


def make_pdf(pages: list[list[str]]) -> bytes:
    import pymupdf
    doc = pymupdf.open()
    for lines in pages:
        page = doc.new_page()
        y = 72
        for line in lines:
            page.insert_text((72, y), line, fontsize=11)
            y += 16
    data = doc.tobytes()
    doc.close()
    return data


# ---------------------------------------------------------------- validation

@pytest.mark.parametrize("name,expected", [
    ("../../etc/passwd.pdf", "passwd.pdf"),
    ("C:\\Users\\x\\bill <march>.CSV", "bill_march_.csv"),
    ("résumé.txt", "resume.txt"),
    ("", "upload"),
    ("a" * 300 + ".pdf", "a" * 110 + ".pdf"),
])
def test_safe_filename(name, expected):
    assert validation.safe_filename(name) == expected


def test_validate_accepts_matching_content():
    u = validation.validate("manual", "m.pdf", make_pdf([["hello"]]))
    assert u.content_type == validation.PDF and len(u.sha256) == 64 and u.safe_filename == "m.pdf"
    assert validation.validate("electricity_bill", "b.csv", b"Month,kWh\nJan,100\n").content_type == validation.CSV


@pytest.mark.parametrize("kind,name,data,err", [
    ("manual", "m.pdf", b"not a pdf", UnsupportedMedia),
    ("manual", "m.exe", b"MZ....", UnsupportedMedia),
    ("matrix_airah", "m.xlsx", b"PK\x03\x04broken", UnsupportedMedia),
    ("pointlist", "p.csv", b"\x00\x01\x02\x03", UnsupportedMedia),
    ("matrix_airah", "m.csv", b"a,b", UnsupportedMedia),
    ("manual", "m.txt", b"", ValidationFailed),
    ("nonsense", "m.txt", b"x", ValidationFailed),
])
def test_validate_rejects(kind, name, data, err):
    with pytest.raises(err):
        validation.validate(kind, name, data)


def test_validate_size_limit():
    with pytest.raises(PayloadTooLarge):
        validation.validate("manual", "m.txt", b"x" * 2048, max_bytes=1024)


def test_xlsx_sniffed_from_zip_contents():
    import io

    import openpyxl
    wb = openpyxl.Workbook()
    wb.active.append(["Point Name"])
    buf = io.BytesIO()
    wb.save(buf)
    assert validation.sniff(buf.getvalue()) == validation.XLSX


# ---------------------------------------------------------------- pdf

def test_pdf_pages_pymupdf_matches_pdfplumber():
    data = make_pdf([["Electricity bill March 2024", "Total kWh 12,345", "Amount due 3,210.50"], ["Page two text"]])
    a = pdf_processor._pymupdf(data)
    b = pdf_processor._pdfplumber(data)
    assert a.method == "pymupdf" and b.method == "pdfplumber"
    assert a.page_count == 2 and len(a.pages) == 2
    norm = [" ".join(p.split()) for p in a.pages]
    assert norm == [" ".join(p.split()) for p in b.pages]
    assert "12,345" in a.pages[0] and a.pages[0].count("\n") >= 3


def test_pdf_falls_back(monkeypatch):
    data = make_pdf([["fallback works"]])
    monkeypatch.setattr(pdf_processor, "_pymupdf", lambda d: (_ for _ in ()).throw(RuntimeError("boom")))
    out = pdf_processor.extract(data)
    assert out.method == "pdfplumber" and "fallback works" in out.text


# ---------------------------------------------------------------- tables and point lists

def test_csv_table_detects_delimiter():
    rows = csv_processor.table("Point Name;Units\nAHU-1-SAT;degC\n\nAHU-1-RAT;degC\n")
    assert rows == [{"point name": "AHU-1-SAT", "units": "degC"}, {"point name": "AHU-1-RAT", "units": "degC"}]


def test_point_import_duplicates_and_collisions():
    data = (b"Point Name,Device,Object Type,Instance,Units\n"
            b"AHU1-SAT,Dev100,AI,1,degC\nAHU1-SAT,Dev100,AI,1,degC\nAHU1 SAT,Dev200,AI,1,degC\n,,,,\n")
    r = point_import.parse(data, ".csv")
    assert [p.name for p in r.points] == ["AHU1-SAT", "AHU1 SAT"]
    assert r.duplicates == ["AHU1-SAT"] and r.name_collisions == ["AHU1 SAT"]
    assert r.points[0].object_ref == "AI:1" and not r.points[0].is_duplicate and r.points[1].is_duplicate


def test_point_import_headerless_list_keeps_first_line():
    r = point_import.parse(b"AHU-1-SAT\nAHU-1-RAT\n", ".txt")
    assert [p.name for p in r.points] == ["AHU-1-SAT", "AHU-1-RAT"]


def test_point_import_xlsx():
    import io

    import openpyxl
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Object Name", "Description", "Device"])
    ws.append(["CH-1-CHWST", "Chilled water supply temp", "CH1"])
    ws.append(["CH-1-CHWRT", "Chilled water return temp", "CH1"])
    buf = io.BytesIO()
    wb.save(buf)
    r = point_import.parse(buf.getvalue(), ".xlsx")
    assert [(p.name, p.device, p.description) for p in r.points] == [
        ("CH-1-CHWST", "CH1", "Chilled water supply temp"), ("CH-1-CHWRT", "CH1", "Chilled water return temp")]
    assert r.text.splitlines()[1].startswith("CH-1-CHWST")


# ---------------------------------------------------------------- manual provenance

@pytest.fixture(scope="module")
def manual_pages():
    t = ref.sample_site()["manual"]
    cut = t.index("\n", len(t) // 2) + 1
    return [t[:cut], t[cut:]]


def test_manual_facts_have_provenance(manual_pages):
    facts = {f.field: f for f in manual_processor.extract_facts(manual_pages, "manual.pdf")}
    assert facts["area"].numeric_value == 7280 and facts["area"].confidence == "stated" and facts["area"].page == 1
    assert "7,280" in facts["area"].quote
    assert facts["hours"].numeric_value == 168 and facts["hours"].confidence == "derived"
    assert facts["annual_kwh"].numeric_value == 1731400 and facts["annual_kwh"].confidence == "stated"
    assert facts["hvac"].confidence == "derived"
    assert facts["currency"].confidence == "inferred"
    assert all(f.confidence in ("stated", "derived", "inferred") for f in facts.values())
    assert any(k.startswith("strategy_") for k in facts)


def test_manual_values_equal_engine_inputs(manual_pages):
    """Provenance must not change values: the facts equal what fillSite puts in the site fields."""
    from app.document_processing.manual import apply_site_suggestions
    site: dict = {"area": None}
    apply_site_suggestions(site, "".join(manual_pages), set(), "manual.pdf")
    facts = {f.field: f for f in manual_processor.extract_facts(manual_pages, "manual.pdf")}
    for k in ("area", "hours", "bench", "rate", "hvac"):
        if site.get(k) is not None:
            assert facts[k].numeric_value == pytest.approx(site[k]), k


def test_equipment_from_manual(manual_pages):
    eq = {e.equipment_type: e for e in manual_processor.extract_equipment(manual_pages)}
    assert eq["chiller"].quantity == 1 and eq["chiller"].capacity == 407 and eq["chiller"].capacity_unit == "kW"
    assert eq["chiller"].confidence == "stated" and eq["chiller"].page == 1


_TAGGED_MANUAL = [
    "Table of Contents\n3.1.10 \tCooling Tower Fans ............ 18\n3.2.3 \tBoiler Enable and Temperature Control ..... 20\n",
    "Point naming\nHP# \tHeat Pump\nCHWP# \tCilled Water Pump\n",
    "3.1 Chilled Water Plant (Level 32)\nITEM \tDETAILS\nCH-1 \tChiller 1\nCH-2 \tChiller 2\nCH-3 \tChiller 3\n"
    "CHWP-1 \tChilled Water Pump 1\nCHWP-2 \tChilled Water Pump 2\nCDWP-1 \tCondenser Water Pump 1\n"
    "CT-1 \tCooling Tower 1\nCT-2 \tCooling Tower 2\n"
    "3.1.10 \tCooling Tower Fans\nThere are two sets of cooling towers that are controlled from a PLC.\n"
    "3.2.3 \tBoiler Enable and Temperature Control\nBLR-1 \tBoiler 1\nHWP-1 \tHot Water Pump 1\n",
    "AIR HANDLING UNIT \tAREA SERVED\nAHU 7-1 \tLevel 7\nAHU 8-1 \tLevel 8\nAHU 14-1 \tLevel 14\nAHU 14-1 \tLevel 14\n",
]


def test_equipment_counts_tagged_units_not_section_numbers():
    eq = {e.equipment_type: e for e in manual_processor.extract_equipment(_TAGGED_MANUAL)}
    assert eq["chiller"].quantity == 3 and eq["chiller"].page == 3 and eq["chiller"].confidence == "derived"
    assert eq["cooling_tower"].quantity == 2          # not 10, from "3.1.10 Cooling Tower Fans"
    assert eq["boiler"].quantity == 1                 # not 3, from "3.2.3 Boiler Enable"
    assert eq["ahu"].quantity == 3                    # distinct tags: AHU 14-1 listed twice counts once
    assert eq["pump"].quantity == 4                   # CHWP-1, CHWP-2, CDWP-1, HWP-1
    assert "CH-1" in eq["chiller"].quote or "Chiller 1" in eq["chiller"].quote
    assert "heat_pump" not in eq                      # only a naming-convention legend entry, not installed plant


def test_equipment_ignores_contents_lines_and_section_numbers():
    pages = ["Contents\n3.1.10 Cooling Tower Fans ........ 18\n", "3.1.12 Supplementary Condenser Water Pump control\n"]
    eq = {e.equipment_type: e for e in manual_processor.extract_equipment(pages)}
    assert not (eq.get("cooling_tower") and eq["cooling_tower"].quantity)
    assert not (eq.get("pump") and eq["pump"].quantity)


# Passages of a real functional description (hard-wrapped by the PDF, with a contents page).
_SEQUENCES = [
    "Contents\n3.3.3.3 Night Purge ........................ 31\n3.3.5 Economy Cycle Control ......... 33\n",
    "Room Temperature Set point Calculation\nThe room temperature set point will be set globaly by the BMCS based on the outside air\n"
    "temperature. The set point is rescheduled between 19oC and 24oC (adj.), in respect to the out\nside air temperature between 2oC and 45oC (adj.).\n"
    "3.1.6 Stage Up\nStage 1-2\nThe lead chiller for the week, depend on run hours (i.e. Chiller 1 or Chiller 2) will be called to\n"
    "run under the following conditions:\n Lead Chiller (Chiller 3) return temperature greater than or equal 13 oC (adj.)\n"
    "The above condition is maintained for 15 minutes (adj.)\n",
    "When the fan is enabled, the return Carbon Dioxide (CO2) Sensor is monitored and compared\nto the CO2 Setpoint, set initially at 700 ppm (adj.). "
    "The Economy Dampers (OAD, RAD &\nRED will modulate to maintain the desired CO2 setpoint.\n"
    "The air handling units are started and stopped by time schedules, which will be initially set to run the units from 7:00am to 6:00pm (adj.). The supply\n"
    "Night purge allowed time schedule is on, which will be initially set between\n4:00am to 6:00am (adj.)\n",
]


def _state(pages, n):
    from app.engines.core.features import feature
    from app.engines.patterns import FEAT
    return feature("".join(pages), FEAT[n])


def test_described_sequences_are_recognised():
    t = _state(_SEQUENCES, 4)       # chiller staging on return temperature, weekly lead/lag
    assert t["state"] == "yes" and "chiller" in t["quote"].lower()
    r = _state(_SEQUENCES, 2)       # room setpoint rescheduled against outside temperature (a wrapped sentence)
    assert r["state"] == "yes" and "outside air temperature" in r["quote"]
    assert _state(_SEQUENCES, 12)["state"] == "yes"       # dampers modulate to a CO2 setpoint


def test_a_contents_line_is_not_evidence_of_a_strategy():
    assert _state(["Contents\n3.3.3.3 Night Purge ........................ 31\n"], 11)["state"] == "absent"


def test_schedule_is_shown_as_evidence_and_never_sets_the_weekly_hours():
    facts = manual_processor.extract_facts(_SEQUENCES, "fd.pdf")
    sched = [f for f in facts if f.field == "schedule"]
    assert [f.value for f in sched] == ["7:00am to 6:00pm", "4:00am to 6:00am"]
    assert sched[0].page == 3 and "run the units from 7:00am to 6:00pm" in sched[0].quote
    assert not [f for f in facts if f.field == "hours"]     # days are not stated, so no weekly hours are made up
    odd = manual_processor.extract_facts(["The CO system is enabled to run between 7:00 am & 7.00pm (adj.)."], "x")
    assert [f.value for f in odd if f.field == "schedule"] == ["7:00am to 7:00pm"]


# ---------------------------------------------------------------- storage

def test_local_storage_roundtrip(tmp_path):
    from app.services.storage import LocalStorage, StorageError, new_key
    st = LocalStorage(tmp_path)
    bid = uuid.uuid4()
    key = new_key("documents", bid, ".pdf")
    st.put(key, b"abc", "application/pdf")
    assert st.get(key) == b"abc"
    st.delete_prefix(f"documents/{bid}/")
    with pytest.raises(StorageError):
        st.get(key)
    for bad in ("../x", "documents/../../etc/passwd", "documents/abc/def"):
        with pytest.raises(StorageError):
            st.put(bad, b"x", "text/plain")


def test_s3_storage_roundtrip():
    moto = pytest.importorskip("moto")
    from app.core.config import Settings
    from app.services.storage import S3Storage, new_key
    with moto.mock_aws():
        s = Settings(storage_backend="s3", s3_bucket="test-bucket", s3_access_key="k", s3_secret_key="s",
                     s3_region="us-east-1")
        st = S3Storage(s)
        st.client.create_bucket(Bucket="test-bucket")
        st.check()
        bid = uuid.uuid4()
        key = new_key("reports", bid, ".html")
        st.put(key, b"<html>", "text/html")
        assert st.get(key) == b"<html>"
        st.delete_prefix(f"reports/{bid}/")
        assert st.client.list_objects_v2(Bucket="test-bucket").get("KeyCount") == 0
