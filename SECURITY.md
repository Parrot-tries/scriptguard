# Security Policy

## Supported versions

Security fixes are applied to the current `0.1.x` line. This is an MVP; there is no long-term support branch.

## Reporting a vulnerability

Use a private GitHub security advisory on the published repository. If advisories are unavailable, contact the maintainer through the GitHub profile associated with the repository. Do not open a public issue for an unfixed vulnerability.

Include:

- the affected version or commit;
- the smallest document or request that reproduces the issue;
- the observed behavior and why it is a security concern;
- any relevant platform and dependency versions.

Do not send confidential documents. Reproduce with synthetic or redacted samples.

## Security model and boundaries

SCRIPTGUARD is a **single-user, local-first** service. It is not designed to be exposed directly to the internet.

- The API binds to `127.0.0.1` by default and has no authentication, authorization, accounts, or tenant separation.
- The web app and API share an origin through a Next.js rewrite. There is no CORS relaxation.
- All uploaded content is untrusted. Documents are parsed as data; embedded scripts, macros, and external resources are never executed or fetched.
- The service stores the original uploads only until processing finishes, then deletes them. Extracted text, reports, and rendered page images remain until the analysis is deleted.
- Data at rest is unencrypted. Use full-disk encryption on shared hosts.

## Implemented controls

- Extension allowlist: TXT/text, DOCX, HTML/HTM, PDF, PNG/JPEG for reference images.
- Per-file size ceiling from bounded settings; HTTP uploads enforced before queueing.
- Magic-byte validation for PDF, DOCX (ZIP), PNG/JPEG.
- Role validation before any job directory is created.
- Strict UTF-8 decoding for text; BOM-aware UTF-8/16/32 handling; invalid encodings fail with a bounded error.
- DOCX parsed with python-docx; malformed archives fail asynchronously and clean up.
- HTML text extraction with BeautifulSoup's `html.parser`; no network access, no JavaScript execution.
- PDF parsed and rasterized with PyMuPDF; no PDF JavaScript execution and no external resource loading.
- Reference images decoded and verified with Pillow before use.
- Analysis IDs are server-generated. Job paths are resolved and checked for containment. Page filenames must match `page-\d{3}.png` or `diff-page-\d{3}.png`.
- Uploads are written with fixed internal filenames, not user-controlled paths.
- Atomic writes for inputs, texts, and reports.
- Per-analysis wall-clock timeout; worker cancellation checkpoints; bounded worker threads.
- Bounded settings (`max_upload_mb` 1–100, DPI 48–200, timeout 5–600 s, preview pages 1–50, diff threshold 0–1).
- Structured error envelope with bounded details; raw document text is not logged.
- `/api` responses set `Cache-Control: no-store`.
- Next.js sets `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer`, `Permissions-Policy` restrictions, and `Cross-Origin-Opener-Policy: same-origin`.
- HTML reports escape all interpolated values.

## Known security limitations

- **No authentication.** Any local process that can reach `127.0.0.1:8901` can read, create, cancel, or delete analyses. Do not bind to `0.0.0.0` or expose the port without an authenticated reverse proxy and network controls.
- **No CSRF token.** The API expects JSON/multipart requests from the local UI. A hostile local page may be able to trigger simple requests; authentication at a proxy is the recommended boundary.
- **No antivirus or content disarm.** Parsers handle untrusted files, but a parser vulnerability remains possible. Keep dependencies updated.
- **Parser attack surface.** PyMuPDF, fontTools, uharfbuzz, Pillow, python-docx, and BeautifulSoup process complex formats. Size, time, and concurrency caps reduce but do not eliminate denial-of-service risk.
- **No rate limiting beyond queue depth and timeouts.** A local user can queue many analyses.
- **No encryption at rest.** Job artifacts and the SQLite database are plain files.
- **API docs are exposed locally** at `/api/docs` and `/api/openapi.json`; this is intentional for a developer tool but should be disabled or proxied in shared deployments.
- **No independent security audit** has been performed. Treat the MVP accordingly.

## Dependency and disclosure practice

- Runtime dependencies are pinned in `requirements.lock`; Node dependencies in `package-lock.json`.
- Run `pip list --outdated` and `npm audit` periodically; update deliberately and rerun the full suite.
- Security-relevant fixes are recorded in `CHANGELOG.md` once a fix is available.
