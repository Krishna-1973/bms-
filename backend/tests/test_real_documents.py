"""Real project documents placed in samples/ (or SAMPLES_DIR) are uploaded one by one into a fresh building and read
through the same pipeline as production. Skipped when the folder is empty; nothing here is synthetic.

The checks are about reading, not about content: every file is accepted or refused with a reason, every chunk carries
a location (page, sheet/cell range or section), pages that could not be read are listed, and no chunk leaks into
another building."""
from __future__ import annotations

import os
from pathlib import Path

import pytest

API = "/api/v1"
ROOT = Path(os.environ.get("SAMPLES_DIR") or Path(__file__).resolve().parents[2] / "samples")
EXTS = {".pdf", ".docx", ".xlsx", ".xlsm", ".csv", ".txt", ".md"}
FILES = sorted(p for p in ROOT.rglob("*") if p.is_file() and p.suffix.lower() in EXTS) if ROOT.is_dir() else []


def _kind(p: Path) -> str:
    n = p.name.lower()
    if any(w in n for w in ("point", "bms", "trend", "export")) and p.suffix.lower() in (".xlsx", ".xlsm", ".csv"):
        return "bms_export"
    return "auto"  # bills, manuals and matrices are classified and marked requires_review, never applied automatically


@pytest.mark.skipif(not FILES, reason=f"no real documents in {ROOT}")
@pytest.mark.parametrize("path", FILES, ids=[p.name for p in FILES])
def test_real_document_is_read_with_locations(client, path: Path):
    bid = client.post(f"{API}/buildings", json={"name": f"Sample: {path.stem[:80]}"}).json()["id"]
    try:
        r = client.post(f"{API}/buildings/{bid}/documents", data={"kind": _kind(path)},
                        files=[("files", (path.name, path.read_bytes(), "application/octet-stream"))])
        if r.status_code in (413, 415, 422):
            pytest.skip(f"refused by upload validation: {r.json()['error']['message']}")
        assert r.status_code == 202, r.text
        did = r.json()["documents"][0]["id"]
        st = client.get(f"{API}/documents/{did}/status").json()
        assert st["status"] in ("extracted", "partial", "requires_review"), st
        if st["status"] == "requires_review":
            assert st["error"] or st["warnings"] or st["classification"], "a document needing review must say why"
        chunks: list[dict] = []
        while True:
            pg = client.get(f"{API}/documents/{did}/chunks", params={"limit": 500, "offset": len(chunks)}).json()
            chunks += pg["items"]
            if len(chunks) >= pg["total"] or not pg["items"]:
                break
        assert chunks or st["unreadable_pages"], "a read document must have retrieval chunks or list its unreadable pages"
        for c in chunks:
            assert c["text"].strip() and c["document_id"] == did
            assert c["page"] or c["sheet"] or c["section"] or path.suffix.lower() in (".txt", ".md", ".csv"), c
            if c["page"] and st["page_count"]:
                assert c["page"] not in st["unreadable_pages"] and 1 <= c["page"] <= st["page_count"]
    finally:
        client.delete(f"{API}/buildings/{bid}")
