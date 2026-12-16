# SCRIPTGUARD API Reference

Base URL in local development: `http://127.0.0.1:8901`. The web app proxies `/api/*` from port 3200, so browser code uses relative paths.

Interactive documentation: `/api/docs` (Swagger UI) and `/api/openapi.json`.

All JSON responses are produced by Pydantic models. Error bodies use one envelope:

```json
{
  "error": {
    "code": "validation_error",
    "message": "A readable explanation.",
    "details": null
  }
}
```

| HTTP | `code` examples | Raised by |
| --- | --- | --- |
| 400 | `validation_error` | Invalid role pairing or settings range |
| 404 | `not_found` | Unknown analysis or page artifact |
| 409 | `conflict` | Cancel/delete in a state that forbids it |
| 413 | `file_too_large` | Upload exceeds the configured ceiling |
| 415 | `unsupported_format` | Extension or magic bytes rejected |
| 422 | `extraction_failed`, `request_validation_error` | Document could not be read / malformed request body |
| 503 | `unavailable` | Database or worker not ready |

Every `/api` response carries `Cache-Control: no-store` except page images, which use `private, max-age=300`.

## Service

### `GET /api`

```json
{
  "service": "SCRIPTGUARD",
  "version": "0.1.0",
  "report_schema": "scriptguard.report.v1",
  "docs": "/api/docs",
  "openapi": "/api/openapi.json",
  "health": "/api/health"
}
```

### `GET /api/health`

```json
{
  "status": "ok",
  "service": "SCRIPTGUARD",
  "version": "0.1.0",
  "report_schema": "scriptguard.report.v1",
  "database": "ok",
  "worker_alive": 1,
  "workers_configured": 1,
  "worker_started": true
}
```

`status` becomes `degraded` and the response still returns 200 when the database check fails, so a supervisor can distinguish a live-but-unhealthy process. Use the `database` field for routing decisions.

## Analyses

### `POST /api/analyses` — queue an analysis

`multipart/form-data`:

| Field | Required | Accepts | Rules |
| --- | --- | --- | --- |
| `document` | yes | `.txt`, `.text`, `.docx`, `.html`, `.htm`, `.pdf` | Primary document |
| `rendered_pdf` | no | `.pdf` | Only when primary is TXT/DOCX/HTML |
| `reference_document` | no | `.txt`, `.text`, `.docx`, `.html`, `.htm` | Only when primary is PDF |
| `reference_image` | no | `.png`, `.jpg`, `.jpeg` | Requires a PDF to render (primary PDF or `rendered_pdf`) |

A TXT/DOCX/HTML primary without `rendered_pdf` is accepted but reports extraction-dependent checks as `NOT TESTED`; it is still useful for Unicode and shaping analysis alone. Invalid role combinations are rejected with `400` before a job directory exists.

```bash
curl -X POST http://127.0.0.1:8901/api/analyses \
  -F "document=@fixtures/text/nepali_clean.txt" \
  -F "rendered_pdf=@fixtures/pdf/clean_noto.pdf"
```

Response: `202 Accepted`

```
Location: /api/analyses/an_1f0c9a4e6b2d4f8c9a1b2c3d4e5f6071
```

```json
{
  "id": "an_1f0c9a4e6b2d4f8c9a1b2c3d4e5f6071",
  "status": "queued",
  "stage": "queued",
  "progress": 0,
  "created_at": "2026-12-16T09:15:00Z",
  "started_at": null,
  "completed_at": null,
  "primary": {
    "filename": "nepali_clean.txt",
    "format": "txt",
    "size_bytes": 745,
    "sha256": "…"
  },
  "inputs": { "rendered_pdf": { "filename": "clean_noto.pdf", "format": "pdf", "size_bytes": 21411, "sha256": "…" } },
  "summary": null,
  "error": null,
  "links": {
    "self": "/api/analyses/an_1f0c9a4e6b2d4f8c9a1b2c3d4e5f6071",
    "pages": "/api/analyses/an_1f0c9a4e6b2d4f8c9a1b2c3d4e5f6071/pages",
    "report_json": "/api/analyses/an_1f0c9a4e6b2d4f8c9a1b2c3d4e5f6071/report?format=json",
    "report_html": "/api/analyses/an_1f0c9a4e6b2d4f8c9a1b2c3d4e5f6071/report?format=html",
    "report_summary": "/api/analyses/an_1f0c9a4e6b2d4f8c9a1b2c3d4e5f6071/report?format=summary"
  }
}
```

`primary` and each `inputs` entry contain `filename`, `format`, `size_bytes`, and `sha256` calculated by the server; client filenames are display metadata only.

### `GET /api/analyses/{id}` — state, report, texts

Query: `include_texts` (boolean, default `true`). Set `false` to omit extracted text and keep the payload small.

Lifecycle fields: `status` is `queued`, `running`, `completed`, `failed`, or `cancelled`; `stage` is the current pipeline stage; `progress` is 0–100.

When `status == "completed"` the response adds:

- `report`: the full schema-versioned report (checks, findings, evidence).
- `texts`: `primary`, `source`, and `pdf` extracted text plus preview metadata.
- `pages`: rendered page descriptors and optional diff overlay descriptors.

When `status == "failed"` the response adds an `error` object with `code`, `message`, and bounded `details`.

### `GET /api/analyses` — history

Query parameters: `limit` (1–100, default 20), `offset` (≥0), `status` (repeatable filter).

```json
{
  "items": [
    {
      "id": "an_…",
      "status": "completed",
      "stage": "finalize",
      "progress": 100,
      "created_at": "2026-12-16T09:15:00Z",
      "completed_at": "2026-12-16T09:15:03Z",
      "primary": { "filename": "nepali_clean.txt", "format": "txt", "size_bytes": 745 },
      "summary": { "status": "PASS", "complete": true, "findings_count": 0, "needs_ocr": false }
    }
  ],
  "total": 1,
  "limit": 20,
  "offset": 0
}
```

### `POST /api/analyses/{id}/cancel`

Allowed while `queued` or `running`. Returns the updated analysis (200). Cancelling a finished analysis returns `409`.

### `DELETE /api/analyses/{id}`

Removes the database row and the whole job directory. Returns `204`.

## Reports

### `GET /api/analyses/{id}/report`

| Query | Values | Response |
| --- | --- | --- |
| `format` | `json` | `application/json` report |
| | `html` | `text/html` standalone report |
| | `summary` | `text/plain` summary |
| `download` | `true` | Adds `Content-Disposition: attachment` |

Reports exist only for `status == "completed"`; otherwise `409`.

The JSON report top level:

```json
{
  "schema_version": "scriptguard.report.v1",
  "engine": { "name": "SCRIPTGUARD", "version": "0.1.0" },
  "analysis": { "id": "an_…", "created_at": "…", "completed_at": "…" },
  "primary": { "filename": "nepali_clean.txt", "format": "txt", "sha256": "…", "size_bytes": 745 },
  "inputs": { "rendered_pdf": { "filename": "clean_noto.pdf", "format": "pdf", "sha256": "…", "size_bytes": 21411 } },
  "settings": { "max_upload_mb": 20, "render_dpi": 96, "timeout_seconds": 120, "max_preview_pages": 10, "reference_diff_threshold": 0.02 },
  "status": "PASS",
  "complete": true,
  "extraction": { "needs_ocr": false, "method": "…", "encoding": "utf-8" },
  "checks": [ { "id": "extraction", "status": "PASS", "required": true, "summary": "…", "evidence": [ … ] } ],
  "findings": [],
  "recommended_actions": [ "…" ],
  "unicode": { … },
  "shaping": { … },
  "pdf": { … },
  "comparison": { … },
  "rendering": { … },
  "visual": null
}
```

Check IDs: `extraction`, `unicode`, `shaping`, `pdf_structure`, `pdf_fonts`, `pdf_text`, `comparison`, `rendering`, `visual_regression`.

Status precedence: `FAIL` > `WARNING` > required `NOT_TESTED` > `PASS`. `complete` is false when a required check is `NOT_TESTED`.

## Page artifacts

### `GET /api/analyses/{id}/pages/{filename}`

Serves `page-NNN.png` or `diff-page-NNN.png`. Filenames are validated against that pattern and resolved inside the job directory; anything else is `404`. Used by the report's Rendering tab and the reference overlay.

## Comparison

### `POST /api/compare`

Compare two pieces of text without creating an analysis.

```json
{
  "original": "नमस्ते संसार",
  "extracted": "नमस्ते संसार",
  "mode": "exact"
}
```

`mode` is `exact`; a normalization-aware boolean exists on the CLI, while the API always reports exact, NFC, and integrity equality together.

```json
{
  "mode": "exact",
  "exact_equal": true,
  "nfc_equal": true,
  "integrity_equal": true,
  "stats": {
    "original_codepoints": 12,
    "extracted_codepoints": 12,
    "original_graphemes": 9,
    "extracted_graphemes": 9,
    "inserted": 0,
    "deleted": 0,
    "substituted": 0,
    "normalization_only": 0,
    "line_ending_only": 0,
    "reflow_only": 0,
    "unchanged": 12
  },
  "diffs": [],
  "grapheme_diffs": [],
  "diffs_truncated": false,
  "grapheme_diffs_truncated": false,
  "notes": []
}
```

`diffs` and `grapheme_diffs` are bounded lists; the `*_truncated` flags tell you when the stored list was cut. Totals in `stats` are always complete.

## Settings

### `GET /api/settings`

```json
{
  "max_upload_mb": 20,
  "render_dpi": 96,
  "timeout_seconds": 120,
  "max_preview_pages": 10,
  "reference_diff_threshold": 0.02
}
```

### `PUT /api/settings`

Send a full or partial object. Unknown keys are rejected. Out-of-range values return `400` with the field and range.

| Field | Range | Default |
| --- | --- | --- |
| `max_upload_mb` | 1–100 | 20 |
| `render_dpi` | 48–200 | 96 |
| `timeout_seconds` | 5–600 | 120 |
| `max_preview_pages` | 1–50 | 10 |
| `reference_diff_threshold` | 0–1 | 0.02 |

Settings are stored in the SQLite `settings` row and override environment defaults for new analyses. Existing analyses keep the settings they ran with inside their report.
