# Deployment

How to run Building Value Discovery on another machine: Windows installer (recommended) or Docker Compose.

---

## 1. Windows app (recommended)

### Requirements

- Windows 10 / 11, 64-bit  
- Several GB free disk (AI models ≈ 5 GB with `qwen3.5:4b`)  
- Internet for the **first** install (Python, Ollama, models, Chromium)

### Install

1. Use **`dist\BuildingValueDiscovery-Setup-1.8.6.exe`** (from a release / build), **or** clone this repo and run **`Install.bat`**.  
2. Keep the PC online until install finishes.  
3. Browser opens at **http://localhost:8000**.

### Daily use

```bat
Start.bat                 → http://localhost:8000
Start.bat -Console        → show server logs
Start.bat -Port 8010      → alternate port
Stop.bat                  → stop
```

Local-only by default (`127.0.0.1`). For LAN access:

```bat
Install.bat -AllowNetwork
```

That creates an API key, writes `runtime\connection.txt`, and adds a Private/Domain firewall rule for the local subnet. Prefer HTTPS (reverse proxy) if you expose beyond a trusted LAN.

### Demo data

Pass **`-EnableDemo`** only when you want the labelled demonstration / sample reports seeded. Default installs do **not** seed client sample buildings.

### Logs

```text
runtime\logs\install.log
runtime\logs\start.log
runtime\logs\server.log
```

More detail: [README.md](../README.md), [AI.md](AI.md), [INTEGRATION.md](INTEGRATION.md).

---

## 2. Docker Compose

### Prerequisites

- Docker Engine + Compose plugin  
- Copy env template and set secrets:

```bash
cp .env.example .env
```

**Required in `.env`:**

| Variable | Notes |
|---|---|
| `POSTGRES_PASSWORD` | Not a `change-me-*` placeholder in production |
| `MINIO_ROOT_PASSWORD` | Same |
| `API_KEY` | **Required** (min 16 characters). All API calls need `X-API-Key` |

Optional: `OLLAMA_*`, `AI_PROVIDER` / `GROQ_API_KEY`, `CORS_ORIGINS`, `TRUSTED_HOSTS`.

### Start

```bash
docker compose up -d --build
# optional bundled Ollama:
docker compose --profile ollama up -d --build
# then set OLLAMA_BASE_URL=http://ollama:11434 in .env
```

| What | URL |
|---|---|
| UI (nginx) | http://localhost:8080 |
| API (loopback only) | http://127.0.0.1:8000 — send `X-API-Key` |
| Swagger | http://127.0.0.1:8000/docs |
| MinIO console | http://127.0.0.1:9001 |

The backend port is bound to **127.0.0.1** only. Use nginx for the UI. `API_KEY_LOCAL_EXEMPT` defaults to **false** in Compose so forwarded headers cannot bypass the key.

### Notes

- Live SSE progress is best-effort across Celery workers (in-memory bus). Report completion still works via polling in the UI.  
- Volumes: `pgdata`, `redisdata`, `miniodata` (and `ollamadata` with the ollama profile). Back them up before upgrades.  
- Pin image digests in production instead of `:latest` for MinIO/Ollama when you harden further.

### Stop

```bash
docker compose down
# add -v only if you intend to delete database and object storage volumes
```

---

## 3. Developer single-process (no installer)

See [README.md](../README.md) §12. Typical:

```powershell
cd backend
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements-dev.txt
python -m playwright install chromium
# set SQLITE + FRONTEND_DIR + CELERY_EAGER=true …
alembic upgrade head
uvicorn app.main:app --port 8000
```

---

## 4. Security checklist

| Check | Windows install | Docker |
|---|---|---|
| Bind | `127.0.0.1` unless `-AllowNetwork` | API on `127.0.0.1:8000` |
| API key | Generated when network mode on | **Required** via `API_KEY` |
| Host allow-list | `TRUSTED_HOSTS` | Set in compose |
| Origin check | State-changing `/api` with Origin header | Same |
| AI data | Local Ollama by default | Same; Groq only if configured |

Nothing uploaded needs to leave the PC on a normal local install. If `AI_PROVIDER=groq`, document excerpts are sent to Groq — treat that as cloud mode.
