"""Run the SCRIPTGUARD API with uvicorn (localhost by default)."""

from __future__ import annotations

import sys

import uvicorn

from .app import create_app
from .config import ApiConfig


def main() -> int:
    config = ApiConfig.from_env()
    app = create_app(data_dir=config.data_dir, workers=config.workers)
    uvicorn.run(
        app,
        host=config.host,
        port=config.port,
        log_level=config.log_level,
        access_log=True,
        proxy_headers=False,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
