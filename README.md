# Building Value Discovery

**Version:** 1.8.6 (Windows app)  
**What it does:** Scores how well a building’s BMS can support **AIRAH DA28** / OEH HVAC optimisation strategies. You upload energy bills, a BMS / O&M manual, and a points matrix. It returns an **Executive report** and a **Detailed gap analysis** (scores, gaps, savings).  

Scores and money are calculated in code. The local AI (Ollama) only finds quotes and drafts evidence — it never invents scores. Nothing leaves this PC on a normal local install.

---

## 1. Languages, frameworks and versions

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
| Local AI | **Ollama** | chat: `qwen3.5:4b` (or larger if GPU allows); embeddings: `bge-m3` |
| Frontend | **HTML / CSS / JavaScript** | no Node build step; served by the API |
| Installer scripts | **PowerShell** | Windows 10 / 11, 64-bit |
| Package installer | `Setup.exe` (Inno) | `dist\BuildingValueDiscovery-Setup-1.8.6.exe` |

Full pinned packages: [`backend/requirements.txt`](backend/requirements.txt).

---

## 2. What you need on another PC

| Item | Requirement |
|---|---|
| OS | Windows 10 or 11, **64-bit** |
| Disk | Several GB free (AI models ≈ **5 GB**; more with a large GPU) |
| Network | Needed for the **first** install (Python, Ollama, models, Chromium) |
| Browser | Chrome, Edge, or similar → `http://localhost:8000` |
| Admin | **Not** required for a normal install (firewall / optional OCR may ask) |

---

## 3. How to install (other systems)

### Option A — Setup.exe (recommended for other PCs)

1. Copy the project folder **or** only the installer from `dist\`.
2. Double-click **`dist\BuildingValueDiscovery-Setup-1.8.6.exe`**.
3. Follow the wizard (installs under `%LOCALAPPDATA%\BuildingValueDiscovery`).
4. Keep the PC **online** while Python, Ollama and AI models install.
5. When finished, the app starts and the browser opens.

### Option B — Install.bat (this project folder)

1. Open the project folder (`bmzs`).
2. Double-click **`Install.bat`**.
3. Wait for the steps below (first run can take several minutes).
4. Shortcuts are created; the app starts.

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

---

## 4. Steps you will see during install

The installer prints numbered steps like this:

| Step | What it does | Typical OK message |
|---|---|---|
| **1/11** Checking this computer | Windows 64-bit, disk space, internet | `OK Windows 10…`, `OK … GB free`, `OK Internet…` |
| **2/11** Checking Python 3.12 | Finds or installs Python | `OK Found …\Python312\python.exe` |
| **3/11** Checking Ollama | Finds or installs Ollama; starts server | `OK Ollama … is running on http://127.0.0.1:11434` |
| **4/11** Checking the AI models | Pulls `qwen3.5:4b` (or larger) + `bge-m3` | model names listed, or `Skipped (-SkipModels)` |
| **5/11** Setting up the application | Creates `runtime\venv`, `pip install` | `OK Python packages installed` |
| **6/11** Checking Tesseract OCR | Optional scanned-PDF OCR | `OK Found …\tesseract.exe` or a warning |
| **7/11** Checking the PDF engine | Playwright Chromium (~150 MB) | `OK Chromium for PDF reports is installed` |
| **8/11** Settings and database | Writes `runtime\bvd.env`, runs Alembic | `OK Database ready in …\data` |
| **9/11** Network access | Local-only by default | `OK Only this PC can open the application` |
| **10/11** Testing the installed application | Test start: DB, AI, OCR, PDF | `OK The application starts…` |
| **11/11** Creating shortcuts | Desktop + Start menu | shortcut paths listed |

Then:

```text
Building Value Discovery is installed (X.X min).
Starting the application...
```

Browser should open at **http://localhost:8000**.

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

### First use — generate reports

1. Open http://localhost:8000 → screen **1 Upload**.
2. Upload (sample files are in `samples\`):

   | Slot | Sample file |
   |---|---|
   | 1 Energy report | `Electricity_12M_Report_Jul2025-Jun2026.pdf` |
   | 2 BMS manual | `2006.11.16_ Johnson Controls_ Functional Description_ Piccadilly Tower (3).pdf` |
   | 3 BMS points | `BMS_Points.xlsx` |

3. Check **Site settings** (currency, energy rate, floor area).
4. Leave **Wait for the local AI…** checked if you want quoted facts (adds a few minutes).
5. Click **Generate both reports**.
6. Screen moves **2 Analyse** → then **3 Reports**.
7. Use **Preview** / **Download PDF** for Executive and Detailed gap.

Workflow on screen: **1 Upload → 2 Analyse → 3 Reports**.

---

## 6. Errors on another system (and how to fix them)

### During install

| You see | Cause | What to do |
|---|---|---|
| `Installation failed: …` | Hard failure | Read the red line; open `runtime\logs\install.log`; fix; run `Install.bat` again |
| No internet / download fails | Offline or blocked network | Connect to internet; retry; corporate proxy may block winget / ollama / python.org |
| Python installer failed | Python 3.12 did not install | Install [Python 3.12](https://www.python.org/downloads/) yourself (tick “Add to PATH”), then re-run install |
| Ollama installer failed | Ollama did not install | Install from [ollama.com](https://ollama.com), start it, re-run install |
| Could not download chat/embedding model | Network / disk | Free disk space; re-run install; or pull manually: `ollama pull qwen3.5:4b` and `ollama pull bge-m3` |
| `!! No chat model is available` | Models missing | AI features off until models install; app still runs for scores |
| `!! Tesseract is not installed` | OCR skipped | Scanned PDFs won’t be read; typed/digital PDFs still work. Install Tesseract or re-run without `-SkipOcr` |
| `!! Chromium could not be installed` | PDF engine missing | Reports still as HTML; re-run install to retry Playwright Chromium |
| Low memory warning (`!! … GB of memory is low`) | RAM &lt; 12 GB | AI will be slow; use small model `qwen3.5:4b` |
| Firewall / Public network warnings (`-AllowNetwork`) | Windows blocked port | Allow elevation; set Wi‑Fi/Ethernet to **Private** |

### During start / open

| You see | Cause | What to do |
|---|---|---|
| Page won’t open | App not started / wrong port | Run `Start.bat`; open http://localhost:8000 |
| `Connecting…` never becomes **Live** | Server or Ollama not ready | Wait 30–60 s; check `runtime\logs\start.log` and `server.log` |
| Port already in use | Something else on 8000 | `Start.bat -Port 8010` or stop the other program |
| Browser opens but blank / old UI | Cache after upgrade | Hard refresh (Ctrl+F5); use latest build |
| Server stops unexpectedly | Crash | Read end of `runtime\logs\server.log`; re-run `Start.bat` |

### During use / reports

| You see | Cause | What to do |
|---|---|---|
| **TARIFF NEEDED** | No energy rate | Enter rate in Site settings |
| Subsystem / Sensor **0 mapped** | Empty **Site object / Verified** in matrix | Fill those columns; re-upload `BMS_Points.xlsx` |
| EUI / NABERS missing | No floor area | Enter floor area (m²) |
| Location **Not stated** | Address not on manual cover / not extracted | Put street line on cover; re-upload manual |
| Scanned PDF empty | Needs OCR | Install Tesseract; re-run install with OCR |
| Write coverage 0% with points mapped | Old build | Use **1.8.6** / current Setup |
| Overall **25**, Sensor **0/82** | Stale old report after upgrade | Regenerate; open the **latest** pair; hard refresh |
| AI findings / chat unavailable | Ollama or model down | Start Ollama; `ollama list`; re-run `Install.bat` if needed |
| PDF download missing, only HTML | Chromium missing | Re-run install (PDF step); HTML still works |

### Logs (always check these on another PC)

```text
runtime\logs\install.log     ← install / repair
runtime\logs\start.log       ← Start.bat
runtime\logs\server.log      ← application server
runtime\logs\install-check.log  ← install test start (if present)
```

---

## 7. Project layout (what to share / keep)

```text
bmzs/
  Install.bat / Start.bat / Stop.bat / Uninstall.bat
  README.md
  dist/                         Setup.exe for other PCs
  samples/                      demo energy + manual + BMS points
  frontend/                     HTML / CSS / JS UI (no build)
  backend/                      Python FastAPI app
  installer/                    PowerShell install / start / stop
  database/                     schema reference
  docs/
    user-manual/                User Manual PDF + HTML
    technical/                  Technical Document PDF + HTML
    reports_latest/             example Executive + Detailed gap reports
```

**Do not zip these for a source share** (they are recreated by install): `runtime\`, `backend\.venv\`, `data\` (local DB/uploads), `backend\.env`.

---

## 8. Quick reference

```text
Install   →  dist\BuildingValueDiscovery-Setup-1.8.6.exe  OR  Install.bat
Start     →  Start.bat  →  http://localhost:8000
Upload    →  Energy + BMS manual + BMS points  (see samples\)
Settings  →  Currency, energy rate, floor area
Generate  →  Generate both reports
Output    →  Executive PDF + Detailed gap PDF
Stop      →  Stop.bat
Repair    →  Stop app → Install.bat again
```

---

## 9. User & technical manuals

| Doc | Link |
|---|---|
| User Manual (PDF) | [docs/user-manual/BuildingValueDiscovery-User-Manual-1.8.1.pdf](docs/user-manual/BuildingValueDiscovery-User-Manual-1.8.1.pdf) |
| User Manual (HTML) | [docs/user-manual/index.html](docs/user-manual/index.html) |
| Technical Document (PDF) | [docs/technical/BuildingValueDiscovery-Technical-Document-1.8.1.pdf](docs/technical/BuildingValueDiscovery-Technical-Document-1.8.1.pdf) |
| AI behaviour | [docs/AI.md](docs/AI.md) |
| API | [docs/API.md](docs/API.md) |
| Deployment | [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) |
| Integration (other apps on network) | [docs/INTEGRATION.md](docs/INTEGRATION.md) |
| Validation | [docs/VALIDATION.md](docs/VALIDATION.md) |

---

## 10. Optional: Docker / developer run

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

## 11. Uninstall

Double-click **`Uninstall.bat`**. It removes shortcuts, `runtime\` and settings, and **asks** before deleting your data and AI models. System Python / Ollama / Tesseract stay installed unless you remove them yourself.
