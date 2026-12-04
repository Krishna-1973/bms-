"""Methodology changes approved after the migration (docs/VALIDATION.md, D1 and D2)."""
from __future__ import annotations

import math

from app.engines.financial import assumptions

API = "/api/v1"


def test_d1_billed_rate_used_below_half_per_kwh(client):
    bid = client.post(f"{API}/buildings", json={"name": "GBP office"}).json()["id"]
    csv = "Month,kWh,kW,kVA,PF,Cost\n" + "".join(f"2024-{m:02d},100000,300,,0.9,29500\n" for m in range(1, 13))
    assert client.put(f"{API}/buildings/{bid}/bills/electricity", json={"text": csv}).status_code == 200
    client.put(f"{API}/buildings/{bid}/profile", json={"area": 6000})
    run = client.post(f"{API}/buildings/{bid}/analysis/airah", json={}).json()
    R = run["results"]
    assert math.isclose(R["rate"], 0.295)
    assert R["totC"] < R["cost"]
    assert math.isclose(R["totC"], R["totK"] * 0.295 + R["totG"] * R["gas"]["rate"] + R["totW"] * R["water"]["rate"], rel_tol=0.02)
    client.delete(f"{API}/buildings/{bid}")


def test_d2_blank_grid_factor_uses_form_default():
    assert assumptions({"grid": None})["grid"] == 0.208
    assert assumptions({})["grid"] == 0.208
    assert assumptions({"grid": 0.5})["grid"] == 0.5
    assert assumptions({"grid": 0})["grid"] == 0


def test_d12_assumed_hours_are_not_blamed_on_missing_setback(client):
    """With no manual the weekly hours are an assumption, so high night load is not evidence of missing scheduling."""
    bid = client.post(f"{API}/buildings", json={"name": "No manual tower"}).json()["id"]
    csv = "Month,kWh,kW,kVA,PF,Cost\n" + "".join(f"2024-{m:02d},100000,300,,0.9,29500\n" for m in range(1, 13))
    client.put(f"{API}/buildings/{bid}/bills/electricity", json={"text": csv})
    client.put(f"{API}/buildings/{bid}/profile", json={"area": 6000})
    R = client.post(f"{API}/buildings/{bid}/analysis/airah", json={}).json()["results"]
    hours = next(c for c in R["corr"] if c["key"] == "hours")
    assert not hours["ok"], hours                      # the load factor is above what the assumed hours would give
    assert "not in place" not in hours["verdict"]
    assert "does not state the weekly hours" in hours["verdict"]
    client.delete(f"{API}/buildings/{bid}")
