# SCRIPTGUARD CLI Reference

The CLI runs the same deterministic pipeline as the API, without a server. Installed as `scriptguard` by `pip install -e ".[dev]"`.

```
scriptguard [-h] [--version] COMMAND ...
```

| Command | Purpose |
| --- | --- |
| `inspect` | Run the full pipeline and print a summary, JSON, or HTML |
| `report` | Run the pipeline and write a report file |
| `compare` | Compare two UTF-8 text files |
| `fonts` | Inspect fonts in a PDF, TTF, or OTF |
| `version` | Print the engine version |

## Exit codes

| Code | Meaning |
| --- | --- |
| 0 | `PASS` |
| 1 | `FAIL` |
| 2 | `WARNING` |
| 3 | `NOT TESTED` (a required check could not run) |
| 64 | Usage error |
| 65 | Input or data error (missing file, bad pairing, unreadable document) |
| 70 | Internal error |
| 130 | Interrupted |

These codes make the CLI usable as a CI gate. `NOT TESTED` deliberately does not pass silently.

## `inspect`

```
scriptguard inspect DOCUMENT
  [--rendered-pdf FILE] [--reference-document FILE] [--reference-image FILE]
  [--font-dir DIR] [--format {summary,json,html}] [--out DIR] [-o FILE]
  [--dpi N] [--max-preview-pages N] [--reference-threshold X]
  [--max-upload-mb N] [--timeout S] [-v | --progress-events]
```

- `DOCUMENT`: `.txt`, `.text`, `.docx`, `.html`, `.htm`, `.pdf`.
- `--rendered-pdf`: exported PDF for a TXT/DOCX/HTML primary.
- `--reference-document`: independent TXT/DOCX/HTML source for a PDF primary.
- `--reference-image`: reference PNG/JPEG of the first page; requires a PDF.
- `--font-dir`: directory containing `NotoSansDevanagari-Regular.ttf` and `NotoSans-Regular.ttf`. Defaults to the bundled `fixtures/fonts`, then a discovered system path.
- `--format`: `summary` (default), `json`, or `html`.
- `--out`: directory that receives rendered page previews and diff images. Without it, artifacts are written to a temporary directory and removed.
- `-o/--output`: write the report to this file instead of stdout.
- `--dpi`, `--max-preview-pages`, `--reference-threshold`, `--max-upload-mb`, `--timeout`: bounded overrides; same ranges as the API settings.
- `-v`: print pipeline stages to stderr.
- `--progress-events`: emit machine-readable NDJSON progress events to stderr instead of human stage lines (mutually exclusive with `-v`). Stdout is unchanged, so `--format json` plus `--progress-events` keeps stdout a single JSON document.

Progress event lines use schema `scriptguard.progress.v1` and an integer `elapsed_ms` measured from handler start:

```json
{"schema":"scriptguard.progress.v1","event":"stage","stage":"validate","elapsed_ms":0}
{"schema":"scriptguard.progress.v1","event":"complete","status":"PASS","exit_code":0,"elapsed_ms":412}
```

- `stage` events fire for `validate`, ingest stages (`ingest-primary`, `ingest-rendered-pdf`, `ingest-reference`), `extraction`, `unicode`, `shaping`, `pdf`, `comparison`, `rendering`, and `finalize`.
- The final line is either `{"event":"complete","status":...,"exit_code":...}` on success/analysis failure, or `{"event":"error","kind":"usage|input|internal","exit_code":64|65|70,"message":"..."}` when the run aborts before a report exists.

Examples:

```powershell
# Clean source/PDF pair
scriptguard inspect fixtures/text/nepali_clean.txt `
  --rendered-pdf fixtures/pdf/clean_noto.pdf --format json -o clean.json

# Altered PDF — expect exit code 1 and an extracted-text-mismatch finding
scriptguard inspect fixtures/text/nepali_clean.txt --rendered-pdf fixtures/pdf/nepali_altered.pdf

# OCR-only PDF — expect exit code 3, no invented text
scriptguard inspect fixtures/pdf/nepali_ocr_scan.pdf

# PDF primary with an independent source
scriptguard inspect fixtures/pdf/clean_noto.pdf `
  --reference-document fixtures/text/nepali_clean.txt --format html -o report.html

# CI: single JSON report on stdout, NDJSON stage events on stderr
scriptguard inspect fixtures/text/nepali_clean.txt `
  --rendered-pdf fixtures/pdf/clean_noto.pdf --format json --progress-events -o clean.json
```

## `report`

Same inputs and overrides as `inspect`, but the default output is `json` and it always writes a file (`-o` or an automatic name). Use it when you want a durable artifact rather than terminal output.

```powershell
scriptguard report fixtures/text/nepali_clean.txt `
  --rendered-pdf fixtures/pdf/clean_noto.pdf --format html -o artifacts/report.html
```

## `compare`

```
scriptguard compare ORIGINAL EXTRACTED
  [--normalization-aware] [--format {summary,json}] [-o FILE]
```

- Both files must be valid UTF-8.
- `--normalization-aware` normalizes both sides to NFC in memory before the exact comparison; the report still records both exact and NFC equality.
- Output classifies insertions, deletions, substitutions, normalization-only, line-ending-only, and reflow-only changes separately.

```powershell
scriptguard compare authored.txt extracted.txt --format json
```

Exit codes follow the comparison status: `0` when the texts are exact-equal (PASS), `1` when codepoints were inserted, deleted, or substituted (FAIL), `2` when the only differences are normalization, line-ending, or reflow-only (WARNING).

## `fonts`

```
scriptguard fonts TARGET [--json]
```

- For a PDF: lists embedded font programs, subtype, encoding, embedding status, parse result, family, cmap coverage, and pages used.
- For a TTF/OTF: parses the font directly and reports tables, units per em, glyph count, unicode cmap coverage, and embedding flags.

```powershell
scriptguard fonts fixtures/pdf/clean_noto.pdf --json
scriptguard fonts fixtures/fonts/NotoSansDevanagari-Regular.ttf
```

## Environment variables

The CLI honors the same bounded settings as the API: `SCRIPTGUARD_MAX_UPLOAD_MB`, `SCRIPTGUARD_RENDER_DPI`, `SCRIPTGUARD_TIMEOUT_SECONDS`, `SCRIPTGUARD_MAX_PREVIEW_PAGES`, `SCRIPTGUARD_REFERENCE_THRESHOLD`, and `SCRIPTGUARD_FONT_DIR`. Explicit flags win over environment values.

## Notes

- The CLI never calls the HTTP API; it imports the same packages, so it works offline.
- Reports are identical in schema to the API's JSON report.
- No OCR, no PDF generation, no semantic comparison. The CLI is exactly as honest as the server.
