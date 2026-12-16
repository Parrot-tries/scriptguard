"""FastAPI application for SCRIPTGUARD's local-first HTTP service."""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import FastAPI, File, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import ValidationError as PydanticValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from scriptguard_core import ENGINE_NAME, REPORT_SCHEMA, __version__
from scriptguard_core.config import Settings
from scriptguard_core.errors import (
    ConflictError,
    FileTooLargeError,
    NotFoundError,
    ScriptGuardError,
    ValidationError,
)
from scriptguard_core.models import Report
from scriptguard_core.reporting import report_to_html, report_to_json, report_to_summary
from scriptguard_core.utils import ensure_within, new_id, sha256_bytes, utc_now_iso
from scriptguard_document import InputFile, PipelineInput, preflight_submission

from .config import ApiConfig
from .db import Database
from .jobs import (
    JobWorker,
    job_dir_for,
    read_texts,
    remove_job_dir,
    remove_job_inputs,
    save_job_inputs,
    validate_page_filename,
)
from .schemas import CompareRequest
from .service import run_comparison

logger = logging.getLogger("scriptguard_api")

STATUS_FILTER = Literal["queued", "running", "completed", "failed", "cancelled"]
REPORT_FORMAT = Literal["json", "html", "summary"]
REPORT_MEDIA = {
    "json": "application/json",
    "html": "text/html; charset=utf-8",
    "summary": "text/plain; charset=utf-8",
}
REPORT_EXT = {"json": "json", "html": "html", "summary": "txt"}


def _store(request: Request) -> Database:
    return request.app.state.store


def _worker(request: Request) -> JobWorker:
    return request.app.state.worker


def _config(request: Request) -> ApiConfig:
    return request.app.state.config


def _clean_upload_name(raw: str | None) -> str:
    base = (raw or "").replace("\\", "/").split("/")[-1].strip()
    base = "".join(ch for ch in base if ch.isprintable() and ch not in '<>:"|?*').strip(". ")
    if len(base) > 180:
        suffix = Path(base).suffix[:16]
        base = base[: 180 - len(suffix)] + suffix
    return base


async def _read_upload(
    upload: UploadFile | None,
    *,
    field_name: str,
    role_label: str,
    max_bytes: int,
    required: bool = False,
) -> tuple[str, bytes] | None:
    if upload is None:
        if required:
            raise ValidationError(f"A {role_label} file is required in the '{field_name}' field.")
        return None
    filename = _clean_upload_name(upload.filename)
    if not filename:
        await upload.close()
        if required:
            raise ValidationError(f"A {role_label} file is required in the '{field_name}' field.")
        return None
    data = bytearray()
    try:
        while True:
            chunk = await upload.read(64 * 1024)
            if not chunk:
                break
            data.extend(chunk)
            if len(data) > max_bytes:
                raise FileTooLargeError(
                    f"{role_label.capitalize()} '{filename}' exceeds the configured upload limit of {max_bytes // (1024 * 1024)} MB."
                )
    finally:
        await upload.close()
    return filename, bytes(data)


def _primary_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "filename": row["primary_filename"],
        "format": row["primary_format"],
        "size_bytes": row["primary_size_bytes"],
        "sha256": row["primary_sha256"],
    }


def _summary_dict(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": row.get("result_status"),
        "complete": row.get("complete"),
        "findings_count": row.get("findings_count"),
        "needs_ocr": row.get("needs_ocr"),
    }


def _links(analysis_id: str) -> dict[str, str]:
    base = f"/api/analyses/{analysis_id}"
    return {
        "self": base,
        "pages": f"{base}/pages",
        "report_json": f"{base}/report?format=json",
        "report_html": f"{base}/report?format=html",
        "report_summary": f"{base}/report?format=summary",
    }


def _summary_item(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": row["id"],
        "status": row["status"],
        "stage": row["stage"],
        "progress": row["progress"],
        "created_at": row["created_at"],
        "started_at": row.get("started_at"),
        "completed_at": row.get("completed_at"),
        "primary": _primary_dict(row),
        "summary": _summary_dict(row),
        "links": _links(row["id"]),
    }


def _detail(store: Database, row: dict[str, Any], jobs_dir: Path) -> dict[str, Any]:
    analysis_id = row["id"]
    report: dict[str, Any] | None = None
    if row.get("report_json"):
        try:
            report = json.loads(row["report_json"])
        except ValueError:
            report = None
    texts: dict[str, Any] | None = None
    if row["status"] == "completed":
        try:
            texts = read_texts(job_dir_for(jobs_dir, analysis_id))
        except ValueError:
            texts = None

    pages: list[dict[str, Any]] = []
    reference_diff: dict[str, Any] | None = None
    if isinstance(report, dict):
        assets = report.get("assets") or {}
        for page in assets.get("render_pages") or []:
            filename = page.get("filename") if isinstance(page, dict) else None
            if isinstance(filename, str) and validate_page_filename(filename):
                pages.append(
                    {
                        "page": page.get("page"),
                        "filename": filename,
                        "url": f"/api/analyses/{analysis_id}/pages/{filename}",
                        "width": page.get("width"),
                        "height": page.get("height"),
                    }
                )
        diff_name = assets.get("reference_diff")
        if isinstance(diff_name, str) and validate_page_filename(diff_name):
            reference_diff = {
                "filename": diff_name,
                "url": f"/api/analyses/{analysis_id}/pages/{diff_name}",
            }
    return {
        "id": analysis_id,
        "status": row["status"],
        "stage": row["stage"],
        "progress": row["progress"],
        "created_at": row["created_at"],
        "started_at": row.get("started_at"),
        "completed_at": row.get("completed_at"),
        "cancel_requested": row.get("cancel_requested", False),
        "primary": _primary_dict(row),
        "inputs": row.get("inputs", []),
        "settings": row.get("settings", {}),
        "summary": _summary_dict(row),
        "error": row.get("error"),
        "report": report,
        "texts": texts,
        "assets": {"pages": pages, "reference_diff": reference_diff},
        "links": _links(analysis_id),
    }


def _validation_details(exc: RequestValidationError) -> list[dict[str, Any]]:
    details: list[dict[str, Any]] = []
    for error in exc.errors()[:20]:
        details.append(
            {
                "loc": [str(part) for part in error.get("loc", [])],
                "msg": str(error.get("msg", "Invalid value.")),
                "type": str(error.get("type", "value_error")),
            }
        )
    return details


def create_app(
    data_dir: str | Path | None = None,
    *,
    start_worker: bool = True,
    workers: int | None = None,
) -> FastAPI:
    """Create the API app. Tests may pass a temporary data_dir and worker count."""
    config = ApiConfig.from_env(data_dir=data_dir, workers=workers)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        config.data_dir.mkdir(parents=True, exist_ok=True)
        config.jobs_dir.mkdir(parents=True, exist_ok=True)
        store = Database(config.db_path)
        applied = store.migrate()
        if applied:
            logger.info("applied database migrations: %s", applied)
        worker = JobWorker(store, config.jobs_dir, workers=config.workers)
        app.state.store = store
        app.state.worker = worker
        app.state.config = config
        pending = store.recover_pending(now=utc_now_iso())
        worker_started = False
        if start_worker:
            worker.start()
            worker_started = True
            for analysis_id in pending:
                worker.submit(analysis_id)
        app.state.worker_started = worker_started
        try:
            yield
        finally:
            worker.stop(timeout=15.0)

    app = FastAPI(
        title="SCRIPTGUARD API",
        version=__version__,
        description=(
            "Local-first multilingual document integrity service. Upload TXT, DOCX, HTML, or PDF files; "
            "SCRIPTGUARD extracts text, analyses Unicode and Devanagari shaping, inspects PDF fonts and text layers, "
            "compares source against extracted text, rasterizes previews, and returns evidence-backed JSON/HTML/summary reports. "
            "No OCR, PDF generation, semantic comparison, or fake AI analysis is performed. The service binds to localhost "
            "and has no built-in authentication; do not expose it directly to untrusted networks."
        ),
        docs_url="/api/docs",
        openapi_url="/api/openapi.json",
        redoc_url=None,
        lifespan=lifespan,
    )
    app.state.config = config

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if (request.url.path == "/api" or request.url.path.startswith("/api/")) and "cache-control" not in response.headers:
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(ScriptGuardError)
    async def handle_domain_error(request: Request, exc: ScriptGuardError):
        return JSONResponse(status_code=exc.status_code, content=exc.to_dict())

    @app.exception_handler(RequestValidationError)
    async def handle_request_validation(request: Request, exc: RequestValidationError):
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "request_validation_error",
                    "message": "The request could not be validated.",
                    "details": {"issues": _validation_details(exc)},
                }
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(request: Request, exc: StarletteHTTPException):
        detail = exc.detail if isinstance(exc.detail, str) else "Request failed."
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": "http_error", "message": detail, "details": {"status": exc.status_code}}},
            headers=getattr(exc, "headers", None),
        )

    @app.exception_handler(Exception)
    async def handle_unexpected(request: Request, exc: Exception):
        logger.exception("Unhandled API error on %s %s", request.method, request.url.path)
        return JSONResponse(
            status_code=500,
            content={
                "error": {
                    "code": "internal_error",
                    "message": "An unexpected internal error occurred.",
                    "details": {"exception": type(exc).__name__},
                }
            },
        )

    # --- Service metadata and health --------------------------------------

    @app.get("/api", tags=["service"], summary="Service index")
    async def api_index() -> dict[str, Any]:
        return {
            "service": ENGINE_NAME,
            "version": __version__,
            "report_schema": REPORT_SCHEMA,
            "docs": "/api/docs",
            "openapi": "/api/openapi.json",
            "health": "/api/health",
        }

    @app.get("/api/health", tags=["service"], summary="Health and worker status")
    async def health(request: Request):
        store = _store(request)
        worker = _worker(request)
        db_ok = store.health()
        body = {
            "status": "ok" if db_ok else "degraded",
            "service": ENGINE_NAME,
            "version": __version__,
            "report_schema": REPORT_SCHEMA,
            "database": "ok" if db_ok else "unavailable",
            "worker_alive": worker.alive_workers,
            "workers_configured": worker.worker_count,
            "worker_started": bool(getattr(request.app.state, "worker_started", False)),
            "active_jobs": worker.active_job_ids,
            "queue_depth": store.queue_depth() if db_ok else 0,
            "time": utc_now_iso(),
        }
        if not db_ok:
            return JSONResponse(status_code=503, content=body)
        return body

    # --- Settings ---------------------------------------------------------

    @app.get("/api/settings", tags=["settings"], summary="Get active analysis settings", response_model=Settings)
    async def get_settings(request: Request) -> Settings:
        return _store(request).get_settings()

    @app.put("/api/settings", tags=["settings"], summary="Update analysis settings", response_model=Settings)
    async def put_settings(request: Request, settings: Settings) -> Settings:
        return await asyncio.to_thread(_store(request).save_settings, settings, updated_at=utc_now_iso())

    # --- Analyses ---------------------------------------------------------

    @app.post(
        "/api/analyses",
        tags=["analyses"],
        summary="Upload a document and queue an analysis",
        status_code=202,
        description=(
            "Multipart upload using the field `document` for the primary TXT, DOCX, HTML, or PDF. Optional companions: "
            "`rendered_pdf` (only when primary is TXT/DOCX/HTML), `reference_document` (only when primary is PDF), "
            "and `reference_image` (PNG/JPEG; requires a PDF to render). Returns 202 with an analysis id. "
            "Processing continues in the background; poll GET /api/analyses/{id}."
        ),
    )
    async def create_analysis(
        request: Request,
        document: UploadFile = File(..., description="Primary document: .txt, .docx, .html, .htm, or .pdf"),
        rendered_pdf: UploadFile | None = File(default=None, description="Optional exported PDF for a TXT/DOCX/HTML primary"),
        reference_document: UploadFile | None = File(default=None, description="Optional independent source for a PDF primary"),
        reference_image: UploadFile | None = File(default=None, description="Optional reference PNG/JPEG for page-1 visual comparison"),
    ):
        store = _store(request)
        config = _config(request)
        settings = store.get_settings()
        max_bytes = settings.max_upload_mb * 1024 * 1024

        primary = await _read_upload(
            document, field_name="document", role_label="primary document", max_bytes=max_bytes, required=True
        )
        assert primary is not None
        others: dict[str, tuple[str, bytes] | None] = {}
        for field_name, role_label in (
            ("rendered_pdf", "rendered PDF"),
            ("reference_document", "reference document"),
            ("reference_image", "reference image"),
        ):
            upload = {"rendered_pdf": rendered_pdf, "reference_document": reference_document, "reference_image": reference_image}[field_name]
            others[field_name] = await _read_upload(
                upload, field_name=field_name, role_label=role_label, max_bytes=max_bytes, required=False
            )

        def to_input(pair: tuple[str, bytes] | None) -> InputFile | None:
            return InputFile(pair[0], pair[1]) if pair is not None else None

        payload = PipelineInput(
            primary=InputFile(primary[0], primary[1]),
            rendered_pdf=to_input(others["rendered_pdf"]),
            reference_document=to_input(others["reference_document"]),
            reference_image=to_input(others["reference_image"]),
            settings=settings,
        )
        # Validate roles, formats, magic bytes, image decodability, and limits before queueing.
        resolved = preflight_submission(payload)
        analysis_id = new_id("an")
        inputs_meta = [
            {
                "role": role,
                "filename": file.filename,
                "format": fmt,
                "size_bytes": len(file.data),
                "sha256": sha256_bytes(file.data),
            }
            for role, file, fmt in resolved.roles
        ]
        uploads_to_save = {role: file.data for role, file, _fmt in resolved.roles}
        try:
            await asyncio.to_thread(save_job_inputs, config.jobs_dir, analysis_id, uploads_to_save)
            row = await asyncio.to_thread(
                store.create_analysis,
                analysis_id=analysis_id,
                created_at=utc_now_iso(),
                primary=inputs_meta[0],
                inputs=inputs_meta,
                settings=settings,
            )
        except Exception:
            remove_job_dir(config.jobs_dir, analysis_id)
            raise
        if getattr(request.app.state, "worker_started", False):
            _worker(request).submit(analysis_id)
        detail = _detail(store, row, config.jobs_dir)
        return JSONResponse(
            status_code=202,
            content=detail,
            headers={"Location": f"/api/analyses/{analysis_id}"},
        )

    @app.get("/api/analyses", tags=["analyses"], summary="List analyses (history)")
    async def list_analyses(
        request: Request,
        limit: int = Query(default=20, ge=1, le=100),
        offset: int = Query(default=0, ge=0),
        status: STATUS_FILTER | None = Query(default=None),
    ) -> dict[str, Any]:
        store = _store(request)
        rows, total = await asyncio.to_thread(store.list_analyses, limit=limit, offset=offset, status=status)
        return {"items": [_summary_item(r) for r in rows], "total": total, "limit": limit, "offset": offset}

    @app.get("/api/analyses/{analysis_id}", tags=["analyses"], summary="Get analysis state, report, and extracted texts")
    async def get_analysis(request: Request, analysis_id: str) -> dict[str, Any]:
        store = _store(request)
        row = await asyncio.to_thread(store.get_analysis, analysis_id)
        if row is None:
            raise NotFoundError(f"Analysis '{analysis_id}' was not found.")
        return _detail(store, row, _config(request).jobs_dir)

    @app.post("/api/analyses/{analysis_id}/cancel", tags=["analyses"], summary="Cancel a queued or running analysis")
    async def cancel_analysis(request: Request, analysis_id: str) -> dict[str, Any]:
        store = _store(request)
        await asyncio.to_thread(store.request_cancel, analysis_id, now=utc_now_iso())
        row = store.get_analysis(analysis_id)
        if row is None:
            raise NotFoundError(f"Analysis '{analysis_id}' was not found.")
        return _detail(store, row, _config(request).jobs_dir)

    @app.delete("/api/analyses/{analysis_id}", tags=["analyses"], summary="Delete an analysis and its artifacts", status_code=204)
    async def delete_analysis(request: Request, analysis_id: str):
        store = _store(request)
        config = _config(request)
        deleted = await asyncio.to_thread(store.delete_analysis, analysis_id)
        if not deleted:
            raise NotFoundError(f"Analysis '{analysis_id}' was not found.")
        await asyncio.to_thread(remove_job_inputs, config.jobs_dir, analysis_id)
        await asyncio.to_thread(remove_job_dir, config.jobs_dir, analysis_id)
        return Response(status_code=204)

    @app.get(
        "/api/analyses/{analysis_id}/report",
        tags=["analyses"],
        summary="Download the completed report as JSON, HTML, or a plain-text summary",
    )
    async def get_report(
        request: Request,
        analysis_id: str,
        report_format: REPORT_FORMAT = Query(default="json", alias="format"),
        download: bool = Query(default=False, description="Set true to send Content-Disposition: attachment"),
    ):
        store = _store(request)
        row = await asyncio.to_thread(store.get_analysis, analysis_id)
        if row is None:
            raise NotFoundError(f"Analysis '{analysis_id}' was not found.")
        if row["status"] != "completed" or not row.get("report_json"):
            raise ConflictError(f"Analysis '{analysis_id}' is {row['status']} and has no completed report yet.")
        try:
            report = Report.model_validate_json(row["report_json"])
        except PydanticValidationError as exc:
            raise ScriptGuardError("Stored report could not be read.", code="report_corrupt", status_code=500) from exc
        if report_format == "json":
            content = report_to_json(report)
        elif report_format == "html":
            content = report_to_html(report)
        else:
            content = report_to_summary(report)
        disposition = "attachment" if download else "inline"
        headers = {"Content-Disposition": f'{disposition}; filename="scriptguard-{analysis_id}.{REPORT_EXT[report_format]}"'}
        return Response(content=content, media_type=REPORT_MEDIA[report_format], headers=headers)

    @app.get(
        "/api/analyses/{analysis_id}/pages/{filename}",
        tags=["analyses"],
        summary="Fetch a rendered page preview or the reference diff image",
        response_class=FileResponse,
    )
    async def get_page(request: Request, analysis_id: str, filename: str):
        store = _store(request)
        config = _config(request)
        if not validate_page_filename(filename):
            raise NotFoundError("Preview image was not found.")
        row = await asyncio.to_thread(store.get_analysis, analysis_id, include_report=False)
        if row is None or row["status"] != "completed":
            raise NotFoundError("Preview image was not found.")
        try:
            pages_dir = (job_dir_for(config.jobs_dir, analysis_id) / "pages").resolve()
            candidate = (pages_dir / filename).resolve()
        except ValueError as exc:
            raise NotFoundError("Preview image was not found.") from exc
        if not ensure_within(pages_dir, candidate) or not candidate.is_file():
            raise NotFoundError("Preview image was not found.")
        return FileResponse(
            candidate,
            media_type="image/png",
            filename=filename,
            content_disposition_type="inline",
            headers={"Cache-Control": "private, max-age=300"},
        )

    # --- Comparison endpoint ---------------------------------------------

    @app.post("/api/compare", tags=["comparison"], summary="Compare original and extracted text directly")
    async def compare_endpoint(request: Request, payload: CompareRequest) -> dict[str, Any]:
        del request
        return await asyncio.to_thread(run_comparison, payload.original, payload.extracted, payload.mode)

    return app
