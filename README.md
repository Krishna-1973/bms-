# Building Value Discovery

**Version:** 1.8.6 (Windows app)  
**Repository:** [Krishna-1973/bms-](https://github.com/Krishna-1973/bms-)

Scores how well a building’s BMS can support **AIRAH DA28** / OEH HVAC optimisation strategies.

You upload three inputs (energy bills, BMS / O&M manual, points matrix). The app returns an **Executive report** and a **Detailed gap analysis** with scores, gaps, and savings.

**Important rule:** scores, money, and carbon are calculated in **code**. Local AI (**Ollama**) only finds quotes and drafts evidence — it never invents scores. On a normal local install, nothing leaves this PC.

---

## Contents

1. [What you need before install](#1-what-you-need-before-install)
2. [Software versions (what gets installed)](#2-software-versions-what-gets-installed)
3. [Ollama and AI models](#3-ollama-and-ai-models)
4. [How to install (new PC / fresh download)](#4-how-to-install-new-pc--fresh-download)
5. [How to run the application](#5-how-to-run-the-application)
6. [How the application works](#6-how-the-application-works)
7. [How reports are made](#7-how-reports-are-made)
8. [First use — generate reports](#8-first-use--generate-reports)
9. [Errors and fixes](#9-errors-and-fixes)
10. [Project layout](#10-project-layout)
11. [More documentation](#11-more-documentation)
12. [Optional: Docker / developer run](#12-optional-docker--developer-run)
13. [Uninstall](#13-uninstall)

---

## 1. What you need before install

| Item | Requirement |
|---|---|
| **OS** | Windows 10 or 11, **64-bit** |
| **Disk** | Several GB free (AI models ≈ **5 GB** with the small chat model; more with a large GPU / larger model) |
| **RAM** | 8 GB minimum; **12 GB+** recommended for comfortable AI use |
| **Network** | Needed for the **first** install (Python, Ollama, models, Chromium) |
| **Browser** | Chrome, Edge, or similar → `http://localhost:8000` |
| **Admin** | **Not** required for a normal install (firewall / optional OCR may ask) |

You do **not** need to install Python, Ollama, or Node by hand if you use `Install.bat` or `Setup.exe` — the installer does that.

### What the installer will set up for you

| Component | Required? | Why |
|---|---|---|
| **Python 3.12** | Yes | Runs the FastAPI backend |
| **Ollama** | Recommended | Local AI for quotes, findings, chat |
| **Chat model** (`qwen3.5:4b` or larger) | Recommended | Reads manuals / drafts findings |
| **Embedding model** (`bge-m3`) | Recommended | Search across uploaded documents |
| **Playwright Chromium** | Recommended | PDF report download |
| **Tesseract OCR** | Optional | Scanned (image-only) PDFs |
| **App virtualenv + packages** | Yes | Application code dependencies |
| **SQLite database** | Yes | Buildings, analyses, reports on this PC |

Without Ollama / models, the app still runs and still produces **scores and savings**. AI quotes, findings, and chat stay off until Ollama is ready.

---

## 2. Software versions (what gets installed)

| Layer | Language / tool | Version / notes |
|---|---|---|
| Backend API | **Python** | **3.12** (required; `requires-python >= 3.12`) |
| Web API | FastAPI | 0.115.6 |
| ASGI server | Uvicorn | 0.32.1 |
| Data validation | Pydantic | 2.10.3 |
| ORM / DB | SQLAlchemy + Alembic | 2.0.36 / 1.14.0 |
| Local DB (Windows) | **SQLite** | `data\bvd.db` |
| Docker DB (optional) | PostgreSQL + pgvector | 16 |
| Jobs (Docker) | Celery + Redis | 5.7 / 8.1 |
| Documents | PyMuPDF, pdfplumber, openpyxl, python-docx, pandas | see `backend/requirements.txt` |
| OCR | Tesseract + pytesseract | optional (scanned PDFs) |
| PDF reports | Playwright **Chromium** (WeasyPrint fallback) | Playwright 1.64.1 |
| Local AI | **Ollama** | chat + embeddings (see next section) |
| Frontend | **HTML / CSS / JavaScript** | no Node build step; served by the API |
| Installer scripts | **PowerShell** | Windows 10 / 11, 64-bit |
| Package installer | `Setup.exe` (Inno) | `dist\BuildingValueDiscovery-Setup-1.8.6.exe` |

Full pinned Python packages: [`backend/requirements.txt`](backend/requirements.txt).

---

## 3. Ollama and AI models

Ollama runs **on this PC** at `http://127.0.0.1:11434`. The app talks to it for evidence only — not for scores.

### Models the installer pulls

| Model | Role | Approx. size | When chosen |
|---|---|---|---|
| **`qwen3.5:4b`** | Default chat / JSON model | ~3.3–3.4 GB | Default on most PCs |
| **`qwen3.5:9b`** | Larger chat model | ~7 GB | If you pass `-Model qwen3.5:9b` or enough GPU/RAM |
| **`qwen3.5:27b`** | Largest chat model | ~17 GB | Installer may pick this only with **≥ 20 GB** GPU memory |
| **`bge-m3`** | Embeddings (document search) | ~1.2 GB | Always (unless `-SkipModels`) |

### What Ollama is used for

| AI does | AI never does |
|---|---|
| Find and quote evidence from your uploads | Invent or change scores, kWh, money, carbon |
| Extract building facts (address, plant, hours…) with page quotes | Mark facts as confirmed (they start unverified) |
| Draft strategy findings and optional report narrative | Invent points, equipment, or savings |
| Answer chat questions about **this** building’s documents | Send data off the PC on a normal local install |

### Manual Ollama setup (if the installer skipped models)

1. Install from [ollama.com](https://ollama.com) and start Ollama.
2. Pull models:

```bat
ollama pull qwen3.5:4b
ollama pull bge-m3
```

3. Check: `ollama list`
4. Re-run `Install.bat` or just `Start.bat` — the app reads models from `runtime\bvd.env`.

### Useful install flags for AI

```bat
Install.bat -SkipModels          ← skip model download (use existing ollama list)
Install.bat -Model qwen3.5:9b    ← force a larger chat model
```

---

## 4. How to install (new PC / fresh download)

### Option A — Setup.exe (recommended for other PCs)

1. Copy the project folder **or** only the installer from `dist\`.
2. Double-click **`dist\BuildingValueDiscovery-Setup-1.8.6.exe`**.
3. Follow the wizard (installs under `%LOCALAPPDATA%\BuildingValueDiscovery`).
4. Keep the PC **online** while Python, Ollama and AI models install.
5. When finished, the app starts and the browser opens.

### Option B — Install.bat (this project folder / GitHub clone)

1. Clone or download this repository.
2. Open the project folder.
3. Double-click **`Install.bat`**.
4. Wait for the steps below (first run can take several minutes).
5. Shortcuts are created; the app starts.

**Useful options** (Command Prompt / PowerShell from the project folder):

```bat
Install.bat -SkipModels
Install.bat -EnableDemo
Install.bat -AllowNetwork
Install.bat -Model qwen3.5:4b
Install.bat -SkipOcr
Install.bat -NoShortcut -NoLaunch
```

| Option | Meaning |
|---|---|
| `-SkipModels` | Do not download AI models (use if `ollama list` already shows them) |
| `-EnableDemo` | Allow demonstration building |
| `-AllowNetwork` | Other PCs can connect (API key + firewall; may ask admin) |
| `-SkipOcr` / `-SkipPdf` / `-SkipCheck` | Skip OCR / Chromium / install test |
| `-NoShortcut -NoLaunch` | Install only; do not create shortcuts or start |

Running `Install.bat` again **repairs / updates** and keeps data (stop the app first if it is running).

### Steps you will see during install

| Step | What it does | Typical OK message |
|---|---|---|
| **1/11** Checking this computer | Windows 64-bit, disk space, internet | `OK Windows 10…`, `OK … GB free`, `OK Internet…` |
| **2/11** Checking Python 3.12 | Finds or installs Python | `OK Found …\Python312\python.exe` |
| **3/11** Checking Ollama | Finds or installs Ollama; starts server | `OK Ollama … is running on http://127.0.0.1:11434` |
| **4/11** Checking the AI models | Pulls chat model + `bge-m3` | model names listed, or `Skipped (-SkipModels)` |
| **5/11** Setting up the application | Creates `runtime\venv`, `pip install` | `OK Python packages installed` |
| **6/11** Checking Tesseract OCR | Optional scanned-PDF OCR | `OK Found …\tesseract.exe` or a warning |
| **7/11** Checking the PDF engine | Playwright Chromium (~150 MB) | `OK Chromium for PDF reports is installed` |
| **8/11** Settings and database | Writes `runtime\bvd.env`, runs Alembic | `OK Database ready in …\data` |
| **9/11** Network access | Local-only by default | `OK Only this PC can open the application` |
| **10/11** Testing the installed application | Test start: DB, AI, OCR, PDF | `OK The application starts…` |
| **11/11** Creating shortcuts | Desktop + Start menu | shortcut paths listed |

Yellow lines starting with `!!` are **warnings** (app can still run). Red **Installation failed:** means fix the message and run install again. Full log: `runtime\logs\install.log`.

---

## 5. How to run the application

### Every day (after install)

1. Double-click **`Start.bat`**  
   **or** desktop / Start-menu shortcut **Building Value Discovery**.
2. Wait until the browser opens at **http://localhost:8000**.
3. Header should show **Live** and the AI model (for example `qwen3.5:4b`).

```bat
Start.bat -Console      ← show server messages in the window
Start.bat -Port 8010    ← use another port if 8000 is busy
```

### Stop

- Tray icon → **Stop**, or double-click **`Stop.bat`**.

### Quick reference

```text
Install   →  dist\BuildingValueDiscovery-Setup-1.8.6.exe  OR  Install.bat
Start     →  Start.bat  →  http://localhost:8000
Upload    →  Energy + BMS manual + BMS points
Settings  →  Currency, energy rate, floor area
Generate  →  Generate both reports
Output    →  Executive PDF + Detailed gap PDF
Stop      →  Stop.bat
Repair    →  Stop app → Install.bat again
```

---

## 6. How the application works

### On-screen workflow

**1 Upload → 2 Analyse → 3 Reports**

| Screen | What you do | What the app does |
|---|---|---|
| **1 Upload** | Create / select a building; upload 3 files; set site settings | Stores files, reads them with code, indexes for AI search |
| **2 Analyse** | Wait (or watch progress) | Runs AIRAH / optimisation engines: scores, gaps, savings |
| **3 Reports** | Preview / download PDFs; optional AI findings update | Builds Executive + Detailed gap from the analysis numbers |

### The three files (what each one feeds)

| File | Read by **code** (scores & money) | Read by **Ollama** (cited evidence only) |
|---|---|---|
| **Energy / electricity report** | Monthly kWh, peak kW, annual total, baseline, load factor | Searchable for findings and chat |
| **BMS / O&M manual** | Strategy status, comfort band, hours, constraints, plant present | Building facts, equipment, findings, chat |
| **BMS points / AIRAH matrix** | Which points exist, mapped, verified → Subsystem / Sensor / Control scores | Searchable for findings |
| **Tariff + currency (typed)** | Every money figure: spend, savings, NPV, payback | — |

### What code calculates (always)

- Point counts, mapped / verified coverage  
- Strategy status (active / partial / blocked / …)  
- Layer scores and overall readiness  
- Energy savings (kWh), money, carbon, NABERS / EUI when inputs allow  

### What Ollama adds (optional)

- Quoted building facts from the manual  
- Cited findings per strategy  
- Narrative wording around the engine numbers  
- Chat Q&A over the uploaded documents  

If Ollama is missing, analysis and reports still work; AI blocks show “not available”.

### Behind the scenes (short pipeline)

```text
Upload files
  → Validate type / size
  → Extract text (PDF / Excel); OCR scanned pages if Tesseract is installed
  → Chunk (~800 tokens) and embed with bge-m3
  → Deterministic engines score strategies and savings
  → Optional Qwen findings / narrative (quotes checked against source text)
  → HTML reports → Chromium PDF
```

More detail: [`docs/FLOW.md`](docs/FLOW.md), [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md), [`docs/AI.md`](docs/AI.md).

---

## 7. How reports are made

When you click **Generate both reports**, the app:

1. Creates / uses the building and project.  
2. Parses the **energy report** → monthly kWh, peaks, annual total.  
3. Parses the **BMS manual** → setpoints, hours, plant, constraints (with page).  
4. (Background) Qwen may extract quoted building facts from the manual.  
5. Applies **Site settings** you typed (currency, tariff, floor area override the manual).  
6. Imports the **points matrix** → strategies, points, mapped / verified links.  
7. Runs the **AIRAH analysis engines** → five layer scores, strategy status, gaps, kWh, money, carbon.  
8. Writes **both reports** from Jinja HTML templates, filled only with engine numbers, then converts to PDF with Chromium.  
9. (Background) Optional **AI findings** per strategy; you can then **Update both reports with the AI findings**.

### The two report types

| Report | Purpose |
|---|---|
| **Executive** | Short decision view: overall score, key savings, recommendation |
| **Detailed gap analysis** | Strategy-by-strategy gaps, point coverage, evidence, savings detail |

### Validation

Before a report is treated as final, the app checks that scores and savings in the HTML **match** the analysis run. AI quotes are checked against stored document chunks — inventing a quote that is not in the file is rejected.

### Why a value can be missing

| Report shows | Because | To fix |
|---|---|---|
| **TARIFF NEEDED** | No energy rate | Enter rate in Site settings |
| Subsystem / Sensor **0 mapped** | Empty Site object / Verified columns in matrix | Fill those columns; re-upload points |
| EUI / NABERS missing | No floor area | Enter floor area (m²) |
| Location **Not stated** | Address not found / not extracted | Put street on manual cover; re-upload |
| AI findings pending | Qwen still working | Wait, then update reports with AI findings |

---

## 8. First use — generate reports

1. Open http://localhost:8000 → screen **1 Upload**.  
2. Upload (sample files may be in `samples\` when provided):

   | Slot | What to upload |
   |---|---|
   | 1 Energy report | 12-month electricity / energy PDF |
   | 2 BMS manual | O&M / functional description PDF |
   | 3 BMS points | AIRAH / points matrix Excel (`.xlsx`) |

3. Check **Site settings** (currency, energy rate, floor area).  
4. Leave **Wait for the local AI…** checked if you want quoted facts (adds a few minutes).  
5. Click **Generate both reports**.  
6. Screen moves **2 Analyse** → then **3 Reports**.  
7. Use **Preview** / **Download PDF** for Executive and Detailed gap.

---

## 9. Errors and fixes

### During install

| You see | Cause | What to do |
|---|---|---|
| `Installation failed: …` | Hard failure | Read the red line; open `runtime\logs\install.log`; fix; run `Install.bat` again |
| No internet / download fails | Offline or blocked network | Connect; retry; corporate proxy may block winget / ollama / python.org |
| Python installer failed | Python 3.12 did not install | Install [Python 3.12](https://www.python.org/downloads/) (tick “Add to PATH”), then re-run install |
| Ollama installer failed | Ollama did not install | Install from [ollama.com](https://ollama.com), start it, re-run install |
| Could not download chat/embedding model | Network / disk | Free disk; re-run; or `ollama pull qwen3.5:4b` and `ollama pull bge-m3` |
| `!! No chat model is available` | Models missing | AI off until models install; scores still work |
| `!! Tesseract is not installed` | OCR skipped | Scanned PDFs won’t be read; digital PDFs still work |
| `!! Chromium could not be installed` | PDF engine missing | Reports still as HTML; re-run install for Playwright |
| Low memory warning | RAM &lt; 12 GB | AI slow; keep `qwen3.5:4b` |

### During start / open

| You see | Cause | What to do |
|---|---|---|
| Page won’t open | App not started / wrong port | Run `Start.bat`; open http://localhost:8000 |
| `Connecting…` never becomes **Live** | Server or Ollama not ready | Wait 30–60 s; check `runtime\logs\start.log` and `server.log` |
| Port already in use | Something else on 8000 | `Start.bat -Port 8010` |
| Browser blank / old UI | Cache after upgrade | Hard refresh (Ctrl+F5) |

### Logs

```text
runtime\logs\install.log     ← install / repair
runtime\logs\start.log       ← Start.bat
runtime\logs\server.log      ← application server
```

---

## 10. Project layout

```text
bmzs/
  Install.bat / Start.bat / Stop.bat / Uninstall.bat
  README.md
  dist/                         Setup.exe for other PCs
  samples/                      demo energy + manual + BMS points (if included)
  frontend/                     HTML / CSS / JS UI (no build)
  backend/                      Python FastAPI app
  installer/                    PowerShell install / start / stop
  database/                     schema reference
  docs/
    user-manual/                User Manual PDF + HTML
    technical/                  Technical Document PDF + HTML
    FLOW.md                     Upload → report path
    ARCHITECTURE.md             Engines vs AI
    AI.md                       Local AI behaviour
```

**Do not zip these for a source share** (recreated by install): `runtime\`, `backend\.venv\`, `data\`, `backend\.env`.

---

## 11. More documentation

| Doc | Link |
|---|---|
| User Manual (PDF) | [docs/user-manual/BuildingValueDiscovery-User-Manual-1.8.1.pdf](docs/user-manual/BuildingValueDiscovery-User-Manual-1.8.1.pdf) |
| User Manual (HTML) | [docs/user-manual/index.html](docs/user-manual/index.html) |
| Technical Document (PDF) | [docs/technical/BuildingValueDiscovery-Technical-Document-1.8.1.pdf](docs/technical/BuildingValueDiscovery-Technical-Document-1.8.1.pdf) |
| How upload becomes a report | [docs/FLOW.md](docs/FLOW.md) |
| Architecture | [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) |
| AI behaviour | [docs/AI.md](docs/AI.md) |
| API | [docs/API.md](docs/API.md) |
| Deployment | [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) |
| Integration | [docs/INTEGRATION.md](docs/INTEGRATION.md) |
| Validation | [docs/VALIDATION.md](docs/VALIDATION.md) |

---

## 12. Optional: Docker / developer run

### Docker

```bash
cp .env.example .env        # set POSTGRES_PASSWORD and MINIO_ROOT_PASSWORD
docker compose up -d --build
```

| What | URL |
|---|---|
| App (via nginx) | http://localhost:8080 |
| API | http://localhost:8000/api/v1 |
| Swagger | http://localhost:8000/docs |

Details: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

### Local Python (developers, no Install.bat)

```powershell
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
python -m playwright install chromium

$env:APP_ENV="development"; $env:DATABASE_URL="sqlite:///./bvd.db"
$env:STORAGE_BACKEND="local"; $env:STORAGE_DIR="./storage"
$env:CELERY_EAGER="true"; $env:ENABLE_DEMO="true"; $env:LOG_JSON="false"
$env:FRONTEND_DIR="../frontend"

alembic upgrade head
uvicorn app.main:app --port 8000
```

Open http://localhost:8000. Optional AI: install Ollama, `ollama pull qwen3.5:4b`, `ollama pull bge-m3`, set `AI_ENABLED=true` and `OLLAMA_BASE_URL=http://localhost:11434`.

### Tests

```bash
cd backend
pytest --cov
pytest -m "not e2e"
ruff check .
mypy app
```

---

## 13. Uninstall

Double-click **`Uninstall.bat`**. It removes shortcuts, `runtime\` and settings, and **asks** before deleting your data and AI models. System Python / Ollama / Tesseract stay installed unless you remove them yourself.
