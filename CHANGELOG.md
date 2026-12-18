# Changelog

All notable changes to SCRIPTGUARD are recorded here. The format follows Keep a Changelog; versions use semantic versioning.

## [Unreleased]

### Added

- CLI `--progress-events` on `inspect` and `report`: NDJSON progress events on stderr (`scriptguard.progress.v1` stage events plus a final `complete` or `error` event with `elapsed_ms` and exit code), mutually exclusive with `--verbose`.

### Fixed

- Web upload form now sends the primary file as the API's `document` multipart field.
- PDF report tab no longer reads a non-existent per-page `word_count` field.
- Settings form uses explicit validation so out-of-range values produce an in-page error.
- Upload validation now checks companion file extensions and the configured size limit before upload.
- Documentation endpoint table matches the actual report download routes.

## [0.1.0] - 2026-12-16

### Added

- TXT, DOCX, HTML, and PDF ingestion with strict encoding handling and bounded extraction.
- Role-validated input pairing and preflight validation before queueing.
- Unicode analysis: normalization forms, replacement characters, bidi controls, invisible formats, combining marks, script distribution.
- Devanagari inventory and HarfBuzz cluster shaping with bundled Noto Sans Devanagari and Noto Sans.
- PDF structure, page geometry, text-layer, and embedded-font inspection.
- Exact codepoint and grapheme comparison with normalization-only and reflow-only classification.
- Page rasterization, layout observations, and optional reference-image diff with threshold.
- Deterministic status precedence and first-class `NOT_TESTED` coverage.
- JSON, standalone HTML, and plain-text reports.
- FastAPI service with SQLite migrations, worker threads, cancellation, timeouts, and recovery.
- Next.js web interface: landing, upload, history, report tabs, settings, downloads, 404/error states.
- CLI commands: `inspect`, `report`, `compare`, `fonts`, `version`.
- Fixture corpus with 15 expected-result cases and 6 error cases.
- 270 Python tests and 12 Playwright browser tests.

### Known limitations

- No OCR, no PDF generation, no semantic equivalence.
- First-page-only visual comparison.
- Single-user local deployment without authentication.
- Stored report collections are capped; totals remain complete.

[Unreleased]: https://github.com/Parrot-tries/scriptguard/compare/v0.1.0...HEAD
[0.1.0]: https://github.com/Parrot-tries/scriptguard/releases/tag/v0.1.0
