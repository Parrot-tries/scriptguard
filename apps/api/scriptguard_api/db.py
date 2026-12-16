"""SQLite persistence and schema migrations for SCRIPTGUARD."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from scriptguard_core.config import Settings, env_settings
from scriptguard_core.errors import ConflictError, NotFoundError

TERMINAL_STATUSES = frozenset({"completed", "failed", "cancelled"})
ACTIVE_STATUSES = frozenset({"queued", "running"})

# Each migration is (version, name, [statements]). Applied versions are tracked
# in schema_migrations so a database is only upgraded forward once.
MIGRATIONS: list[tuple[int, str, list[str]]] = [
    (
        1,
        "initial analyses and settings tables",
        [
            """
            CREATE TABLE analyses (
                id TEXT PRIMARY KEY,
                status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed', 'cancelled')),
                stage TEXT NOT NULL DEFAULT 'queued',
                progress REAL NOT NULL DEFAULT 0.0 CHECK (progress >= 0.0 AND progress <= 1.0),
                created_at TEXT NOT NULL,
                started_at TEXT,
                completed_at TEXT,
                cancel_requested INTEGER NOT NULL DEFAULT 0 CHECK (cancel_requested IN (0, 1)),
                primary_filename TEXT NOT NULL,
                primary_format TEXT NOT NULL,
                primary_size_bytes INTEGER NOT NULL CHECK (primary_size_bytes >= 0),
                primary_sha256 TEXT NOT NULL,
                inputs_json TEXT NOT NULL,
                settings_json TEXT NOT NULL,
                result_status TEXT CHECK (result_status IN ('PASS', 'FAIL', 'WARNING', 'NOT_TESTED')),
                complete INTEGER CHECK (complete IN (0, 1)),
                findings_count INTEGER,
                needs_ocr INTEGER CHECK (needs_ocr IN (0, 1)),
                error_json TEXT,
                report_json TEXT
            )
            """,
            "CREATE INDEX idx_analyses_created_at ON analyses(created_at DESC, id DESC)",
            "CREATE INDEX idx_analyses_status ON analyses(status)",
            """
            CREATE TABLE settings (
                key TEXT PRIMARY KEY,
                value_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
            """,
        ],
    ),
]


class Database:
    """Small SQLite data-access layer. One short-lived connection per call."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.path), timeout=5.0, isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("PRAGMA busy_timeout = 5000")
            yield conn
        finally:
            conn.close()

    def migrate(self) -> list[int]:
        """Apply pending migrations in order. Safe to call on every startup."""
        applied_now: list[int] = []
        with self.connect() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
            )
            conn.execute("BEGIN IMMEDIATE")
            try:
                existing = {int(r["version"]) for r in conn.execute("SELECT version FROM schema_migrations")}
                for version, name, statements in MIGRATIONS:
                    if version in existing:
                        continue
                    for statement in statements:
                        conn.execute(statement)
                    conn.execute(
                        "INSERT INTO schema_migrations (version, name, applied_at) VALUES (?, ?, datetime('now'))",
                        (version, name),
                    )
                    applied_now.append(version)
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return applied_now

    def schema_version(self) -> int:
        with self.connect() as conn:
            row = conn.execute("SELECT MAX(version) AS v FROM schema_migrations").fetchone()
            return int(row["v"]) if row and row["v"] is not None else 0

    def health(self) -> bool:
        try:
            with self.connect() as conn:
                conn.execute("SELECT 1").fetchone()
            return True
        except sqlite3.Error:
            return False

    # --- Settings ---------------------------------------------------------

    def get_settings(self) -> Settings:
        try:
            with self.connect() as conn:
                row = conn.execute("SELECT value_json FROM settings WHERE key = 'analysis'").fetchone()
            if row:
                return Settings.model_validate(json.loads(row["value_json"]))
        except Exception:
            pass
        try:
            return env_settings()
        except Exception:
            return Settings()

    def save_settings(self, settings: Settings, *, updated_at: str) -> Settings:
        payload = settings.model_dump_json()
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    "INSERT INTO settings (key, value_json, updated_at) VALUES ('analysis', ?, ?) "
                    "ON CONFLICT(key) DO UPDATE SET value_json = excluded.value_json, updated_at = excluded.updated_at",
                    (payload, updated_at),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return settings

    # --- Analyses ---------------------------------------------------------

    def create_analysis(
        self,
        *,
        analysis_id: str,
        created_at: str,
        primary: dict[str, Any],
        inputs: list[dict[str, Any]],
        settings: Settings,
    ) -> dict[str, Any]:
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    """
                    INSERT INTO analyses (
                        id, status, stage, progress, created_at,
                        primary_filename, primary_format, primary_size_bytes, primary_sha256,
                        inputs_json, settings_json
                    ) VALUES (?, 'queued', 'queued', 0.0, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        analysis_id,
                        created_at,
                        primary["filename"],
                        primary["format"],
                        int(primary["size_bytes"]),
                        primary["sha256"],
                        json.dumps(inputs, ensure_ascii=False),
                        settings.model_dump_json(),
                    ),
                )
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        row = self.get_analysis(analysis_id)
        assert row is not None
        return row

    @staticmethod
    def _decode(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        data = dict(row)
        data["inputs"] = json.loads(data.pop("inputs_json"))
        data["settings"] = json.loads(data.pop("settings_json"))
        error_json = data.pop("error_json", None)
        data["error"] = json.loads(error_json) if error_json else None
        data["cancel_requested"] = bool(data.get("cancel_requested", 0))
        if data.get("complete") is not None:
            data["complete"] = bool(data["complete"])
        if data.get("needs_ocr") is not None:
            data["needs_ocr"] = bool(data["needs_ocr"])
        return data

    def get_analysis(self, analysis_id: str, *, include_report: bool = True) -> dict[str, Any] | None:
        columns = "*" if include_report else (
            "id, status, stage, progress, created_at, started_at, completed_at, cancel_requested, "
            "primary_filename, primary_format, primary_size_bytes, primary_sha256, inputs_json, settings_json, "
            "result_status, complete, findings_count, needs_ocr, error_json"
        )
        with self.connect() as conn:
            row = conn.execute(f"SELECT {columns} FROM analyses WHERE id = ?", (analysis_id,)).fetchone()
        return self._decode(row)

    def list_analyses(self, *, limit: int = 20, offset: int = 0, status: str | None = None) -> tuple[list[dict[str, Any]], int]:
        columns = (
            "id, status, stage, progress, created_at, started_at, completed_at, cancel_requested, "
            "primary_filename, primary_format, primary_size_bytes, primary_sha256, inputs_json, settings_json, "
            "result_status, complete, findings_count, needs_ocr, error_json"
        )
        where = ""
        params: list[Any] = []
        if status:
            where = " WHERE status = ?"
            params.append(status)
        with self.connect() as conn:
            total = int(conn.execute(f"SELECT COUNT(*) AS c FROM analyses{where}", params).fetchone()["c"])
            rows = conn.execute(
                f"SELECT {columns} FROM analyses{where} ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?",
                [*params, limit, offset],
            ).fetchall()
        return [self._decode(r) for r in rows if r is not None], total  # type: ignore[misc]

    def claim_analysis(self, analysis_id: str, *, started_at: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute(
                "UPDATE analyses SET status = 'running', started_at = ?, stage = 'starting', progress = 0.02 "
                "WHERE id = ? AND status = 'queued' AND cancel_requested = 0",
                (started_at, analysis_id),
            )
            return cur.rowcount == 1

    def update_progress(self, analysis_id: str, stage: str, progress: float) -> bool:
        clamped = max(0.0, min(0.99, float(progress)))
        with self.connect() as conn:
            cur = conn.execute(
                "UPDATE analyses SET stage = ?, progress = ? WHERE id = ? AND status = 'running' AND cancel_requested = 0",
                (stage, clamped, analysis_id),
            )
            return cur.rowcount == 1

    def cancellation_state(self, analysis_id: str) -> bool | None:
        """None when the row no longer exists, otherwise whether cancel was requested."""
        with self.connect() as conn:
            row = conn.execute("SELECT cancel_requested FROM analyses WHERE id = ?", (analysis_id,)).fetchone()
        if row is None:
            return None
        return bool(row["cancel_requested"])

    def mark_completed(
        self,
        analysis_id: str,
        *,
        completed_at: str,
        result_status: str,
        complete: bool,
        findings_count: int,
        needs_ocr: bool,
        report_json: str,
    ) -> bool:
        with self.connect() as conn:
            cur = conn.execute(
                """
                UPDATE analyses
                SET status = 'completed', stage = 'completed', progress = 1.0, completed_at = ?,
                    result_status = ?, complete = ?, findings_count = ?, needs_ocr = ?,
                    report_json = ?, error_json = NULL
                WHERE id = ? AND status = 'running' AND cancel_requested = 0
                """,
                (
                    completed_at,
                    result_status,
                    1 if complete else 0,
                    findings_count,
                    1 if needs_ocr else 0,
                    report_json,
                    analysis_id,
                ),
            )
            return cur.rowcount == 1

    def mark_failed(self, analysis_id: str, *, error: dict[str, Any], completed_at: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute(
                "UPDATE analyses SET status = 'failed', stage = 'failed', completed_at = ?, error_json = ? "
                "WHERE id = ? AND status IN ('queued', 'running')",
                (completed_at, json.dumps(error, ensure_ascii=False), analysis_id),
            )
            return cur.rowcount == 1

    def mark_cancelled(self, analysis_id: str, *, completed_at: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute(
                "UPDATE analyses SET status = 'cancelled', stage = 'cancelled', completed_at = ? "
                "WHERE id = ? AND status IN ('queued', 'running')",
                (completed_at, analysis_id),
            )
            return cur.rowcount == 1

    def request_cancel(self, analysis_id: str, *, now: str) -> dict[str, Any]:
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                row = conn.execute("SELECT * FROM analyses WHERE id = ?", (analysis_id,)).fetchone()
                if row is None:
                    raise NotFoundError(f"Analysis '{analysis_id}' was not found.")
                status = row["status"]
                if status in TERMINAL_STATUSES:
                    raise ConflictError(f"Analysis '{analysis_id}' is already {status} and cannot be cancelled.")
                if status == "queued":
                    conn.execute(
                        "UPDATE analyses SET status = 'cancelled', stage = 'cancelled', cancel_requested = 1, completed_at = ? WHERE id = ?",
                        (now, analysis_id),
                    )
                else:
                    conn.execute("UPDATE analyses SET cancel_requested = 1 WHERE id = ?", (analysis_id,))
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        updated = self.get_analysis(analysis_id, include_report=False)
        assert updated is not None
        return updated

    def delete_analysis(self, analysis_id: str) -> bool:
        with self.connect() as conn:
            cur = conn.execute("DELETE FROM analyses WHERE id = ?", (analysis_id,))
            return cur.rowcount == 1

    def recover_pending(self, *, now: str) -> list[str]:
        """Reset abandoned running jobs to queued and return all runnable IDs."""
        with self.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute(
                    "UPDATE analyses SET status = 'cancelled', stage = 'cancelled', completed_at = ? "
                    "WHERE status IN ('running', 'queued') AND cancel_requested = 1",
                    (now,),
                )
                conn.execute(
                    "UPDATE analyses SET status = 'queued', stage = 'queued', progress = 0.0, started_at = NULL, completed_at = NULL "
                    "WHERE status = 'running' AND cancel_requested = 0"
                )
                rows = conn.execute(
                    "SELECT id FROM analyses WHERE status = 'queued' AND cancel_requested = 0 ORDER BY created_at ASC, id ASC"
                ).fetchall()
                conn.execute("COMMIT")
            except Exception:
                conn.execute("ROLLBACK")
                raise
        return [str(r["id"]) for r in rows]

    def queue_depth(self) -> int:
        with self.connect() as conn:
            row = conn.execute("SELECT COUNT(*) AS c FROM analyses WHERE status = 'queued'").fetchone()
        return int(row["c"]) if row else 0
