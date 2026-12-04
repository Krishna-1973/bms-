# Migration and validation report

This report covers the move from the single-file app (`legacy/original.html`, kept unchanged) to the FastAPI, PostgreSQL and Celery platform. It lists what was tested and the results. It also lists every place where the new system behaves differently from the original or where the original looks wrong. Last, it lists what could not be run on the build machine.

Where the original JavaScript looks wrong, the methodology was changed only with explicit approval. Each such item is listed under [Discrepancies and items for approval](#discrepancies-and-items-for-approval). Four were approved and implemented (D1, D2, D10 and D11); the rest are kept as in the original.

## Summary

| Area | Result |
|---|---|
| Automated tests (pytest) | 391 passed, 1 skipped (the real-document suite: `samples/` is empty), including the Chromium PDF tests (`-m pdf`) and the browser end-to-end tests (`-m e2e`). 3 live Ollama tests run separately with `pytest -m ollama`. |
| Detailed gap analysis (template `gap-3.0`) | Compact layout of the reference report: header, five scorecards, then the five layers with their evidence tables and gaps, method and final notes. 30 structure, tampering and synthetic-PDF tests, and 17 document checks (9 on the HTML, 8 on the PDF) on every generated report. Inspected page by page: ganesh G36 7 pages, Citadines AIRAH 9 pages (both from a snapshot of the dev data), the demonstration building in G36 6 pages, and a building without data 9 pages. The executive report is byte-identical to its golden copy. See [Detailed gap analysis](#detailed-gap-analysis-template-gap-30). |
| Engine parity with the original JavaScript | 14 scenarios, 156 parity tests, all identical within 0.5% (scores, statuses and texts exact). The baselines come from the original page with the two approved changes (D1, D2) applied in memory. The AI work changed no engine. |
| AI guardrails (Ollama test double) | 39 guardrail tests, plus findings, chat, narrative and report tests: all passed. See [AI and document intelligence](#ai-and-document-intelligence). |
| Live local model | `pytest -m ollama` against `qwen3.5:9b` and `bge-m3` on this machine: 3 passed (embedding dimension, schema-valid classification, grounded chat answer) |
| OCR | Tesseract 5 installed on this machine; a rendered scanned page was read by OCR in the test suite |
| Real project documents | **Not run: `samples/` is empty.** See [Real documents and production readiness](#real-documents-and-production-readiness). |
| Browser end-to-end (Playwright, Chromium) | 2 passed: the original workflow (create, matrix and bills, run both, report, stale handling, reload), and the documents, dashboard, analysis centre and assistant tabs |
| Line coverage of `backend/app` | 82% (the build fails below 80%) |
| Ruff lint | Clean |
| MyPy (strict for `core`, `services`, `repositories`) | Clean, 150 files |
| Migrations from a clean database | Upgrade to `0007`, compare with the models (no drift), downgrade, upgrade again: passed on SQLite. Postgres DDL (including `CREATE EXTENSION vector` and the HNSW index) generated offline. |
| Docker Compose, Postgres + pgvector, MinIO, Redis worker, Ollama profile | Configured and checked statically, **not run here** (no Docker on the build machine) |

Machine: Windows 11, Python 3.12, SQLite, local file storage, Celery in eager mode. This was the agreed "local fallback" verification environment.

## What was tested

### Calculation parity (`tests/test_engines_parity.py`)

`backend/scripts/js_baselines.py` runs the original page in headless Chromium and records its results for 14 scenarios (`backend/tests/fixtures/scenarios/`). The Python engines must reproduce each one. For every scenario the test compares:
- site inputs and the five layer scores, plus the overall score;
- headline energy figures (annual kWh, cost, rate, load factor, EUI, HVAC kWh);
- domain scores and point statuses after auto N/A;
- every strategy (readiness, status, savings) and every gap (text, priority, values);
- subsystems, sensors, control, correlations and G36 clause coverage;
- finance (capex, NPV, IRR, payback, cash flow, phases) and NABERS.

The scenarios cover:
- the original sample, for both AIRAH and G36;
- energy taken from the manual only;
- capex with default and with custom finance;
- missing floor area with NABERS off;
- INR currency with a hotel reference and demand charges;
- gas and water bills;
- every point unmapped, for both frameworks;
- point-list matching followed by manual edits;
- a different office manual;
- a G36 workbook with clause results;
- G36 equipment applicability with capex.

The script applies the approved methodology changes (D1 and D2 below) to an in-memory copy of the page before recording; `legacy/original.html` itself is never modified. `baseline_airah.json` and `baseline_g36.json` keep the unmodified original's output for reference, and `js_baselines.py --check` shows that the only differences come from the approved changes.

Result: all identical. Python's `sum()` had to be replaced by a plain left-to-right sum (`jsutil.jsum`). Python's version sums differently from JavaScript's `reduce`, which changed the order of ties in some ranked lists.

### API (`tests/test_api.py`, 21 tests)

- Health and readiness. The error envelope `{error: {code, message, details, request_id}}` and the `X-Request-ID` echo.
- The demonstration building reproduces the original sample: overall 54, layer scores D83 S27 B59 N51 C48, 58 gaps. Its savings are £98,712/yr: the original showed £100,614 because it valued savings at the manual's 0.27/kWh instead of the billed 0.265 (approved change D1). Its reports carry the "DEMONSTRATION DATA" watermark.
- A new building starts with every point **Not mapped**.
- Bills upload with SHA-256 duplicate detection, period ordering and secure download headers.
- Upload validation:
  - a wrong extension returns 415;
  - content that doesn't match its extension returns 415;
  - an empty file returns 422;
  - an unreadable workbook returns 422 `document_unreadable`;
  - an unknown utility returns 422;
  - a file over the size limit returns 413.
- Manual facts carry page, method and confidence, start `unverified` and can be confirmed. Equipment CRUD works, and manuals can be processed asynchronously.
- A BMS point-list import sets matches to **Mapped**, never Verified, and skips duplicate rows and files. Verifying a point requires the site reference that was checked.
- Analysis staleness: editing data marks the run stale, and report generation then returns 409 `analysis_stale`. AIRAH and G36 run separately. "Run both" creates two runs and keeps the user's selected basis.
- Async analysis and report generation (Celery eager). Changing a project's assumptions makes its run stale.
- **Building isolation:** every building-scoped endpoint called with another building's ids returns 404.
- Audit trail entries for mapping verification and point imports. Deleting a building removes its stored files.

### Documents, storage and parsers (`test_processors.py`, `test_parsers.py`, `test_engine_inputs.py`)

- PDF text extraction per page (PyMuPDF with a pdfplumber fallback). Excel `.xlsx` and `.xlsm` reading. CSV and TXT reading.
- MIME sniffing by magic bytes, and safe filenames. Storage keys can't be traversed (`../`). The S3 backend was tested against `moto`.
- Matrix round-trip, G36 workbook detection and gas and water unit conversion.
- Engine input building, the input fingerprint, and saving statuses.

### Production configuration (`test_production.py`, `test_migrations.py`)

- S3 storage refuses to start without credentials from the environment. Production refuses a wildcard CORS origin.
- `ENABLE_DEMO=false` hides the demo action and returns 403 from `POST /demo`.
- Frontend files contain no secrets and no hard-coded API host.
- PDF rendering produces real A4 PDFs with headless Chromium (WeasyPrint as fallback). `pytest -m pdf` checks page count, the header and "Page i of N" footer on every page, embedded fonts, every section heading, the detailed gap analysis as one portrait document without a contents page (5 to 12 pages for the demonstration building), no text under 7 pt, no blank page, margins, extractable text, and that both reports carry the same KPIs. When no engine is available, the report still succeeds with HTML, and `pdf_error` explains why there's no PDF.
- `docker-compose.yml` has every service with a health check, restart policy, dependency conditions and named volumes.
- Migrations from a clean database:
  - upgrade, then the schema is compared with the models and shows no drift;
  - the catalogues are seeded (20 strategies);
  - downgrade, then upgrade again;
  - the Postgres SQL is generated offline, including JSONB and the seed rows.

### Browser end-to-end (`tests/e2e/test_workflow.py`)

The test starts the real server with the real frontend and drives Chromium through the full workflow:
1. Open the empty state and create a building.
2. Upload a filled 113-point matrix: 5 points become verified and 25 mapped.
3. Upload 12 months of bills.
4. Click "Run both". Both runs succeed and neither is stale.
5. Generate an Executive report and download its HTML. The filename is "Executive report - E2E Tower - AIRAH DA28 - v1.html". The file contains the evidence basis and has no demo watermark.
6. Edit the floor area. The run shows "Out of date".
7. Reload. The building, the edited area, the bills, the stale flag and the report history all persist.
8. Generate again. The app refuses because the run is stale and offers "Re-run AIRAH and generate". That re-runs the analysis and saves v2.

### AI and document intelligence

The Ollama test double (`tests/ollama_double.py`) is an `httpx.MockTransport` with scripted answers, labelled as a test double and used only in tests. The checks it exercises are the same ones applied to the real model.

- **Document reading** (`test_document_intelligence.py`):
  - DOCX headings become sections, and its tables are kept.
  - Numbered text headings become sections.
  - Worksheets keep the sheet name and A1 ranges: a table at B3 is reported as `B3:D5`, and its chunk as `B4:D5` with the header repeated.
  - A PDF page without text is listed as unreadable with a warning when OCR is off, and nothing is invented for it.
  - A rendered scanned page is read by Tesseract.
  - Chunks never span pages, overlap by about 100 tokens and stay within the size limit.
  - Upload goes through the API, with duplicate detection.
  - Retrieval returns only the requested building's chunks; a non-UUID building id raises an error.
  - Unembedded chunks are SQL NULL (the regression behind migration 0005), embedding marks the document indexed, and a missing embedding model is recorded while keyword retrieval keeps working.
- **Guardrails** (`test_ai_guardrails.py`, 39 tests):
  - Model selection: primary, fallback, none, server down, AI disabled.
  - Schema retries: accepted after a retry, rejected after three attempts, validator errors sent back, fallback model on failure, every attempt logged.
  - Citation matching, and refusal of quotes from chunks that were not retrieved.
  - The findings validator refuses invented points, untagged or unlisted tags, unknown equipment, figures, VERIFIED without a citation, the wrong framework and the wrong requirement.
  - Status caps, severity rules F0 to F6, gap categories, conflict rules K1 to K4, and the narrative number and compliance checks.
- **AI findings** (`test_ai_findings.py`):
  - Grounded findings are stored with their citations. A claimed VERIFIED is downgraded when the points aren't verified, and severity comes from the rules.
  - Findings that name an invented point are rejected after three attempts, and nothing is stored.
  - An unreachable server is recorded on the run.
  - The G36 requirements workbook importer is tested: header detection, clause normalisation, duplicates, one active set, the 404 across buildings, and the embedded catalogue staying the default.
- **Assistant and AI endpoints** (`test_ai_api.py`):
  - `/ai/status` and `/ai/models` don't expose the Ollama address.
  - A chat answer cites this building's document. A citation of another building's chunk is rejected, and so is an answer without a citation.
  - No matching evidence means no model call.
  - No model returns 503 `ai_unavailable` with the safe status fields only.
  - Data, chunks and stored files survive an application restart.
- **Report validation** (`test_report_validation.py`):
  - A generated report passes every critical check.
  - Each tampering of the stored HTML is caught by its own check:
    - score or sub-score changed;
    - savings changed;
    - another building's id;
    - framework swapped;
    - unknown run;
    - foreign document;
    - finding not in the database;
    - an added "fully compliant" sentence;
    - data block removed;
    - "not quantified" without the NOT QUANTIFIED label;
    - the unverified label removed.
  - Approval returns 409 `validation_failed` while the stored file is tampered, then succeeds once it is restored, and the approval is audited.
  - Executive and detailed reports from different analysis versions fail `same_version`.
  - The management overview keeps AIRAH and G36 separate.
  - Narratives: numbers are refused and the placeholders filled; an unknown placeholder or a compliance claim is refused; a critical quality-review issue drops the block; no chat model means "not generated".
  - A report carries the AI narrative and still validates.

Found and fixed while testing:
- Chunk embeddings stored as JSON `null` on SQLite were never selected for embedding (migration 0005).
- Long AI report generation held the SQLite write lock (now committed before model calls; WAL; asynchronous generation).
- Narrative score placeholders were filled as raw floats ("54.0/100"); they are now rounded like the rest of the report. Only the AI text changed; the scores did not.
- The Documents tab offered image files the backend refuses; it now lists only the accepted types.

### Real documents and production readiness

`tests/test_real_documents.py` uploads every PDF, DOCX, XLSX/XLSM, CSV, TXT and MD file in `samples/` (or `SAMPLES_DIR`) into a fresh building through the production pipeline. It checks that each file is accepted or refused with a reason, that every chunk has a location (page, sheet and cell range, or section), that unreadable pages are listed, and that chunks stay within their document.

**`samples/` is empty, so this suite has not been run on real project documents.** None of the tests above uses fabricated evidence to show production readiness. The scripted documents in the unit tests prove the mechanics, not the reading quality on your documents. Before relying on the platform for a document type, put representative real documents in `samples/` and run `pytest tests/test_real_documents.py -v`, then the live model tests with `pytest -m ollama`.

The gap categories, evidence statuses, conflict rules and AI finding severity are labels next to the engine output, documented in [GAP_PRIORITISATION.md](GAP_PRIORITISATION.md) (status: proposed, for approval). They change no score, saving or engine priority.

### Manual browser check

The same workflow was also checked by hand in the embedded browser:
- the empty state, the demonstration building (54/100, 58 gaps, watermark and banner);
- uploads with progress bars, point verification with a site reference, and "Run both";
- the stale note after an edit, and a report refused while stale;
- versioned report history with local times, and download headers (`nosniff`, `no-store`, ETag).

### Detailed gap analysis (template gap-3.0)

The detailed gap analysis follows the compact reference layout (the original tool's detailed gap report, about 7 pages). It reads the same stored analysis run as the executive report; no calculation changed, and the executive report's HTML and PDF are unchanged (`tests/test_exec_unchanged.py` compares them byte for byte with a golden copy). Its components are macros in `templates/_gap.html`, and its styles are in `gap.css` and `pdf-gap.css`, loaded only for this report.

Template `gap-2.0` printed 43 to 73 pages: a separate contents page, eight chapter divider pages, two landscape sections, and appendices that repeated the layer tables (the full point register, a card per gap, verification procedures, an evidence register). Template `gap-3.0` is one flowing A4 portrait document:
- header: building, framework, sources and assessment time, template version, total annual value (or NOT QUANTIFIED);
- the five layer scorecards (score, status, basis, progress bar);
- Design: strategy logic completeness, G36 clause readiness (G36 only), write conflicts and arbitration, gaps;
- System: domain delivery, strategy readiness, gaps;
- Subsystem: coverage by subsystem, gaps;
- Sensor: all missing sensors, gaps;
- Control: AI safety layer (G36 safety and alarm points in G36), closed-loop check, write points, gaps;
- findings from documents (only when validated AI findings exist);
- method and assumptions (scoring method, point mapping and energy basis, assumed or missing inputs, limitations);
- final engineering notes and next steps, then the footer.

Every gap table has the reference columns: Gap, Standard / design, Observed, Evidence, Recommendation, Value, Priority. Without an energy baseline, values read "not quantified", never zero. The PDF prints at scale 0.75 with small print raised to 12.5 px, so no body text is under 7 pt. Table rows are never split, and table headers repeat on continuation pages.

Each report records its template version (`template_version`, migration `0007`). Validation adds two sets of document checks for this report only, and a PASS / FAIL / WARN summary shown under **Checks**:

- **HTML** (`pdf_validation.html_checks`, 9 checks):
  - the layer and closing blocks in order, with their headings;
  - a header row and column widths that add up to 100% on every table;
  - every engine gap and validated finding exactly once, with its register ID;
  - every evidence register with as many rows as the engine result (strategies, logic, conflicts, domains, subsystems, missing sensors, safety points, control loops, write points, G36 clauses);
  - the demonstration label on demo data;
  - supervisory AI never shown as ready while a safety point is missing or unverified;
  - no `NaN`, `undefined` or unfilled template placeholders;
  - the template version shown;
  - evidence named on every gap (warning).
- **PDF** (`pdf_validation.pdf_checks`, 8 checks, on the PDF just rendered and again on the stored PDF when re-validating or approving):
  - the page count;
  - every page A4 portrait;
  - embedded fonts;
  - "Page i of N" on every page;
  - no body text under 7 pt;
  - no blank page;
  - no text outside the side margins or spilling into the running header and footer;
  - the demonstration label on every page of demo data.

Tests (`tests/test_gap_report.py`, 30 tests):
- block order, with no contents, chapter, card or landscape markup left;
- header and scorecards equal to the engine figures;
- table headers and widths;
- each layer's gaps once with their register IDs and engine fields;
- complete evidence registers;
- the stored template version and check summary;
- the executive report untouched;
- the G36 report free of AIRAH content;
- eleven tamperings of the stored HTML, each caught by its own check;
- the building without data: NOT QUANTIFIED, no zero values, "Not ready";
- the AI readiness rule;
- synthetic PDFs (no browser needed): a well-formed document passes, and each defect fails its check (small text, blank page, clipped text, landscape page, wrong page number, unembedded font, page count, missing demonstration label).

Generated and inspected page by page:

| Report | Pages |
|---|---|
| ganesh, ASHRAE G36 (snapshot of the dev data) | 7 |
| Citadines Trafalgar Square, AIRAH DA28 (snapshot of the dev data) | 9 |
| Demonstration building, G36 (scratch database) | 6 |
| Demonstration building, AIRAH (scratch database) | 9 |
| Building without data (scratch database) | 9 |

Found and fixed while inspecting them:
- the demonstration watermark ran past the right margin;
- the strategy logic matrix squeezed the strategy names;
- the total value wrapped under the building name;
- money values broke mid-word;
- the last page held only the footer.

## Discrepancies and items for approval

D1 and D2 were errors in the original methodology. Both were approved and are implemented. D3 is a possible concern, kept as in the original. Items D4 to D9 are intentional behaviour differences in the new platform, or implementation notes.

### D1. Billed energy rate ignored at or below 0.5 per kWh (approved and implemented)

**Original line 858:** `let rate=S.rate; if(hasCost&&annual>0){const r=(totCost-demCharges)/annual; if(r>0.5) rate=r}`

The original used the effective billed rate only when it was above 0.5 per kWh. Otherwise it used the site's "Energy rate if no cost" (default **8**, or the value read from the manual). That threshold suits INR (about ₹8/kWh). In GBP, AUD or USD, real rates are about 0.1 to 0.4 per kWh, so a correctly billed building was valued at the fallback rate.

**Effect seen in testing:** a building with £372,000/yr of bills (1.26 GWh, so £0.295/kWh) showed **£1.83M/yr of identified savings**. That is about 27 times too high, and more than the whole bill. NPV and payback inflated in the same way.

**Approved change:** whenever the bills carry a cost, the billed rate (cost less demand charges, divided by kWh) is used, provided it is above zero. The fallback rate now applies only when the bills have no cost, or when demand charges consume the whole cost. The change is in `engines/energy/baseline.py` and covered by `tests/test_approved_changes.py`.

**Effect on the scenarios:**
- The sample building now uses its billed £0.265/kWh instead of the manual's 0.27: savings go from £100,614 to £98,712 a year (AIRAH), and from £55,502 to £54,453 (G36).
- `airah_inr_hotel` (a typed rate of 8.5 with GBP sample bills) now uses the billed 0.265. Savings go from 3.17M to 98,712 a year.
- `g36_office_capex` (the manual says 0.24/kWh, bills say 0.265) now uses the billed rate.
- The scenarios driven by manual energy only are unchanged.

### D2. Grid emission factor: blank meant 0.71, the form showed 0.208 (approved and implemented)

The finance form's default is 0.208 kg CO₂/kWh. But when the field was blank, the original's `finance()` used `v('fGrid', 0.71)` (line 1025), which is the Indian grid factor. A user who cleared the field got about 3.4 times the carbon.

**Approved change:** a blank grid factor now uses the form default, 0.208. An explicit value, including 0, is still used as given. The change is in `engines/financial/finance.py` and covered by `tests/test_approved_changes.py`. No regression scenario has a blank factor, so their results are unchanged.

### D3. A G36 clause "pass" promotes mapped points to verified (kept, labelled)

In a G36 workbook, a clause marked "passed" promotes that clause's mapped points to verified (original `applyG36Status`). This is commissioning evidence, not a tag match, so it is consistent with "never treat auto-matched points as verified". It is kept. The mapping method records `g36_workbook`, so the source of the verification is traceable.

### D4. Defaults for blank site fields (kept, reported as assumptions)

These defaults are kept from the original:
- 60 occupied h/week;
- an EUI benchmark of 160 kWh/m²·yr;
- an HVAC share of 55%;
- 80% of gas used for heating;
- an energy rate of 8 per kWh, used only when the bills carry no cost (see D1).

A missing floor area is **not** assumed, so intensity and NABERS are skipped. The reports' "Evidence basis" section lists which values came from documents and which are defaults.

### D5. A new manual file clears "edited by user" flags (as the original)

Uploading a manual re-fills the site fields from it and clears the user-edited flags. This matches the original (`SITE_IDS.forEach(... delete dataset.user)`). A user-typed floor area is overwritten by the manual's value. This is kept for parity; it could instead preserve user edits if you prefer.

### D6. A point list is matched against both frameworks by default

The original matched an uploaded BMS point list against the current basis only. The API's `POST /points/import` defaults to `frameworks=airah,ashrae-g36`. One upload maps both, and each framework's statuses stay separate. Matches are always **Mapped**, never Verified. As in the original, re-matching resets unmatched statuses that were not set by the user.

### D7. PDF text extraction: PyMuPDF instead of pdf.js

Bill and manual PDFs are read with PyMuPDF (pdfplumber as a fallback), page by page. The original used pdf.js in the browser. The parsers are unchanged, and the test bills give identical results. Unusual PDF layouts could still split lines differently. The bills response (`GET /buildings/{id}/bills`) therefore lists every parsed month, with warnings and missing months, for checking.

### D8. Input fingerprint canonicalises numbers

The staleness fingerprint treats `1` and `1.0` as equal. Values read back from the database's float columns would otherwise make a fresh run look stale. This affects only the stale flag, never the results.

### D9. Sums use JavaScript order

`jsutil.jsum` reproduces JavaScript's left-to-right floating-point sum, as described under parity above. This is an implementation note, not a methodology change.

### D10. Electricity CSV columns were matched by the first header that fits (approved and implemented)

The original picked each column with the first header matching a loose pattern (`original.html` line 536). This misread time-of-use bill exports. For the header `Billing_Period,Utility_Type,Peak_Consumption_kWh,OffPeak_Consumption_kWh,Peak_Rate_AUD,OffPeak_Rate_AUD,Supply_Charge_AUD,Total_Cost_AUD` it read:

| Field | Original read | Now |
|---|---|---|
| kWh | `Peak_Consumption_kWh` only (85,204.96) | peak + off-peak (101,647.69) |
| Peak kW | `Peak_Consumption_kWh` (matched `peak`) | blank: the file has no demand column |
| Cost | `Supply_Charge_AUD` (matched `charge`, came first; 50.00) | `Total_Cost_AUD` (25,880.52) |

`parse_bills` now:
- takes a consumption column whose header has `total` if there is one; otherwise adds all time-of-use parts (peak, off-peak, shoulder, day/night, block, tier); otherwise takes the first;
- never reads a header with a rate, price, cost, charge or `per` in it as consumption or demand, nor a `kWh` header as demand;
- takes cost from `total`, `amount`, `payable` or `due` first, then `cost`, then any other charge.

A month with a blank time-of-use part is left out rather than summed short. Files in the documented format (`Month,kWh,Peak_kW,PF,Cost`) and every parity scenario read exactly as before. Tests: `test_bills_csv_time_of_use_columns` and `test_bills_csv_column_preferences` in `tests/test_parsers.py`.

### D11. Several electricity CSVs are merged month by month (requested and implemented)

The original kept only the first CSV of an upload and replaced the existing bills with it, so 12 to 24 months could not be loaded from monthly files or added over time. Electricity now works as gas and water already did: every CSV in an upload, and any CSV added later, is merged month by month into the bill table, and a later file wins a month. A single CSV on an empty (or sample) table is still kept exactly as typed. An upload takes at most 36 files. The engines are unchanged: any number of months is averaged to one year (`12 / n`), so 24 months gives the mean of two years. Tests: `test_merge_electricity_several_csvs` and `test_bills_upload_many_months`.

### D12. Strategy detection reads the manual as running text (requested and implemented)

Checked by hand against a real 66-page functional description, the original's keyword matching missed strategies the manual describes in full: chiller staging on return-temperature thresholds with weekly lead/lag (#4), the room setpoint rescheduled between 19 and 24 °C against outside temperature (#2), and dampers modulating to a CO₂ setpoint (#12); the CO monitoring system in the car park section (#13) was not linked to the car park. Three causes, all fixed:

- A PDF wraps lines mid-sentence and the original split text at every line break, so a rule that wraps over two lines was never seen whole. A line that continues the previous one (no full stop before it, starts in lower case) is now joined to it. The quote shown for a strategy is therefore the whole sentence, not a fragment ending at the line break.
- A contents line (`3.3.3.3 Night Purge ........ 31`) counted as the manual describing the strategy. Contents lines are now ignored.
- The "optimised" patterns for #2, #4, #12 and #13 now include these sequences (rescheduled against outside temperature; staging on return or leaving temperature, low-load chiller, stage up/down; a CO₂ setpoint; a CO monitoring system).

A strategy detected as "described" is shown as active; "mentioned" counts as a contradiction in the design score, so scores on a manual like this one rise. The parity tests keep the original's state for every strategy in the 14 scenarios and accept only a longer quote (`test_strategies`, `test_gaps_text_and_values`). The executive golden (`tests/fixtures/exec_golden.json`) was regenerated; the one executive-report difference from this change is the quote wording. It was also out of date on the "AI narrative not generated" wording, which is not part of this change.

Also in this change:

- **Schedules as evidence.** A clock-time range given for a time schedule ("run the units from 7:00am to 6:00pm") is recorded as an unverified `schedule` fact with its page and quote. It never sets the weekly hours, because the manual does not say which days.
- **The "setback is not in place" remark.** The operating-hours check said plant runs beyond documented hours even when the manual gave no weekly hours and 60 h/week was only assumed. It now says the manual does not state the weekly hours, so the result is not evidence that scheduling or setback is missing. When the manual does state hours the wording is unchanged.

Tests: `test_described_sequences_are_recognised`, `test_a_contents_line_is_not_evidence_of_a_strategy`, `test_schedule_is_shown_as_evidence_and_never_sets_the_weekly_hours`, `test_d12_assumed_hours_are_not_blamed_on_missing_setback`.

### D13. Reports checked against the real documents: money needs a tariff, and the site facts are shown (requested and implemented)

A real electricity report and a real manual were run through the app and the two reports compared line by line with the documents. What was wrong, and what changed:

- **Money without a tariff.** With no tariff the engine priced energy at its built-in A$8.00 and the reports showed annual spend, savings, NPV and ten-year value built on it. A tariff now counts as known only when the bills carry a cost, the manual states one, or the user entered an energy rate. Until then every money figure in both reports reads `TARIFF NEEDED` (KPI cards, bottom line, forecast, roadmap, top actions, finance table, detailed-report values and final notes). Energy (kWh), carbon, the score and the gap list are unchanged. Once a rate is entered the figures return. The engine's arithmetic is not touched; only what is shown. Capex and payback stay out, as the project's no-capex setting says.
- **Point counts.** The totals block under the point register (counts under "Description") was read as points. A row now needs a Pt ID, so the 119/88/9 figures become 113 points, 82 read and 8 subsystems.
- **Australian carbon factor.** A$ projects defaulted to the engine's 0.208 kg CO₂e/kWh. They now default to 0.640 (NSW grid); a factor the user sets is never overridden. This changes carbon avoided from 19 t to about 59 t on the real building.
- **Peak demand.** A report that gives kW only was shown as kVA after the engine divided by an assumed 0.95 power factor (195 kVA from 185.2 kW). The reports show the stated kW. The engine still divides (parity code).
- **Wording read from the manual.** Energy targets say none were found when none are; hours show the manual's schedule ("7:00am to 6:00pm (units, adjustable)") and the comfort setpoint shows the 19–24 °C reset or the fixed 22 °C. Where the manual states no hours the 60 h/week remains an assumption and says so. A "no" finding quotes a prose sentence rather than a table fragment where one exists. The building name follows the file name when the manual's cover differs only by a typo.
- **Site facts (new, from the electricity report).** Address, meter, data period, average daily use, peak demand with date and time, base load and its share, weekend against weekday, highest and lowest month, the missing-data gap and a "meter coverage: to confirm" row. Nothing is shown that the report does not state.
- **Building constraints (new, from the manual's own words, with page and quote).** N2 field bus without BACnet, chilled water setpoint not changeable from the BMS (#7), cooling towers on a stand-alone PLC (#8, #16), boiler and car park controls (#6, #13), electric duct heaters on VAV boxes (counted from the VAV table), fire controls hard-wired by others, the manual's date, and the existing energy metering. A constraint appears only when the manual says it.
- **Report sections (new).** Owner and indicative timing for each roadmap phase, #6 hot water reset and the unvalued strategies in the roadmap, a check phase for strategies already running, guard-rails and fallback by strategy, and a measurement plan. Timing and owners are indicative, not commitments.

- **Inputs still needed (new).** A table in both reports lists each blank input (floor area, tariff, demand charge, contract demand, power factor, gas, water and tower share, BMS point list) and what it holds back (EUI, ECI, NABERS estimate, money, the AI safety points). Only blanks are listed. The site table also shows the manual's run schedule as "Operating hours", marked unverified; it still never sets the weekly hours.
- **Stop gates (new, critical report checks).** A report fails validation when: money appears for a run without a tariff (`tariff_gate`; a per-m² rate is a project assumption and is allowed); a not-applicable or out-of-scope strategy has a value (`na_gate`); the electricity report gives a location or the manual gives a schedule that the report does not show (`stated_gate`); or an AI finding has no evidence (`finding_evidence`). The point count against the matrix is guarded where the matrix is read (the totals block is never counted), not in the report.

The Executive golden was regenerated for these changes (an added page and table columns); the parity tests are unchanged and pass. Tests: `tests/test_report_facts.py`, `test_totals_block_under_the_register_is_not_read_as_points`.

### D15. No default energy rate of 8 (methodology change vs legacy JS)

The legacy engine filled a blank energy rate with `8` (an INR-era default). That produced money figures and could surface in `costSrc.rate`, evidence assumptions ("assumes 8"), and validation warnings. The engine now leaves a blank rate unpriced: `rate = 0`, electricity `cost = 0` when there is no bill/manual cost and no user-entered rate, evidence classifies Energy rate as **missing** with `TARIFF NEEDED` (not assumed), and report validation says the cost is unpriced rather than "assumes N per kWh". Reports continue to mask money as `TARIFF NEEDED` until a real tariff is known (D13). This changes arithmetic vs the original JS default-8 path; scenario fixtures that depended on rate 8 are not weakened — document the methodology change here instead.

Test: `test_no_default_rate_eight`.

## Security controls

| Requirement | Where | Tested |
|---|---|---|
| File type, MIME and size validation; safe filenames | `processors/validation.py` (extension allow-list per document kind, magic-byte sniffing, `MAX_UPLOAD_MB`, sanitised names) | `test_api.py`, `test_processors.py` |
| Upload checksum and duplicate detection | SHA-256 per document; duplicates reported, not stored twice | `test_bills_upload_and_duplicates`, point-list duplicate file |
| SQL injection | SQLAlchemy ORM and bound parameters only; no SQL built from strings | review |
| CORS | `CORS_ORIGINS` allow-list; production refuses `*` | `test_production.py` |
| Secrets from the environment | `.env` / environment only; compose refuses to start without the passwords; S3 needs keys | `test_production.py` |
| No secrets in frontend JavaScript | `frontend/app` holds no keys or hard-coded API host | `test_frontend_has_no_secrets_or_hardcoded_api_host` |
| Input validation | Pydantic schemas; errors in the standard envelope | `test_error_envelope`, `test_upload_validation` |
| Audit logging | `audit_logs` written in the same transaction as the change | `test_audit_trail` |
| Database transactions | One unit of work per request; files stored during a failed request are deleted on rollback; tasks dispatched only after commit | `test_api.py` |
| Secure document download | Building-checked ids, `Content-Disposition: attachment`, `nosniff`, `no-store`, ETag | `test_bills_upload_and_duplicates`, report download tests |
| Project-level access checks | Every id is checked against its building (and project); otherwise 404 | `test_building_isolation` |
| Internal storage paths not exposed | Responses never include `storage_key`; keys are random UUIDs | `test_bills_upload_and_duplicates` |
| No mock data in production | New buildings start unmapped. The sample is only the `is_demo` building, created on request, watermarked, and disabled by `ENABLE_DEMO=false` (the compose default) | `test_fresh_building_starts_unmapped`, `test_demo_switch` |

| Local AI stays local and scoped | Ollama's address is never returned by the API or present in frontend code; retrieval requires a building UUID; citations must come from the excerpts retrieved for that building | `test_ai_api.py`, `test_document_intelligence.py::test_retrieval_never_crosses_buildings` |
| AI output never trusted unchecked | Pydantic schemas, bounded retries, rejected output logged in `ai_tasks` and never shown; narratives escaped before engine figures are inserted | `test_ai_guardrails.py`, `test_report_validation.py` |
| Report integrity | Validation on render and on approval; approval refused on a failed critical check; evidence register per report | `test_report_validation.py` |

There is no login in this release, as agreed. Every request acts as the single local user, and `require_building_access` is the hook for per-user permissions later.

## Not run on the build machine

| Item | Status | How to check |
|---|---|---|
| `docker compose up` (seven services, plus `ollama` and `ollama-pull` under the `ollama` profile) | Configured and parsed, not run: Docker is not installed here | `docker compose up -d --build` (add `--profile ollama` for the model container), then `docker compose ps` should show every service healthy (see `DEPLOYMENT.md`) |
| PostgreSQL 16 with pgvector | The migrations target Postgres (UUID, JSONB, timestamptz, `vector(1024)` with an HNSW index) and the offline DDL is generated and tested. Not run against a live server, so the pgvector search path is untested here (the SQLite path is tested) | In compose: `docker compose exec backend alembic current` shows `0007 (head)`, and readiness reports the catalogue as seeded. Upload a document with Ollama running and check `GET /api/v1/ai/status?building_id=...` shows the chunks embedded. To run the test suite against Postgres, set `TEST_DATABASE_URL` to an empty scratch Postgres database and run `pytest -m "not e2e"` from a checkout. |
| MinIO | The S3 code path was tested against `moto`, not a live MinIO | Readiness (`/api/v1/health/ready`) checks the bucket |
| Redis and the Celery worker | Tasks were tested in eager mode only | Upload a manual with `?async=true` and watch `docker compose logs worker` |
| Tesseract in the backend image | Installed by the Dockerfile; OCR itself is tested locally with Tesseract 5 | `docker compose exec backend tesseract --version` |
| `qwen3.5:27b` | Not pulled here (4 GB GPU); the live tests ran with `qwen3.5:9b` as the primary | On the server: `OLLAMA_MODEL=qwen3.5:27b pytest -m ollama` from `backend/` with Ollama reachable |
| Real project documents | `samples/` is empty | Put documents in `samples/`, then `pytest tests/test_real_documents.py -v` |
| WeasyPrint PDF fallback | Not exercised here (no Pango/GTK); Chromium produced every PDF. The HTML is always produced, and `pdf_error` explains a missing PDF | With `PDF_ENGINE=weasyprint` on a machine with Pango: generate a report with PDF ticked, or run `pytest -m pdf`. |

## Re-running the checks

From `backend/`:

```bash
pip install -r requirements-dev.txt
python -m playwright install chromium      # once, for the browser test
ruff check .
mypy app
pytest --cov                               # unit, API, parity, migration and browser tests
pytest -m "not e2e"                        # without the browser test
pytest -m ollama                           # live checks against Ollama (OLLAMA_BASE_URL / OLLAMA_MODEL from the environment)
pytest tests/test_real_documents.py -v     # real documents in ../samples (or SAMPLES_DIR)
python scripts/js_baselines.py             # re-record the JavaScript baselines from legacy/original.html
python scripts/gen_api_docs.py             # regenerate docs/API.md
```
