"""Start the API for browser tests against a clean, disposable data directory."""

from __future__ import annotations

import os
import shutil
from pathlib import Path

import uvicorn

from scriptguard_api.app import create_app

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = Path(os.environ.get("SCRIPTGUARD_E2E_DATA_DIR") or (ROOT / ".e2e-data"))

shutil.rmtree(DATA_DIR, ignore_errors=True)

app = create_app(data_dir=DATA_DIR, start_worker=True, workers=1)


if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8901, log_level="warning")
