# SCRIPTGUARD Architecture

## Goals

1. Verify the authored text against the text a reader can extract from the exported PDF.
2. Expose the evidence behind every verdict: codepoints, clusters, font tables, page geometry, pixels.
3. Never claim coverage it does not have. Optional or unavailable checks report `NOT TESTED`.
4. Keep document processing local and deterministic.

Non-goals: OCR, PDF generation, semantic/paraphrase equivalence, AI judgement, multi-tenant hosting.

## System view

```
┌──────────────────────────────┐        ┌──────────────────────────────────────┐
│ Next.js web (port 3200)      │        │ FastAPI (127.0.0.1:8901)             │
│  landing / upload / history  │ /api/* │  routes, validation, error envelope  │
│  report tabs / settings      │───────▶│  SQLite store + JobWorker threads    │
└──────────────────────────────┘ rewrite└───────────────┬──────────────────────┘
                                                        │
                          ┌─────────────────────────────┼─────────────────────────────┐
                          │                             │                             │
                 scriptguard_document          scriptguard_unicode          scriptguard_rendering
                 ingestion, pipeline,          Unicode analysis,            MuPDF rasterization,
                 comparison, reporting         HarfBuzz shaping             visual diff, fonts
                          │                             │                             │
                          └─────────────────────────────┴─────────────────────────────┘
                                                        │
                                                data/ (SQLite + jobs)
```

The CLI imports the same document/unicode/rendering packages directly. It does not call the HTTP API, so it works without a running server.

## Packages and responsibilities

### `packages/core/scriptguard_core`

- `models.py`: Pydantic models for inputs, settings, checks, findings, Unicode/shaping/PDF/rendering reports, and the top-level `Report`.
- `config.py`: bounded `Settings`, environment overrides, extension map, font discovery.
- `errors.py`: typed domain errors (`ValidationError`, `ExtractionError`, `UnsupportedFormatError`, `FileTooLargeError`, `NotFoundError`, `ConflictError`).
- `utils.py`: hashing, timestamps, IDs, atomic writes.

### `packages/unicode/scriptguard_unicode`

- Unicode analysis: NFC/NFD/NFKC stability, replacement characters, bidi controls, invisible format characters, combining marks, script runs, Devanagari inventory (consonants, matras, virama, nukta, anusvara, danda, ZWJ/ZWNJ, conjunct/reordered clusters, orphan signs).
- HarfBuzz shaping: each unique grapheme cluster is shaped with a real font; missing glyphs and glyph counts are recorded.
- Bounded output: occurrence lists and cluster tables are capped, with truncation flags; totals stay complete.

### `packages/document/scriptguard_document`

- Ingestion: strict UTF-8 TXT (BOM-aware UTF-8/16/32), DOCX paragraphs/tables, HTML text with external resources ignored, PDF text layer via PyMuPDF.
- `pipeline.py`: role validation, preflight checks, check execution, report assembly, recommended actions.
- Comparison: exact codepoint diff plus grapheme diff; classifies normalization-only, line-ending-only, and whitespace/reflow-only changes separately from integrity changes.
- Report rendering: JSON, standalone HTML, plain-text summary.

### `packages/rendering/scriptguard_rendering`

- PDF page rasterization with MuPDF at the configured DPI.
- Reference image validation and first-page visual diff with a changed-pixel ratio and diff overlay.
- Font inspection: embedded program parsing with fontTools, cmap coverage, embedding flags, per-page usage, and codepoints each font was asked to draw.

### `apps/api/scriptguard_api`

- `app.py`: FastAPI application factory, routes, structured error handlers, request validation, cache headers.
- `db.py`: SQLite schema and migrations (`schema_migrations`), analyses/settings tables, state transitions, list/pagination, cancellation state, recovery.
- `jobs.py`: job directory layout, fixed role filenames, atomic writes, traversal guards, `JobWorker` threads, cancellation checkpoints, timeout enforcement, cleanup.
- `config.py`: API host/port/data/workers/log configuration.

### `apps/cli/scriptguard_cli`

Argparse front end for `inspect`, `report`, `compare`, `fonts`, and `version`. Exit codes are stable and documented. It uses the same pipeline and report models as the API.

### `apps/web`

Next.js App Router client. Server components render static pages; interactive surfaces are client components. `/api/:path*` is rewritten to the FastAPI base URL, so the browser uses one origin and no CORS configuration is required. Security headers are set in `next.config.mjs`.

## Processing flow

1. **Upload** (`POST /api/analyses`, multipart): fields `document`, `rendered_pdf`, `reference_document`, `reference_image`.
2. **Preflight**: role compatibility, extension allowlist, size ceiling, magic bytes, image decodability, PDF parseability where required. Nothing is queued if this fails.
3. **Persist inputs**: fixed internal names (`primary.bin`, `rendered_pdf.bin`, `reference_document.bin`, `reference_image.bin`) in `data/jobs/<analysis_id>/inputs/`; metadata and SHA-256 are stored in SQLite.
4. **Queue**: row is `queued`, worker is notified. `202` with `Location: /api/analyses/<id>`.
5. **Worker** claims `queued` + `cancel_requested=0`, sets `running`, and runs stages:
   `validate → ingest primary → ingest companions → extraction → unicode → shaping → pdf structure/fonts/text → comparison → rendering → visual regression (optional) → finalize`.
6. **Checkpoints**: after each stage the worker refreshes progress and checks cancellation/timeout. A cancelled or timed-out run removes its job directory and records a terminal state.
7. **Report**: a `Report` object is serialized with the schema version, engine version, input fingerprints, settings, checks, findings, and artifact references. Raw inputs are deleted; extracted texts and rendered pages remain for the UI/downloads.
8. **Delete**: removes the DB row and the entire job directory. Page requests re-validate the filename and containment before serving.

## Check semantics

Required checks: `extraction`, `unicode`, `shaping`, `pdf_structure`, `pdf_fonts`, `pdf_text`, `comparison` (when a pair is supplied), `rendering` (when a PDF is present). `visual_regression` is optional.

- `PASS`: the check ran and produced no integrity problem.
- `WARNING`: the check ran and found a review-worthy difference.
- `FAIL`: the check ran and found a concrete integrity break (for example, deleted codepoints).
- `NOT_TESTED`: the check could not run because required inputs or capabilities are absent. Included in `unsupported_checks`/findings with a reason.

Overall status is the maximum of check statuses under `FAIL > WARNING > required NOT_TESTED > PASS`. `complete` is false when a required check is `NOT_TESTED`; an optional visual `WARNING` does not clear `complete`.

## API design

- JSON envelope for errors: `{"error": {"code", "message", "details"}}`.
- Status codes: `202` accepted, `400` validation, `404` not found, `409` conflict, `413` too large, `415` unsupported format, `422` extraction/request validation, `503` unhealthy.
- `GET /api/analyses` paginates with `limit`/`offset` and optional `status`.
- `GET /api/analyses/{id}` returns state, inputs, settings, report, extracted texts, preview links, and errors.
- Report downloads: `GET .../report?format=json|html|summary&download=true`.
- Page artifacts: `GET .../pages/{filename}` where the filename must match `page-\d{3}.png` or `diff-page-\d{3}.png`.
- All `/api` responses set `Cache-Control: no-store`; page images use private caching.
- OpenAPI is exposed at `/api/openapi.json` and Swagger UI at `/api/docs`.

See [docs/API.md](docs/API.md) for request/response examples.

## Storage

SQLite database (`data/scriptguard.sqlite3`), migration-managed:

- `analyses`: id, status, stage, progress, timestamps, primary filename/format/size/hash, inputs JSON, settings JSON, summary fields, report JSON, error JSON, cancel flag.
- `settings`: one `analysis` row holding the bounded settings JSON.
- `schema_migrations`: applied versions.

Job directory:

```
data/jobs/<analysis_id>/
  inputs/            # deleted after the run
  texts.json         # primary/source/pdf extracted text, bounded
  pages/             # page-NNN.png and diff-page-NNN.png
```

Analysis IDs are server-generated and validated before path construction. Page filenames are regex-restricted. Path resolution must stay inside the job directory.

## Security boundaries

- The API binds to `127.0.0.1` by default. It has no authentication; it is a local single-user service.
- Uploads are untrusted: extension allowlist, magic-byte checks, size caps, strict decoding, image verification, PDF parsing bounds, and no execution of embedded document content.
- HTML is parsed as text; external resources, scripts, and remote loads are not fetched.
- DOCX is parsed as a package by python-docx; malformed archives fail cleanly.
- Raw document content is not written to logs. Error details are bounded.
- The web app sets `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, `Permissions-Policy`, and `Cross-Origin-Opener-Policy`.
- Data at rest is not encrypted. Use full-disk encryption if the host is shared.

## Trade-offs

| Decision | Reason | Cost |
| --- | --- | --- |
| Explicit exported PDF | Eliminates a large, fragile office-automation dependency and keeps evidence honest | The user must export the PDF themselves |
| No OCR | Avoids fabricated text and huge model/runtime dependencies | Image-only PDFs cannot be text-verified |
| Thread workers, not processes | Simple SQLite coordination and shared configuration | CPU-heavy shaping/rendering competes with API threads; workers are capped |
| SQLite + filesystem | Zero external services; easy backup and audit | Not suitable for horizontal scaling as-is |
| Exact comparison only | Verdicts are reproducible and explainable | Paraphrase and reading-order changes appear as diffs |
| First-page visual diff | Bounded cost and deterministic artifacts | Remaining pages are only text/font inspected |
| Bounded stored collections | Keeps DB rows and UI payloads predictable | Full occurrence lists beyond caps require re-running with narrower input |

## Extension points

- Add an OCR adapter behind an explicit setting; keep `NOT_TESTED` behavior when absent.
- Add script-specific shaping fixtures and font coverage for additional writing systems.
- Add full-document visual comparison with per-page thresholds.
- Add an authenticated reverse-proxy profile for shared deployments.
- Add a process-pool worker backend if shaping/rendering throughput becomes the bottleneck.
