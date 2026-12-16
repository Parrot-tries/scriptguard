"""Runtime configuration for the local SCRIPTGUARD API service."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8901


def _env_int(name: str, default: int, *, low: int, high: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    return value if low <= value <= high else default


@dataclass(frozen=True)
class ApiConfig:
    """Filesystem and process settings. The API never binds publicly by default."""

    data_dir: Path
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    workers: int = 1
    log_level: str = "info"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "scriptguard.sqlite3"

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @classmethod
    def from_env(cls, data_dir: str | Path | None = None, *, host: str | None = None, port: int | None = None, workers: int | None = None) -> "ApiConfig":
        resolved_dir = Path(data_dir) if data_dir is not None else Path(os.environ.get("SCRIPTGUARD_DATA_DIR") or (Path.cwd() / "data"))
        resolved_host = host if host is not None else (os.environ.get("SCRIPTGUARD_HOST") or DEFAULT_HOST)
        resolved_port = port if port is not None else _env_int("SCRIPTGUARD_PORT", DEFAULT_PORT, low=1, high=65535)
        resolved_workers = workers if workers is not None else _env_int("SCRIPTGUARD_WORKERS", 1, low=1, high=4)
        return cls(
            data_dir=resolved_dir.expanduser().resolve(),
            host=resolved_host,
            port=resolved_port,
            workers=resolved_workers,
            log_level=os.environ.get("SCRIPTGUARD_LOG_LEVEL", "info"),
        )
