# SCRIPTGUARD deployment notes
#
# This is the local-first default profile: API and worker on 127.0.0.1,
# Next.js server on 127.0.0.1:3200, SQLite and job artifacts under data/.
# It is single-user by design. There is no authentication in this build.

## Requirements

- Python 3.11+ (3.12 tested)
- Node.js 22+ and npm
- Writable data directory (default `./data`)
- The bundled fonts under `fixtures/fonts/`, or a system font directory that contains
  `NotoSansDevanagari-Regular.ttf` and `NotoSans-Regular.ttf`

No LibreOffice, no OCR engine, no external database, and no network access are required at runtime.

## Install

```powershell
cd projects/scriptguard
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.lock
pip install -e . --no-deps
npm ci
npm run build
```

`pip install -e ".[dev]"` is the development equivalent and adds pytest, httpx, and reportlab.

## Run

```powershell
# Terminal 1 — API + background worker
$env:SCRIPTGUARD_DATA_DIR = ".\data"
$env:SCRIPTGUARD_FONT_DIR = ".\fixtures\fonts"
.\.venv\Scripts\scriptguard-api.exe

# Terminal 2 — production web server
$env:SCRIPTGUARD_API_URL = "http://127.0.0.1:8901"
npm run start:web
```

Open <http://127.0.0.1:3200>. Health check: `Invoke-RestMethod http://127.0.0.1:8901/api/health`.

The API refuses to bind anywhere but the configured host. Setting `SCRIPTGUARD_HOST=0.0.0.0` is possible but is not a supported profile without the reverse proxy below.

## Data layout

```
data/
  scriptguard.sqlite3     # analyses, settings, migrations
  jobs/<analysis_id>/
    inputs/               # deleted when processing finishes
    texts.json            # extracted text, bounded
    pages/                # page-NNN.png, diff-page-NNN.png
```

Back up by stopping the API and copying `data/` in full; the database and job artifacts must stay consistent. Deleting an analysis through the UI/API removes both the row and its directory. There is no automatic retention or size quota — monitor disk usage for heavy use.

## Environment reference

| Variable | Default | Notes |
| --- | --- | --- |
| `SCRIPTGUARD_DATA_DIR` | `./data` | Resolved to an absolute path at startup |
| `SCRIPTGUARD_HOST` | `127.0.0.1` | Keep loopback unless proxied |
| `SCRIPTGUARD_PORT` | `8901` | |
| `SCRIPTGUARD_WORKERS` | `1` | 1–4 background threads |
| `SCRIPTGUARD_FONT_DIR` | discovered | Must contain both Noto fonts |
| `SCRIPTGUARD_MAX_UPLOAD_MB` | `20` | 1–100, overridable in the UI |
| `SCRIPTGUARD_RENDER_DPI` | `96` | 48–200 |
| `SCRIPTGUARD_TIMEOUT_SECONDS` | `120` | 5–600 |
| `SCRIPTGUARD_MAX_PREVIEW_PAGES` | `10` | 1–50 |
| `SCRIPTGUARD_REFERENCE_THRESHOLD` | `0.02` | 0–1 changed-pixel ratio |
| `SCRIPTGUARD_LOG_LEVEL` | `info` | uvicorn level |
| `SCRIPTGUARD_API_URL` | `http://127.0.0.1:8901` | Next.js rewrite target, read at build and start |

Settings saved through the UI/API override the environment defaults for new analyses.

## Reverse proxy profile (optional, for a trusted team network)

The service has no authentication, CSRF token, or tenant isolation. If more than one person must reach it, put an authenticating reverse proxy in front and keep the API on loopback.

Caddy example (TLS and basic auth handled by the proxy):

```caddyfile
scriptguard.internal.example {
  basic_auth {
    editor $2a$14$REPLACE_WITH_A_REAL_HASH
  }
  reverse_proxy 127.0.0.1:3200
}
```

The proxy must forward to the Next.js server (3200), not directly to 8901, so the `/api` rewrite and security headers stay in play. Add rate limiting at the proxy. Do not put the API behind a path prefix without changing `next.config.mjs`; the rewrite assumes `/api/*`.

If you expose the service this way:

- terminate TLS at the proxy;
- keep `SCRIPTGUARD_HOST=127.0.0.1`;
- restrict the origin to trusted users;
- monitor disk usage and job count;
- treat all uploaded documents as confidential and keep backups encrypted.

## Hardening checklist

- [ ] Loopback binding or authenticated reverse proxy in place
- [ ] `data/` on an encrypted volume if documents are sensitive
- [ ] Disk quota or external monitoring for `data/`
- [ ] Dependency updates reviewed (`pip list --outdated`, `npm audit`)
- [ ] Backups tested by restoring into a clean directory
- [ ] Logs checked to confirm document text is not present
- [ ] API docs (`/api/docs`) disabled or proxy-restricted if not needed

## Operations

- **Cancel**: `POST /api/analyses/{id}/cancel`; the worker checks cancellation between stages and removes partial artifacts.
- **Recovery**: on startup, rows left in `running` are reset to `queued` and picked up again; cancel-requested rows are finalized as cancelled.
- **Timeouts**: each analysis has a wall-clock budget; exceeding it records a terminal timeout error.
- **Logs**: uvicorn access logs plus worker stage messages. Document content is not logged.
- **Upgrades**: stop both processes, update the checkout, reinstall Python and Node dependencies, rebuild the web app, restart. Migrations run on API startup.

## Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| `/api/health` returns `degraded` | Data directory not writable or database locked | Check permissions; ensure only one API process owns `data/` |
| Upload returns 413 | File exceeds `max_upload_mb` | Raise the limit in Settings (max 100) or split the document |
| Upload returns 415 | Extension or magic bytes rejected | Supply TXT/DOCX/HTML/PDF; reference images must be PNG/JPEG |
| Analysis stays `queued` | Worker not started or crashed | Restart `scriptguard-api`; check `/api/health` `worker_alive` |
| `NOT TESTED` on OCR-only PDF | No text layer present; OCR is not implemented | Expected behavior in 0.1.0 |
| Web page cannot reach API | `SCRIPTGUARD_API_URL` wrong at build/start | Rebuild with the correct URL and restart `npm run start:web` |
| Playwright cannot launch Chromium | Browser not installed / custom path missing | `npx playwright install chromium` or set `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` |
