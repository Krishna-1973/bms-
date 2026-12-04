"""Writes docs/API.md from the app's OpenAPI schema.

    python scripts/gen_api_docs.py            (from backend/)
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("DATABASE_URL", "sqlite://")
os.environ.setdefault("STORAGE_BACKEND", "local")

from app.main import app  # noqa: E402

METHODS = ("get", "post", "put", "delete")


def _schema_name(s: dict | None) -> str:
    if not s:
        return ""
    if "$ref" in s:
        return s["$ref"].rsplit("/", 1)[-1]
    if s.get("type") == "array":
        return f"list[{_schema_name(s.get('items'))}]"
    if "anyOf" in s:
        return " | ".join(_schema_name(x) or x.get("type", "") for x in s["anyOf"])
    return s.get("type", "")


def _body(op: dict) -> str:
    content = (op.get("requestBody") or {}).get("content") or {}
    out = []
    for ctype, c in content.items():
        name = _schema_name(c.get("schema"))
        out.append(f"`{ctype}`" + (f" `{name}`" if name and not name.startswith("Body_") else ""))
    return ", ".join(out)


def _responses(op: dict) -> str:
    out = []
    for code, r in sorted(op.get("responses", {}).items()):
        if code == "422":
            continue
        schema = next(iter((r.get("content") or {}).values()), {}).get("schema")
        name = _schema_name(schema)
        out.append(f"{code}" + (f" `{name}`" if name else ""))
    return ", ".join(out)


def main() -> None:
    spec = app.openapi()
    lines = [
        "# API reference",
        "",
        f"Generated from the OpenAPI schema of **{spec['info']['title']} {spec['info']['version']}** by "
        "`backend/scripts/gen_api_docs.py`. Do not edit by hand. The live, interactive version is at `/docs` (Swagger UI) "
        "and the raw schema at `/openapi.json`.",
        "",
        "## Conventions",
        "",
        "- Base path `/api/v1`. Ids are UUIDs. Every building-scoped id is checked against the building in the path: "
        "an id that belongs to another building returns 404.",
        "- Errors use one envelope: `{\"error\": {\"code\", \"message\", \"details\", \"request_id\"}}`. Codes: `not_found`, "
        "`validation_failed`, `conflict`, `analysis_missing`, `analysis_stale`, `document_unreadable`, `payload_too_large`, "
        "`unsupported_media_type`, `forbidden`, `internal_error`, `bad_request`, `fact_unconfirmed`, `report_not_ready`, "
        "`run_not_succeeded`, `ai_disabled`, `ai_running`, `ai_unavailable` (503: no local model; `details.status` says why), "
        "`unauthorized` (401: API key missing or wrong).",
        "- When the server has an API key (`API_KEY`), send it in `X-API-Key` (or `Authorization: Bearer <key>`) on every "
        "`/api/v1` request. Health checks and `/api/v1/auth/me` are open; requests from the server's own machine need no key "
        "while `API_KEY_LOCAL_EXEMPT` is on. See [INTEGRATION.md](INTEGRATION.md).",
        "- Approving a report re-runs its validation on the stored file; a failed critical check returns 409 "
        "`validation_failed` with the failed check ids in `details.failed`.",
        "- Send `X-Request-ID` to correlate logs; it is echoed back (one is generated otherwise).",
        "- Endpoints marked *async* accept `?async=true` and return 202 with a status URL; the work runs on the Celery worker "
        "(in eager mode on a background thread). Reports generated this way are `queued` then `rendering`; poll "
        "`GET /api/v1/reports/{report_id}` until `ready` or `failed`.",
        "- Framework slugs: `airah` (AIRAH DA28) and `ashrae-g36` (ASHRAE Guideline 36).",
        "- AI endpoints never return the Ollama address; answers and findings cite only the requested building's documents. "
        "See [AI.md](AI.md).",
        "",
    ]
    by_tag: dict[str, list[tuple[str, str, dict]]] = {}
    for path, item in spec["paths"].items():
        for m in METHODS:
            if m in item:
                op = item[m]
                by_tag.setdefault((op.get("tags") or ["other"])[0], []).append((m.upper(), path, op))
    for tag in sorted(by_tag):
        lines += [f"## {tag.capitalize()}", "", "| Method | Path | Summary | Body | Responses |", "|---|---|---|---|---|"]
        for m, path, op in by_tag[tag]:
            summary = (op.get("summary") or "").replace("|", "\\|")
            if any(p.get("name") == "async" for p in op.get("parameters", [])):
                summary += " *(async)*"
            cells = [summary, _body(op), _responses(op)]
            cells = [c.replace(" | ", " \\| ") for c in cells]
            lines.append(f"| {m} | `{path}` | {cells[0]} | {cells[1]} | {cells[2]} |")
        lines.append("")
        for m, path, op in by_tag[tag]:
            params = [p for p in op.get("parameters", []) if p.get("in") == "query"]
            desc = (op.get("description") or "").strip()
            if not params and not desc:
                continue
            lines.append(f"**{m} `{path}`**" + (f": {desc}" if desc else ""))
            for p in params:
                req = " (required)" if p.get("required") else ""
                pdesc = p.get("description") or (p.get("schema") or {}).get("description") or ""
                lines.append(f"- `{p['name']}`{req}: {_schema_name(p.get('schema'))}{' — ' + pdesc if pdesc else ''}")
            lines.append("")
    lines += ["## Schemas", ""]
    for name, s in sorted(spec.get("components", {}).get("schemas", {}).items()):
        if name.startswith(("Body_", "HTTPValidationError", "ValidationError")):
            continue
        props = s.get("properties") or {}
        if not props:
            continue
        req = set(s.get("required") or [])
        fields = ", ".join(f"`{k}`{'' if k in req else '?'}: {_schema_name(v) or 'object'}" for k, v in props.items())
        lines.append(f"- **{name}**: {fields}")
    out = BACKEND.parent / "docs" / "API.md"
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"wrote {out} ({sum(len(v) for v in by_tag.values())} operations)")


if __name__ == "__main__":
    main()
