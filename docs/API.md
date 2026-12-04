# API reference

Generated from the OpenAPI schema of **Building Value Discovery API 2.0.0** by `backend/scripts/gen_api_docs.py`. Do not edit by hand. The live, interactive version is at `/docs` (Swagger UI) and the raw schema at `/openapi.json`.

## Conventions

- Base path `/api/v1`. Ids are UUIDs. Every building-scoped id is checked against the building in the path: an id that belongs to another building returns 404.
- Errors use one envelope: `{"error": {"code", "message", "details", "request_id"}}`. Codes: `not_found`, `validation_failed`, `conflict`, `analysis_missing`, `analysis_stale`, `document_unreadable`, `payload_too_large`, `unsupported_media_type`, `forbidden`, `internal_error`, `bad_request`, `fact_unconfirmed`, `report_not_ready`, `run_not_succeeded`, `ai_disabled`, `ai_running`, `ai_unavailable` (503: no local model; `details.status` says why), `unauthorized` (401: API key missing or wrong).
- When the server has an API key (`API_KEY`), send it in `X-API-Key` (or `Authorization: Bearer <key>`) on every `/api/v1` request. Health checks and `/api/v1/auth/me` are open; requests from the server's own machine need no key while `API_KEY_LOCAL_EXEMPT` is on. See [INTEGRATION.md](INTEGRATION.md).
- Approving a report re-runs its validation on the stored file; a failed critical check returns 409 `validation_failed` with the failed check ids in `details.failed`.
- Send `X-Request-ID` to correlate logs; it is echoed back (one is generated otherwise).
- Endpoints marked *async* accept `?async=true` and return 202 with a status URL; the work runs on the Celery worker (in eager mode on a background thread). Reports generated this way are `queued` then `rendering`; poll `GET /api/v1/reports/{report_id}` until `ready` or `failed`.
- Framework slugs: `airah` (AIRAH DA28) and `ashrae-g36` (ASHRAE Guideline 36).
- AI endpoints never return the Ollama address; answers and findings cite only the requested building's documents. See [AI.md](AI.md).

## Ai

| Method | Path | Summary | Body | Responses |
|---|---|---|---|---|
| GET | `/api/v1/ai/status` | Ollama availability, selected models, OCR and indexing status |  | 200 |
| GET | `/api/v1/ai/models` | Models installed in Ollama and the configured primary / fallback / embedding models |  | 200 |
| POST | `/api/v1/ai/chat` | Ask about one building; answered only from its documents, with checked citations | `application/json` `ChatIn` | 200 |

**GET `/api/v1/ai/status`**
- `refresh`: boolean — Probe Ollama now instead of using the 30 s cache
- `building_id`: string | null

**GET `/api/v1/ai/models`**
- `refresh`: boolean

## Analysis

| Method | Path | Summary | Body | Responses |
|---|---|---|---|---|
| POST | `/api/v1/buildings/{building_id}/analysis/airah` | Run the AIRAH DA28 analysis *(async)* | `application/json` `RunRequest \| null` | 200 `RunOut`, 202 `RunAccepted` |
| POST | `/api/v1/buildings/{building_id}/analysis/ashrae-g36` | Run the ASHRAE Guideline 36 analysis *(async)* | `application/json` `RunRequest \| null` | 200 `RunOut`, 202 `RunAccepted` |
| POST | `/api/v1/buildings/{building_id}/analysis/complete` | Run AIRAH and ASHRAE G36 (two separate runs) *(async)* | `application/json` `RunRequest \| null` | 200 `CompleteOut`, 202 `list[RunAccepted]` |
| GET | `/api/v1/buildings/{building_id}/analysis` | Run history |  | 200 `list[RunSummary]` |
| GET | `/api/v1/buildings/{building_id}/analysis/runs` | Runs of one project and framework a report can be rendered from |  | 200 `list[RunSummary]` |
| GET | `/api/v1/buildings/{building_id}/analysis/latest` | Latest succeeded run of a framework, with a stale flag |  | 200 `RunOut \| null` |
| GET | `/api/v1/buildings/{building_id}/analysis/{run_id}` | One run with results |  | 200 `RunOut` |
| GET | `/api/v1/analysis/{run_id}` | One run with results (by run id) |  | 200 `RunOut` |

**POST `/api/v1/buildings/{building_id}/analysis/airah`**: Runs on the building's current data and the project's assumptions. status is 'succeeded' or 'failed'; only a succeeded run has results.
- `async`: boolean — Queue the run on the worker and return 202 with a status URL

**POST `/api/v1/buildings/{building_id}/analysis/ashrae-g36`**
- `async`: boolean — Queue the run on the worker and return 202 with a status URL

**POST `/api/v1/buildings/{building_id}/analysis/complete`**
- `async`: boolean — Queue the run on the worker and return 202 with a status URL

**GET `/api/v1/buildings/{building_id}/analysis`**
- `project_id`: string | null
- `framework`: string | null
- `limit`: integer

**GET `/api/v1/buildings/{building_id}/analysis/runs`**: Newest first. stale is true when the building data or assumptions changed since the run; only succeeded, current runs can be reported on.
- `framework` (required): string
- `project_id`: string | null
- `limit`: integer

**GET `/api/v1/buildings/{building_id}/analysis/latest`**
- `framework` (required): string
- `project_id`: string | null

## Bills

| Method | Path | Summary | Body | Responses |
|---|---|---|---|---|
| GET | `/api/v1/buildings/{building_id}/bills` | Electricity, gas and water bills with validation warnings |  | 200 `BillsOut` |
| POST | `/api/v1/buildings/{building_id}/bills/{utility}` | Upload bills (PDF or CSV/TXT, several at once) | `multipart/form-data` | 201 `UploadResult` |
| PUT | `/api/v1/buildings/{building_id}/bills/{utility}` | Replace the bill text | `application/json` `BillTextIn` | 200 `UtilityBills` |
| DELETE | `/api/v1/buildings/{building_id}/bills/{utility}` | Clear the bills of one utility |  | 204 |

**POST `/api/v1/buildings/{building_id}/bills/{utility}`**: Bills are merged month by month into the bill table (a later file wins a month), so 12 to 24 months can be loaded at once or added over time; up to 36 files per upload. A single CSV on an empty table is kept as typed. The same file uploaded twice is detected by checksum and the stored copy reused.

**PUT `/api/v1/buildings/{building_id}/bills/{utility}`**: The text stays editable as in the original. Saving re-parses it into the bill rows.

## Buildings

| Method | Path | Summary | Body | Responses |
|---|---|---|---|---|
| GET | `/api/v1/buildings` | List buildings |  | 200 `list[BuildingSummary]` |
| POST | `/api/v1/buildings` | Create a building | `application/json` `BuildingCreate` | 201 `BuildingDetail` |
| GET | `/api/v1/buildings/{building_id}` | Building with profile, state and projects |  | 200 `BuildingDetail` |
| PUT | `/api/v1/buildings/{building_id}` | Rename, change basis or notes | `application/json` `BuildingUpdate` | 200 `BuildingDetail` |
| DELETE | `/api/v1/buildings/{building_id}` | Delete a building and all its data and files |  | 204 |
| PUT | `/api/v1/buildings/{building_id}/profile` | Update site settings and texts | `application/json` `ProfileUpdate` | 200 `BuildingDetail` |
| GET | `/api/v1/buildings/{building_id}/audit` | Audit trail of a building |  | 200 |
| POST | `/api/v1/demo` | Load the demonstration building |  | 201 `BuildingDetail` |

**POST `/api/v1/buildings`**: Creates the building with an empty profile, a default assessment project and both framework matrices. Every point starts Not mapped.

**PUT `/api/v1/buildings/{building_id}/profile`**: Site form fields sent here count as edited by the user unless mark_user is false. Bill text is re-parsed into the bill tables and manual text into the extracted facts, in the same transaction.

**GET `/api/v1/buildings/{building_id}/audit`**
- `limit`: integer

**POST `/api/v1/demo`**: Creates the Citadines Trafalgar Square example (manual, 12 months of bills, illustrative point statuses), flagged is_demo and watermarked in reports. Disabled when ENABLE_DEMO=false.

## Documents

| Method | Path | Summary | Body | Responses |
|---|---|---|---|---|
| POST | `/api/v1/buildings/{building_id}/documents` | Upload one or more building documents | `multipart/form-data` | 202 `DocumentsUploadOut` |
| GET | `/api/v1/documents/{document_id}/status` | Processing status of a document |  | 200 `DocumentStatusOut` |
| POST | `/api/v1/documents/{document_id}/reprocess` | Read and index the stored file again |  | 200 `DocumentStatusOut` |
| PUT | `/api/v1/documents/{document_id}` | Confirm or correct a reference document's kind | `application/json` `DocumentKindUpdate` | 200 `DocumentStatusOut` |
| POST | `/api/v1/documents/{document_id}/apply` | Apply a stored document as an analysis input (bills, manual, matrix or point list) | `application/json` `ApplyIn` | 200 `ApplyOut` |
| GET | `/api/v1/documents/{document_id}/chunks` | Retrieval chunks read from a document |  | 200 `Page_ChunkOut_` |
| GET | `/api/v1/documents/{document_id}/tables` | Tables read from a document |  | 200 `list[TableOut]` |
| GET | `/api/v1/buildings/{building_id}/documents/dashboard` | Document processing dashboard for a building |  | 200 |

**POST `/api/v1/buildings/{building_id}/documents`**: Stores each file (validated, SHA-256 de-duplicated) and reads it in the background: text per page, tables, OCR of scanned pages, classification, chunking and indexing. `kind` applies to all files; `kinds` (one per file) overrides it. Kind `auto` is classified by rules (and the local model when available). Bills, manuals, matrices and point lists are never applied automatically: a document that looks like one is marked requires_review with a suggestion, and `apply` makes it an input.

**GET `/api/v1/documents/{document_id}/chunks`**
- `q`: string | null
- `page`: integer | null
- `limit`: integer
- `offset`: integer

**GET `/api/v1/documents/{document_id}/tables`**
- `max_rows`: integer

## Findings

| Method | Path | Summary | Body | Responses |
|---|---|---|---|---|
| GET | `/api/v1/analysis/{run_id}/evidence` | Evidence layer of a run |  | 200 `RunEvidenceOut` |
| GET | `/api/v1/analysis/{run_id}/gaps` | Gap register of a run with categories |  | 200 `list[GapOut]` |
| GET | `/api/v1/analysis/{run_id}/findings` | Validated AI findings of a run |  | 200 `list[FindingOut]` |
| POST | `/api/v1/analysis/{run_id}/findings/enrich` | Generate (or regenerate) the AI findings of a run in the background |  | 202 `EnrichAccepted` |
| GET | `/api/v1/buildings/{building_id}/requirement-sets` | Imported requirement sets of a building |  | 200 `list[RequirementSetOut]` |
| POST | `/api/v1/buildings/{building_id}/requirement-sets/{framework_slug}` | Import a requirement set from an uploaded workbook | `application/json` `RequirementImportIn` | 201 `RequirementSetDetail` |
| GET | `/api/v1/buildings/{building_id}/requirement-sets/{set_id}/detail` | One requirement set with its items |  | 200 `RequirementSetDetail` |
| POST | `/api/v1/buildings/{building_id}/requirement-sets/{set_id}/activate` | Make a requirement set the active one |  | 200 `RequirementSetOut` |
| POST | `/api/v1/buildings/{building_id}/requirement-sets/{set_id}/deactivate` | Return to the embedded catalogue |  | 200 `RequirementSetOut` |
| GET | `/api/v1/buildings/{building_id}/findings/summary` | Findings summary of the latest runs of a project |  | 200 |

**GET `/api/v1/analysis/{run_id}/gaps`**
- `category`: string | null
- `evidence_status`: string | null

**GET `/api/v1/analysis/{run_id}/findings`**
- `severity`: string | null
- `verification_status`: string | null
- `reference`: string | null

**GET `/api/v1/buildings/{building_id}/requirement-sets`**
- `project_id`: string | null

**POST `/api/v1/buildings/{building_id}/requirement-sets/{framework_slug}`**: Reads the requirement table of a stored workbook (e.g. a G36 requirements list) and makes it the active set for the project. It replaces the embedded catalogue in the clause-level evidence of later runs; scores and savings still use the embedded catalogue. Re-run the analysis to apply it.

**GET `/api/v1/buildings/{building_id}/findings/summary`**
- `project_id`: string | null

## Health

| Method | Path | Summary | Body | Responses |
|---|---|---|---|---|
| GET | `/api/v1/health` | Liveness |  | 200 `object` |
| GET | `/api/v1/health/ready` | Readiness: database, storage and task broker |  | 200 |
| GET | `/api/v1/auth/me` | Current actor, and whether this caller needs or has the API key |  | 200 `object` |

## Manuals

| Method | Path | Summary | Body | Responses |
|---|---|---|---|---|
| GET | `/api/v1/buildings/{building_id}/documents` | Uploaded documents |  | 200 `list[DocumentOut]` |
| GET | `/api/v1/buildings/{building_id}/manuals` | The current manual |  | 200 `ManualOut` |
| POST | `/api/v1/buildings/{building_id}/manuals` | Upload the building manual (PDF or TXT) *(async)* | `multipart/form-data` | 201 `UploadResult` |
| GET | `/api/v1/buildings/{building_id}/extracted-data` | Facts read from the manual, with provenance |  | 200 `list[ExtractedDataOut]` |
| PUT | `/api/v1/buildings/{building_id}/extracted-data/{item_id}` | Confirm or reject an extracted fact | `application/json` `ExtractedDataUpdate` | 200 `ExtractedDataOut` |
| POST | `/api/v1/buildings/{building_id}/extracted-data/{item_id}/apply` | Write a confirmed fact into the profile |  | 200 |
| PUT | `/api/v1/buildings/{building_id}/equipment/{item_id}/links` | Link equipment to register points and strategies | `application/json` `EquipmentLinksIn` | 200 `EquipmentOut` |
| GET | `/api/v1/buildings/{building_id}/equipment` | Equipment inventory |  | 200 `list[EquipmentOut]` |
| POST | `/api/v1/buildings/{building_id}/equipment` | Add equipment | `application/json` `EquipmentIn` | 201 `EquipmentOut` |
| GET | `/api/v1/buildings/{building_id}/equipment/{item_id}` | One equipment item |  | 200 `EquipmentOut` |
| PUT | `/api/v1/buildings/{building_id}/equipment/{item_id}` | Edit equipment | `application/json` `EquipmentUpdate` | 200 `EquipmentOut` |
| DELETE | `/api/v1/buildings/{building_id}/equipment/{item_id}` | Delete equipment |  | 204 |
| GET | `/api/v1/buildings/{building_id}/documents/{document_id}` | One uploaded document (status: processing, processed or failed) |  | 200 `DocumentOut` |
| GET | `/api/v1/buildings/{building_id}/documents/{document_id}/download` | Download an uploaded document |  | 200 |

**GET `/api/v1/buildings/{building_id}/documents`**
- `kind`: string | null

**POST `/api/v1/buildings/{building_id}/manuals`**: Fills the site fields the user has not edited and records each fact read with its page, pattern and confidence (stated / derived / inferred). Facts start unverified.
- `async`: boolean — Read the manual in the background (202)

**GET `/api/v1/buildings/{building_id}/extracted-data`**
- `category`: string | null
- `status`: string | null

**POST `/api/v1/buildings/{building_id}/extracted-data/{item_id}/apply`**: Only confirmed facts can be applied. Floor area and weekly operating hours are engine inputs: applying them marks the field as entered by the user and makes earlier runs stale.

## Matrices

| Method | Path | Summary | Body | Responses |
|---|---|---|---|---|
| GET | `/api/v1/buildings/{building_id}/matrices` | Active matrix per framework and history |  | 200 `MatricesOut` |
| POST | `/api/v1/buildings/{building_id}/matrices/airah` | Upload a filled AIRAH DA28 points-traceability matrix (.xlsx, .xlsm, .xls) | `multipart/form-data` | 201 `UploadResult` |
| POST | `/api/v1/buildings/{building_id}/matrices/ashrae-g36` | Upload an ASHRAE G36 point-mapping workbook (Point_Mapping sheet, optional clause statuses) | `multipart/form-data` | 201 `UploadResult` |
| POST | `/api/v1/buildings/{building_id}/matrices/{framework_slug}/reset` | Back to the built-in workbook; every point Not mapped (demonstration building: sample statuses) |  | 200 `MatrixUploadOut` |

## Points

| Method | Path | Summary | Body | Responses |
|---|---|---|---|---|
| POST | `/api/v1/buildings/{building_id}/points/import` | Import a BMS point list (CSV, TXT, XLSX, XLSM) | `multipart/form-data` | 201 `PointImportResult` |
| GET | `/api/v1/buildings/{building_id}/points` | The site's BMS point register |  | 200 `Page_BmsPointOut_` |
| GET | `/api/v1/buildings/{building_id}/points/{point_id}` | One BMS point |  | 200 `BmsPointOut` |
| PUT | `/api/v1/buildings/{building_id}/points/{point_id}` | Edit a BMS point | `application/json` `BmsPointUpdate` | 200 `BmsPointOut` |
| DELETE | `/api/v1/buildings/{building_id}/points/{point_id}` | Delete a BMS point |  | 204 |
| GET | `/api/v1/buildings/{building_id}/mappings` | Framework requirement points with their mapping status |  | 200 `MappingsOut` |
| PUT | `/api/v1/buildings/{building_id}/mappings` | Set statuses / site references | `application/json` `MappingsUpdate` | 200 `MappingsOut` |
| GET | `/api/v1/buildings/{building_id}/mappings/missing.csv` | Not mapped points as CSV |  | 200 |
| POST | `/api/v1/buildings/{building_id}/mappings/{mapping_id}/verify` | Mark a point Verified (records who and when) | `application/json` `VerifyRequest` | 200 `PointRow` |

**POST `/api/v1/buildings/{building_id}/points/import`**: Stores the site's BMS points (duplicates skipped, same name on another device flagged) and matches them to the framework tags. A matched tag becomes Mapped, never Verified.
- `frameworks`: string — Comma-separated frameworks to match

**GET `/api/v1/buildings/{building_id}/points`**
- `q`: string | null
- `duplicates`: boolean | null — Only flagged (true) or unflagged (false) points
- `device`: string | null
- `limit`: integer
- `offset`: integer

**GET `/api/v1/buildings/{building_id}/mappings`**
- `framework` (required): string — airah or ashrae-g36

**PUT `/api/v1/buildings/{building_id}/mappings`**: A status change marks the point as set by a person; a reference on a Not mapped point maps it. Link a register point with bms_point_id.
- `framework` (required): string

**GET `/api/v1/buildings/{building_id}/mappings/missing.csv`**
- `framework` (required): string

## Projects

| Method | Path | Summary | Body | Responses |
|---|---|---|---|---|
| GET | `/api/v1/buildings/{building_id}/projects` | Assessment projects of a building |  | 200 `list[ProjectOut]` |
| POST | `/api/v1/buildings/{building_id}/projects` | Create a project | `application/json` `ProjectCreate` | 201 `ProjectOut` |
| GET | `/api/v1/projects/{project_id}` | A project with its financial assumptions |  | 200 `ProjectOut` |
| PUT | `/api/v1/projects/{project_id}` | Update a project | `application/json` `ProjectUpdate` | 200 `ProjectOut` |
| PUT | `/api/v1/projects/{project_id}/financial-assumptions` | Set the financial assumptions of a project | `application/json` `FinancialAssumptionsIn` | 200 `FinancialAssumptionsOut` |

## Reference

| Method | Path | Summary | Body | Responses |
|---|---|---|---|---|
| GET | `/api/v1/reference` | Constants for rendering (layers, statuses, currencies, defaults, brand) |  | 200 |
| GET | `/api/v1/reference/{framework_slug}` | Constants plus the method text of one framework |  | 200 |

## Reports

| Method | Path | Summary | Body | Responses |
|---|---|---|---|---|
| POST | `/api/v1/buildings/{building_id}/reports/executive` | Generate an Executive report (AIRAH or ASHRAE G36) *(async)* | `application/json` `ReportRequest` | 201 `ReportOut`, 202 `ReportOut`, 409 |
| POST | `/api/v1/buildings/{building_id}/reports/detailed-gap-analysis` | Generate a Detailed gap analysis (AIRAH or ASHRAE G36) *(async)* | `application/json` `ReportRequest` | 201 `ReportOut`, 202 `ReportOut`, 409 |
| POST | `/api/v1/buildings/{building_id}/reports/pair` | Generate the Executive report and the Detailed gap analysis from one analysis run *(async)* | `application/json` `ReportRequest` | 201 `ReportPairOut`, 202 `ReportPairOut`, 409 |
| POST | `/api/v1/buildings/{building_id}/reports/overview` | Generate the combined management overview (AIRAH and ASHRAE G36 side by side) *(async)* | `application/json` `OverviewRequest` | 201 `ReportOut`, 202 `ReportOut`, 409 |
| GET | `/api/v1/buildings/{building_id}/reports` | Report history |  | 200 `list[ReportOut]` |
| GET | `/api/v1/buildings/{building_id}/reports/preview` | In-app report view of the latest valid run (HTML fragment, nothing stored) |  | 200 `string`, 409 |
| GET | `/api/v1/buildings/{building_id}/reports/preview.pdf` | A4 PDF preview of a report from one analysis run (rendered, nothing stored) |  | 200, 409, 503 |
| GET | `/api/v1/buildings/{building_id}/reports/{report_id}` | One report |  | 200 `ReportOut` |
| GET | `/api/v1/buildings/{building_id}/reports/{report_id}/download` | Download a report file |  | 200 |
| GET | `/api/v1/reports/{report_id}` | One report (by report id) |  | 200 `ReportOut` |
| GET | `/api/v1/reports/{report_id}/download` | Download a report file (by report id) |  | 200 |
| GET | `/api/v1/reports/{report_id}/fragment` | The report as an HTML fragment for the in-app view |  | 200 `string` |
| POST | `/api/v1/reports/{report_id}/approve` | Approve a report (refused when a critical validation check fails) |  | 200 `ReportOut`, 409 |
| POST | `/api/v1/reports/{report_id}/review` | Mark a report as reviewed (the step before approval; refused when validation fails) |  | 200 `ReportOut`, 409 |
| POST | `/api/v1/reports/{report_id}/validate` | Re-run the report validation checks |  | 200 `ReportOut` |
| GET | `/api/v1/analysis/{run_id}/snapshot` | The immutable snapshot of a run: inputs, fingerprint, versions, headline results, bound reports |  | 200 `SnapshotOut` |
| GET | `/api/v1/reports/{report_id}/evidence` | Source documents and cited excerpts the report relies on |  | 200 `list[ReportEvidenceOut]` |

**POST `/api/v1/buildings/{building_id}/reports/executive`**: Renders from the project's latest succeeded run of the framework. Each call creates a new version; files are kept. PDF failures are reported in pdf_error, the HTML is still produced.
- `async`: boolean — Render on the worker and return 202 with a status URL

**POST `/api/v1/buildings/{building_id}/reports/detailed-gap-analysis`**
- `async`: boolean — Render on the worker and return 202 with a status URL

**POST `/api/v1/buildings/{building_id}/reports/pair`**: Both reports are pinned to the same run (run_id, or the latest valid run), so their figures come from one snapshot; the validation checks same_snapshot and kpi_consistency confirm it.
- `async`: boolean — Render on the worker and return 202 with a status URL

**POST `/api/v1/buildings/{building_id}/reports/overview`**: Needs a current analysis of both frameworks. The two assessments are shown separately; their scores and savings are never combined.
- `async`: boolean — Render on the worker and return 202 with a status URL

**GET `/api/v1/buildings/{building_id}/reports`**
- `project_id`: string | null

**GET `/api/v1/buildings/{building_id}/reports/preview`**
- `framework` (required): string
- `kind`: string
- `project_id`: string | null
- `run_id`: string | null
- `asset_base`: string

**GET `/api/v1/buildings/{building_id}/reports/preview.pdf`**: Same layout as a generated version, without the AI summary. Defaults to the latest valid run.
- `framework` (required): string
- `kind`: string
- `project_id`: string | null
- `run_id`: string | null

**GET `/api/v1/buildings/{building_id}/reports/{report_id}/download`**
- `format`: string

**GET `/api/v1/reports/{report_id}/download`**
- `format`: string

**GET `/api/v1/reports/{report_id}/fragment`**
- `asset_base`: string

## Schemas

- **ApplyIn**: `kind`: string
- **ApplyOut**: `document`: DocumentOut, `messages`?: list[string]
- **BillRowOut**: `id`: string, `period`: string, `kwh`?: number | null, `peak_kw`?: number | null, `peak_kva`?: number | null, `power_factor`?: number | null, `raw_value`?: number | null, `raw_unit`?: string | null, `kl`?: number | null, `cost`?: number | null, `notes`?: string | null, `source_document_id`?: string | null, `data_basis`: string
- **BillTextIn**: `text`: string
- **BillsOut**: `electricity`: UtilityBills, `gas`: UtilityBills, `water`: UtilityBills
- **BmsPointOut**: `id`: string, `name`: string, `normalised_name`: string, `description`?: string | null, `device`?: string, `object_type`?: string | null, `object_instance`?: string | null, `object_ref`?: string, `units`?: string | null, `direction`?: string | null, `equipment`?: string | null, `is_duplicate`: boolean, `source_document_id`?: string | null, `created_at`: string
- **BmsPointUpdate**: `description`?: string | null, `units`?: string | null, `direction`?: string | null, `equipment`?: string | null, `is_duplicate`?: boolean | null
- **BuildingCreate**: `name`: string, `basis`?: string, `notes`?: string | null
- **BuildingDetail**: `id`: string, `name`: string, `basis`: string, `is_demo`: boolean, `banner`?: string | null, `notes`?: string | null, `created_at`: string, `updated_at`: string, `default_project_id`?: string | null, `latest`?: object, `profile`: ProfileOut, `state`: ProfileState, `projects`: list[ProjectOut]
- **BuildingSummary**: `id`: string, `name`: string, `basis`: string, `is_demo`: boolean, `banner`?: string | null, `notes`?: string | null, `created_at`: string, `updated_at`: string, `default_project_id`?: string | null, `latest`?: object
- **BuildingUpdate**: `name`?: string | null, `basis`?: string | null, `notes`?: string | null
- **ChatIn**: `building_id`: string, `question`: string, `project_id`?: string | null, `framework`?: string | null, `document_ids`?: list[string] | null
- **Chip**: `text`: string, `tone`: string
- **ChunkOut**: `id`: string, `document_id`: string, `ordinal`: integer, `text`: string, `page`?: integer | null, `sheet`?: string | null, `cell_range`?: string | null, `section`?: string | null, `doc_kind`: string, `source`: string, `frameworks`?: list[string], `equipment`?: list[string], `refs`?: list[string], `token_estimate`: integer, `embedded`?: boolean
- **CompleteOut**: `runs`: list[RunOut]
- **DocumentKindUpdate**: `kind`: string
- **DocumentOut**: `id`: string, `kind`: string, `original_filename`: string, `content_type`: string, `size_bytes`: integer, `sha256`: string, `status`: string, `error`?: string | null, `page_count`?: integer | null, `summary`?: object, `created_at`: string
- **DocumentStatusOut**: `id`: string, `building_id`: string, `kind`: string, `original_filename`: string, `status`: string, `error`?: string | null, `title`?: string | null, `page_count`?: integer | null, `pages`?: integer | null, `tables`?: integer, `chunks`?: integer, `embedded`?: integer, `ocr_pages`?: list[integer], `unreadable_pages`?: list[integer], `warnings`?: list[string], `index_warning`?: string | null, `classification`?: object | null, `applied_as`?: string | null, `ai_extraction`?: object | null, `trend`?: object | null
- **DocumentsUploadOut**: `documents`: list[DocumentOut], `duplicates`?: list[string], `messages`?: list[string]
- **EnergyNote**: `src`: string, `months`?: integer, `kwh`?: number | null, `cost`?: number | null, `rate`?: number | null, `hvac`?: number | null, `flat`?: boolean, `kwh_quote`?: string | null, `err`?: string
- **EnrichAccepted**: `run_id`: string, `ai_status`: string, `status_url`: string
- **EquipmentIn**: `equipment_type`: string, `name`: string, `quantity`?: integer | null, `capacity`?: number | null, `capacity_unit`?: string | null, `description`?: string | null, `equipment_code`?: string | null, `location`?: string | null, `manufacturer`?: string | null, `verification_status`?: string
- **EquipmentLinksIn**: `tags`?: list[string], `strategies`?: list[integer]
- **EquipmentOut**: `id`: string, `equipment_type`: string, `name`: string, `quantity`?: integer | null, `capacity`?: number | null, `capacity_unit`?: string | null, `description`?: string | null, `source`: string, `document_id`?: string | null, `page`?: integer | null, `quote`?: string | null, `confidence`: string, `verification_status`: string, `evidence_status`: string, `equipment_code`?: string | null, `location`?: string | null, `manufacturer`?: string | null, `sheet`?: string | null, `point_tags`?: list[string], `strategies`?: list[integer], `created_at`: string
- **EquipmentUpdate**: `equipment_type`?: string | null, `name`?: string | null, `quantity`?: integer | null, `capacity`?: number | null, `capacity_unit`?: string | null, `description`?: string | null, `equipment_code`?: string | null, `location`?: string | null, `manufacturer`?: string | null, `verification_status`?: string | null
- **ExtractedDataOut**: `id`: string, `document_id`?: string | null, `source_name`: string, `field`: string, `category`: string, `value`: string, `numeric_value`?: number | null, `unit`?: string | null, `page`?: integer | null, `quote`?: string | null, `method`: string, `confidence`: string, `verification_status`: string, `verified_by`?: string | null, `verified_at`?: string | null
- **ExtractedDataUpdate**: `verification_status`: string
- **FinancialAssumptionsIn**: `no_capex`?: boolean, `pt`?: number | null, `cx`?: number | null, `plat`?: number | null, `tar`?: number | null, `esc`?: number | null, `disc`?: number | null, `yrs`?: number | null, `grid`?: number | null, `gas_co2`?: number | null
- **FinancialAssumptionsOut**: `no_capex`?: boolean, `pt`?: number | null, `cx`?: number | null, `plat`?: number | null, `tar`?: number | null, `esc`?: number | null, `disc`?: number | null, `yrs`?: number | null, `grid`?: number | null, `gas_co2`?: number | null, `updated_at`?: string | null
- **FindingEvidenceOut**: `chunk_id`?: string | null, `document_id`?: string | null, `document_name`: string, `page`?: integer | null, `sheet`?: string | null, `cell_range`?: string | null, `section`?: string | null, `quote`: string
- **FindingOut**: `id`: string, `run_id`: string, `seq`: integer, `finding_id`: string, `framework`: string, `scope`: string, `requirement_reference`: string, `equipment`?: string | null, `finding_title`: string, `expected_condition`: string, `actual_condition`: string, `gap_description`: string, `rule_severity`: string, `rule`: string, `ai_severity`: string, `priority`: string, `confidence`: number, `verification_status`: string, `recommended_action`: string, `verification_method`: string, `points_referenced`: list[string], `validation_status`: string, `validation_notes`: list[string], `model`?: string | null, `prompt_version`?: string | null, `created_at`: string, `evidence`?: list[FindingEvidenceOut]
- **GapOut**: `id`: string, `seq`: integer, `layer`: string, `strategy_n`?: integer | null, `title`: string, `standard`?: string | null, `observed`?: string | null, `evidence`?: list[], `action`?: string | null, `priority`: string, `category`?: string | null, `category_rule`?: string | null, `evidence_status`?: string | null, `discipline`: string, `verification`?: string | null, `annual_value`?: number | null, `kwh`?: number | null, `unlock_value`?: number | null
- **LatestRun**: `id`: string, `overall`?: integer | null, `created_at`: string
- **ManualOut**: `document`?: DocumentOut | null, `manual_name`: string, `facts`: integer, `equipment`: integer
- **MappingUpdate**: `tag`: string, `s`?: integer | null, `ref`?: string | null, `bms_point_id`?: string | null
- **MappingsOut**: `framework`: string, `source`: string, `default_file`: string, `counts`: PointCounts, `g36_mapped`?: integer | null, `clause_statuses`?: integer, `points`: list[PointRow]
- **MappingsUpdate**: `items`: list[MappingUpdate]
- **MatricesOut**: `active`: object, `history`: list[MatrixUploadOut]
- **MatrixUploadOut**: `id`: string, `framework`: string, `source`: string, `document_id`?: string | null, `is_active`: boolean, `summary`?: object, `created_at`: string
- **OverviewRequest**: `project_id`?: string | null, `formats`?: list[string]
- **Page_BmsPointOut_**: `items`: list[BmsPointOut], `total`: integer, `limit`: integer, `offset`: integer
- **Page_ChunkOut_**: `items`: list[ChunkOut], `total`: integer, `limit`: integer, `offset`: integer
- **PointCounts**: `verified`: integer, `mapped`: integer, `missing`: integer, `na`: integer, `read`: integer, `write`: integer, `read_write`: integer
- **PointImportResult**: `document_id`: string, `duplicate_file`: boolean, `rows`: integer, `created`: integer, `skipped_duplicates`: integer, `already_imported`: integer, `name_collisions`: list[string], `matched`: object, `messages`: list[string]
- **PointRow**: `mapping_id`?: string | null, `id`?: object, `tag`: string, `stag`?: string | null, `eq0`?: string | null, `g36`?: boolean, `desc`?: string, `note`?: object, `eq`?: string, `sub`?: string, `obj`?: string, `dir`?: string, `nR`?: integer, `nW`?: integer, `uses`?: integer, `s`?: integer, `ref`?: string, `user`?: boolean, `auto`?: boolean, `method`?: string, `bms_point_id`?: string | null, `verified_by`?: string | null, `verified_at`?: string | null
- **ProfileOut**: `address`?: string | null, `building_type`?: string | null, `floors`?: integer | null, `occupancy`?: string | null, `energy_sources`?: list[string] | null, `hvac_system_types`?: list[string] | null, `bms_platform`?: string | null, `control_systems`?: string | null, `name`?: string | null, `currency`?: string, `area`?: number | null, `hours`?: number | null, `bench`?: number | null, `hvac`?: number | null, `dem`?: number | null, `rate`?: number | null, `gas_heat`?: number | null, `gas_rate`?: number | null, `tower_w`?: number | null, `wat_rate`?: number | null, `nabers_on`?: boolean, `nabers_type`?: string, `nabers_ref`?: number | null, `user_fields`?: list[string], `manual_name`?: string, `manual_text`?: string, `bill_text`?: string, `gas_text`?: string, `water_text`?: string
- **ProfileState**: `bill`: Chip, `gas`: Chip, `water`: Chip, `capex`: Chip, `manual`: Chip, `energy`: EnergyNote, `field_tags`: object, `currency_symbol`: string
- **ProfileUpdate**: `address`?: string | null, `building_type`?: string | null, `floors`?: integer | null, `occupancy`?: string | null, `energy_sources`?: list[string] | null, `hvac_system_types`?: list[string] | null, `bms_platform`?: string | null, `control_systems`?: string | null, `name`?: string | null, `currency`?: string | null, `area`?: number | null, `hours`?: number | null, `bench`?: number | null, `hvac`?: number | null, `dem`?: number | null, `rate`?: number | null, `gas_heat`?: number | null, `gas_rate`?: number | null, `tower_w`?: number | null, `wat_rate`?: number | null, `nabers_on`?: boolean | null, `nabers_type`?: string | null, `nabers_ref`?: number | null, `manual_text`?: string | null, `manual_name`?: string | null, `bill_text`?: string | null, `gas_text`?: string | null, `water_text`?: string | null, `user_fields`?: list[string] | null, `mark_user`?: boolean
- **ProjectCreate**: `name`: string, `description`?: string | null, `start_date`?: string | null, `end_date`?: string | null, `assumptions`?: FinancialAssumptionsIn | null
- **ProjectOut**: `id`: string, `building_id`: string, `name`: string, `description`?: string | null, `status`: string, `is_default`: boolean, `start_date`?: string | null, `end_date`?: string | null, `created_at`: string, `updated_at`: string, `assumptions`?: FinancialAssumptionsOut | null
- **ProjectUpdate**: `name`?: string | null, `description`?: string | null, `status`?: string | null, `start_date`?: string | null, `end_date`?: string | null
- **ReportEvidenceOut**: `ordinal`: integer, `role`: string, `document_id`?: string | null, `chunk_id`?: string | null, `document_name`: string, `document_sha256`?: string | null, `page`?: integer | null, `sheet`?: string | null, `cell_range`?: string | null, `label`?: string | null
- **ReportOut**: `id`: string, `building_id`: string, `project_id`: string, `run_id`: string, `run_ids`?: list[string], `framework`: string, `kind`: string, `version`: integer, `status`: string, `title`: string, `html_available`?: boolean, `pdf_available`?: boolean, `html_sha256`?: string | null, `pdf_sha256`?: string | null, `html_size`?: integer | null, `pdf_size`?: integer | null, `pdf_error`?: string | null, `error`?: string | null, `created_at`: string, `data_version`?: string | null, `validation_status`?: string, `validation`?: ReportValidation, `approved_by`?: string | null, `approved_at`?: string | null, `reviewed_by`?: string | null, `reviewed_at`?: string | null, `calc_version`?: string | null, `kpis`?: object, `page_count`?: integer | null, `pdf_engine`?: string | null, `template_version`?: string | null, `lifecycle`?: string
- **ReportPairOut**: `run_id`: string, `executive`: ReportOut, `detailed_gap`: ReportOut
- **ReportRequest**: `framework`: string, `project_id`?: string | null, `run_id`?: string | null, `formats`?: list[string], `ai_summary`?: boolean
- **ReportValidation**: `status`?: string, `checks`?: list[ValidationCheck], `warnings`?: list[ValidationCheck], `failed`?: list[string]
- **RequirementImportIn**: `document_id`: string, `project_id`?: string | null, `name`?: string | null, `sheet`?: string | null
- **RequirementSetDetail**: `id`: string, `project_id`: string, `document_id`?: string | null, `framework`: string, `version`: integer, `name`: string, `sheet`?: string | null, `active`: boolean, `n_items`: integer, `created_at`: string, `items`: list[object]
- **RequirementSetOut**: `id`: string, `project_id`: string, `document_id`?: string | null, `framework`: string, `version`: integer, `name`: string, `sheet`?: string | null, `active`: boolean, `n_items`: integer, `created_at`: string
- **RunAccepted**: `run_id`: string, `status`: string, `status_url`: string
- **RunEvidenceOut**: `run_id`: string, `framework`: string, `ai_status`: string, `ai_summary`: object, `evidence`: object
- **RunOut**: `id`: string, `building_id`: string, `project_id`: string, `framework`: string, `status`: string, `input_fingerprint`: string, `error`?: string | null, `created_at`: string, `started_at`?: string | null, `finished_at`?: string | null, `overall`?: integer | null, `stale`?: boolean | null, `ai_status`?: string | null, `results`?: object | null, `meta`?: string | null
- **RunRequest**: `project_id`?: string | null, `tz_offset_minutes`?: integer | null
- **RunSummary**: `id`: string, `building_id`: string, `project_id`: string, `framework`: string, `status`: string, `input_fingerprint`: string, `error`?: string | null, `created_at`: string, `started_at`?: string | null, `finished_at`?: string | null, `overall`?: integer | null, `stale`?: boolean | null, `ai_status`?: string | null
- **SnapshotOut**: `run_id`: string, `building_id`: string, `project_id`: string, `framework`: string, `status`: string, `created_at`: string, `finished_at`?: string | null, `input_fingerprint`: string, `catalogue_version`?: string | null, `calc_version`: string, `stale`: boolean, `overall`?: number | null, `scores`?: object, `annual_savings`?: number | null, `annual_kwh_savings`?: number | null, `gap_count`?: integer | null, `inputs`?: object, `reports`?: list[ReportOut]
- **TableOut**: `id`: string, `ordinal`: integer, `page`?: integer | null, `sheet`?: string | null, `cell_range`?: string | null, `n_rows`: integer, `n_cols`: integer, `rows`: list[list[string]]
- **UploadResult**: `documents`: list[DocumentOut], `duplicates`?: list[string], `messages`?: list[string], `warnings`?: list[string], `toast`: string, `profile`: ProfileOut, `state`: ProfileState
- **UtilityBills**: `rows`: list[BillRowOut], `text`: string, `error`?: string, `warnings`?: list[string], `duplicate_periods`?: list[string], `missing_months`?: list[string], `months`?: integer, `measured_months`?: integer, `complete_year`?: boolean
- **ValidationCheck**: `id`: string, `label`: string, `critical`: boolean, `ok`: boolean, `detail`?: string
- **VerifyRequest**: `ref`?: string | null, `note`?: string | null
