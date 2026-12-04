# Local AI: document intelligence, evidence and narratives

The platform uses a local model (Ollama) to read building documents, cite them, and write explanatory text. It never calculates anything. Every score, readiness value, saving, NPV, payback and gap priority comes from the deterministic Python engines, which match the original JavaScript (see [VALIDATION.md](VALIDATION.md)). Nothing leaves the machine: Ollama runs locally or on your own server.

With AI switched off (`AI_ENABLED=false`) or no model reachable, documents are still read, chunked and keyword-searchable, and analysis and reports work. The AI blocks show "not generated" or "not available" together with the reason.

## What the AI does and does not do

| The AI does | The AI never does |
|---|---|
| Classifies uploaded documents and suggests their kind | Apply a bill, manual, matrix or point list as an analysis input (the user does, with **Apply as input**) |
| Extracts building facts and equipment, each with a quote and page | Mark an extracted fact or equipment item as confirmed (they start `unverified` or `inferred`) |
| Drafts findings for AIRAH strategies and G36 clauses from cited excerpts | Invent points, equipment, measurements, clauses or savings: the checks below reject such a response |
| Writes the narrative paragraphs of the reports around engine figures | Write a figure: figures are placeholders filled from the engine result |
| Answers questions about one building from that building's documents | Mix buildings, or answer without a citation unless it says the documents don't answer the question |
| — | Claim compliance, or treat an auto-mapped point as verified |

## Pipeline

```mermaid
flowchart LR
  up[Upload] --> val["Validate: type, MIME, size, SHA-256"]
  val --> ext["Read: PDF per page, DOCX, Excel/CSV with cell ranges, text"]
  ext --> ocr["OCR pages without text (Tesseract, 300 dpi)"]
  ocr --> cls["Classify (rules, then the model)"]
  cls --> chk["Chunk: about 800 tokens, 100 overlap, never across pages"]
  chk --> emb["Embed with bge-m3 (1024 dimensions)"]
  emb --> idx[("document_chunks + pgvector HNSW")]
  idx --> rag["Retrieval: always filtered by building"]
  run["Deterministic engines"] --> ev["Evidence status per point, strategy, clause"]
  ev --> fnd["AI findings: cited, validated, status capped, severity by rule"]
  rag --> fnd
  rag --> chat["Assistant"]
  rag --> nar["Report narratives with placeholders"]
```

## Models

| Setting | Server default | This machine | Role |
|---|---|---|---|
| `OLLAMA_MODEL` | `qwen3.5:27b` | `qwen3.5:9b` (4 GB GPU, 16 GB RAM) | Primary chat model |
| `OLLAMA_FALLBACK_MODEL` | `qwen3.5:9b` | `qwen3.5:9b` | Used when the primary model is not installed or a call to it fails |
| `OLLAMA_EMBEDDING_MODEL` | `bge-m3` | `bge-m3` | Embeddings; must give 1024 dimensions to match the vector column |

At startup, and at most every 30 seconds after that, the backend asks Ollama which models are installed (`/api/tags`), then picks the primary model if it is there and the fallback model otherwise. `GET /api/v1/ai/status` and `GET /api/v1/ai/models` report the choice and the reason when nothing is usable. Neither returns the Ollama address.

Other settings: `OLLAMA_NUM_CTX` (8192; about half goes to evidence excerpts), `OLLAMA_TIMEOUT_S` (300), `AI_MAX_RETRIES` (2, so three attempts), `AI_TEMPERATURE` (0.1), `AI_MAX_TARGETS` (30 requirements enriched per analysis run, safety-related and highest-value first) and `RETRIEVAL_TOP_K` (8).

### Setup

**Windows or macOS, local run:**
1. Install Ollama from https://ollama.com.
2. Pull the models: `ollama pull qwen3.5:9b` and `ollama pull bge-m3` (add `qwen3.5:27b` if the GPU has room).
3. In `backend/.env`, set `AI_ENABLED=true`, `OLLAMA_BASE_URL=http://localhost:11434` and `OLLAMA_MODEL=qwen3.5:9b`.

**Docker, Ollama on the host:** this is the compose default, `OLLAMA_BASE_URL=http://host.docker.internal:11434`. Compose adds the `host-gateway` mapping, so it works on Linux too. On Linux, Ollama must listen on an address the containers can reach (`OLLAMA_HOST=0.0.0.0`).

**Docker, Ollama in a container:** run `docker compose --profile ollama up -d` and set `OLLAMA_BASE_URL=http://ollama:11434`. The one-shot `ollama-pull` service pulls the three configured models into the `ollamadata` volume. For a GPU, uncomment the `deploy` block of the `ollama` service (this needs the NVIDIA Container Toolkit).

**OCR:** the backend image includes Tesseract (`tesseract-ocr`, `tesseract-ocr-eng`). For a local Windows run, install it with `winget install UB-Mannheim.TesseractOCR`. Set `TESSERACT_CMD` if it is not on PATH. Without Tesseract, a page with no text layer is listed as unreadable and the document is marked `partial` with a warning. Nothing is guessed for that page.

## Document intelligence

- **Formats:** PDF (PyMuPDF per page, pdfplumber tables with their page number), DOCX (paragraphs under their heading, tables), XLSX/XLSM/XLS/CSV (each table keeps its sheet name and A1 cell range), TXT and Markdown (`#` and numbered headings such as `5.16.2 Static pressure reset` start sections). Image files are not accepted; scan them to PDF first.
- **OCR:** only for PDF pages with fewer than 30 characters of text, up to `OCR_MAX_PAGES`. OCR'd chunks are marked `source=ocr`.
- **Chunks:** about 800 tokens each, with about 100 tokens of overlap. A chunk never spans two pages. Table chunks repeat the header row and carry their own row range, for example `B4:D5`. Each chunk is tagged with frameworks, equipment tags and requirement references (for example `S3`, `5.16.2`) for filtering.
- **Classification:** rules first, then the model when available. Bills, manuals, matrices and point lists are marked `requires_review` with a suggestion and never applied automatically.
- **Statuses:** `uploaded`, `processing`, `extracted` (read, keyword-searchable), `indexed` (embedded too), `partial` (some pages unreadable), `requires_review`, `failed`. When embeddings could not be generated, `index_warning` says why. Keyword retrieval still works.


## Reading a BMS manual with Qwen

When a manual is uploaded, the built-in reader fills the form from what the text states. The local model then reads the whole manual a second time, **one topic at a time** (address, floors and floor area; operating hours and energy; plant, BMS platform and control systems). For each topic the most relevant excerpts are retrieved from the whole document, so a long manual is not cut off. Each fact must quote the manual. A fact whose quote is missing from the excerpts, that answers a different topic, or that says it is not stated is dropped on its own, so one bad fact no longer discards the rest. A field with a closed meaning must name something of that kind: an energy source has to be a fuel or utility, so "outside air" taken from a night-purge sentence is dropped. Equipment items are checked the same way. Facts are stored as unverified and are never used in a score until a person confirms them. The page waits for the reading (progress comes from `GET /documents/{id}/status` under `ai_extraction`) and then lists the facts with their page and quote.

On a slow computer a 4B model needs minutes per topic. `OLLAMA_TIMEOUT_S` (default 300, set to 900 in `runtime/bvd.env` here) is how long one model call may take.

## Retrieval

`retrieval.search` requires the building id as a UUID; any other type raises an error, so a call without a building filter cannot run. On PostgreSQL it ranks by pgvector cosine distance (HNSW index). On SQLite it computes cosine similarity over the building's chunks. A keyword score re-ranks the results: 0.65 × vector + 0.35 × keyword, plus a bonus for matching equipment or requirement tags. Filters cover project, framework (chunks tagged with another framework are excluded; untagged chunks stay), document kind, document, page, equipment and requirement reference. The excerpts sent to the model are trimmed to the context budget.

## Prompts

Versioned templates in `backend/app/ai/prompts/*.md`. The version is stored with every AI task and finding, and `GET /ai/status` lists the versions in use.

| Prompt | Version | Used for |
|---|---|---|
| `classification` | 1.0 | Document kind |
| `building_info` | 1.2 | Profile facts, asked one topic at a time (address/floors/area, hours/energy, plant/BMS), with quotes |
| `equipment` | 1.0 | Equipment inventory with quotes |
| `bms_points` | 1.0 | Point lists in documents |
| `airah_gap` | 1.0 | Findings for one AIRAH strategy |
| `g36_gap` | 1.0 | Findings for one G36 clause |
| `recommendations` | 1.0 | Recommended actions |
| `executive_writing` | 1.1 | Executive summary paragraphs |
| `detailed_writing` | 1.1 | Methodology and findings paragraphs of the detailed report |
| `quality_review` | 1.0 | Second pass over a filled narrative against the facts |
| `chat` | 1.0 | Assistant answers |

## Guardrails, enforced in code

Every response must match a JSON schema (Pydantic, `app/ai/schemas.py`); Ollama is asked for that schema directly. If the response is invalid JSON, breaks the schema or fails one of the checks below, it goes back to the model with the errors, up to `AI_MAX_RETRIES` times. A response that still fails is stored as `rejected` and never used. If the primary model's call fails, the fallback model is tried. Every attempt is logged in `ai_tasks` with the model, prompt version, tokens, duration, outcome and error.

| Check | Rule |
|---|---|
| Citations | A quote must appear, after whitespace and case normalisation, in the chunk it cites, and that chunk must be one of the excerpts retrieved for this request, so from this building. An ellipsis may join quoted parts in order. A quote needs at least 8 characters. |
| Points | A finding may only name points that exist in the building's point register and belong to the requirement being assessed. Any other tag in the text is rejected. |
| Equipment | Named equipment must exist in the building's equipment inventory. |
| Figures | Findings may not contain money, energy or carbon figures. Narratives may not contain any number except standard references (Guideline 36, section 5.16, OEH #3) and the "/100" scale. Figures appear only as `{placeholder}` and are filled from the engine result. |
| Requirement | A finding must reference the strategy or clause it was asked about, with the right framework. |
| Compliance | "Compliant", "complies", "certified" and similar wording is rejected in narratives. Report validation rejects it anywhere in a report unless it is negated. |
| Evidence status | The model's status is capped by the engine's evidence: it cannot claim VERIFIED unless the requirement's points are verified, it needs a citation for VERIFIED, and auto-mapped points cap it at MAPPED_UNVERIFIED. A capped finding is stored as `downgraded` with a note. |
| Severity | Set by the documented rules F0 to F6 ([GAP_PRIORITISATION.md](GAP_PRIORITISATION.md#4-ai-finding-severity)) from the final status, safety relevance and the linked engine gap. The model's suggestion is kept for reference only. |
| Narrative review | After the automatic checks, the `quality_review` prompt reads the filled text against the facts. A critical issue drops the block, which is then shown as "not generated". |

### Evidence statuses

| Status | Meaning |
|---|---|
| `VERIFIED` | Confirmed on site: a point verified with the site reference checked, or a passed G36 workbook clause |
| `MAPPED_UNVERIFIED` | Matched to a BMS object (by import, auto-match or the user) but not checked on site |
| `INFERRED` | Suggested by a document excerpt, with no point evidence |
| `MISSING` | No evidence |
| `CONFLICTING` | Two sources disagree (rules K1 to K4: register versus documents, or two documents) |
| `NOT_APPLICABLE` | Not applicable to this building |

AIRAH and G36 are assessed separately. Each has its own runs, evidence, findings and reports. The management overview shows both side by side and never combines their scores.

## Reports

- **Narrative blocks** (Executive summary; Methodology and findings in the detailed report) are drafted with placeholders such as `{overall_score}` or `{annual_savings}`. They are filled from the engine result in bold, under the label "AI-drafted from cited evidence · *model*". Without bills, money placeholders read **NOT QUANTIFIED**, never zero.
- **Validation** runs on every rendered report and again on approval. It reads the machine-readable data block embedded in the report and compares it, and the visible text, with the database:
  - building identity and framework;
  - runs belong to this building;
  - scores, sub-scores and savings equal the stored analysis result;
  - NOT QUANTIFIED is shown when savings are not quantified;
  - source documents exist, belong to the building and have unchanged checksums;
  - every cited quote is still in its chunk;
  - findings reference requirements of this analysis;
  - mapped-but-unverified points are labelled;
  - no unsupported compliance claims;
  - the executive and detailed reports share the analysis version.

  A failed critical check blocks approval (409 `validation_failed`). AI blocks that were not generated are warnings.
- **Evidence register:** `GET /reports/{id}/evidence` lists the documents and cited excerpts a report relies on.

## Endpoints

| Endpoint | Purpose |
|---|---|
| `GET /api/v1/ai/status?refresh=&building_id=` | Enabled, reachable, selected models, OCR, prompt versions; per building: chunks, embedded, AI task outcomes |
| `GET /api/v1/ai/models` | Configured and selected models, installed list |
| `POST /api/v1/ai/chat` | `{building_id, question, project_id?, framework?, document_ids?}`. Returns the answer, checked citations (document, page, sheet, cell range), `insufficient_evidence` and the passages considered. 503 `ai_unavailable` without a model. |
| `POST /api/v1/analysis/{run_id}/findings/enrich` | (Re)generate the AI findings of a run in the background; progress in the run's `ai_status` / `ai_summary` |
| `GET /api/v1/analysis/{run_id}/findings` | Validated findings with citations, rule severity and validation notes |
| `POST /api/v1/buildings/{id}/requirement-sets/ashrae-g36` | Import a G36 requirements workbook as the active requirement set. Until one is imported, the embedded G36 catalogue is used. Scores always use the embedded catalogue. |

## Testing

- **Test double** (`backend/tests/ollama_double.py`, labelled as such): an `httpx.MockTransport` that serves `/api/tags`, `/api/chat` and `/api/embed` with scripted answers and hash embeddings. It tests the guardrails (schema retries, fallback, citation, point, equipment and figure checks, status caps, building isolation) without a model. It is never used outside tests.
- **Live tests** (`pytest -m ollama`, excluded by default): run the real model through the same checks (embedding dimension, a schema-valid classification, a grounded chat answer). They passed against `qwen3.5:9b` and `bge-m3` on this machine. They show that the guardrails hold for the real model, not that its answers are good.
- **Real documents** (`tests/test_real_documents.py`): reads every file in `samples/` (or `SAMPLES_DIR`) through the production pipeline. It is skipped while the folder is empty. Production readiness for a document type depends on these runs; see [VALIDATION.md](VALIDATION.md).

## Limits

- Answer quality depends on the model and the documents. A 9B model drafts shorter, more cautious findings than the 27B model and is more often rejected by the checks. Rejected output is logged, never shown as a finding.
- The checks prove that a quote exists in a building's document and that the named points and equipment exist. They cannot prove the model read the quote correctly. Findings therefore start as drafts with an evidence status, and none is VERIFIED without verified points.
- On SQLite (local run), a report with AI narratives takes minutes to generate. The database runs in WAL mode, and model calls happen outside write transactions, so other edits are not blocked meanwhile. Generate reports with `?async=true` (the frontend does).
