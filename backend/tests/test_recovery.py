"""Startup recovery: work left "running" by a stopped single-process app is closed or queued again."""
from __future__ import annotations

import uuid

API = "/api/v1"
_CSV = "Month,kWh\n" + "\n".join(f"2025-{m:02d},70000" for m in range(1, 13))


def test_recover_closes_cut_off_work_and_requeues_ai(client, db, monkeypatch):
    from app.models import AnalysisRun, GeneratedReport
    from app.services import recovery
    from app.workers import tasks

    bid = client.post(f"{API}/buildings", json={"name": "Restarted Tower"}).json()["id"]
    assert client.put(f"{API}/buildings/{bid}/bills/electricity", json={"text": _CSV}).status_code == 200
    run1 = client.post(f"{API}/buildings/{bid}/analysis/airah", json={}).json()
    run2 = client.post(f"{API}/buildings/{bid}/analysis/airah", json={}).json()
    rep = client.post(f"{API}/buildings/{bid}/reports/pair",
                      json={"framework": "airah", "formats": ["html"], "ai_summary": False}).json()

    old, new = db.get(AnalysisRun, uuid.UUID(run1["id"])), db.get(AnalysisRun, uuid.UUID(run2["id"]))
    old.ai_status = new.ai_status = "running"
    cut = db.get(GeneratedReport, uuid.UUID(rep["executive"]["id"]))
    cut.status = "rendering"
    db.commit()

    sent: list[tuple[str, tuple]] = []
    monkeypatch.setattr(tasks, "dispatch_background", lambda task, *a: sent.append((task.name, a)))
    out = recovery.recover(db)

    db.expire_all()
    assert db.get(GeneratedReport, cut.id).status == "failed"
    assert "Interrupted" in (db.get(GeneratedReport, cut.id).error or "")
    # only the newest run of the building is enriched again; the older one is closed
    assert ("bvd.enrich_run", (str(new.id),)) in sent
    assert all(a != (str(old.id),) for _, a in sent)
    assert db.get(AnalysisRun, old.id).ai_status == "failed"
    assert out["reports"] >= 1 and out["enrich"] >= 1
