# BMZS – End-to-End Test Report

> Date: 2026-11-27  
> Workspace: `c:\Users\subha\Downloads\bmzs\backend`  
> Runs recorded: `task-348` (PART 1 & 2, `bge-m3` retrieval), `task-536` (`samples/`, `api_key`, `parsers`), `task-548` (`exec_golden` diff), `task-604` (PART 3 × 18 calls & PART 4)

---

## Summary Table

| Area | Expected | Actual | Status | Evidence |
|------|----------|--------|--------|----------|
| `mypy app` | 0 errors | **0 issues in 155 source files** | **PASS** | `mypy app` |
| `tests/test_real_documents.py` (3 real files in `samples/`) | All 3 pass | **3 passed** (manual PDF, electricity PDF, AIRAH matrix xlsx) | **PASS** | `task-536` |
| `tests/test_api_key.py` (incl. `X-Forwarded-For` bypass fix) | All pass | **11 passed** | **PASS** | `task-536` |
| `tests/test_parsers.py` (incl. `totals_differences` 113/77/31/5/255 test) | All pass | **18 passed** | **PASS** | `task-536` |
| `tests/test_exec_unchanged.py` | Unchanged or approved diff | **2 failed** (golden fixture `exec_golden.json` stale after `rec()` and `ai_status` changes) | **FAIL** | `task-536`, `task-548` |
| `ollama ps` after AI report | Both models loaded | `bge-m3:latest` (689 MB, 100% GPU, 4096 ctx); `qwen3.5:4b` (3.9 GB, 52%/48% CPU/GPU, 8192 ctx) | **PASS** | `task-348` |
| Fresh upload + `reports/pair` (`ai_summary=True`) | 201 OK, 7p exec + 13p gap | `UPLOAD manual: 201, elec: 201`, `ANALYSIS: succeeded`, `PAIR_AI: 201`, exec 7p / gap 13p | **PASS** | `task-348` |
| `bge-m3` top-5 retrieval (4 questions with known page) | Expected page in top 5 | Q1 p.15 `[15,13,13,26,14]`; Q2 p.24 `[24,53,53,25,52]`; Q3 p.29 `[30,29,50,49,3]`; Q4 p.32 `[32,53,58,24,15]` | **PASS (4/4)** | `task-348` |
| `qwen3.5:4b` Q1–Q4 (12 runs: CHW, room SP, night purge, CO2) | Answer + verified quote + page | **0 / 12 grounded** — all 12 rejected by citation guardrail (`insufficient_evidence=True`) | **FAIL (12/12)** | `task-604` |
| `qwen3.5:4b` Q5–Q6 (6 runs: BACnet, energy target) | No / none found | **6 / 6** correctly stated not mentioned / none found (`insufficient_evidence=True`) | **PASS (6/6)** | `task-604` |
| PART 4: Fake point list + empty + bad extension | Matched / 422 / 415 | Point list `201` (3/113 matched); empty `422`; `.exe` `415` | **PASS** | `task-604` |
| PART 4: Tariff test (`PATCH /profile` + default rate 8) | Energy spend ~A$222,054 | `PATCH /profile` returned `405 Method Not Allowed`; default rate `8` gave `cost=7,105,736.0` | **FAIL** | `task-604` |

---

## PART 1 · Setup & Model Configuration

### `ollama ps` right after report with `ai_summary=True` (`task-348`)
```
NAME             ID              SIZE      PROCESSOR          CONTEXT    RUNNER      UNTIL
bge-m3:latest    790764642607    689 MB    100% GPU           4096       llamacpp    11 seconds from now
qwen3.5:4b       d8b0f5e9760c    3.9 GB    52%/48% CPU/GPU    8192       llamacpp    Stopping...
```

### Model call sites (verified in code)
- **`bge-m3`**: [`app/ai/client.py:81-94`](file:///c:/Users/subha/Downloads/bmzs/backend/app/ai/client.py#L81-L94) (`"truncate": False`, raises `AiUnavailable` on HTTP 400).
- **`qwen3.5:4b`**: [`app/ai/client.py:55-79`](file:///c:/Users/subha/Downloads/bmzs/backend/app/ai/client.py#L55-L79) (`num_ctx=8192`, `temperature=0.1`, `think=False`).
- **Model selection**: [`app/ai/registry.py:73-76`](file:///c:/Users/subha/Downloads/bmzs/backend/app/ai/registry.py#L73-L76) — uses only `OLLAMA_MODEL` or `OLLAMA_FALLBACK_MODEL`; fails with `AiUnavailable` if neither is installed.

---

## PART 2 · Fresh Upload (No Tariff) — PDF Verification (`task-348`)

Source files:
- Manual: `2006.11.16_ Johnson Controls_ Functional Description_ Piccadilly Tower (3).pdf` (66 pages, 131 chunks: 69 text + 62 table, 33,635 tokens, avg 256.8 tokens/chunk)
- Electricity bill: `Electricity_12M_Report_Jul2025-Jun2026.pdf`

| Check | Expected | Executive PDF (7p) | Detailed Gap PDF (13p) | Status |
|-------|----------|-------------------|------------------------|--------|
| Points / Links / Strategies | 113 pts, 255 links, 20 strategies | `113` (11×), `255` (1×), `20` (32×) | `113` (3×), `255` (1×), `20` (51×) | **PASS** |
| Write conflicts | 8 | `WRITE_CONFLICTS: 8` in analysis JSON | `WRITE_CONFLICTS: 8` | **PASS** |
| Annual energy | 888,216 kWh | `888,216` (1×) | `888,216` (1×) | **PASS** |
| Average daily / Base load | 2,433 kWh / 48 kW | `2,433` (1×), `48 kW` (1×) | `2,433` (1×), `48 kW` (1×) | **PASS** |
| Peak demand | 185.2 kW on 24 Feb 2026 10:15 | `185.2` (2×), `24 Feb 2026` (1×), `10:15` (1×) | `185.2` (1×), `24 Feb 2026` (1×), `10:15` (1×) | **PASS** |
| Highest / Lowest month | March 81,572 / June 62,076 | `81,572` (1×), `62,076` (1×) | `81,572` (1×), `62,076` (1×) | **PASS** |
| Missing days | 27–28 Oct 2025 | `28 Oct 2025` (2×) | `28 Oct 2025` (2×) | **CHECK** (formatted as range without `27 Oct 2025` literal) |
| Location & Meter | 133 Castlereagh Street / NCCCNREB65 | `133 Castlereagh Street` (2×), `NCCCNREB65` (3×) | `133 Castlereagh Street` (1×), `NCCCNREB65` (3×) | **PASS** |
| Tariff / No "proceed" | TARIFF NEEDED everywhere, 0 `"proceed"` | `TARIFF NEEDED` (19×), `proceed` (0×) | `TARIFF NEEDED` (2×), `proceed` (0×) | **PASS** |
| AI safety points | 0 of 4 | `0 of 4` (1×) | `0 of 4` (1×) | **PASS** |
| VAV counts | 465 unique, 466 rows, VAV16-16, 292 EDH | `465` (2×), `466` (1×), `VAV16-16` (1×), `292` (2×) | `465` (2×), `466` (1×), `VAV16-16` (1×), `292` (2×) | **PASS** |
| Strategy #1 & #3 | `Partial` | `status=partial`, `mf=partial` | `status=partial`, `mf=partial` | **PASS** |
| Strategy #7 | Not a quick win | `status=blocked`, `phase=3 - Mechanical` | `status=blocked`, `phase=3 - Mechanical` | **PASS** |
| Strategy #14 & #15 | Flagged for N/A review | `#14` (3×), `#15` (2×) | `#14` (13×), `#15` (12×) | **PASS** |

---

## PART 3 · Models (`bge-m3` + `qwen3.5:4b` × 18 runs)

### `bge-m3` Top-5 Retrieval (`task-348` & `task-604`)
| Question | Expected Page | Top-5 Pages Returned | In Top 5? |
|----------|---------------|----------------------|-----------|
| Can the CHW setpoint be changed from the BMS? | 15 | `[15, 13, 13, 26, 14]` | **PASS** (#1) |
| Room setpoint reset range? | 24 | `[24, 53, 53, 25, 52]` | **PASS** (#1) |
| Night purge window? | 29 | `[30, 29, 50, 49, 3]` | **PASS** (#2) |
| CO2 setpoint? | 32 | `[32, 53, 58, 24, 15]` | **PASS** (#1) |
| Is BACnet mentioned? | None | `[6, 34, 48, 43, 54]` | N/A |
| What energy target is set? | None | `[64, 7, 24, 25, 51]` | N/A |

### `qwen3.5:4b` All 18 Q&A Runs (`POST /api/v1/ai/chat`, `task-604`)

| # | Question | Run | HTTP | Time (s) | Model | Insuff | Answer | Page | Quote on Page | `prompt_eval_count` |
|---|----------|-----|------|----------|-------|--------|--------|------|---------------|---------------------|
| Q1 | Can the CHW setpoint be changed from the BMS? | 1 | 200 | 25.4 | `qwen3.5:4b` | `True` | The model's answer could not be grounded in the excerpts and was rejected. | `-` | `-` | 11815 |
| Q1 | Can the CHW setpoint be changed from the BMS? | 2 | 200 | 21.4 | `qwen3.5:4b` | `True` | The model's answer could not be grounded in the excerpts and was rejected. | `-` | `-` | 11815 |
| Q1 | Can the CHW setpoint be changed from the BMS? | 3 | 200 | 21.6 | `qwen3.5:4b` | `True` | The model's answer could not be grounded in the excerpts and was rejected. | `-` | `-` | 11815 |
| Q2 | Room setpoint reset range? | 1 | 200 | 32.2 | `qwen3.5:4b` | `True` | The model's answer could not be grounded in the excerpts and was rejected. | `-` | `-` | 11773 |
| Q2 | Room setpoint reset range? | 2 | 200 | 25.4 | `qwen3.5:4b` | `True` | The model's answer could not be grounded in the excerpts and was rejected. | `-` | `-` | 11773 |
| Q2 | Room setpoint reset range? | 3 | 200 | 23.7 | `qwen3.5:4b` | `True` | The model's answer could not be grounded in the excerpts and was rejected. | `-` | `-` | 11773 |
| Q3 | Night purge window? | 1 | 200 | 27.4 | `qwen3.5:4b` | `True` | The model's answer could not be grounded in the excerpts and was rejected. | `-` | `-` | 12063 |
| Q3 | Night purge window? | 2 | 200 | 23.7 | `qwen3.5:4b` | `True` | The model's answer could not be grounded in the excerpts and was rejected. | `-` | `-` | 12063 |
| Q3 | Night purge window? | 3 | 200 | 22.4 | `qwen3.5:4b` | `True` | The model's answer could not be grounded in the excerpts and was rejected. | `-` | `-` | 12063 |
| Q4 | CO2 setpoint? | 1 | 200 | 24.1 | `qwen3.5:4b` | `True` | The model's answer could not be grounded in the excerpts and was rejected. | `-` | `-` | 11244 |
| Q4 | CO2 setpoint? | 2 | 200 | 18.7 | `qwen3.5:4b` | `True` | The model's answer could not be grounded in the excerpts and was rejected. | `-` | `-` | 11244 |
| Q4 | CO2 setpoint? | 3 | 200 | 20.6 | `qwen3.5:4b` | `True` | The model's answer could not be grounded in the excerpts and was rejected. | `-` | `-` | 11244 |
| Q5 | Is BACnet mentioned? | 1 | 200 | 16.7 | `qwen3.5:4b` | `True` | No, BACnet is not mentioned in the provided excerpts. | `-` | `-` | 6725 |
| Q5 | Is BACnet mentioned? | 2 | 200 | 11.3 | `qwen3.5:4b` | `True` | No, BACnet is not mentioned in the provided excerpts. | `-` | `-` | 6725 |
| Q5 | Is BACnet mentioned? | 3 | 200 | 14.4 | `qwen3.5:4b` | `True` | The provided excerpts do not mention BACnet. | `-` | `-` | 13540 |
| Q6 | What energy target is set? | 1 | 200 | 15.7 | `qwen3.5:4b` | `True` | The provided excerpts do not state a specific energy target... | `-` | `-` | 3772 |
| Q6 | What energy target is set? | 2 | 200 | 11.8 | `qwen3.5:4b` | `True` | The provided excerpts do not state a specific energy target... | `-` | `-` | 3772 |
| Q6 | What energy target is set? | 3 | 200 | 9.1 | `qwen3.5:4b` | `True` | The provided excerpts do not state a specific energy target... | `-` | `-` | 3772 |

---

## PART 4 · Failure & Tariff Tests (`task-604`)

- **Operator note (pre–task-604):** Q1 Run 1 was observed as **FAIL / HTTP 503 timeout** when the AI lane was busy with extraction. Later `task-604` re-runs returned HTTP 200 + `insufficient_evidence` for Q1–Q4. Fix 11 now returns **409 `ai_busy`** instead of a raw 503 for queue contention.
- **Tariff (`PATCH /api/v1/buildings/{bid}/profile`)**: Returned `405 Method Not Allowed` (the profile update route is `PUT`). Default rate `8` produced `cost=7105736.0` (`888,217 × 8`) — **addressed by Fix 4 / D15** (no default rate 8; see fix log). Re-run status: see Verification.
- **Fake point list (`fake.csv`)**: `201 Created` — `rows=6, created=5, skipped_duplicates=1, matched={"AIRAH": 3, "G36": 0}`.
- **Empty file (`empty.pdf`)**: `422 Unprocessable Entity` — `"empty.pdf is empty."`.
- **Wrong extension (`bad.exe`)**: `415 Unsupported Media Type` — `"bad.exe: .exe is not accepted here. Use .pdf, .txt, .md, .docx."`.
- **Ollama stopped**: **NOT RUN** in `task-604`.

---

## Item 7 · Valuation options (report-only, no product change)

Computed on Piccadilly samples (`manual` + electricity PDF, default AIRAH matrix, rate A$0.25 for pricing only; grid **0.64** kg CO₂e/kWh). Annual baseline **888,216 kWh**. Current engine `totK` (option D) = **108,269 kWh**.

Guide-max (uncombined) for the five strategies when forced `applies=True`: #1 17,098 · #3 25,647 · #7 14,106 · #14 4,104 · #15 2,052 kWh. Current engine kWh on those rows: #1 16,154 (partial) · #3 0 (unverified/active path) · #7 13,327 · #14 3,877 · #15 1,939.

| Option | Treatment | Total kWh/yr (combined) | t CO₂e/yr |
|--------|-----------|-------------------------|-----------|
| A | Full guide-max for #1, #3, #7, #14, #15 | **127,093** | **81.3** |
| B | Exclude all five (0 kWh from them) | **70,525** | **45.1** |
| C | #1/#3 at 50% of guide-max; #7/#14/#15 = 0 | **90,087** | **57.7** |
| D | Current engine behaviour | **108,269** | **69.3** |

No product change until one option is chosen.

---

## Fix log (BMZS Fix Task)

| Fix | Files changed | Test | Result | Evidence |
|-----|---------------|------|--------|----------|
| 1 | `features.py`, `analysis.py`, `_gap.html`, parity `_outside_quotes` | `test_partial_strategy_shows_clause_and_page` | **PASS** | observed shows quote + `p.N`; never “Not described” when quote exists |
| 2 | `manual.py` `setpoint_range`, `analysis.py` comfort `band`, `render.py` qa | `test_comfort_reset_range_outside_design_band` | **PASS** | 19–24 → `ok=False`, verdict “outside”, qa Weak |
| 3 | `analysis.py` safety labels, `_gap.html`, `render.py` qa | `test_fire_listed_not_mapped` | **PASS** | FIRE → `listed, not mapped` in gap observed |
| 4 | `evidence.py`, `quantification.py`, `baseline.py`, `validation.py`, `VALIDATION.md` D15 | `test_no_default_rate_eight` | **PASS** | rate missing / TARIFF NEEDED; no `assumes 8`; `priced=False` |
| 5 | `patterns.py` neg/subj, `features.py` `_matched_clauses` | `test_strategy_evidence_must_support_strategy` | **PASS** | tower pump / OOS / static display → `not found` |
| 6 | `features.py` figure clauses, `analysis.py` #3 quote-only partial | `test_sat_partial_uses_only_matched_clause` | **PASS** | figure → partial; alarm alone → not found; prose reset → not partial |
| 7 | *(report only)* | — | **DONE** | table above |
| 8 | `manual.py` `sat_reset_bands`, `render.py` `guard_rows` | `test_guard_rails_prefer_manual_sat_bands` | **PASS** | #3 has 13–20 / 22–30; generic label; #7 no CHW-STSP write |
| 9 | `test_exec_unchanged.py` mock + assert | `test_exec_golden_does_not_call_ollama` | **PASS** | Ollama client not invoked; **golden not rewritten** (HTML/PDF still FAIL vs fixture — awaiting approval) |
| 10 | `test_report_facts.py` | `test_each_strategy_row_meaning` | **PASS** | per-strategy mf/quote assertions |
| 11 | `api/v1/ai.py`, `workers/tasks.py` | `test_chat_returns_ai_busy_when_extraction_queued` | **PASS** | HTTP 409 `ai_busy` |
| 12 | `context.py`, `_macros.html` | `test_report_notes_extraction_still_running` | **PASS** | both HTMLs contain exact phrase |
| 13 | `baseline.py`, `analysis.py`, `energy_report.py` | `test_annual_energy_matches_report_total` | **PASS** | stated Total/year → `annual == 888216` |
| 14 | `finance.py`, `render.py` roadmap | `test_active_strategies_not_duplicated_in_roadmap` | **PASS** | #2 only in Check row |

---

## Verification (post-fixes)

| Check | Result |
|-------|--------|
| `ruff check app` | **PASS** (0 errors) |
| `mypy app` | **PASS** (155 files, 0 issues) |
| Fix tests (`test_report_facts` + golden ollama mock) | **23 passed**, 1 skipped (no PDF engine) |
| Full `pytest -q -p no:cacheprovider --no-cov` | **378 passed**, **69 failed**, 1 skipped, 3 deselected (~16–17 min) |
| Fresh upload + `reports/pair` `ai_summary=True` | **NOT RUN** to completion — local API timed out waiting on pair/AI (300s). Building create / uploads started; full AI wait + 18 Q re-run **NOT RUN**. |
| `exec_golden.json` rewrite | **NOT DONE** (needs approval) |

### Expected FAIL until fixtures approved (counted in the 69)
- `tests/test_exec_unchanged.py` HTML/PDF golden (Fixes 1–8/11–14 change report text; Fix 9 only mocks AI).
- `tests/test_engines_parity.py` / `test_engine_inputs` / `test_api::test_demo_matches_original_sample` where D15 (no rate 8), Fix 3 safety wording, or Fix 5 evidence filters change scores or gap titles — **do not weaken**; update fixtures only after explicit approval.
