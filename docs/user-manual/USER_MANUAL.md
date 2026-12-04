# Building Value Discovery — User Manual

**Version 1.8.1** · Windows · Local AI (Ollama)

This manual shows how to **install**, **what to upload**, and **how to use** the application from first open through both reports.

![App mark](images/mark.png)

---

## Contents

1. [What this application does](#1-what-this-application-does)
2. [System requirements](#2-system-requirements)
3. [How to install](#3-how-to-install)
4. [How to start and stop](#4-how-to-start-and-stop)
5. [What you need to upload](#5-what-you-need-to-upload)
6. [Step-by-step: generate reports](#6-step-by-step-generate-reports)
7. [Understanding the reports](#7-understanding-the-reports)
8. [Optional: chat and AI findings](#8-optional-chat-and-ai-findings)
9. [Try the sample files](#9-try-the-sample-files)
10. [Troubleshooting](#10-troubleshooting)

---

## 1 · What this application does

Building Value Discovery scores how well a building’s BMS can support **AIRAH DA28** HVAC optimisation strategies.

You give it:

1. Energy bills (or annual kWh)  
2. The BMS / O&M manual  
3. A BMS points list or AIRAH matrix  

It returns:

- **Executive report** — scores, savings, layers, decisions  
- **Detailed gap analysis** — strategy-by-strategy gaps, sensors, AI safety, evidence  

Scores and money are calculated in code from your files. The local AI (Qwen via Ollama) only finds quotes and drafts evidence — it never invents scores.

Workflow on screen:

**1 Upload → 2 Analyse → 3 Reports**

---

## 2 · System requirements

| Item | Requirement |
|---|---|
| OS | Windows 10 or 11, 64-bit |
| Disk | Several GB free (AI models ≈ 5 GB; more with a large GPU) |
| Network | Needed for the **first** install (Python, Ollama, models) |
| Browser | Chrome, Edge, or similar to open `http://localhost:8000` |
| Admin | Not required for a normal install (OCR / firewall options may ask) |

Nothing you upload leaves this computer (local install).

---

## 3 · How to install

### Option A — Setup.exe (recommended for other PCs)

1. Open the `dist` folder.  
2. Double-click **`BuildingValueDiscovery-Setup-1.8.1.exe`**.  
3. Follow the wizard (installs under `%LOCALAPPDATA%\BuildingValueDiscovery`).  
4. Keep the PC online while Python, Ollama and the AI models install.  
5. When finished, the app starts and the browser opens.

Optional wizard tasks:

- Desktop shortcut  
- Tesseract OCR (scanned PDFs)  
- Demonstration building  
- Network access for other PCs (API key)

### Option B — Install.bat (this project folder)

1. Open the application folder.  
2. Double-click **`Install.bat`**.  
3. Wait for checks: Python → Ollama → models → Chromium PDF → database test.  
4. Shortcuts are created; the app starts.

Useful options:

```text
Install.bat -SkipModels
Install.bat -EnableDemo
Install.bat -AllowNetwork
```

Running `Install.bat` again **repairs / updates** and keeps your data (stop the app first if it is running).

### After install you will have

| File / shortcut | Purpose |
|---|---|
| **Start Building Value Discovery** | Start the app |
| **Stop Building Value Discovery** | Stop the app |
| `Start.bat` / `Stop.bat` | Same, from the folder |
| `Uninstall.bat` | Remove install (asks before deleting data) |

---

## 4 · How to start and stop

### Start

1. Use the desktop / Start-menu shortcut, or double-click **`Start.bat`**.  
2. Wait until the browser opens at **http://localhost:8000**.  
3. Header should show **Live** and the AI model name (for example `qwen3.5:4b`).

```text
Start.bat -Console     ← show server messages in the window
Start.bat -Port 8010   ← use another port if 8000 is busy
```

### Stop

- Tray icon → Stop, or double-click **`Stop.bat`**.

---

## 5 · What you need to upload

![What to upload](images/10-what-to-upload.png)

| # | Slot | What it is | Formats | Required? |
|---|---|---|---|---|
| **1** | **Energy report** | 12–24 months of electricity use (or annual kWh typed in Site settings) | PDF, CSV, TXT | Yes (file **or** annual kWh) |
| **2** | **BMS manual** | Building user / O&M / functional description — controls, schedules, plant | PDF, TXT, MD | Strongly recommended |
| **3** | **BMS points** | AIRAH DA28 matrix or BMS point list with **Site object** and **Verified** filled | XLSX, XLSM, CSV, TXT | Needed for real Subsystem / Sensor / Control scores |

### Why each file matters

| File | Used for |
|---|---|
| Energy report | Annual kWh, spend, load factor, savings money |
| BMS manual | Strategy “Matches / Partial / Fixed”, location, hours, BMS platform, constraints |
| BMS points / matrix | Mapped & verified points → layer scores and gaps |

### Important for the points file

If **Site object / Verified** columns are empty, reports show **0 mapped** and weak Subsystem / Sensor / Control scores. Fill those columns before upload (see sample `samples\BMS_Points.xlsx`).

### Site settings (typed or from the manual)

After you choose the BMS manual, many fields fill automatically. You can override:

- Building name  
- Annual kWh (if no energy file)  
- Currency (A$ / £ / ₹)  
- Energy rate (/kWh) — needed for money figures  
- Floor area (m²) — needed for EUI / NABERS  

---

## 6 · Step-by-step: generate reports

### Step 1 — Upload

Open http://localhost:8000. You should see **1 Upload**.

![Upload screen](images/01-home-upload.png)

1. Click **1 Energy report** → choose your bills PDF/CSV.  
2. Click **2 BMS manual** → choose the O&M / functional description PDF.  
3. Click **3 BMS points** → choose the filled AIRAH matrix / points XLSX.  
4. Check **Site settings** (name, currency, rate, floor area).  
5. Leave **Wait for the local AI…** checked if you want quoted facts from the manual (adds a few minutes).  
6. Click **Generate both reports**.

![Site settings](images/02-site-settings.png)

### Step 2 — Analyse

The screen moves to **2 Analyse**. Keep the tab open.

Typical steps:

1. Creating the building  
2. Uploading energy report  
3. Uploading BMS manual  
4. Uploading BMS points  
5. Running AIRAH analysis  
6. Writing Executive report  
7. Writing Detailed gap analysis  

![Analysing](images/04-analysing.png)

### Step 3 — Reports

When finished you see **3 Reports** with both documents.

![Reports list](images/05-reports-list.png)

For each report:

- **Preview** — open in the browser  
- **Download PDF** — for sharing / printing  
- **Download HTML** — offline copy  

Use **Start again** to clear and run another building.

---

## 7 · Understanding the reports

### Executive report

High-level decision view: overall score, savings, energy KPIs, BMS & optimisation indicators, location from the manual.

![Executive report](images/06-executive-report.png)

Check especially:

| Item | Meaning |
|---|---|
| Location | From BMS manual cover (not “Not stated” when address is in the PDF) |
| Overall score | Average of Design / System / Subsystem / Sensor / Control |
| Energy & tariff | Annual use, reducible %, missing area / demand / PF notes |
| BMS & optimisation | Mapped / verified / write coverage / AI safety |
| Footer | Report ID, analysis run, fingerprint, project, generated time |

![Executive footer](images/07-executive-footer.png)

### Detailed gap analysis

Layer-by-layer gaps: strategy logic, subsystems, sensors, AI safety, write points, evidence quotes.

![Detailed gap report](images/08-detailed-gap-report.png)

![Gap detail section](images/09-gap-detail-section.png)

Examples of correct reading:

- **OSS Partial · start only — no optimum stop** — manual has optimum start, not stop  
- **AI-EN / AI-HB Not mapped** — needed before supervisory AI writes  
- **Write coverage** — weighted share of write points mapped (not wrongly 0% when Direction was blank)

---

## 8 · Optional: chat and AI findings

On the reports screen you can:

- **Ask about this building** — questions answered from your uploads with citations  
- **Update both reports with the AI findings** — when enrichment finishes  

AI findings are labelled unverified until a person confirms them. They do not change calculated scores.

---

## 9 · Try the sample files

In the `samples` folder (also packaged with the installer):

| Sample | Use as |
|---|---|
| `Electricity_12M_Report_Jul2025-Jun2026.pdf` | Energy report |
| `2006.11.16_ Johnson Controls_ Functional Description_ Piccadilly Tower (3).pdf` | BMS manual |
| `BMS_Points.xlsx` | BMS points / matrix |

Upload those three, set currency/rate if needed, then **Generate both reports**.

---

## 10 · Troubleshooting

| You see | Cause | What to do |
|---|---|---|
| Page won’t open | App not started / wrong port | Run `Start.bat`; try http://localhost:8000 |
| Connecting… never becomes Live | Server or Ollama not ready | Wait; check `runtime\logs\server.log` and `start.log` |
| **TARIFF NEEDED** | No energy rate | Enter rate in Site settings |
| Subsystem / Sensor **0 mapped** | Empty Site object / Verified in matrix | Fill matrix and re-upload |
| EUI / NABERS missing | No floor area | Enter floor area (m²) |
| Location Not stated | Address not on manual cover / not extracted | Confirm cover has street line; re-upload manual |
| document extraction still running | Facts pass still running | Wait; only facts (not optional equipment) block this |
| Write coverage 0% with points mapped | Old build | Use **1.8.1+** (Direction restored from catalogue) |
| Executive report shows overall **25**, Sensor **0/82** | Stale **v1** after upgrade | Use **1.8.1+**, hard-refresh, open the **latest** pair (older versions are removed on regenerate) |
| Scanned PDF empty | Needs OCR | Install with OCR task / Tesseract |
| Install fails on AI models | Network / disk | Re-run `Install.bat`; use `-SkipModels` only if you already have models |

Logs:

- `runtime\logs\install.log`  
- `runtime\logs\start.log`  
- `runtime\logs\server.log`  

---

## Quick reference

```text
Install   →  BuildingValueDiscovery-Setup-1.8.1.exe  or  Install.bat
Start     →  Start.bat  →  http://localhost:8000
Upload    →  Energy + BMS manual + BMS points
Settings  →  Currency, rate, floor area
Generate  →  Generate both reports
Output    →  Executive PDF + Detailed gap PDF
Stop      →  Stop.bat
```

---

*Building Value Discovery v1.8.1 — User Manual*  
*Screenshots captured from the local app and sample Piccadilly Tower reports.*

