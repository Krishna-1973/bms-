# Building Value Discovery — Technical Document

**Version:** 1.8.1  
**Audience:** Software engineers, integrators, and technical reviewers  
**Companion:** [User Manual](../user-manual/USER_MANUAL.md)

---

## 1. Purpose

Building Value Discovery (BVD) scores how well a building’s BMS can support the 20 OEH HVAC optimisation strategies. It traces each strategy through the points register, utility bills and building manual; scores design, system, subsystem, sensor and control effectiveness; finds gaps; and values savings, NPV, payback and carbon. It also gives an indicative NABERS Energy rating before and after optimisation.

Two frameworks are analysed separately:

| Framework | Slug | Role |
|---|---|---|
| AIRAH DA28 | `airah` | Traceability matrix of 20 strategies and linked points |
| ASHRAE Guideline 36 | `ashrae-g36` | Clause coverage against G36 high-performance sequences |

Each building owns assessment projects. A project owns analysis runs, financial assumptions and versioned reports (Executive + Detailed gap analysis per framework).

**Design rule:** scores, savings, money and carbon are calculated by deterministic Python. A local model (Ollama) may find and quote evidence, draft findings and optional narrative text, and answer questions. AI output is citation-checked and never changes a score or saving. Analysis and reports work with AI off.

---

## 2. System overview

```
┌─────────────┐     ┌──────────────────────────────────────────┐
│  Frontend   │────▶│  FastAPI backend  /api/v1                │
│  (static)   │     │  routers → services → engines / AI / PDF │
└─────────────┘     └───────────┬──────────────────────────────┘
                                │
        ┌───────────────────────┼───────────────────────┐
        ▼                       ▼                       ▼
   SQLite / Postgres      Local files / MinIO      Ollama (optional)
   (+ pgvector)           documents & reports      chat + embeddings
```

| Mode | Database | Storage | Tasks | Typical use |
|---|---|---|---|---|
| Windows installer / local | SQLite | `data/` or local dir | In-process (eager) | Single PC |
| Docker Compose | PostgreSQL 16 + pgvector | MinIO (S3) | Celery + Redis | Multi-service / shared |

Stack services (Compose): nginx (frontend + `/api` proxy), FastAPI backend, Celery worker, PostgreSQL, Redis, MinIO, optional Ollama profile.

---

## 3. Domain model

| Entity | Meaning |
|---|---|
| **Building** | Site under assessment; owns documents, points, bills, manuals, projects |
| **Project** | Assessment workspace; owns financial assumptions and report versions |
| **Document** | Uploaded file (PDF, DOCX, Excel, CSV, text); indexed for retrieval |
| **Analysis run** | One succeeded/failed execution of `airah` or `ashrae-g36` on current inputs |
| **Report** | Versioned Executive or Detailed gap output (HTML + PDF), tied to a run fingerprint |
| **AiFinding** | Cited, status-capped finding per strategy/clause; never mutates run results |

Building-scoped IDs are validated against the path: an ID belonging to another building returns 404.

---

## 4. Processing pipeline

Path taken by the report screen when three files are uploaded and **Generate both reports** is pressed:

| # | Step | API | Reader | Output |
|---|---|---|---|---|
| 1 | Create building | `POST /buildings` | — | Building + default project |
| 2 | Energy report | `POST …/bills/electricity` | Code: bills / energy_report | Monthly kWh, peak, annual total, gaps |
| 3 | BMS manual | `POST …/manuals` | Code: manual + constraints | Setpoints, plant, constraints (with page) |
| 4 | AI extraction | background | Qwen on indexed chunks | Address, floors, area, BMS platform — unverified until confirmed |
| 5 | Site settings | `PUT …/profile` | — | Currency, tariff, floor area (override manual) |
| 6 | Points list / matrix | `POST …/points/import` | Code: matrix | Strategies, points, links, site refs |
| 7 | Analyse | `POST …/analysis/airah` (and/or G36) | Engines | Layer scores, status, gaps, kWh, money, carbon, NABERS |
| 8 | Reports | `POST …/reports/pair` | Jinja → HTML → Chromium PDF | Executive + Detailed gap; validated vs run |
| 9 | AI findings | background after analysis | findings_service | Cited findings; UI can refresh reports |

Indexing: uploads are chunked (~800 tokens, 100 overlap, never across pages) and embedded with `bge-m3` for retrieval and chat.

### What feeds scores vs AI

| Input | Deterministic (scores / money) | AI (cited evidence only) |
|---|---|---|
| Electricity report | kWh, peak, baseline, load factor | Searchable for findings / chat |
| BMS manual | Strategy feature state, comfort, hours, constraints | Facts, equipment, findings, chat |
| Matrix / point list | Mapped / verified → subsystem, sensor, control | Searchable for findings |
| Tariff + currency | Spend, savings, NPV, payback; grid factor | — |

---

## 5. Calculation engines

Port of `legacy/original.html` (kept unchanged as methodology reference) into Python under `backend/app/engines/`.

| Package | Responsibility |
|---|---|
| `engines/core` | Shared analysis, features (regex on manual), energy |
| `engines/airah` | DA28 catalogue, subsystem mapping, strategy scoring |
| `engines/ashrae_g36` | Clause coverage and applicability |
| `engines/financial` | Capex phases, NPV, IRR, payback |
| `engines/nabers` | Indicative NABERS Energy before/after |
| `engines/evidence_status` | VERIFIED / MAPPED_UNVERIFIED / INFERRED / MISSING / CONFLICTING / N/A |
| `engines/gaps` | Gap category and severity labels (additive; does not change engine scores) |

### Layer scores

Design, System, Subsystem, Sensor and Control effectiveness are derived from point mapping/verification, manual feature detection and control-sequence checks. Overall score aggregates those layers.

### Strategy status (AIRAH)

Statuses such as `active`, `unverified`, `ready`, `partial`, `blocked`, `na` come from deterministic feature checks over the manual text (regex), not from the LLM. Partial rules for strategies #1 and #3 are generic (optimum stop missing; high-select / graphic override), not building-specific.

### Carbon

`saved_kWh × grid_factor / 1000` (NGER factor by currency/region configuration). Money figures require a tariff; otherwise reports show `TARIFF NEEDED`.

### Parity

14 scenarios / 156 parity tests compare Python engines to the original JavaScript within 0.5% (scores and statuses exact). Approved methodology deltas are listed in `docs/VALIDATION.md` (D1, D2, D10, D11).

---

## 6. Document intelligence and AI

Nothing leaves the machine: Ollama runs locally or on your own host. With `AI_ENABLED=false` or no reachable model, documents remain readable and keyword-searchable; analysis and reports continue.

| AI does | AI never does |
|---|---|
| Classify documents; extract facts with quotes | Apply bills/manuals/matrices as analysis inputs (user must **Apply**) |
| Draft findings from retrieved excerpts | Invent points, equipment, savings or compliance claims |
| Write narrative around engine figures (placeholders) | Change scores, readiness, savings, NPV or payback |
| Answer building-scoped chat with citations | Mix buildings or treat auto-mapped points as verified |

### Models

| Setting | Role |
|---|---|
| `OLLAMA_MODEL` | Primary chat / JSON (installer picks by GPU; often `qwen3.5:4b` or `27b`) |
| `OLLAMA_FALLBACK_MODEL` | Used if primary missing or call fails |
| `OLLAMA_EMBEDDING_MODEL` | `bge-m3` (1024-d vectors) |

Guardrails: structured JSON schemas; citation resolve against chunk text; findings status capped by deterministic evidence (`cap_status`); severity from rules, not the model; report validation re-checks citations before approval.

---

## 7. API

- Base path: `/api/v1`
- Live docs: `/docs` (Swagger), schema: `/openapi.json`
- Generated reference: [API.md](../API.md) (`backend/scripts/gen_api_docs.py`)
- Error envelope: `{"error": {"code", "message", "details", "request_id"}}`
- Async endpoints accept `?async=true` → 202 + poll status URL (Celery; eager = background thread)

### Endpoint groups

| Group | Examples |
|---|---|
| Health / auth | `/health`, `/health/ready`, `/auth/me` |
| Buildings / projects | CRUD, profile, assumptions |
| Inputs | bills, manuals, points import, matrices, documents |
| Analysis | airah, ashrae-g36, complete, run history / latest |
| Reports | generate, pair, preview, approve, version history |
| AI | status, models, chat |
| Findings | list / refresh AI findings |

When `API_KEY` is set, send `X-API-Key` or `Authorization: Bearer <key>` on `/api/v1` (health and `/auth/me` are open; localhost exempt while `API_KEY_LOCAL_EXEMPT` is on). See [INTEGRATION.md](../INTEGRATION.md).

---

## 8. Frontend

`frontend/app/` — plain HTML, CSS and JS (no build step). Assets (logo, fonts) live in `frontend/assets/`.

Primary surfaces: upload / site settings / generate reports; documents; dashboard; analysis centre; assistant; reports list with PDF/HTML preview and version history. UI prefers the latest ready report pair (`latest_only`) with cache-bust version query.

---

## 9. Data storage and schema

| Concern | Local | Docker |
|---|---|---|
| Relational data | SQLite (`bvd.db` / `data/`) | PostgreSQL 16 |
| Embeddings | SQLite-compatible storage | pgvector HNSW |
| Files | Local directory | MinIO private bucket |
| Migrations | Alembic (`backend/alembic/`) | Same on container start |
| Reference DDL | — | `database/schema.sql` (generated) |

Schema evolves through numbered migrations (base schema, catalogue seed, documents, pgvector/findings, SQLite embedding fixes, later revisions). Methodology catalogues are seeded on upgrade.

---

## 10. Security and network access

Default install: listen on localhost only; no API key required on the same PC.

`Install.bat -AllowNetwork` (or Setup.exe option):

1. Sets `APP_HOST=0.0.0.0` and a fixed port (default 8000)
2. Opens Windows Firewall (admin once); optional `-AllowFrom` CIDR scope
3. Creates API key; writes `runtime/connection.txt`
4. Optional CORS via `-AllowedOrigins`

Frontend URL and API base are the same origin/port. Building data is never returned without a valid key when network mode is on. AI endpoints never expose the Ollama address.

---

## 11. Deployment

### Windows installer (1.8.1)

`Install.bat` / `BuildingValueDiscovery-Setup-1.8.1.exe` → `%LOCALAPPDATA%\BuildingValueDiscovery` (or project tree for bat install):

- Python 3.12, Ollama + models, venv, Tesseract OCR, Playwright Chromium
- Settings in `runtime/bvd.env`; DB under `data/`
- Shortcuts: Start / Stop; tray icon; logs in `runtime/logs/`
- Fresh install seeds Piccadilly demonstration scores; upgrade repair regenerates stale report versions

### Docker

```bash
cp .env.example .env   # set POSTGRES_PASSWORD, MINIO_ROOT_PASSWORD
docker compose up -d --build
```

| URL | Service |
|---|---|
| http://localhost:8080 | Frontend (nginx) |
| http://localhost:8000/api/v1 | API |
| http://localhost:8000/docs | Swagger |
| http://localhost:9001 | MinIO console (local bind) |

Ollama on host by default (`host.docker.internal`); or `docker compose --profile ollama up -d`.

### Local without Docker

Python 3.12, SQLite, local storage, `CELERY_EAGER=true`, uvicorn on port 8000 serving API + `FRONTEND_DIR`. See README quick start.

### PDF engines

`PDF_ENGINE`: `auto` | `chromium` | `weasyprint` | `off`. Chromium preferred; HTML still produced if PDF unavailable.

---

## 12. Configuration (selected)

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | SQLAlchemy URL (Postgres or SQLite) |
| `STORAGE_BACKEND` / `STORAGE_DIR` / S3_* | File storage |
| `CELERY_EAGER` | In-process tasks when true |
| `AI_ENABLED`, `OLLAMA_*` | Local model |
| `API_KEY`, `APP_HOST`, `CORS_ORIGINS` | Network integration |
| `ENABLE_DEMO` | Demonstration building |
| `MAX_UPLOAD_MB` | Upload size limit |
| `PDF_ENGINE` | Report PDF renderer |

Full examples: `.env.example`, `runtime/bvd.env` after install.

---

## 13. Project layout

```
legacy/original.html          methodology reference (unchanged)
frontend/app/                 report UI (static)
backend/app/
  api/v1/                     REST routers
  ai/                         Ollama client, prompts, citations, retrieval, chat
  engines/                    AIRAH, G36, energy, financial, NABERS, evidence, gaps
  document_processing/        bills, manual, matrix, point-list parsers
  document_intelligence/      extract, classify, chunk, index
  reports/                    Jinja templates, render, validation, versions
  workers/                    Celery tasks
backend/alembic/              migrations
backend/tests/                unit, API, parity, AI guardrails, e2e
docs/                         AI, API, architecture, flow, validation, this document
installer/                    Windows setup packaging
```

---

## 14. Testing and quality gates

From `backend/` with `requirements-dev.txt`:

| Check | Command / note |
|---|---|
| Full suite | `pytest --cov` (fails under 80% coverage) |
| Skip browser | `pytest -m "not e2e"` |
| Live Ollama | `pytest -m ollama` |
| Lint / types | `ruff check .` · `mypy app` |
| Parity | 14 scenarios vs original JS |
| AI guardrails | Ollama test double; citation and status caps |
| Report validation | Structure, tampering, HTML/PDF document checks |

Recorded validation snapshot: hundreds of automated tests green on Windows 11 + Python 3.12 + SQLite local fallback; Docker stack configured but may be unverified on machines without Docker. Details: [VALIDATION.md](../VALIDATION.md).

---

## 15. Related documents

| Document | Contents |
|---|---|
| [ARCHITECTURE.md](../ARCHITECTURE.md) | Deterministic vs AI boundaries, review Q&A |
| [FLOW.md](../FLOW.md) | Upload → report sequence |
| [AI.md](../AI.md) | Models, pipeline, guardrails |
| [API.md](../API.md) | Full endpoint reference |
| [INTEGRATION.md](../INTEGRATION.md) | Network API key and call sequence |
| [VALIDATION.md](../VALIDATION.md) | Parity, discrepancies, coverage |
| [GAP_PRIORITISATION.md](../GAP_PRIORITISATION.md) | Evidence status and gap categories |
| [MIGRATION_INVENTORY.md](../MIGRATION_INVENTORY.md) | Original → Python mapping |
| [User Manual](../user-manual/USER_MANUAL.md) | End-user install and workflow |

---

*Building Value Discovery Technical Document · Version 1.8.1*
