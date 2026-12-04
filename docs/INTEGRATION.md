# Connecting another application

How another application (for example a larger BMS platform) uses Building Value Discovery over the network: the two addresses it needs, the API key, the usual call sequence, and what can go wrong. Every endpoint is listed in [API.md](API.md), and the live version is at `/docs` on the server.

## 1. Turn on network access (on the Building Value Discovery PC)

By default the application only accepts connections from its own PC. To let other computers in, do one of these:

- In **Setup.exe**, tick **Allow other applications on the network to connect**.
- Run **`Install.bat -AllowNetwork`**.

Either way the installer:

- makes the server listen on the network (`APP_HOST=0.0.0.0` in `runtime\bvd.env`) on a fixed port (8000 by default);
- opens Windows Firewall for that port on Private and Domain networks (Windows asks for administrator permission once);
- creates a random API key;
- writes the details for the other team to `runtime\connection.txt`. Open it from the tray icon (right-click, then **Connection details**) or the Start menu.

| Option | What it does |
|---|---|
| `Install.bat -AllowNetwork -AllowFrom 192.168.1.0/24,10.0.0.5` | Only these addresses or ranges get through the firewall (default: the local subnet) |
| `Install.bat -AllowedOrigins https://bms.example.com` | Lets web pages of that application call the API from the browser (CORS) |
| `Install.bat -AllowNetwork -NewApiKey` | Replace the API key; the other application must then use the new one |
| `Install.bat -LocalOnly` | Back to this PC only: closes the firewall port and deletes `connection.txt` |

Re-running the installer without these options keeps the current mode, key and firewall scope.

If Windows shows the network as **Public** (common for Wi-Fi), the firewall keeps the port closed. Set the network to **Private** in Windows Settings > Network & internet; the installer warns when this applies.

## 2. The two addresses

`connection.txt` has the exact values. With the PC at 192.168.1.20:

| What | Address |
|---|---|
| Frontend (open in a browser, link to it, or embed it) | `http://192.168.1.20:8000/` |
| Backend API | `http://192.168.1.20:8000/api/v1` |
| Interactive API documentation | `http://192.168.1.20:8000/docs` |
| OpenAPI schema (for generating a client) | `http://192.168.1.20:8000/openapi.json` |

The frontend and the API come from the same server and port, so the frontend needs no extra configuration.

## 3. The API key

Send the key on every `/api/v1` request, in either header:

```
X-API-Key: <key>
Authorization: Bearer <key>
```

- These work without the key, so the other application can check that the server is up: `GET /api/v1/health`, `GET /api/v1/health/ready`, and `GET /api/v1/auth/me` (which returns `auth_required` and `authenticated` for the key sent).
- The frontend files, `/docs` and `/openapi.json` are not protected; they contain no building data.
- Requests from the Building Value Discovery PC itself need no key (`API_KEY_LOCAL_EXEMPT=true`).
- A missing or wrong key returns 401:

```json
{"error": {"code": "unauthorized", "message": "The API key is missing or wrong. Send it in the X-API-Key header.", "details": null, "request_id": "4f0c..."}}
```

People who open the frontend from another computer are asked for the key once. Their browser keeps it, and **Forget API key** under the API status in the sidebar removes it.

There is one key for the whole server. Anyone who has it can read and change every building. Keep it out of web pages and client-side code: call the API from the other application's backend. If browser code must call it directly, add the page's address with `-AllowedOrigins`.

## 4. Typical call sequence

The examples use `curl` with `$BASE=http://192.168.1.20:8000/api/v1` and `$KEY` set to the key.

1. **Check the server**:

   ```
   curl $BASE/health/ready
   ```

2. **Create a building.** The response has `id` and `default_project_id`; keep both.

   ```
   curl -H "X-API-Key: $KEY" -H "Content-Type: application/json" -d "{\"name\": \"Tower A\", \"basis\": \"AIRAH\"}" $BASE/buildings
   ```

3. **Send the BMS point list** (CSV, TXT, XLSX). Tags are matched to both frameworks, and a matched tag becomes Mapped, never Verified.

   ```
   curl -H "X-API-Key: $KEY" -F "file=@points.csv" "$BASE/buildings/$ID/points/import?frameworks=airah,ashrae-g36"
   ```

   Or upload a filled AIRAH matrix with `POST /buildings/$ID/matrices/airah`, or a G36 workbook with `/matrices/ashrae-g36` (field `file`).

4. **Send the utility bills** (PDF or CSV; several files at once). The `{utility}` part of the path is `electricity`, `gas` or `water`.

   ```
   curl -H "X-API-Key: $KEY" -F "files=@jan.pdf" -F "files=@feb.pdf" $BASE/buildings/$ID/bills/electricity
   ```

5. **Send the building manual** (PDF or TXT) and any other documents:

   ```
   curl -H "X-API-Key: $KEY" -F "file=@manual.pdf" $BASE/buildings/$ID/manuals
   curl -H "X-API-Key: $KEY" -F "files=@drawings.pdf" -F "kind=auto" $BASE/buildings/$ID/documents
   ```

   Documents are read in the background; poll `GET /documents/{document_id}/status`.

6. **Run the analysis** (`airah`, `ashrae-g36`, or `complete` for both). With `async=true` it returns 202 with `run_id` and `status_url`. Poll `status_url` until `status` is `succeeded` or `failed`; the order is `queued`, `running`, then the result.

   ```
   curl -H "X-API-Key: $KEY" -H "Content-Type: application/json" -d "{\"project_id\": \"$PROJECT\"}" "$BASE/buildings/$ID/analysis/airah?async=true"
   ```

7. **Read the results**:
   - `GET /analysis/{run_id}`: scores and savings.
   - `GET /analysis/{run_id}/gaps`: the gap register.
   - `GET /analysis/{run_id}/findings`: AI findings with citations (empty when the local AI is off).
   - `GET /analysis/{run_id}/snapshot`: the inputs and versions behind the run.

8. **Generate the reports.** This produces the Executive report and the Detailed gap analysis from one run. It returns 202 with both reports. Poll `GET /reports/{report_id}` until `status` is `ready` or `failed`, then download:

   ```
   curl -H "X-API-Key: $KEY" -H "Content-Type: application/json" -d "{\"framework\": \"airah\", \"formats\": [\"html\", \"pdf\"]}" "$BASE/buildings/$ID/reports/pair?async=true"
   curl -H "X-API-Key: $KEY" -o executive.pdf "$BASE/reports/$REPORT/download?format=pdf"
   ```

Polling every 2 to 5 seconds is enough. An analysis usually takes seconds. A report with a PDF can take up to about 90 seconds, longer when the AI summary is on and the model is still loading.

## 5. Errors

Every error has the same envelope, `{"error": {"code", "message", "details", "request_id"}}`. Quote `request_id` when reporting a problem: it is also in the server log (`runtime\logs\server.log`).

| HTTP | Code | Meaning |
|---|---|---|
| 401 | `unauthorized` | API key missing or wrong |
| 403 | `forbidden` | Not allowed in this installation (for example the demonstration building with `ENABLE_DEMO=false`) |
| 404 | `not_found` | No such building, run or report, or the id belongs to another building |
| 409 | `analysis_missing`, `analysis_stale`, `run_not_succeeded`, `report_not_ready`, `conflict` | Do the step before first: run (or re-run) the analysis, or wait for the report |
| 413 | `payload_too_large` | File over the upload limit (40 MB per file; `MAX_UPLOAD_MB`) |
| 415 | `unsupported_media_type` | File type not accepted for that upload |
| 422 | `validation_failed`, `document_unreadable` | Bad request body, or a file that could not be read; `details` says where |
| 503 | `ai_unavailable`, `unavailable` | The local AI or a dependency is not available; everything else keeps working |

## 6. Limits

- One shared key, no user accounts: every change is recorded as the same local actor.
- The server is plain HTTP, so on the network the key travels unencrypted. On a network you do not trust, put an HTTPS reverse proxy in front. If the proxy runs on the same PC, set `API_KEY_LOCAL_EXEMPT=false` in `runtime\bvd.env`, because every request it forwards comes from the PC itself.
- One process with a SQLite database: it is fine for a few users and integrations at a time, but it is not meant for heavy concurrent load. See [DEPLOYMENT.md](DEPLOYMENT.md) for the server (Docker, PostgreSQL) setup.
- The PC must be on and the application running (tray icon) for the other application to connect.

## 7. Troubleshooting

| Symptom | Check |
|---|---|
| Connection refused or timeout | The application is running on that PC; the network is Private, not Public; the caller's address is in the firewall scope (`-AllowFrom`); the IP in `connection.txt` is current (it is rewritten at every start) |
| 401 on every call | The header name is `X-API-Key`; the key is the current one (it changes with `-NewApiKey`) |
| Works with curl but not from a web page | The page's address is missing from CORS: re-run the installer with `-AllowedOrigins https://that-page` |
| The application started on another port | In network mode the port is fixed, and the application refuses to start when it is taken; free the port or change `APP_PORT` and re-run `Install.bat -AllowNetwork` |
