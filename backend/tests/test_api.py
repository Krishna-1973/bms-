"""/api/v1 end to end on SQLite with local storage and eager Celery."""
from __future__ import annotations

import time
import uuid
from pathlib import Path

import pytest
from test_parsers import xlsx

from app.engines import reference as ref

API = "/api/v1"
FIX = Path(__file__).parent / "fixtures"


@pytest.fixture(scope="module")
def demo(client):
    r = client.post(f"{API}/demo")
    assert r.status_code == 201, r.text
    return r.json()


@pytest.fixture(scope="module")
def fresh(client):
    r = client.post(f"{API}/buildings", json={"name": "Fresh tower", "basis": "AIRAH"})
    assert r.status_code == 201, r.text
    return r.json()


def err(r, status, code=None):
    assert r.status_code == status, r.text
    e = r.json()["error"]
    assert set(e) == {"code", "message", "details", "request_id"} and e["request_id"]
    if code:
        assert e["code"] == code, e
    return e


# ---------------------------------------------------------------- health, errors

def test_health(client):
    assert client.get(f"{API}/health").json()["status"] == "ok"
    r = client.get(f"{API}/health/ready").json()
    assert r["status"] == "ready" and r["checks"]["database"]["ok"] and r["checks"]["storage"]["ok"]
    assert client.get(f"{API}/auth/me").json()["anonymous"] is True


def test_error_envelope(client):
    err(client.get(f"{API}/buildings/{uuid.uuid4()}"), 404, "not_found")
    err(client.get(f"{API}/buildings/not-a-uuid"), 422, "validation_failed")
    err(client.post(f"{API}/buildings", json={"name": ""}), 422, "validation_failed")
    err(client.get(f"{API}/nope"), 404, "not_found")
    r = client.get(f"{API}/health", headers={"X-Request-ID": "abc-123"})
    assert r.headers["X-Request-ID"] == "abc-123"


def test_reference(client):
    r = client.get(f"{API}/reference").json()
    assert {"layers", "domains", "bases", "currencies", "finance_defaults"} <= set(r)
    assert client.get(f"{API}/reference/ashrae-g36").json()["base"]["short"] == ref.BASES["G36"]["short"]
    err(client.get(f"{API}/reference/xyz"), 404)


# ---------------------------------------------------------------- demo

def test_demo_matches_original_sample(client, demo):
    assert demo["is_demo"] and "Demonstration" in demo["banner"]
    assert demo["profile"]["name"].startswith("Citadines")
    run = client.get(f"{API}/buildings/{demo['id']}/analysis/latest", params={"framework": "airah"}).json()
    assert run["status"] == "succeeded" and run["overall"] == 54 and run["stale"] is False
    R = run["results"]
    assert {k: round(v) for k, v in R["scores"].items()} == {"D": 83, "S": 27, "B": 59, "N": 51, "C": 48}
    assert round(R["totC"]) == 98712  # the original's 100,614 used the manual's 0.27/kWh; approved change D1 uses the billed 0.265
    assert round(R["rate"], 3) == 0.265
    assert R["F"]["irr"] is None
    assert "58 gaps" in run["meta"]
    lst = client.get(f"{API}/buildings").json()
    assert any(x["id"] == demo["id"] and x["latest"]["AIRAH"]["overall"] == 54 for x in lst)


def test_demo_reports_watermarked(client, demo):
    bid = demo["id"]
    r = client.post(f"{API}/buildings/{bid}/reports/executive", json={"framework": "airah", "formats": ["html"]})
    assert r.status_code == 201, r.text
    rep = r.json()
    assert rep["status"] == "ready" and rep["version"] == 1 and rep["html_available"] and not rep["pdf_available"]
    html = client.get(f"{API}/reports/{rep['id']}/download", params={"format": "html"})
    assert html.status_code == 200 and html.text.startswith("<!doctype html>")
    assert "DEMONSTRATION DATA" in html.text and "Indicative, not an official NABERS rating" in html.text
    assert "Evidence basis" in html.text and rep["id"] in html.text
    assert html.headers["content-disposition"].startswith('attachment; filename="Executive report - Citadines')
    assert html.headers["x-content-type-options"] == "nosniff"
    import hashlib
    assert hashlib.sha256(html.content).hexdigest() == rep["html_sha256"]


# ---------------------------------------------------------------- fresh building workflow

def test_fresh_building_starts_unmapped(client, fresh):
    assert not fresh["is_demo"] and fresh["default_project_id"]
    for fw in ("airah", "ashrae-g36"):
        m = client.get(f"{API}/buildings/{fresh['id']}/mappings", params={"framework": fw}).json()
        assert m["counts"]["verified"] == 0 and m["counts"]["mapped"] == 0
        assert all(p["s"] == 0 and p["method"] == "default" for p in m["points"])


def test_profile_and_projects(client, fresh):
    bid = fresh["id"]
    d = client.put(f"{API}/buildings/{bid}/profile", json={"area": 12000, "hours": 70, "name": "Fresh tower"}).json()
    assert d["profile"]["area"] == 12000 and {"area", "hours"} <= set(d["profile"]["user_fields"])
    projects = client.get(f"{API}/buildings/{bid}/projects").json()
    assert len(projects) == 1 and projects[0]["is_default"]
    r = client.post(f"{API}/buildings/{bid}/projects", json={"name": "Retrofit 2027"})
    assert r.status_code == 201, r.text
    err(client.post(f"{API}/buildings/{bid}/projects", json={"name": "Retrofit 2027"}), 409)
    pid = r.json()["id"]
    fa = client.put(f"{API}/projects/{pid}/financial-assumptions", json={"no_capex": False, "pt": 900}).json()
    assert fa["pt"] == 900 and fa["no_capex"] is False
    assert client.get(f"{API}/projects/{pid}").json()["assumptions"]["pt"] == 900


def test_bills_upload_and_duplicates(client, fresh):
    bid = fresh["id"]
    csv = b"Month,kWh,kW,kVA,PF,Cost\n2024-01,100000,300,,0.9,30000\n2024-02,110000,320,,0.9,32000\n"
    r = client.post(f"{API}/buildings/{bid}/bills/electricity", files=[("files", ("bills.csv", csv, "text/csv"))])
    assert r.status_code == 201, r.text
    assert r.json()["documents"][0]["sha256"] and r.json()["duplicates"] == []
    r2 = client.post(f"{API}/buildings/{bid}/bills/electricity", files=[("files", ("again.csv", csv, "text/csv"))])
    assert r2.status_code == 201 and r2.json()["duplicates"] == [r.json()["documents"][0]["id"]]
    assert "already uploaded" in " ".join(r2.json()["warnings"]).lower()
    pdf = (FIX / "sample_bill.pdf").read_bytes()
    r = client.post(f"{API}/buildings/{bid}/bills/electricity", files=[("files", ("bill.pdf", pdf, "application/pdf"))])
    assert r.status_code == 201, r.text
    rows = client.get(f"{API}/buildings/{bid}/bills").json()["electricity"]["rows"]
    assert [x["period"] for x in rows] == ["2024-01", "2024-02", "2024-03"]
    docs = client.get(f"{API}/buildings/{bid}/documents", params={"kind": "electricity_bill"}).json()
    assert len(docs) == 2 and all("storage_key" not in d for d in docs)
    dl = client.get(f"{API}/buildings/{bid}/documents/{docs[0]['id']}/download")
    assert dl.status_code == 200 and dl.headers["x-content-type-options"] == "nosniff"
    r = client.put(f"{API}/buildings/{bid}/bills/gas", json={"text": "Month,kWh,Cost\n2024-01,5000,400\n"})
    assert r.status_code == 200 and len(r.json()["rows"]) == 1


def test_bills_upload_many_months(client, fresh):
    bid = fresh["id"]
    files = [("files", (f"{y}-{m:02d}.csv", f"Month,kWh,Cost\n{y}-{m:02d},{1000 * m},{200 * m}\n".encode(), "text/csv"))
             for y in (2024, 2025) for m in range(1, 13)]
    r = client.post(f"{API}/buildings/{bid}/bills/electricity", files=files)
    assert r.status_code == 201, r.text
    e = client.get(f"{API}/buildings/{bid}/bills").json()["electricity"]
    assert e["months"] == 24 and e["complete_year"] and e["missing_months"] == []
    r = client.post(f"{API}/buildings/{bid}/bills/electricity",
                    files=[("files", ("jan26.csv", b"Month,kWh,Cost\n2026-01,5000,900\n", "text/csv"))])
    assert r.status_code == 201 and client.get(f"{API}/buildings/{bid}/bills").json()["electricity"]["months"] == 25
    too_many = [("files", (f"b{i}.csv", b"Month,kWh\n2024-01,1\n", "text/csv")) for i in range(37)]
    err(client.post(f"{API}/buildings/{bid}/bills/electricity", files=too_many), 422)


def test_upload_validation(client, fresh):
    bid = fresh["id"]
    err(client.post(f"{API}/buildings/{bid}/bills/electricity",
                    files=[("files", ("x.exe", b"MZ\x90\x00", "application/octet-stream"))]), 415)
    err(client.post(f"{API}/buildings/{bid}/manuals", files={"file": ("m.pdf", b"not a pdf", "application/pdf")}), 415)
    err(client.post(f"{API}/buildings/{bid}/manuals", files={"file": ("empty.txt", b"   ", "text/plain")}), 422)
    err(client.post(f"{API}/buildings/{bid}/matrices/airah",
                    files={"file": ("x.xlsx", xlsx({"Sheet1": [["a"]]}), "application/octet-stream")}), 422,
        "document_unreadable")
    err(client.post(f"{API}/buildings/{bid}/bills/heat", files=[("files", ("b.csv", b"a", "text/csv"))]), 422)


def test_upload_size_limit(client, fresh, monkeypatch):
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "max_upload_mb", 1)
    big = b"Month,kWh\n" + b"2024-01,1\n" * 120_000
    err(client.post(f"{API}/buildings/{fresh['id']}/bills/water", files=[("files", ("w.csv", big, "text/csv"))]), 413)


def test_manual_facts_and_equipment(client, fresh):
    bid = fresh["id"]
    r = client.post(f"{API}/buildings/{bid}/manuals",
                    files={"file": ("manual.txt", ref.sample_site()["manual"].encode(), "text/plain")})
    assert r.status_code == 201, r.text
    prof = r.json()["profile"]
    assert prof["area"] == 7280 and prof["user_fields"] == []  # a new manual file clears the edited flags, as the original
    facts = client.get(f"{API}/buildings/{bid}/extracted-data").json()
    assert facts and all(f["verification_status"] == "unverified" for f in facts)
    assert {f["confidence"] for f in facts} <= {"stated", "derived", "inferred"}
    f = facts[0]
    r = client.put(f"{API}/buildings/{bid}/extracted-data/{f['id']}", json={"verification_status": "confirmed"})
    assert r.json()["verification_status"] == "confirmed" and r.json()["verified_by"]
    eq = client.post(f"{API}/buildings/{bid}/equipment", json={"equipment_type": "chiller", "name": "CH-1",
                                                                "quantity": 2, "capacity": 800, "capacity_unit": "kW"})
    assert eq.status_code == 201, eq.text
    e = eq.json()
    assert e["source"] == "user"
    assert client.put(f"{API}/buildings/{bid}/equipment/{e['id']}", json={"quantity": 3}).json()["quantity"] == 3
    assert client.delete(f"{API}/buildings/{bid}/equipment/{e['id']}").status_code == 204
    m = client.get(f"{API}/buildings/{bid}/manuals").json()
    assert m["document"]["kind"] == "manual" and m["facts"] == len(facts)


def test_manual_site_preview_reads_form_fields_and_stores_nothing(client):
    before = client.get(f"{API}/buildings").json()
    n_before = before["total"] if isinstance(before, dict) else len(before)
    r = client.post(f"{API}/manuals/site-preview",
                    files={"file": ("manual.txt", ref.sample_site()["manual"].encode(), "text/plain")})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["filename"] == "manual.txt"
    assert body["site"]["area"]["value"] > 0 and body["site"]["area"]["unit"] == "m²"
    assert body["site"]["name"]["value"]
    assert set(body["missing"]).isdisjoint(body["site"])
    after = client.get(f"{API}/buildings").json()
    assert (after["total"] if isinstance(after, dict) else len(after)) == n_before
    # a manual that states none of them lists them all as missing instead of inventing values
    r = client.post(f"{API}/manuals/site-preview",
                    files={"file": ("plain.txt", b"The chilled water plant starts at 6am. Pumps run in lead/lag.", "text/plain")})
    assert r.status_code == 200, r.text
    assert {"area", "rate", "annual_kwh"} <= set(r.json()["missing"])
    assert "area" not in r.json()["site"] and "rate" not in r.json()["site"]
    err(client.post(f"{API}/manuals/site-preview", files={"file": ("x.exe", b"MZ", "application/octet-stream")}), 415)


def test_manual_async(client):
    bid = client.post(f"{API}/buildings", json={"name": "Async manual"}).json()["id"]
    r = client.post(f"{API}/buildings/{bid}/manuals", params={"async": "true"},
                    files={"file": ("manual.txt", ref.sample_site()["manual"].encode(), "text/plain")})
    assert r.status_code == 202, r.text
    doc = client.get(r.json()["status_url"].replace("/api/v1", API, 1)).json()
    assert doc["status"] == "extracted"
    assert client.get(f"{API}/buildings/{bid}").json()["profile"]["area"]
    client.delete(f"{API}/buildings/{bid}")


def test_point_import_maps_never_verifies(client, fresh):
    bid = fresh["id"]
    tags = [p["tag"] for p in ref.default_wb()["P"][:3]]
    body = "".join(f'"Site.{t}",AI,{i}\n' for i, t in enumerate(tags)) + f'"Site.{tags[0]}",AI,0\n'
    r = client.post(f"{API}/buildings/{bid}/points/import", params={"frameworks": "airah"},
                    files={"file": ("points.csv", body.encode(), "text/csv")})
    assert r.status_code == 201, r.text
    res = r.json()
    assert res["created"] == 3 and res["skipped_duplicates"] == 1 and res["matched"]["AIRAH"] >= 3
    m = client.get(f"{API}/buildings/{bid}/mappings", params={"framework": "airah"}).json()
    hit = {p["tag"]: p for p in m["points"] if p["tag"] in tags}
    assert all(p["s"] == 1 and p["method"] == "pointlist" and p["bms_point_id"] for p in hit.values())
    again = client.post(f"{API}/buildings/{bid}/points/import", params={"frameworks": "airah"},
                        files={"file": ("points2.csv", body.encode(), "text/csv")}).json()
    assert again["duplicate_file"] and again["created"] == 0
    pts = client.get(f"{API}/buildings/{bid}/points", params={"q": tags[0].lower()}).json()
    assert pts["total"] >= 1


def test_traceability_matrix_in_points_slot_loads_as_matrix(client):
    """A filled traceability workbook uploaded as a 'points list' is loaded as the matrix, not read as junk points."""
    import io

    import openpyxl
    bid = client.post(f"{API}/buildings", json={"name": "Matrix in points slot", "basis": "AIRAH"}).json()["id"]
    tags = [p["tag"] for p in ref.default_wb()["P"][:3]]
    wb = openpyxl.Workbook()
    wb.active.title = "Legend"
    wb.active.append(["Caution"])
    pr = wb.create_sheet("Points Register")
    pr.append(["Points Register"])
    pr.append(["Pt ID", "Tag", "Description", "Equipment / system", "Object type", "Units", "AI direction",
               "Site object reference", "Verified"])
    for i, t in enumerate(tags):
        pr.append([f"P{i}", t, "d", "eq", "AV", "-", "R", f"AV-{i}", None])
    wb.create_sheet("Traceability").append(["Strat #", "Point tag", "R/W", "Role"])
    buf = io.BytesIO()
    wb.save(buf)
    r = client.post(f"{API}/buildings/{bid}/points/import", params={"frameworks": "airah"},
                    files={"file": ("matrix.xlsx", buf.getvalue(), "application/octet-stream")})
    assert r.status_code == 201, r.text
    assert any("traceability matrix" in m for m in r.json()["messages"])
    names = {p["name"] for p in client.get(f"{API}/buildings/{bid}/points", params={"limit": 1000}).json()["items"]}
    assert "Caution" not in names
    m = client.get(f"{API}/buildings/{bid}/mappings", params={"framework": "airah"}).json()
    refs = {p["tag"]: p["ref"] for p in m["points"] if p["tag"] in tags}
    assert all(refs.values())


def test_mapping_edit_and_verify(client, fresh):
    bid = fresh["id"]
    m = client.get(f"{API}/buildings/{bid}/mappings", params={"framework": "airah"}).json()
    auto = next(p for p in m["points"] if p["method"] == "pointlist")
    miss = next(p for p in m["points"] if p["s"] == 0)
    r = client.put(f"{API}/buildings/{bid}/mappings", params={"framework": "airah"},
                   json={"items": [{"tag": miss["tag"], "ref": "AV-9001"}]})
    p = next(x for x in r.json()["points"] if x["tag"] == miss["tag"])
    assert p["s"] == 1 and p["ref"] == "AV-9001" and p["user"] and p["method"] == "manual"
    v = client.post(f"{API}/buildings/{bid}/mappings/{auto['mapping_id']}/verify", json={})
    assert v.status_code == 200, v.text
    assert v.json()["s"] == 2 and v.json()["method"] == "manual" and v.json()["verified_by"] and v.json()["verified_at"]
    csv = client.get(f"{API}/buildings/{bid}/mappings/missing.csv", params={"framework": "airah"})
    assert csv.headers["content-type"].startswith("text/csv")
    tags = [line.split(",")[1] for line in csv.text.splitlines()[1:]]
    assert miss["tag"] not in tags and auto["tag"] not in tags


def test_analysis_stale_and_reports(client, fresh):
    bid = fresh["id"]
    err(client.post(f"{API}/buildings/{bid}/reports/executive", json={"framework": "airah"}), 409, "analysis_missing")
    run = client.post(f"{API}/buildings/{bid}/analysis/airah", json={"tz_offset_minutes": 0})
    assert run.status_code == 200, run.text
    run = run.json()
    assert run["status"] == "succeeded" and run["stale"] is False and run["results"]["scores"]

    for kind in ("executive", "detailed-gap-analysis"):
        r = client.post(f"{API}/buildings/{bid}/reports/{kind}", json={"framework": "airah"})
        assert r.status_code == 201, r.text
        rep = r.json()
        assert rep["status"] == "ready" and rep["html_available"] and rep["run_id"] == run["id"]
        assert rep["pdf_available"] or rep["pdf_error"]
    gap = client.get(f"{API}/reports/{rep['id']}/download").text
    assert "Recommendation" in gap and "Priority" in gap and "DEMONSTRATION DATA" not in gap
    assert rep["template_version"] == "gap-3.0"
    frag = client.get(f"{API}/reports/{rep['id']}/fragment")
    assert frag.text.startswith('<article class="report brand') and 'src="/assets/' in frag.text

    client.put(f"{API}/buildings/{bid}/profile", json={"hours": 72})
    latest = client.get(f"{API}/buildings/{bid}/analysis/latest", params={"framework": "airah"}).json()
    assert latest["stale"] is True
    err(client.post(f"{API}/buildings/{bid}/reports/executive", json={"framework": "airah"}), 409, "analysis_stale")
    err(client.get(f"{API}/buildings/{bid}/reports/preview", params={"framework": "airah"}), 409, "analysis_stale")

    run2 = client.post(f"{API}/buildings/{bid}/analysis/airah", json={}).json()
    assert run2["stale"] is False
    r = client.post(f"{API}/buildings/{bid}/reports/executive", json={"framework": "airah", "formats": ["html"]})
    assert r.json()["version"] == 2
    assert client.get(f"{API}/buildings/{bid}/reports/preview", params={"framework": "airah"}).status_code == 200


def test_g36_separate_and_complete(client, fresh):
    bid = fresh["id"]
    basis = client.get(f"{API}/buildings/{bid}").json()["basis"]
    out = client.post(f"{API}/buildings/{bid}/analysis/complete", json={}).json()
    fws = [r["framework"] for r in out["runs"]]
    assert fws == ["AIRAH", "G36"] and all(r["status"] == "succeeded" for r in out["runs"])
    assert client.get(f"{API}/buildings/{bid}").json()["basis"] == basis
    g = out["runs"][1]["results"]
    assert g["g36"]["tot"] > 0
    r = client.post(f"{API}/buildings/{bid}/reports/detailed-gap-analysis",
                    json={"framework": "ashrae-g36", "formats": ["html"]})
    assert r.status_code == 201 and r.json()["framework"] == "G36"
    assert "G36 sequence clause readiness" in client.get(f"{API}/reports/{r.json()['id']}/download").text
    hist = client.get(f"{API}/buildings/{bid}/analysis", params={"framework": "ashrae-g36"}).json()
    assert hist and all(h["framework"] == "G36" for h in hist)
    reps = client.get(f"{API}/buildings/{bid}/reports").json()
    assert {(x["framework"], x["kind"]) for x in reps} >= {("AIRAH", "executive"), ("AIRAH", "detailed_gap"),
                                                          ("G36", "detailed_gap")}


def test_async_analysis_and_report(client, fresh):
    bid = fresh["id"]
    r = client.post(f"{API}/buildings/{bid}/analysis/ashrae-g36", params={"async": "true"}, json={})
    assert r.status_code == 202, r.text
    run = client.get(r.json()["status_url"].replace("/api/v1", API, 1)).json()
    assert run["status"] == "succeeded"
    r = client.post(f"{API}/buildings/{bid}/reports/executive", params={"async": "true"},
                    json={"framework": "ashrae-g36", "formats": ["html"]})
    assert r.status_code == 202 and r.json()["status"] == "queued"
    status = None
    for _ in range(100):  # eager mode renders on a background thread
        status = client.get(f"{API}/reports/{r.json()['id']}").json()["status"]
        if status in ("ready", "failed"):
            break
        time.sleep(0.2)
    assert status == "ready"


def test_project_assumptions_make_run_stale(client, fresh):
    bid = fresh["id"]
    pid = fresh["default_project_id"]
    client.post(f"{API}/buildings/{bid}/analysis/airah", json={})
    client.put(f"{API}/projects/{pid}/financial-assumptions", json={"no_capex": False, "pt": 700})
    assert client.get(f"{API}/buildings/{bid}/analysis/latest",
                      params={"framework": "airah"}).json()["stale"] is True
    run = client.post(f"{API}/buildings/{bid}/analysis/airah", json={}).json()
    assert run["results"]["F"]["capex"] > 0


# ---------------------------------------------------------------- isolation, audit, delete

def test_building_isolation(client, demo, fresh):
    a, b = fresh["id"], demo["id"]
    m = client.get(f"{API}/buildings/{a}/mappings", params={"framework": "airah"}).json()["points"][0]["mapping_id"]
    doc = client.get(f"{API}/buildings/{a}/documents").json()[0]["id"]
    run = client.get(f"{API}/buildings/{a}/analysis").json()[0]["id"]
    rep = client.get(f"{API}/buildings/{a}/reports").json()[0]["id"]
    fact = client.get(f"{API}/buildings/{a}/extracted-data").json()[0]["id"]
    eq = client.get(f"{API}/buildings/{a}/equipment").json()[0]["id"]
    pt = client.get(f"{API}/buildings/{a}/points").json()["items"][0]["id"]
    pid = fresh["default_project_id"]
    for method, url, kw in [
        ("get", f"/buildings/{b}/documents/{doc}", {}),
        ("get", f"/buildings/{b}/documents/{doc}/download", {}),
        ("get", f"/buildings/{b}/analysis/{run}", {}),
        ("get", f"/buildings/{b}/reports/{rep}", {}),
        ("get", f"/buildings/{b}/reports/{rep}/download", {}),
        ("put", f"/buildings/{b}/extracted-data/{fact}", {"json": {"verification_status": "rejected"}}),
        ("post", f"/buildings/{b}/mappings/{m}/verify", {"json": {}}),
        ("post", f"/buildings/{b}/analysis/airah", {"json": {"project_id": pid}}),
        ("post", f"/buildings/{b}/reports/executive", {"json": {"framework": "airah", "project_id": pid}}),
        ("get", f"/buildings/{b}/analysis/latest?framework=airah&project_id={pid}", {}),
        ("get", f"/buildings/{b}/equipment/{eq}", {}),
        ("delete", f"/buildings/{b}/equipment/{eq}", {}),
        ("get", f"/buildings/{b}/points/{pt}", {}),
        ("put", f"/buildings/{b}/points/{pt}", {"json": {"units": "kW"}}),
        ("delete", f"/buildings/{b}/points/{pt}", {}),
        ("put", f"/buildings/{b}/mappings?framework=airah", {"json": {"items": [{"tag": ref.default_wb()["P"][0]["tag"], "bms_point_id": pt}]}}),
        ("get", f"/buildings/{b}/projects?x={pid}", None),
    ]:
        if kw is None:
            assert pid not in client.get(API + url).text
            continue
        err(getattr(client, method)(API + url, **kw), 404)
    assert client.get(f"{API}/buildings/{a}/equipment/{eq}").status_code == 200
    assert client.get(f"{API}/buildings/{a}/points/{pt}").status_code == 200


def test_audit_trail(client, fresh):
    log = client.get(f"{API}/buildings/{fresh['id']}/audit").json()
    actions = {(x["action"], x["entity_type"]) for x in log}
    assert {("create", "building"), ("update", "building_profile"), ("run", "analysis"), ("generate", "report"),
            ("verify", "mapping"), ("import", "bms_points"), ("upload", "manual"), ("update", "mapping"), ("review", "extracted_data")} <= actions
    assert all(x["actor"] for x in log)


def test_delete_building_removes_files(client):
    from app.core.config import get_settings
    bid = client.post(f"{API}/buildings", json={"name": "Temp"}).json()["id"]
    client.post(f"{API}/buildings/{bid}/bills/electricity",
                files=[("files", ("b.csv", b"Month,kWh\n2024-01,100\n", "text/csv"))])
    folder = Path(get_settings().storage_dir) / "documents" / bid
    assert folder.exists()
    assert client.delete(f"{API}/buildings/{bid}").status_code == 204
    err(client.get(f"{API}/buildings/{bid}"), 404)
    assert not folder.exists()
