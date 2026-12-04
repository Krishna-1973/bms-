"""Ensure Piccadilly sample reports are correct on every install.

Why other laptops still showed overall 25 / Sensor 0/82:
  - Reports live in each PC's SQLite DB, not inside Setup.exe.
  - Fresh installs have an empty DB; the old repair exited with
    "no legacy reports" and did nothing.
  - Opening reports after uploading only energy + manual (no filled
    BMS_Points.xlsx) produces Sensor 0 and overall ~25.

This script:
  1. Creates Piccadilly Tower from samples/ when missing.
  2. Uploads manual + electricity bill + BMS_Points.xlsx.
  3. Runs AIRAH analysis and generates the Executive + Detailed pair.
  4. Retires older broken versions when upgrading a bad DB.
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

import httpx

MIN_OVERALL = 40


def _fail(msg: str, code: int = 1) -> None:
    print(f"WARN: {msg}", flush=True)
    raise SystemExit(code)


def _as_list(payload):
    if payload is None:
        return []
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        return payload.get("value") or payload.get("items") or []
    return [payload]


def _is_piccadilly(name: str) -> bool:
    n = "".join(ch for ch in (name or "").lower() if ch.isalnum())
    return n in ("piccadillytower", "picadilytower")


def _wait_doc(client: httpx.Client, bid: str, doc_id: str, timeout: int = 120) -> None:
    # Manuals go processing → indexed (text ready) → optionally richer AI later.
    # Analysis only needs the text extract, so treat indexed/processed as done.
    ready = {"processed", "indexed", "ready", "extracted", "partial"}
    for _ in range(timeout):
        d = client.get(f"/buildings/{bid}/documents/{doc_id}").json()
        st = (d.get("status") or "").lower()
        if st in ready:
            return
        if st == "failed":
            _fail(f"document failed: {d.get('error')}")
        time.sleep(1)
    # Do not abort the whole seed: matrix + partial manual still yield correct Sensor scores.
    print(f"WARN: document still {st!r} after {timeout}s — continuing seed", flush=True)


def _find_sample(samples: Path, patterns: list[str]) -> Path | None:
    for pat in patterns:
        hits = sorted(samples.glob(pat))
        if hits:
            return hits[0]
    return None


def _upload_manual(client: httpx.Client, bid: str, path: Path) -> None:
    with path.open("rb") as fh:
        r = client.post(
            f"/buildings/{bid}/manuals",
            files={"file": (path.name, fh, "application/pdf")},
        )
    if r.status_code >= 400:
        _fail(f"manual upload failed ({r.status_code}): {r.text[:300]}")
    body = r.json()
    docs = body.get("documents") or []
    doc_id = None
    if docs:
        doc_id = docs[0].get("id")
    doc_id = doc_id or body.get("document_id")
    if doc_id:
        _wait_doc(client, bid, str(doc_id))


def _upload_bills(client: httpx.Client, bid: str, path: Path) -> None:
    with path.open("rb") as fh:
        r = client.post(
            f"/buildings/{bid}/bills/electricity",
            files=[("files", (path.name, fh, "application/pdf"))],
        )
    if r.status_code >= 400:
        _fail(f"bills upload failed ({r.status_code}): {r.text[:300]}")


def _import_matrix(client: httpx.Client, bid: str, matrix: Path) -> None:
    with matrix.open("rb") as fh:
        r = client.post(
            f"/buildings/{bid}/points/import",
            params={"frameworks": "airah,ashrae-g36"},
            files={
                "file": (
                    "BMS_Points.xlsx",
                    fh,
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
    if r.status_code >= 400:
        _fail(f"points import failed ({r.status_code}): {r.text[:300]}")


def _analyse_and_report(client: httpx.Client, bid: str, pid: str | None) -> tuple[int | None, dict]:
    accepted = client.post(
        f"/buildings/{bid}/analysis/airah",
        params={"async": "true"},
        json={"project_id": pid, "tz_offset_minutes": 0},
    )
    if accepted.status_code >= 400:
        _fail(f"analysis start failed ({accepted.status_code}): {accepted.text[:300]}")
    run_id = accepted.json()["run_id"]

    run = None
    for _ in range(240):
        r = client.get(f"/analysis/{run_id}").json()
        if r.get("status") == "succeeded":
            run = r
            break
        if r.get("status") == "failed":
            _fail(f"analysis failed: {r.get('error')}")
        time.sleep(1)
    if not run:
        _fail("analysis timed out")

    overall = run.get("overall")
    print(f"INFO: analysis succeeded overall={overall}", flush=True)
    if overall is None or int(overall) < MIN_OVERALL:
        _fail(f"sample produce weak overall={overall}; expected >= {MIN_OVERALL}")

    pair = client.post(
        f"/buildings/{bid}/reports/pair",
        params={"async": "false"},
        json={
            "framework": "airah",
            "project_id": pid,
            "run_id": run["id"],
            "formats": ["html", "pdf"],
            "ai_summary": False,
        },
    )
    if pair.status_code >= 400:
        _fail(f"report pair failed ({pair.status_code}): {pair.text[:300]}")
    return overall, pair.json()


def _delete_older(client: httpx.Client, reports: list, keep_ids: set[str]) -> int:
    removed = 0
    for r in reports:
        rid = str(r.get("id") or "")
        if not rid or rid in keep_ids:
            continue
        if r.get("kind") not in ("executive", "detailed_gap"):
            continue
        resp = client.delete(f"/reports/{rid}")
        if resp.status_code in (204, 404):
            removed += 1
    return removed


def _needs_refresh(building: dict, reports: list) -> bool:
    ready = [
        r for r in reports
        if r.get("status") == "ready" and r.get("kind") in ("executive", "detailed_gap")
    ]
    if len([r for r in ready if r.get("kind") == "executive"]) < 1:
        return True
    if len([r for r in ready if r.get("kind") == "detailed_gap"]) < 1:
        return True
    by_kind = {}
    for r in ready:
        k = r["kind"]
        cur = by_kind.get(k)
        if cur is None or int(r.get("version") or 0) > int(cur.get("version") or 0):
            by_kind[k] = r
    if max(int(by_kind[k].get("version") or 0) for k in by_kind) <= 1:
        # v1 can be good (fresh seed) or bad (empty matrix). Use overall.
        pass
    latest = (building.get("latest") or {}).get("AIRAH") or {}
    overall = latest.get("overall")
    if overall is None:
        return True
    return int(overall) < MIN_OVERALL


def main() -> None:
    if len(sys.argv) < 3:
        _fail("usage: repair_legacy_reports.py <base_api_url> <matrix_xlsx> [api_key] [samples_dir]")

    base = sys.argv[1].rstrip("/")
    matrix = Path(sys.argv[2])
    api_key = sys.argv[3] if len(sys.argv) > 3 and not sys.argv[3].startswith("-") else ""
    # Optional 4th arg, or infer samples/ next to the matrix file.
    samples = Path(sys.argv[4]) if len(sys.argv) > 4 else matrix.parent
    headers = {"X-API-Key": api_key} if api_key else {}

    if not matrix.is_file():
        _fail(f"matrix file not found: {matrix}")
    if not samples.is_dir():
        samples = matrix.parent

    manual = _find_sample(samples, ["*Piccadilly*.pdf", "*Functional Description*.pdf", "*Picadily*.pdf"])
    bills = _find_sample(samples, ["Electricity_12M_Report*.pdf", "*Electricity*.pdf"])

    with httpx.Client(base_url=base, headers=headers, timeout=300.0) as client:
        buildings = _as_list(client.get("/buildings").json())
        pic_list = [b for b in buildings if _is_piccadilly(b.get("name") or "")]
        target = pic_list[0] if pic_list else None

        if target is None:
            print("INFO: no Piccadilly building — seeding sample from installer samples/", flush=True)
            created = client.post("/buildings", json={"name": "Piccadilly Tower", "basis": "AIRAH"})
            if created.status_code >= 400:
                _fail(f"create building failed ({created.status_code}): {created.text[:300]}")
            target = created.json()
            bid = target["id"]
            pid = target.get("default_project_id")

            if manual:
                print(f"INFO: uploading manual {manual.name}", flush=True)
                _upload_manual(client, bid, manual)
            else:
                print("WARN: sample BMS manual not found; continuing with matrix only", flush=True)

            if bills:
                print(f"INFO: uploading bills {bills.name}", flush=True)
                _upload_bills(client, bid, bills)
            else:
                print("WARN: sample electricity report not found; continuing", flush=True)

            print("INFO: importing BMS_Points.xlsx", flush=True)
            _import_matrix(client, bid, matrix)

            # Stable rate so money figures render (INR matches prior known-good screenshots).
            try:
                client.put(
                    f"/buildings/{bid}/profile",
                    json={"site_name": "Piccadilly Tower", "currency": "INR", "rate": 12.0},
                )
            except Exception:
                pass

            overall, pj = _analyse_and_report(client, bid, pid)
            print(
                "OK: seeded Piccadilly sample "
                f"executive=v{pj['executive']['version']} "
                f"detailed=v{pj['detailed_gap']['version']} "
                f"overall={overall}",
                flush=True,
            )
            print(json.dumps({"executive": pj["executive"]["id"], "detailed_gap": pj["detailed_gap"]["id"]}), flush=True)
            return

        bid = target["id"]
        pid = target.get("default_project_id")
        reports = _as_list(client.get(f"/buildings/{bid}/reports").json())
        # Refresh building summary (overall) after list
        buildings = _as_list(client.get("/buildings").json())
        target = next((b for b in buildings if b.get("id") == bid), target)

        if not _needs_refresh(target, reports):
            print("OK: Piccadilly reports already look correct (overall >= 40)", flush=True)
            return

        print("INFO: Piccadilly reports need refresh — re-importing sample matrix", flush=True)
        if manual:
            try:
                _upload_manual(client, bid, manual)
            except SystemExit as e:
                print(f"WARN: manual refresh skipped: {e}", flush=True)
        if bills:
            try:
                _upload_bills(client, bid, bills)
            except SystemExit as e:
                print(f"WARN: bills refresh skipped: {e}", flush=True)

        _import_matrix(client, bid, matrix)
        overall, pj = _analyse_and_report(client, bid, pid)
        keep = {str(pj["executive"]["id"]), str(pj["detailed_gap"]["id"])}
        after = _as_list(client.get(f"/buildings/{bid}/reports").json())
        removed = _delete_older(client, after, keep)
        print(
            "OK: repaired Piccadilly reports "
            f"executive=v{pj['executive']['version']} "
            f"detailed=v{pj['detailed_gap']['version']} "
            f"overall={overall} removed_old={removed}",
            flush=True,
        )
        print(json.dumps({"executive": pj["executive"]["id"], "detailed_gap": pj["detailed_gap"]["id"]}), flush=True)


if __name__ == "__main__":
    main()
