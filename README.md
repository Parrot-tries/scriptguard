# SCRIPTGUARD

[![CI](https://github.com/Parrot-tries/scriptguard/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/Parrot-tries/scriptguard/actions/workflows/ci.yml)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776ab)](https://www.python.org)
[![Node.js 22+](https://img.shields.io/badge/Node.js-22%2B-339933)](https://nodejs.org)
[![Next.js 15](https://img.shields.io/badge/Next.js-15-black)](https://nextjs.org)
[![Rust landing page](https://img.shields.io/badge/Rust-Axum-b7410e)](landing/Cargo.toml)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

**Multilingual document integrity and publishing QA. Every character matters.**

SCRIPTGUARD is a local-first verification tool for documents that must survive export. It compares the text you authored against the text a reader can actually extract from the exported PDF, then inspects the Unicode, the Devanagari shaping, the embedded fonts, and the rendered page. Every result is deterministic and every finding points at evidence.

This is an MVP, not a promise of universal document correctness. It does not use OCR, does not generate PDFs, and does not claim semantic equivalence. Checks that cannot run are reported as `NOT TESTED`, never guessed.

**Status:** MVP, CI green. The workflow runs the pytest suite, the web typecheck/build and Playwright suite, and the Rust landing page tests and release build on every push. Exact dates, counts and limits are recorded under [Testing](#testing).

**Portfolio case study:** <https://parrot-tries.github.io/#project-scriptguard>

[Installation](#installation) · [Running it](#running-it) · [CLI](#cli) · [Configuration](#configuration) · [Testing](#testing) · [Landing page](#rust-landing-page) · [Docs](#documentation)

![SCRIPTGUARD landing page](docs/screenshots/landing.png)

## Contents

- [At a glance](#at-a-glance) · [The problem](#the-problem) · [What it checks](#what-it-checks) · [Scope](#scope) · [Screenshots](#screenshots) · [Rust landing page](#rust-landing-page) · [Architecture summary](#architecture-summary)
- [Technology stack](#technology-stack) · [Installation](#installation) · [Configuration](#configuration) · [Running it](#running-it) · [Input pairing](#input-pairing) · [Testing](#testing) · [Limitations](#limitations)
- [Roadmap](#roadmap) · [Documentation](#documentation) · [Contributing and security](#contributing-and-security) · [License](#license)

## At a glance

| | |
| --- | --- |
| What it is | Local-first document integrity and publishing QA for exported PDFs and their source files |
| Checks | Nine: extraction, Unicode, Devanagari shaping, PDF structure, PDF fonts, PDF text, comparison, rendering and optional visual regression |
| Stack | Python 3.11+ (FastAPI, PyMuPDF, uharfbuzz, fontTools), Next.js 15 / React 19 dashboard, Rust + Axum landing page |
| Storage | Local SQLite database plus per-analysis job directories |
| Verification | 270 pytest tests, 12 Playwright tests, 13 Rust tests; CI runs all three suites |
| Limits | No OCR, no PDF generation, no semantic comparison, no model verdicts |
| License | MIT; bundled Noto fonts under SIL Open Font License 1.1 |

## The problem

A document can look correct and still be wrong:

- A PDF text layer drops a vowel sign, so copy-and-paste returns different words.
- A font lacks a conjunct glyph, and the renderer silently substitutes `.notdef`.
- A normalization step rewrites composed characters, breaking exact search or indexing.
- A PDF embeds a Latin-only subset and loses Devanagari coverage.
- The exported page no longer matches the approved reference image.

Word processors and PDF viewers show the rendered page. They rarely show the codepoints, cmap coverage, or text-layer diffs. SCRIPTGUARD does.

## What it checks

| Check | What the evidence covers |
| --- | --- |
| `extraction` | Which extractor ran, encoding, and whether OCR would be required |
| `unicode` | NFC/NFD stability, replacement characters, bidi controls, invisibles, combining marks, script distribution |
| `shaping` | HarfBuzz cluster shaping with bundled Devanagari-capable fonts: conjuncts, matras, viramas, ZWJ/ZWNJ, missing glyphs |
| `pdf_structure` | Page count, geometry, encryption, metadata, text-layer presence |
| `pdf_fonts` | Embedded font programs, cmap coverage, embedding flags, codepoints each font was asked to draw |
| `pdf_text` | Whether the text layer is readable and internally consistent |
| `comparison` | Exact codepoint and grapheme diffs between the authored source and the PDF text layer |
| `rendering` | Page rasterization at a controlled DPI, with clipping/overlap observations |
| `visual_regression` | Optional changed-pixel comparison against a supplied reference page image |

Overall status precedence: `FAIL` > `WARNING` > required `NOT_TESTED` > `PASS`. An optional visual warning raises the report to `WARNING` but does not make it incomplete.

## Scope

What SCRIPTGUARD deliberately will not do:

- **No OCR.** Image-only PDFs are detected, marked as needing OCR, and left unread.
- **No PDF generation.** The exported PDF must be supplied. LibreOffice is not invoked.
- **No semantic comparison.** Diffing is exact at codepoint and grapheme level.
- **No AI verdicts.** No model decides whether a document is "probably fine."
- **No invented benchmarks.** The repository contains no synthetic performance claims.

## Screenshots

| Clean pair | Altered PDF |
| --- | --- |
| ![Clean report](docs/screenshots/report-clean.png) | ![Altered report](docs/screenshots/report-altered.png) |

## Rust landing page

The portfolio landing page is a standalone **Rust + Axum** server in `landing/`. A single release binary embeds the HTML, CSS, JavaScript, favicon, report screenshots, and the measured timing dataset (`landing/web/timings.json`) at compile time — no filesystem reads per request and no remote fonts or scripts.

```powershell
cargo run --release --manifest-path landing/Cargo.toml
# http://127.0.0.1:3300 · /healthz · /api/timings
```

Set `SCRIPTGUARD_LANDING_ADDR` (default `127.0.0.1:3300`) or a PaaS `PORT` (binds `0.0.0.0:$PORT`) to override the bind address. Responses carry a strict Content-Security-Policy (`default-src 'self'`), `nosniff`, `DENY` framing, `no-referrer`, same-origin opener and resource policies, `x-permitted-cross-domain-policies: none`, and a restrictive permissions policy. The page uses no inline scripts or styles and loads nothing from third-party origins.

The timings on the page are real measurements of the checked-in fixtures, not estimates:

```powershell
.\.venv\Scripts\python.exe scripts/measure_timings.py --runs 7 --warmups 2
```

Each scenario is measured twice — end-to-end CLI wall clock (`python -m scriptguard_cli inspect ... --format summary` in a fresh subprocess) and in-process `run_pipeline()` with per-stage checkpoints — after discarding two warm-up cycles. Every run's exit code and status is verified against `fixtures/expected/manifest.json`; the script rewrites `landing/web/timings.json` (schema `scriptguard.timings.v1`). The landing page shows medians, p95, raw runs, stage breakdowns, machine specs, and the measurement protocol, and the Rust server validates the dataset at startup and in its integration tests.

## Architecture summary

```
Next.js web (3200)  ──/api/* rewrite──▶  FastAPI (127.0.0.1:8901)
                                              │
                                              ├── SQLite (analyses, settings, migrations)
                                              ├── data/jobs/<id>/ (inputs, texts, pages, reports)
                                              └── JobWorker threads
                                                    ├── scriptguard_document (ingestion, pipeline, comparison)
                                                    ├── scriptguard_unicode (Unicode + HarfBuzz shaping)
                                                    └── scriptguard_rendering (MuPDF rasterization, visual diff)
```

The API validates role combinations and file signatures before anything is queued. A background worker runs the pipeline, writes a schema-versioned report, and removes raw inputs when the run ends. The web app is a client of the same public HTTP API. Full details are in [ARCHITECTURE.md](ARCHITECTURE.md).

## Technology stack

- **Python 3.11+** (developed and tested on 3.12)
- FastAPI, Pydantic 2, uvicorn, python-multipart
- PyMuPDF (MuPDF), fontTools, uharfbuzz, Pillow, python-docx, BeautifulSoup, regex
- SQLite via the Python standard library
- **Node.js 22+**, Next.js 15.5, React 19, TypeScript 5.9, Tailwind CSS 3.4
- pytest and Playwright for verification

## Installation

Requires Python 3.11+ and Node.js 22+. Run from the repository root:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"

npm install
npm run build
```

On macOS/Linux, activate with `source .venv/bin/activate`.

The Noto fonts used by the fixtures and shaping checks are checked in under `fixtures/fonts/`. No system font installation is required.

## Configuration

Configuration is read from the environment, then overridden by the saved settings row in SQLite. The UI and `PUT /api/settings` edit that row.

| Variable | Default | Purpose |
| --- | --- | --- |
| `SCRIPTGUARD_DATA_DIR` | `./data` | SQLite database and per-analysis job directories |
| `SCRIPTGUARD_HOST` | `127.0.0.1` | API bind address |
| `SCRIPTGUARD_PORT` | `8901` | API port |
| `SCRIPTGUARD_WORKERS` | `1` | Background worker threads (1–4) |
| `SCRIPTGUARD_FONT_DIR` | discovered | Directory with `NotoSansDevanagari-Regular.ttf` and `NotoSans-Regular.ttf` |
| `SCRIPTGUARD_MAX_UPLOAD_MB` | `20` | Per-file upload ceiling (1–100) |
| `SCRIPTGUARD_RENDER_DPI` | `96` | Page rasterization DPI (48–200) |
| `SCRIPTGUARD_TIMEOUT_SECONDS` | `120` | Per-analysis wall-clock budget (5–600) |
| `SCRIPTGUARD_MAX_PREVIEW_PAGES` | `10` | Rendered page cap (1–50) |
| `SCRIPTGUARD_REFERENCE_THRESHOLD` | `0.02` | Reference diff ratio that raises a warning (0–1) |
| `SCRIPTGUARD_LOG_LEVEL` | `info` | uvicorn log level |
| `SCRIPTGUARD_API_URL` | `http://127.0.0.1:8901` | Web rewrite target (build/start time) |

See [.env.example](.env.example) and [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Running it

Two processes:

```powershell
# terminal 1 — API and worker
.\.venv\Scripts\scriptguard-api.exe

# terminal 2 — production web build
npm run start:web
```

Open <http://127.0.0.1:3200>. Interactive API docs live at <http://127.0.0.1:8901/api/docs>.

### CLI

The CLI runs the same pipeline without the server:

```powershell
scriptguard inspect source.txt --rendered-pdf exported.pdf --out artifacts --format json
scriptguard compare authored.txt extracted.txt --normalization-aware
scriptguard fonts exported.pdf
scriptguard report source.txt -o summary.txt
scriptguard inspect source.txt --rendered-pdf exported.pdf --format json --progress-events -o report.json
```

Run the checked-in fixture pair to see a complete report (clean Nepali source text against a PDF embedding Noto Sans Devanagari and Noto Sans):

```powershell
.\.venv\Scripts\scriptguard.exe inspect fixtures/text/nepali_clean.txt --rendered-pdf fixtures/pdf/clean_noto.pdf --font-dir fixtures/fonts --format summary
```

That exits `0` with eight checks passing (`extraction`, `unicode`, `shaping`, `pdf_structure`, `pdf_fonts`, `pdf_text`, `comparison`, `rendering`) and `visual_regression` marked `NOT_TESTED` because no reference image was supplied. Swap in `fixtures/pdf/nepali_altered.pdf` to see `comparison` fail with an `extracted-text-mismatch` finding and exit code `1`. Every fixture and its intentional damage is documented in [`fixtures/README.md`](fixtures/README.md).

Exit codes: `0` PASS, `1` FAIL, `2` WARNING, `3` NOT TESTED, `64` usage, `65` input/data, `70` internal. Full reference: [docs/CLI.md](docs/CLI.md).

### Input pairing

- TXT, DOCX, HTML primary → optional `rendered_pdf`, optional `reference_image`.
- PDF primary → optional `reference_document` (TXT/DOCX/HTML), optional `reference_image`.
- A reference image always requires a PDF to render. A second PDF is never accepted as a source.

Invalid combinations are rejected before a job directory is created.

## Testing

```powershell
$env:PYTHONUTF8 = "1"
.\.venv\Scripts\python.exe -m pytest -q

npm run typecheck
npm run build

npx playwright install chromium              # once; or set PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH
npm run test:e2e

cargo test --manifest-path landing/Cargo.toml
cargo build --release --manifest-path landing/Cargo.toml
```

Verified on 2026-12-16 (engine + workspace):

- `pytest`: **270 passed** (unit, API, database/worker, CLI, fixture pipeline), 1 third-party deprecation warning.
- `next build`: **success** (8 routes).
- Playwright: **12 passed**, covering upload validation, clean/altered/OCR pairings, PDF-primary, reference comparison, report tabs, downloads, history, settings, delete, and error states.

Verified on 2026-12-17 (Rust landing page):

- `cargo test --manifest-path landing/Cargo.toml`: **13 passed** (3 unit tests for address resolution + 10 HTTP integration tests for the embedded page, dataset validation, routes, content types, and security headers).
- `cargo build --release --manifest-path landing/Cargo.toml`: **success** (single stripped release binary, ~1.5 MB).
- Live server browser audit at 1440, 1024, 768, 390, and 360 px widths: 0 console errors, 0 page errors, 0 failed requests, no horizontal page overflow, anchor targets land flush below the sticky header, scenario tabs/charts/copy buttons work, and both report screenshots load.
- `landing/web/timings.json` (`scriptguard.timings.v1`, generated `2026-12-17T02:50:25Z`): 8 scenarios × 7 measured runs after 2 discarded warm-ups; median CLI wall clock 2.78 s, median in-process pipeline 121 ms. Raw runs and per-stage checkpoints are preserved, including outliers.

## Limitations

- Single-user local deployment. There is no authentication or tenant isolation; do not expose it publicly without an authenticated reverse proxy.
- No OCR. Scanned PDFs remain `NOT TESTED` for extraction-dependent checks.
- No PDF synthesis. Word processors and LibreOffice are not invoked.
- Visual comparison covers the first page only, at the configured DPI.
- Shaping shapes clusters independently; it is not a paragraph layout engine.
- Stored reports cap large collections (for example, 80 unique shaped clusters and a bounded diff list) while keeping totals complete.
- Font coverage is evaluated through cmap/shaping evidence, not through a full print-production preflight.

## Roadmap

See [ROADMAP.md](ROADMAP.md). Near-term work: optional OCR adapter, full-document visual diffs, script-specific shaping fixtures beyond Devanagari, and a documented reverse-proxy deployment profile.

## Documentation

- [ARCHITECTURE.md](ARCHITECTURE.md) — engine, API, worker, data model, security boundaries
- [docs/API.md](docs/API.md) — endpoints, payloads, status codes
- [docs/CLI.md](docs/CLI.md) — commands, flags, exit codes
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) — install, run, environment, reverse proxy
- [fixtures/README.md](fixtures/README.md) — test documents, expected results, intentional damage
- [ROADMAP.md](ROADMAP.md) — near-term work and release criteria
- [CONTRIBUTING.md](CONTRIBUTING.md) · [SECURITY.md](SECURITY.md) · [CHANGELOG.md](CHANGELOG.md)

## Contributing and security

Read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request. Report vulnerabilities through the process in [SECURITY.md](SECURITY.md). Do not include confidential documents in issues.

## License

MIT. Bundled Noto fonts are licensed under the SIL Open Font License 1.1; see [fixtures/fonts/OFL.txt](fixtures/fonts/OFL.txt) and [fixtures/fonts/NOTICE.txt](fixtures/fonts/NOTICE.txt).
