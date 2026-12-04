# BMZS – System Architecture

> Version: 2026-11-27  
> Author: verified from `c:\Users\subha\Downloads\bmzs\backend` source code

---

## Overview

Deterministic code reads **all** structured files (matrix workbook, electricity-bill PDF, point-list CSV) **and** also reads the building manual PDF directly for VAV box counts, plant/equipment detection, site facts, and regex-based strategy feature detection.

The two local AI models (`bge-m3` and `qwen3.5:4b`) are used only for:
1. **Indexing & retrieval** (`bge-m3` embeds document chunks and user/strategy queries)
2. **Evidence extraction, AI findings, report narrative, and chat Q&A** (`qwen3.5:4b` reads retrieved chunks and returns structured JSON with cited quotes)

Every number in a report — point counts, energy totals, VAV counts, strategy statuses, scores, and savings — comes from deterministic code.

---

## 1 · What deterministic code calculates (and how it reads the manual)

| Data item | Source | Code location |
|-----------|--------|---------------|
| Point count (113), read-only (77), write-only (31), read+write (5) | Points Register sheet of the AIRAH matrix workbook | `app/document_processing/matrix.py · read_matrix()` |
| Links (255), Strategies (20), Write conflicts (8) | Traceability, Strategies, and Write Conflicts sheets | `app/document_processing/matrix.py · read_matrix()` |
| Totals block validation | Totals rows under Points Register vs parsed P/L counts | `app/document_processing/matrix.py · totals_differences()` |
| Subsystems (8) | **Points Register rows (`W["P"]`)**, grouped by `p["sub"]` (`subOverride` → `ref.SUBMAP[eq]` → `eq` → `"Other"`) | `app/engines/airah/catalogue.py:14`, `app/engines/core/analysis.py:306-308` |
| VAV box count (465 unique / 466 rows / VAV16-16 dup / 292 with EDH) | Building manual PDF – VAV equipment table (regex) | `app/document_processing/constraints.py` |
| Manual constraints (e.g. CHW setpoint locked in chiller controls) | Building manual PDF (regex) | `app/document_processing/constraints.py · manual_constraints()` |
| Strategy manual detection (`feature()`) | Building manual PDF (regex `FEAT` patterns + `_is_clause()` filter) — **does not call qwen** | `app/engines/core/features.py:37-46`, `app/engines/patterns.py:9-33` |
| Partial status on #1 and #3 | Generic control-sequence checks in `analyse()` (not building-specific) | `app/engines/core/analysis.py:130-135` |
| Annual energy (888,216 kWh), 12 months, peak, missing days | Electricity-bill PDF | `app/document_processing/energy_report.py` |
| Carbon avoided | `saved_kWh × 0.640 / 1000` (NGER 2025-26 factor) | `app/engines/core/energy.py` |
| Money / "Proceed" recommendation | Requires tariff and capex; shows `"TARIFF NEEDED"` / omits `"proceed"` when missing | `app/reports/render.py · rec()` |

---

## 2 · Answers to architecture review questions

### Q1: Can qwen's `"state"` change strategy status, score, or savings?
**No.**
- Strategy `status` (`active`, `unverified`, `ready`, `partial`, `blocked`, `na`) is computed in `app/engines/core/analysis.py:124-140` using deterministic `feature(man, FEAT.get(s["n"]))` (`app/engines/core/features.py:37-46`), which is pure regex over the manual text — it never calls `qwen`.
- Strategy scores (`d_score`, `s_score`, `b_score`) and savings (`kwh`, `gkwh`, `cost`) are computed deterministically in `analysis.py` and `energy.py`.
- Where `qwen` **is** called (`app/services/findings_service.py`), its output is stored separately in `ai_findings`:
  - `cap_status()` (`findings_service.py:158-179`) caps `qwen`'s `verification_status` by the deterministic evidence status (e.g. `qwen` cannot upgrade `MAPPED_UNVERIFIED` to `VERIFIED`, and auto-mapped points are never `VERIFIED`).
  - `rule_severity` and `priority` come deterministically from `engines.gaps.finding_severity()` (`findings_service.py:204`); `qwen`'s `ai_severity` is stored for review only.
  - `findings_service.py` never modifies `AnalysisRun.results`, strategy statuses, scores, or savings.

### Q2: Is every report quote checked against its cited page?
- **AI-generated quotes (chat, findings, extracted facts):** Checked by `citations.resolve()` (`app/ai/citations.py:65-85`) against the retrieved chunk's text (`quote_in(c.quote, h.chunk.text)`). The `page` number is always taken from `ch.page` on the stored chunk, never from the model (`citations.py:82-84`). Before report approval, `app/reports/validation.py:222-224` re-verifies every `AiFinding` citation against `DocumentChunk.text`.
- **Deterministic quotes (`feature()`, `constraints.py`):** Extracted directly from the manual's page text by regex; `_is_clause()` and `is_reference_line()` (`app/engines/core/features.py:49-73`) filter out table-of-contents dot-leaders, legends, and product descriptions.

### Q3: Logic for #1 and #3 (no building-specific hard-coding)
In `app/engines/core/analysis.py:130-135`:
```python
elif mf["state"] == "yes":
    if s["n"] == 1 and not test(r"optimum\s+stop|optimal\s+stop", man):
        status = "partial"
        mf = {**mf, "state": "partial"}
    elif s["n"] == 3 and test(r"high select|overr?id(?:e|ing)|graphic", man):
        status = "partial"
        mf = {**mf, "state": "partial"}
    else:
        status = "active" if rd >= 0.7 else "unverified"
```
- **#1 (Optimum start/stop):** `FEAT[1]` matches optimum start; if the manual does not mention `optimum stop` or `optimal stop`, the strategy is marked `partial` (start only, no stop).
- **#3 (Master AHU supply air temperature reset):** `FEAT[3]` matches SAT/coil air-off reset; if the manual describes `high select`, `override`/`overriding`, or `graphic` override, it is marked `partial`.
- Neither rule references any building name, ID, or site-specific string.

### Q4: Product-name filtering (`_PRODUCT_DESC` vs `is_reference_line`)
In `app/engines/core/features.py:9-15, 49-73`:
- `_is_prose(s)` requires ≥ 7 words, ≥ 4 alphabetic words, and ≥ 50% lowercase alphabetic words.
- `is_reference_line(s)` drops dot-leader contents lines and non-prose lines.
- `_PRODUCT_DESC` filters out specific Johnson Controls hardware/catalogue lines (`DX9100`, `NAE`, `ADS`, `VMA`, `XT-`, `XP-`, etc.). Note: `_PRODUCT_DESC` is a vendor-specific heuristic; `is_reference_line()` and `_is_prose()` handle general formatting.

### Q5: Actual chunk count, average tokens, and `prompt_eval_count`
Measured directly from `2006.11.16_ Johnson Controls_ Functional Description_ Piccadilly Tower (3).pdf` via `app/document_intelligence/extract.py` + `chunker.py` (`TARGET_TOKENS=800`, `OVERLAP_TOKENS=100`, `CHARS_PER_TOKEN=4`, chunks never cross page boundaries):

| Metric | Value |
|--------|-------|
| Pages | 66 |
| Extracted tables | 62 |
| **Total chunks** | **131** (69 text + 62 table) |
| Total characters | 134,202 |
| **Total estimated tokens** | **33,635** |
| **Average tokens / chunk** | **256.8** (min 4, max 800) |
| `prompt_eval_count` | Logged per call in `ai_tasks.prompt_tokens` (see `docs/TEST_REPORT.md`) |

### Q6: Where do the 8 subsystems really come from?
From **Points Register rows (`W["P"]`)**, not the Write Conflicts sheet:
- `app/engines/airah/catalogue.py:14`: `p["sub"] = p.get("subOverride") or ref.SUBMAP.get(p.get("eq") or "") or p.get("eq") or "Other"`
- `app/engines/core/analysis.py:306-308`: iterates `for p in W["P"]:` and groups into `subs` keyed by `p["sub"]`.

---

## 3 · Model configuration & guardrails

### `bge-m3` (embeddings)
- Called in `app/ai/client.py:81-94` (`OllamaClient.embed()`).
- `"truncate": False` — if an input exceeds `bge-m3`'s context limit, Ollama returns HTTP 400 and `client.py` raises `AiUnavailable` with the error detail instead of silently truncating.
- Retrieval (`app/ai/retrieval.py:138`): `score = 0.65 * max(cosine, 0.0) + 0.35 * keyword_bm25`.
- Budget (`app/ai/retrieval.py:157-166`): caps retrieved evidence at `ollama_num_ctx // 2` = **4,096 tokens**.

### `qwen3.5:4b` (chat / structured JSON)
- Configured via `OLLAMA_MODEL` / `OLLAMA_FALLBACK_MODEL` in `.env` / `app/core/config.py:57-58`.
- `app/ai/registry.py:73-76`: checks only `OLLAMA_MODEL` then `OLLAMA_FALLBACK_MODEL`. If neither is installed, `require_chat()` fails with `AiUnavailable` (no silent fallback to an arbitrary model).
- Settings (`app/ai/client.py:58-59`): `num_ctx=8192`, `temperature=0.1`, `think=False`.
- Model name recorded in `ai_tasks.model`, `ai_findings.model`, `AnalysisRun.ai_summary["model"]`, and rendered in both `exec.html` and `_gap.html`.
