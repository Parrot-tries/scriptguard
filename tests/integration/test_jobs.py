"""Database, filesystem-layout, and background-worker tests."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from scriptguard_api import jobs
from scriptguard_api.db import Database
from scriptguard_api.jobs import (
    JobTimeoutError,
    JobWorker,
    job_dir_for,
    read_texts,
    remove_job_dir,
    remove_job_inputs,
    save_job_inputs,
    validate_page_filename,
    write_texts,
)
from scriptguard_core.config import Settings
from scriptguard_core.errors import ConflictError, NotFoundError
from scriptguard_core.utils import sha256_bytes, utc_now_iso

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


# --- helpers ------------------------------------------------------------


def _bytes(rel: str) -> bytes:
    return (FIXTURES / rel).read_bytes()


def _create(
    store: Database,
    jobs_dir: Path,
    analysis_id: str,
    *,
    primary: tuple[str, str] = ("nepali_clean.txt", "text/nepali_clean.txt"),
    rendered_pdf: str | None = "pdf/clean_noto.pdf",
    settings: Settings | None = None,
) -> None:
    uploads: dict[str, bytes] = {"primary": _bytes(primary[1])}
    inputs: list[dict[str, Any]] = [
        {
            "role": "primary",
            "filename": primary[0],
            "format": primary[1].rsplit(".", 1)[-1],
            "size_bytes": len(uploads["primary"]),
            "sha256": sha256_bytes(uploads["primary"]),
        }
    ]
    if rendered_pdf is not None:
        uploads["rendered_pdf"] = _bytes(rendered_pdf)
        inputs.append(
            {
                "role": "rendered_pdf",
                "filename": Path(rendered_pdf).name,
                "format": "pdf",
                "size_bytes": len(uploads["rendered_pdf"]),
                "sha256": sha256_bytes(uploads["rendered_pdf"]),
            }
        )
    save_job_inputs(jobs_dir, analysis_id, uploads)
    store.create_analysis(
        analysis_id=analysis_id,
        created_at=utc_now_iso(),
        primary=inputs[0],
        inputs=inputs,
        settings=settings or Settings(),
    )


@pytest.fixture()
def store(tmp_path: Path) -> Database:
    database = Database(tmp_path / "data" / "scriptguard.sqlite3")
    assert database.migrate() == [1]
    return database


@pytest.fixture()
def jobs_dir(tmp_path: Path) -> Path:
    directory = tmp_path / "data" / "jobs"
    directory.mkdir(parents=True)
    return directory


# --- database -----------------------------------------------------------


def test_migrations_are_idempotent_and_tracked(store: Database) -> None:
    assert store.schema_version() == 1
    assert store.migrate() == []
    assert store.schema_version() == 1
    assert store.health() is True
    with store.connect() as conn:
        rows = conn.execute("SELECT version, name FROM schema_migrations ORDER BY version").fetchall()
    assert [tuple(row) for row in rows] == [(1, "initial analyses and settings tables")]


def test_settings_defaults_and_roundtrip(store: Database) -> None:
    defaults = store.get_settings()
    assert defaults == Settings()
    changed = Settings(render_dpi=72, max_preview_pages=4, timeout_seconds=30)
    saved = store.save_settings(changed, updated_at=utc_now_iso())
    assert saved == changed
    assert store.get_settings() == changed
    # Invalid JSON in the settings row falls back to environment/defaults.
    with store.connect() as conn:
        conn.execute("UPDATE settings SET value_json = 'not json' WHERE key = 'analysis'")
    assert store.get_settings() == Settings()


def test_create_get_list_and_filter(store: Database) -> None:
    settings = Settings()
    primary = {
        "filename": "nepali_clean.txt",
        "format": "txt",
        "size_bytes": len(_bytes("text/nepali_clean.txt")),
        "sha256": sha256_bytes(_bytes("text/nepali_clean.txt")),
    }
    row = store.create_analysis(
        analysis_id="an_one",
        created_at="2026-01-01T00:00:00.000Z",
        primary=primary,
        inputs=[{"role": "primary", **primary}],
        settings=settings,
    )
    assert row["status"] == "queued"
    assert row["stage"] == "queued"
    assert row["progress"] == 0.0
    assert row["settings"] == settings.model_dump()
    assert row["inputs"][0]["role"] == "primary"
    assert store.get_analysis("an_one")["id"] == "an_one"
    assert store.get_analysis("an_missing") is None
    assert store.get_analysis("an_one", include_report=False)["id"] == "an_one"

    for index, status in enumerate(("completed", "failed", "cancelled")):
        store.create_analysis(
            analysis_id=f"an_{status}",
            created_at=f"2026-01-0{index + 2}T00:00:00.000Z",
            primary=primary,
            inputs=[],
            settings=settings,
        )
        assert store.queue_depth() >= 0
        if status == "completed":
            assert store.claim_analysis(f"an_{status}", started_at=utc_now_iso())
            assert store.mark_completed(
                f"an_{status}",
                completed_at=utc_now_iso(),
                result_status="PASS",
                complete=True,
                findings_count=0,
                needs_ocr=False,
                report_json="{}",
            )
        else:
            with store.connect() as conn:
                conn.execute(
                    "UPDATE analyses SET status = ?, stage = ? WHERE id = ?",
                    (status, status, f"an_{status}"),
                )

    rows, total = store.list_analyses(limit=2, offset=0)
    assert total == 4
    assert len(rows) == 2
    assert all("report_json" not in row for row in rows)
    assert rows[0]["id"] == "an_cancelled"

    completed, completed_total = store.list_analyses(status="completed")
    assert completed_total == 1
    assert completed[0]["id"] == "an_completed"
    assert completed[0]["result_status"] == "PASS"
    assert completed[0]["complete"] is True

    queued, queued_total = store.list_analyses(status="queued")
    assert queued_total == 1
    assert queued[0]["id"] == "an_one"
    assert store.queue_depth() == 1
    assert store.list_analyses(status="running")[1] == 0


def test_status_transitions_and_guards(store: Database) -> None:
    primary = {"filename": "a.txt", "format": "txt", "size_bytes": 1, "sha256": "x" * 64}
    store.create_analysis(analysis_id="an_a", created_at=utc_now_iso(), primary=primary, inputs=[], settings=Settings())

    assert store.claim_analysis("an_missing", started_at=utc_now_iso()) is False
    assert store.claim_analysis("an_a", started_at=utc_now_iso()) is True
    assert store.claim_analysis("an_a", started_at=utc_now_iso()) is False
    assert store.update_progress("an_a", "unicode", 0.36) is True
    assert store.update_progress("an_a", "unicode", 4.0) is True
    row = store.get_analysis("an_a")
    assert row["stage"] == "unicode"
    assert row["progress"] == 0.99
    assert store.cancellation_state("an_a") is False
    assert store.cancellation_state("an_missing") is None

    assert store.mark_completed(
        "an_a",
        completed_at=utc_now_iso(),
        result_status="PASS",
        complete=True,
        findings_count=0,
        needs_ocr=False,
        report_json='{"ok": true}',
    ) is True
    assert store.get_analysis("an_a")["status"] == "completed"
    assert store.get_analysis("an_a")["report_json"] == '{"ok": true}'
    assert store.mark_completed(
        "an_a",
        completed_at=utc_now_iso(),
        result_status="FAIL",
        complete=False,
        findings_count=1,
        needs_ocr=True,
        report_json="{}",
    ) is False
    assert store.mark_failed("an_a", error={"code": "x", "message": "y", "details": {}}, completed_at=utc_now_iso()) is False
    assert store.mark_cancelled("an_a", completed_at=utc_now_iso()) is False

    # Completion is blocked when cancellation was requested.
    store.create_analysis(analysis_id="an_b", created_at=utc_now_iso(), primary=primary, inputs=[], settings=Settings())
    assert store.claim_analysis("an_b", started_at=utc_now_iso()) is True
    assert store.request_cancel("an_b", now=utc_now_iso())["cancel_requested"] is True
    assert store.mark_completed(
        "an_b",
        completed_at=utc_now_iso(),
        result_status="PASS",
        complete=True,
        findings_count=0,
        needs_ocr=False,
        report_json="{}",
    ) is False
    assert store.update_progress("an_b", "unicode", 0.36) is False


def test_request_cancel_rules(store: Database) -> None:
    primary = {"filename": "a.txt", "format": "txt", "size_bytes": 1, "sha256": "x" * 64}
    store.create_analysis(analysis_id="an_q", created_at=utc_now_iso(), primary=primary, inputs=[], settings=Settings())
    cancelled = store.request_cancel("an_q", now=utc_now_iso())
    assert cancelled["status"] == "cancelled"
    assert cancelled["cancel_requested"] is True
    assert cancelled["completed_at"] is not None
    with pytest.raises(ConflictError):
        store.request_cancel("an_q", now=utc_now_iso())
    with pytest.raises(NotFoundError):
        store.request_cancel("an_missing", now=utc_now_iso())

    store.create_analysis(analysis_id="an_r", created_at=utc_now_iso(), primary=primary, inputs=[], settings=Settings())
    assert store.claim_analysis("an_r", started_at=utc_now_iso()) is True
    running = store.request_cancel("an_r", now=utc_now_iso())
    assert running["status"] == "running"
    assert running["cancel_requested"] is True
    assert store.cancellation_state("an_r") is True


def test_recover_pending_and_delete(store: Database) -> None:
    primary = {"filename": "a.txt", "format": "txt", "size_bytes": 1, "sha256": "x" * 64}
    for analysis_id in ("an_run_ok", "an_run_cancel", "an_queue_cancel", "an_queue_ok"):
        store.create_analysis(
            analysis_id=analysis_id,
            created_at=utc_now_iso(),
            primary=primary,
            inputs=[],
            settings=Settings(),
        )
    for analysis_id in ("an_run_ok", "an_run_cancel"):
        assert store.claim_analysis(analysis_id, started_at=utc_now_iso()) is True
    assert store.request_cancel("an_run_cancel", now=utc_now_iso())["cancel_requested"] is True
    assert store.request_cancel("an_queue_cancel", now=utc_now_iso())["status"] == "cancelled"

    pending = store.recover_pending(now=utc_now_iso())
    assert pending == ["an_run_ok", "an_queue_ok"]
    assert store.get_analysis("an_run_ok")["status"] == "queued"
    assert store.get_analysis("an_run_ok")["progress"] == 0.0
    assert store.get_analysis("an_run_cancel")["status"] == "cancelled"
    assert store.get_analysis("an_queue_cancel")["status"] == "cancelled"
    assert store.get_analysis("an_queue_ok")["status"] == "queued"
    assert store.recover_pending(now=utc_now_iso()) == ["an_run_ok", "an_queue_ok"]

    assert store.delete_analysis("an_queue_ok") is True
    assert store.delete_analysis("an_queue_ok") is False
    assert store.queue_depth() == 1


# --- filesystem layout --------------------------------------------------


def test_job_dir_for_traversal_guard(tmp_path: Path) -> None:
    base = tmp_path / "jobs"
    base.mkdir()
    assert job_dir_for(base, "an_123") == (base / "an_123").resolve()
    for bad in ("../escape", "..", "nested/../../escape", "C:\\Windows"):
        with pytest.raises(ValueError):
            job_dir_for(base, bad)
    with pytest.raises(ValueError):
        job_dir_for(base, ".")
    with pytest.raises(ValueError):
        job_dir_for(base, "")


def test_save_read_remove_job_inputs(tmp_path: Path) -> None:
    base = tmp_path / "jobs"
    base.mkdir()
    with pytest.raises(ValueError):
        save_job_inputs(base, "an_x", {"shell": b"nope"})
    assert not (base / "an_x").exists()

    save_job_inputs(base, "an_x", {"primary": b"one", "rendered_pdf": b"two"})
    directory = base / "an_x" / "inputs"
    assert (directory / "primary.bin").read_bytes() == b"one"
    assert (directory / "rendered_pdf.bin").read_bytes() == b"two"
    with pytest.raises(FileExistsError):
        save_job_inputs(base, "an_x", {"primary": b"again"})
    remove_job_inputs(base, "an_x")
    assert not directory.exists()
    # Second removal is a no-op.
    remove_job_inputs(base, "an_x")

    write_texts(base / "an_x", {"primary": "नेपाली", "source": None, "pdf": "pdf"})
    assert read_texts(base / "an_x") == {"primary": "नेपाली", "source": None, "pdf": "pdf"}
    (base / "an_x" / "texts.json").write_text("[]", encoding="utf-8")
    assert read_texts(base / "an_x") is None
    (base / "an_x" / "texts.json").write_text("{broken", encoding="utf-8")
    assert read_texts(base / "an_x") is None
    (base / "an_x" / "texts.json").unlink()
    assert read_texts(base / "an_x") is None

    remove_job_dir(base, "an_x")
    assert not (base / "an_x").exists()
    remove_job_dir(base, "an_x")
    # Traversal attempts are swallowed and never touch sibling paths.
    remove_job_dir(base, "../escape")
    remove_job_inputs(base, "../escape")
    assert not (tmp_path / "escape").exists()


@pytest.mark.parametrize(
    ("filename", "allowed"),
    [
        ("page-001.png", True),
        ("page-999.png", True),
        ("diff-page-001.png", True),
        ("diff-page-042.png", True),
        ("page-1.png", False),
        ("page-0001.png", False),
        ("page-001.PNG", False),
        ("page-001.png.exe", False),
        ("../page-001.png", False),
        ("diff-page-001.jpg", False),
        ("", False),
    ],
)
def test_validate_page_filename(filename: str, allowed: bool) -> None:
    assert validate_page_filename(filename) is allowed


# --- worker -------------------------------------------------------------


def test_worker_processes_successful_job(store: Database, jobs_dir: Path) -> None:
    worker = JobWorker(store, jobs_dir, workers=1)
    _create(store, jobs_dir, "an_ok")
    worker.process("an_ok")
    row = store.get_analysis("an_ok")
    assert row["status"] == "completed"
    assert row["result_status"] == "PASS"
    assert row["complete"] is True
    assert row["findings_count"] == 0
    assert row["needs_ocr"] is False
    assert row["progress"] == 1.0
    assert row["error"] is None
    report = json.loads(row["report_json"])
    assert report["status"] == "PASS"
    assert report["analysis_id"] == "an_ok"
    assert read_texts(jobs_dir / "an_ok")["primary"].startswith("नेपाली")
    assert (jobs_dir / "an_ok" / "pages" / "page-001.png").is_file()
    assert not (jobs_dir / "an_ok" / "inputs").exists()
    assert worker.active_job_ids == []
    # Re-processing a terminal job is a no-op claim.
    worker.process("an_ok")
    assert store.get_analysis("an_ok")["status"] == "completed"


def test_worker_unknown_job_is_ignored(store: Database, jobs_dir: Path) -> None:
    worker = JobWorker(store, jobs_dir)
    worker.process("an_missing")
    assert worker.active_job_ids == []
    assert store.get_analysis("an_missing") is None


def test_worker_failed_extraction(store: Database, jobs_dir: Path) -> None:
    worker = JobWorker(store, jobs_dir)
    _create(
        store,
        jobs_dir,
        "an_bad",
        primary=("invalid_utf8.txt", "text/invalid_utf8.txt"),
        rendered_pdf=None,
    )
    worker.process("an_bad")
    row = store.get_analysis("an_bad")
    assert row["status"] == "failed"
    assert row["error"]["code"] == "extraction_failed"
    assert "not valid UTF-8" in row["error"]["message"]
    assert not (jobs_dir / "an_bad").exists()
    assert worker.active_job_ids == []


def test_worker_cancel_during_run(store: Database, jobs_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    worker = JobWorker(store, jobs_dir)
    _create(store, jobs_dir, "an_cancel")

    def fake_pipeline(payload, artifact_dir, *, checkpoint=None):
        store.request_cancel("an_cancel", now=utc_now_iso())
        assert checkpoint is not None
        checkpoint("unicode")
        raise AssertionError("checkpoint should have raised")

    monkeypatch.setattr(jobs, "run_pipeline", fake_pipeline)
    worker.process("an_cancel")
    row = store.get_analysis("an_cancel")
    assert row["status"] == "cancelled"
    assert row["cancel_requested"] is True
    assert not (jobs_dir / "an_cancel").exists()
    assert worker.active_job_ids == []


def test_worker_timeout(store: Database, jobs_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    worker = JobWorker(store, jobs_dir)
    _create(store, jobs_dir, "an_slow", settings=Settings(timeout_seconds=5))
    clock = {"calls": 0}

    def fake_monotonic() -> float:
        clock["calls"] += 1
        return 0.0 if clock["calls"] == 1 else 1000.0

    def fake_pipeline(payload, artifact_dir, *, checkpoint=None):
        assert checkpoint is not None
        checkpoint("unicode")
        raise AssertionError("checkpoint should have raised")

    monkeypatch.setattr(jobs.time, "monotonic", fake_monotonic)
    monkeypatch.setattr(jobs, "run_pipeline", fake_pipeline)
    worker.process("an_slow")
    row = store.get_analysis("an_slow")
    assert row["status"] == "failed"
    assert row["error"]["code"] == "timeout"
    assert "5 seconds" in row["error"]["message"]
    assert not (jobs_dir / "an_slow").exists()


def test_worker_missing_saved_upload_fails_cleanly(store: Database, jobs_dir: Path) -> None:
    _create(store, jobs_dir, "an_gone")
    (jobs_dir / "an_gone" / "inputs" / "primary.bin").unlink()
    JobWorker(store, jobs_dir).process("an_gone")
    row = store.get_analysis("an_gone")
    assert row["status"] == "failed"
    assert row["error"]["code"] == "extraction_failed"
    assert "missing" in row["error"]["message"]


def test_worker_start_stop_and_queue(store: Database, jobs_dir: Path) -> None:
    worker = JobWorker(store, jobs_dir, workers=2)
    worker.start()
    worker.start()  # idempotent while threads are alive
    assert worker.alive_workers == 2
    _create(store, jobs_dir, "an_threaded")
    worker.submit("an_threaded")
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        if store.get_analysis("an_threaded")["status"] in {"completed", "failed", "cancelled"}:
            break
        time.sleep(0.05)
    assert store.get_analysis("an_threaded")["status"] == "completed"
    worker.stop(timeout=5.0)
    assert worker.alive_workers == 0
    worker.stop(timeout=1.0)  # no-op


def test_job_timeout_error_is_exposed_for_tests() -> None:
    assert issubclass(JobTimeoutError, Exception)
