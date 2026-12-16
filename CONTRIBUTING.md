# Contributing to SCRIPTGUARD

## Development setup

Requirements: Python 3.11+ (3.12 tested), Node.js 22+, npm.

```powershell
cd projects/scriptguard
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
npm install
npm run build
```

macOS/Linux: `source .venv/bin/activate`.

## Commands

```powershell
# Python unit + integration + fixture tests
$env:PYTHONUTF8 = "1"
.\.venv\Scripts\python.exe -m pytest -q

# Web typecheck and production build
npm run typecheck
npm run build

# Browser tests (API + built web start automatically)
$env:PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH = "$env:LOCALAPPDATA\ms-playwright\chromium_headless_shell-1259\chrome-headless-shell-win64\chrome-headless-shell.exe"
npm run test:e2e
```

The Playwright configuration starts the API against a disposable `.e2e-data` directory and the production Next.js server on port 3200. Stop any process already using ports 8901 or 3200 first.

## Coding conventions

### Python

- Python 3.11+ syntax, `from __future__ import annotations` where useful.
- Pydantic models for persisted/report data; dataclasses for internal pipeline structures.
- Domain errors from `scriptguard_core.errors`; no bare exceptions across API boundaries.
- Bounded collections and explicit truncation flags. Never silently drop evidence.
- Path handling through `job_dir_for`/`ensure_within`; never join user input directly.
- Tests live under `tests/unit` or `tests/integration`; fixtures under `fixtures/`.

### TypeScript / React

- Strict TypeScript. No `any` unless narrowing an unknown boundary.
- Shared API types in `apps/web/src/lib/api.ts` must match the Pydantic models.
- Client components only where interactivity is required.
- All error states must render a message and a recovery action.
- No fake data, placeholder results, or optimistic verdicts.

## Testing requirements

- Every bug fix needs a regression test that fails before the fix.
- New checks need fixture coverage plus an expected manifest entry.
- New API routes need integration tests for success, validation failure, and not-found behavior.
- New UI flows need at least one Playwright path when they are part of a primary workflow.
- Run the full Python suite, typecheck, production build, and browser suite before opening a pull request. Do not disable or delete failing tests to get green.

### Fixtures

`fixtures/expected/manifest.json` maps cases to expected statuses and evidence. Regenerate derived PDFs only with the scripts under `scripts/`; do not hand-edit binary fixtures. If a fixture changes, update the expected JSON deliberately and explain why in the pull request.

## Pull request process

1. Fork or branch from `main`.
2. Keep changes focused; avoid unrelated refactors.
3. Update documentation when behavior, configuration, or limitations change.
4. Add a `CHANGELOG.md` entry under `Unreleased` for user-visible changes.
5. Confirm no secrets, personal documents, or generated caches are staged.
6. Fill in the test evidence: exact commands and results.

Review looks for: honest coverage semantics, bounded resource use, path containment, error handling, and type/model agreement.

## Reporting issues

Include the exact command, platform, Python/Node versions, fixture or a minimal reproduction, and the observed output. Do not attach confidential documents. Security issues follow `SECURITY.md` instead of the public issue tracker.
