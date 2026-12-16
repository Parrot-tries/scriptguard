"""Background job queue and on-disk job layout for SCRIPTGUARD."""

from __future__ import annotations

import json
import logging
import os
import queue
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from scriptguard_core.config import Settings
from scriptguard_core.errors import CancelledError, ExtractionError, NotFoundError, ScriptGuardError
from scriptguard_core.utils import utc_now_iso
from scriptguard_document import InputFile, PipelineInput, run_pipeline

from .db import Database

logger = logging.getLogger("scriptguard_api.jobs")

ROLE_FILES = {
    "primary": "primary.bin",
    "rendered_pdf": "rendered_pdf.bin",
    "reference_document": "reference_document.bin",
    "reference_image": "reference_image.bin",
}
STAGE_PROGRESS: dict[str, float] = {
    "validate": 0.05,
    "ingest-primary": 0.12,
    "ingest-rendered-pdf": 0.16,
    "ingest-reference": 0.16,
    "extraction": 0.22,
    "unicode": 0.36,
    "shaping": 0.50,
    "pdf": 0.66,
    "comparison": 0.78,
    "rendering": 0.92,
    "finalize": 0.97,
}
ALLOWED_PAGE_FILE = __import__("re").compile(r"^(?:page-\d{3}|diff-page-\d{3})\.png$")


class JobTimeoutError(Exception):
    """Raised when a running analysis passes its configured time budget."""


def job_dir_for(jobs_dir: Path, analysis_id: str) -> Path:
    base = Path(jobs_dir).resolve()
    if not analysis_id or not all(ch.isascii() and (ch.isalnum() or ch in "-_") for ch in analysis_id):
        raise ValueError("Job path escaped the jobs directory.")
    candidate = (base / analysis_id).resolve()
    if base not in candidate.parents:
        raise ValueError("Job path escaped the jobs directory.")
    return candidate


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with open(temp, "wb") as handle:
            handle.write(data)
        os.replace(temp, path)
    finally:
        if temp.exists():
            try:
                temp.unlink()
            except OSError:
                pass


def save_job_inputs(jobs_dir: Path, analysis_id: str, uploads: dict[str, bytes]) -> None:
    """Persist role-tagged upload bytes under fixed internal filenames."""
    unknown = sorted(set(uploads) - set(ROLE_FILES))
    if unknown:
        raise ValueError(f"Unknown upload role: {unknown[0]}")
    directory = job_dir_for(jobs_dir, analysis_id) / "inputs"
    directory.mkdir(parents=True, exist_ok=False)
    for role, data in uploads.items():
        _atomic_write(directory / ROLE_FILES[role], data)


def remove_job_inputs(jobs_dir: Path, analysis_id: str) -> None:
    try:
        shutil.rmtree(job_dir_for(jobs_dir, analysis_id) / "inputs", ignore_errors=True)
    except ValueError:
        pass


def remove_job_dir(jobs_dir: Path, analysis_id: str) -> None:
    try:
        shutil.rmtree(job_dir_for(jobs_dir, analysis_id), ignore_errors=True)
    except (ValueError, OSError):
        pass


def write_texts(job_dir: Path, texts: dict[str, str | None]) -> None:
    payload = json.dumps(texts, ensure_ascii=False).encode("utf-8")
    _atomic_write(job_dir / "texts.json", payload)


def read_texts(job_dir: Path) -> dict[str, str | None] | None:
    path = job_dir / "texts.json"
    if not path.is_file():
        return None
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(loaded, dict):
        return None
    return {
        "primary": loaded.get("primary"),
        "source": loaded.get("source"),
        "pdf": loaded.get("pdf"),
    }


class JobWorker:
    """In-process worker pool consuming queued analysis IDs. CPU work runs off the event loop."""

    def __init__(self, store: Database, jobs_dir: Path, *, workers: int = 1):
        self.store = store
        self.jobs_dir = Path(jobs_dir)
        self.worker_count = max(1, int(workers))
        self._queue: "queue.Queue[str | None]" = queue.Queue()
        self._threads: list[threading.Thread] = []
        self._stop = threading.Event()
        self._lock = threading.Lock()
        self._active: set[str] = set()

    def start(self) -> None:
        if any(t.is_alive() for t in self._threads):
            return
        self._stop.clear()
        for index in range(self.worker_count):
            thread = threading.Thread(target=self._loop, name=f"scriptguard-worker-{index + 1}", daemon=True)
            thread.start()
            self._threads.append(thread)

    def stop(self, timeout: float = 10.0) -> None:
        self._stop.set()
        for _ in self._threads:
            self._queue.put(None)
        deadline = time.monotonic() + timeout
        for thread in self._threads:
            remaining = max(0.0, deadline - time.monotonic())
            thread.join(timeout=remaining)
        self._threads = [t for t in self._threads if t.is_alive()]

    def submit(self, analysis_id: str) -> None:
        self._queue.put(analysis_id)

    @property
    def alive_workers(self) -> int:
        return sum(1 for t in self._threads if t.is_alive())

    @property
    def active_job_ids(self) -> list[str]:
        with self._lock:
            return sorted(self._active)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                item = self._queue.get(timeout=0.1)
            except queue.Empty:
                continue
            try:
                if item is None:
                    return
                self.process(item)
            finally:
                self._queue.task_done()

    def process(self, analysis_id: str) -> None:
        """Claim and run one queued analysis. Never raises for job-level failures."""
        started = utc_now_iso()
        if not self.store.claim_analysis(analysis_id, started_at=started):
            return
        with self._lock:
            self._active.add(analysis_id)
        job_dir = job_dir_for(self.jobs_dir, analysis_id)
        try:
            row = self.store.get_analysis(analysis_id)
            if row is None:
                raise CancelledError("Analysis was removed before processing.")
            self._execute(analysis_id, row, job_dir)
        except CancelledError:
            self.store.mark_cancelled(analysis_id, completed_at=utc_now_iso())
            remove_job_dir(self.jobs_dir, analysis_id)
            logger.info("analysis %s cancelled", analysis_id)
        except JobTimeoutError as exc:
            self.store.mark_failed(
                analysis_id,
                error={
                    "code": "timeout",
                    "message": str(exc) or "Analysis exceeded its configured timeout.",
                    "details": {"reason": "timeout"},
                },
                completed_at=utc_now_iso(),
            )
            remove_job_dir(self.jobs_dir, analysis_id)
            logger.warning("analysis %s timed out", analysis_id)
        except ScriptGuardError as exc:
            payload = exc.to_dict()["error"]
            self.store.mark_failed(analysis_id, error=payload, completed_at=utc_now_iso())
            remove_job_dir(self.jobs_dir, analysis_id)
            logger.info("analysis %s failed with %s", analysis_id, exc.code)
        except Exception as exc:  # pragma: no cover - defensive path, covered by forced failure tests
            logger.exception("analysis %s failed unexpectedly", analysis_id)
            self.store.mark_failed(
                analysis_id,
                error={
                    "code": "internal_error",
                    "message": "Analysis failed because of an internal processing error.",
                    "details": {"exception": type(exc).__name__},
                },
                completed_at=utc_now_iso(),
            )
            remove_job_dir(self.jobs_dir, analysis_id)
        finally:
            remove_job_inputs(self.jobs_dir, analysis_id)
            with self._lock:
                self._active.discard(analysis_id)

    def _load_uploads(self, row: dict[str, Any], job_dir: Path) -> dict[str, InputFile]:
        inputs_dir = job_dir / "inputs"
        loaded: dict[str, InputFile] = {}
        for meta in row["inputs"]:
            role = str(meta.get("role", ""))
            if role not in ROLE_FILES:
                raise ExtractionError(f"Saved upload role '{role}' is not recognised.")
            path = inputs_dir / ROLE_FILES[role]
            if not path.is_file():
                raise ExtractionError(f"Saved upload for '{role}' is missing and the analysis can no longer run.")
            loaded[role] = InputFile(filename=str(meta.get("filename") or path.name), data=path.read_bytes())
        if "primary" not in loaded:
            raise ExtractionError("Saved primary upload is missing and the analysis can no longer run.")
        return loaded

    def _execute(self, analysis_id: str, row: dict[str, Any], job_dir: Path) -> None:
        settings = Settings.model_validate(row["settings"])
        deadline = time.monotonic() + float(settings.timeout_seconds)
        uploads = self._load_uploads(row, job_dir)

        def checkpoint(stage: str) -> None:
            cancel = self.store.cancellation_state(analysis_id)
            if cancel is None or cancel:
                raise CancelledError("Analysis was cancelled.")
            if time.monotonic() > deadline:
                raise JobTimeoutError(
                    f"Analysis exceeded the configured timeout of {settings.timeout_seconds} seconds."
                )
            progress = STAGE_PROGRESS.get(stage, 0.05)
            if not self.store.update_progress(analysis_id, stage, progress):
                raise CancelledError("Analysis is no longer active.")

        payload = PipelineInput(
            primary=uploads["primary"],
            rendered_pdf=uploads.get("rendered_pdf"),
            reference_document=uploads.get("reference_document"),
            reference_image=uploads.get("reference_image"),
            settings=settings,
            analysis_id=analysis_id,
        )
        pages_dir = job_dir / "pages"
        output = run_pipeline(payload, pages_dir, checkpoint=checkpoint)
        report = output.report

        # Last cancellation/timeout check before committing the result.
        cancel = self.store.cancellation_state(analysis_id)
        if cancel is None or cancel:
            raise CancelledError("Analysis was cancelled before the report was saved.")
        if time.monotonic() > deadline:
            raise JobTimeoutError(f"Analysis exceeded the configured timeout of {settings.timeout_seconds} seconds.")

        texts = {
            "primary": output.primary_text,
            "source": output.source_text,
            "pdf": output.pdf_text,
        }
        write_texts(job_dir, texts)
        saved = self.store.mark_completed(
            analysis_id,
            completed_at=utc_now_iso(),
            result_status=report.status.value,
            complete=report.complete,
            findings_count=len(report.findings),
            needs_ocr=report.extraction.needs_ocr,
            report_json=report.model_dump_json(),
        )
        if not saved:
            # Row was cancelled or deleted in the tiny window above.
            remove_job_dir(self.jobs_dir, analysis_id)
            raise CancelledError("Analysis was cancelled before the report was saved.")
        logger.info("analysis %s completed with status %s", analysis_id, report.status.value)


def validate_page_filename(filename: str) -> bool:
    return bool(ALLOWED_PAGE_FILE.fullmatch(filename or ""))
