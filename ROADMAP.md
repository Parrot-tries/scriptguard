# SCRIPTGUARD Roadmap

## Completed (0.1.0)

- TXT, DOCX, HTML, and PDF ingestion with strict encoding handling.
- Role-validated input pairing (source/PDF, PDF/source, reference images).
- Unicode analysis: normalization forms, replacement characters, bidi controls, invisible formats, combining marks, script distribution.
- Devanagari inventory and HarfBuzz cluster shaping with bundled Noto fonts.
- PDF structure, text-layer, page geometry, and embedded-font inspection.
- Exact codepoint + grapheme comparison with normalization/reflow classification.
- Page rasterization, layout observations, optional reference-image diff.
- Deterministic status precedence and explicit `NOT TESTED` coverage.
- JSON, standalone HTML, and plain-text reports.
- FastAPI service with SQLite persistence, worker threads, cancellation, timeouts, recovery.
- Next.js interface: upload, history, report tabs, settings, downloads, error states.
- CLI: `inspect`, `report`, `compare`, `fonts`, `version` with stable exit codes.
- Fixture corpus with checked-in expected results for 15 success and 6 error cases.
- 270 pytest tests and 12 Playwright browser tests.

## Current development (0.1.x)

- Documentation and handover completion.
- Browser-test coverage for console/runtime errors on every primary page.
- Further hardening of malformed DOCX/HTML/PDF paths and bounded error messages.
- Screenshot refresh for release notes.
- CLI machine-readable NDJSON progress events (`--progress-events`) for CI integrations.

## Planned improvements

### Near term

- Optional OCR adapter (Tesseract-compatible) behind an explicit setting, with the same `NOT_TESTED` fallback.
- Full-document visual comparison with per-page thresholds and page selection.
- More script fixtures: Bengali, Tamil, Thai, Arabic, and mixed-direction documents.
- Structured export of shaping evidence (glyph IDs and cluster maps) for font engineers.

### Medium term

- Pluggable comparison modes (reading-order-preserving, whitespace-aware) that never claim semantic equality.
- Font subsetting recommendations based on the codepoints actually used.
- A documented, authenticated reverse-proxy deployment profile.
- Container image and reproducible build pipeline.
- Performance work on large PDFs: streaming text extraction, page-range rendering, bounded memory.

### Longer term

- Multi-document batch verification with aggregate reports.
- Publishing-pipeline integrations (GitHub Actions, pre-commit, CMS webhooks).
- Optional encrypted-at-rest job storage.
- Localization of the interface; the analysis itself is already Unicode-based.

## Known limitations

- No OCR; scanned PDFs remain `NOT TESTED` for extraction-dependent checks.
- No PDF generation and no office-suite automation.
- Visual comparison is first-page only.
- Shaping is cluster-level, not full paragraph layout.
- Single-user local service without authentication.
- Stored diff/cluster/occurrence lists are capped; totals remain complete.
- Parser behavior depends on PyMuPDF, fontTools, and python-docx versions pinned in `requirements.lock`.

## Release criteria for 0.2.0

- OCR adapter is opt-in and cannot silently fabricate text.
- Full-document visual diff has regression fixtures for pass, changed, resized, and page-count mismatch.
- No new required runtime services.
- All existing tests pass, plus new OCR/visual fixtures.
- Documentation states exactly what the new checks do and do not prove.
