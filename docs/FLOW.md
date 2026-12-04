# How an upload becomes a report

This is the path the report screen (`frontend/app`) takes when you upload the three files and press
**Generate both reports**. It was traced through the code and checked end to end with the Piccadilly Tower files
(electricity report PDF, Johnson Controls functional description PDF, AIRAH traceability matrix XLSX).

**The rule that shapes everything:** scores, savings, money and carbon are calculated by code from the files. The local
model (Qwen, through Ollama) reads the documents to *find and quote* evidence, drafts findings and optional narrative
text, and answers questions. Every AI result is checked against the quoted text before it is kept, it is labelled
unverified, and it never changes a score or a saving. The reports are correct without the AI; the AI adds cited
evidence on top.

## 1 · The steps, in order

| # | Screen step | API call | What reads the file | What it produces |
|---|---|---|---|---|
| 1 | Creating the building | `POST /buildings` | — | building + default project |
| 2 | Energy report | `POST /buildings/{id}/bills/electricity` | **Code**: `document_processing/bills.py`, `energy_report.py` (PyMuPDF text, OCR for scanned pages) | 12 monthly kWh and peak kW rows, the report's stated annual total, meter, period, data gaps |
| 3 | BMS manual | `POST /buildings/{id}/manuals` | **Code**: `document_processing/manual.py` | setpoints, reset bands, hours, plant present (heating, carpark…), constraints (e.g. "CHW setpoint cannot be changed from the BMS"), each with its page |
| 4 | Qwen reads the manual | background | **Qwen** (`services/ai_extraction.py`) on the indexed chunks | address, floors, area, hours, BMS platform, plant, equipment list — each quoted; unverified until a person confirms it |
| 5 | Site settings | `PUT /buildings/{id}/profile` | — | currency (A$ / £ / ₹), tariff, floor area typed by the user (these override the manual) |
| 6 | Points list | `POST /buildings/{id}/points/import` | **Code**: `document_processing/matrix.py` | the AIRAH matrix (20 strategies, 113 points, 255 links) and each point's site reference / verified status |
| 7 | Analysing | `POST /buildings/{id}/analysis/airah` | **Code**: `engines/` (the original tool's calculations) | five layer scores, strategy status, gaps, kWh, money, carbon, NABERS |
| 8 | Writing both reports | `POST /buildings/{id}/reports/pair` | **Code**: `reports/` (Jinja templates → HTML → Chromium PDF), optional Qwen narrative | Executive report + Detailed gap analysis, validated (scores and savings must match the run) |
| 9 | AI findings | background after step 7 | **Qwen** (`services/findings_service.py`) per strategy, on retrieved excerpts | cited findings per strategy; the screen then offers **Update both reports with the AI findings** |

Indexing (all uploads): every uploaded file is split into chunks (`document_intelligence/chunker.py`) and embedded with
`bge-m3`, so Qwen and the chat can search all three files. For Piccadilly Tower: electricity report 4 chunks, manual 131,
matrix 32 — all embedded.

## 2 · What each file feeds

| File | Read by code (used in scores and money) | Read by Qwen (cited evidence only) |
|---|---|---|
| Electricity report | monthly kWh, peak, annual total, baseline, load factor, seasonal swing | searchable for findings and chat |
| BMS manual | strategy status ("described / partial / fixed"), comfort band, hours, constraints, plant present | building facts, equipment, findings per strategy, chat |
| AIRAH matrix / point list | which points exist, are mapped, are verified → Subsystem, Sensor, Control scores | searchable for findings |
| Tariff + currency (typed) | every money figure: spend, savings, NPV, payback; grid factor by currency | — |

## 3 · Why a value can be missing

| Report shows | Because | To fix |
|---|---|---|
| TARIFF NEEDED | no tariff in the bills, the manual or Site settings | enter the energy rate (and currency) |
| Subsystem / Sensor / Control 0 – Ineffective | the matrix's Site object reference / Verified columns are empty, so 0 points are mapped | fill those columns and upload the matrix again |
| EUI / NABERS not estimated | no floor area | enter the floor area |
| AI findings pending | Qwen is still working through the strategies | wait, then press **Update both reports with the AI findings** |

## 4 · Local model settings (`runtime\bvd.env` or `backend\.env`)

| Setting | Default | Why |
|---|---|---|
| `OLLAMA_MODEL` | qwen3.5:4b (installer picks by GPU) | chat / JSON model |
| `OLLAMA_NUM_CTX` | 8192 | context per call; evidence is budgeted to a quarter of it so the JSON answer fits |
| `OLLAMA_NUM_PREDICT` | 2048 | longest answer; bounds a runaway answer |
| `OLLAMA_KEEP_ALIVE` | 30m | keeps the chat model loaded between calls |
| `OLLAMA_EMBED_ON_CPU` | true | search queries embed on the CPU so bge-m3 does not take GPU memory from Qwen |

On a 4 GB GPU, qwen3.5:4b does not fit entirely (about half runs on the CPU), which is what limits its speed. A GPU with
8 GB or more runs it fully on the GPU.

### Groq (optional, faster)

| Setting | Value |
|---|---|
| `AI_PROVIDER` | `groq` |
| `GROQ_API_KEY` | your key from console.groq.com (keep it only in this file) |
| `GROQ_MODEL` | `qwen/qwen3.8-27b` (default; a *preview* model on Groq, so change it here if Groq withdraws it) |

With these set, every AI step (manual reading, AI findings, narrative, chat) is answered by Groq: the prompts, which
contain excerpts of the uploaded documents, are sent to Groq. Search embeddings stay on this computer. If Groq fails
(bad key, outage, rate limit longer than `GROQ_MAX_WAIT_S`), that call is answered by the local Ollama model instead, so
a run never stops. `ai_tasks.model` records `groq:<model>` or the local model for every call. On Groq's free plan the
token-per-minute limit is the bottleneck (the app waits out each 429); a paid plan removes most of the waiting.

## 5 · Restarts

In the single-process install the job queues are in memory. On start, `services/recovery.py` closes analyses and
reports that a stop cut off (marked failed: "run it again") and queues again the indexing, the manual reading and the AI
findings of the latest run, so nothing stays "running" for ever.
