"""HTTP API integration tests using FastAPI's TestClient and real fixture files."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from scriptguard_api.app import create_app
from scriptguard_core import __version__ as VERSION
from scriptguard_core.config import Settings

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"
TERMINAL = {"completed", "failed", "cancelled"}
CHECK_ORDER = [
    "extraction",
    "unicode",
    "shaping",
    "pdf_structure",
    "pdf_fonts",
    "pdf_text",
    "comparison",
    "rendering",
    "visual_regression",
]


# --- helpers ------------------------------------------------------------


def _bytes(rel: str) -> bytes:
    return (FIXTURES / rel).read_bytes()


def _upload(client: TestClient, primary: str | None, **roles: str):
    files: list[tuple[str, tuple[str, bytes, str]]] = []
    if primary is not None:
        files.append(("document", (Path(primary).name, _bytes(primary), "application/octet-stream")))
    for field in ("rendered_pdf", "reference_document", "reference_image"):
        rel = roles.get(field)
        if rel is not None:
            files.append((field, (Path(rel).name, _bytes(rel), "application/octet-stream")))
    return client.post("/api/analyses", files=files or None)


def _wait(client: TestClient, analysis_id: str, timeout: float = 60.0) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    last: dict[str, Any] | None = None
    while time.monotonic() < deadline:
        response = client.get(f"/api/analyses/{analysis_id}")
        assert response.status_code == 200, response.text
        last = response.json()
        if last["status"] in TERMINAL:
            return last
        time.sleep(0.05)
    raise AssertionError(f"analysis {analysis_id} did not finish; last={last and last['status']}")


def _error(response) -> dict[str, Any]:
    body = response.json()
    assert set(body) == {"error"}, body
    error = body["error"]
    assert set(error) == {"code", "message", "details"}, error
    assert isinstance(error["message"], str) and error["message"]
    return error


def _assert_security_headers(response) -> None:
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-frame-options"] == "DENY"
    assert "camera=()" in response.headers["permissions-policy"]


@pytest.fixture()
def client(tmp_path: Path):
    app = create_app(data_dir=tmp_path / "data", start_worker=True, workers=1)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def idle_client(tmp_path: Path):
    app = create_app(data_dir=tmp_path / "data-idle", start_worker=False, workers=1)
    with TestClient(app) as test_client:
        yield test_client


# --- service metadata ---------------------------------------------------


def test_service_index_health_and_docs(client: TestClient) -> None:
    index = client.get("/api")
    assert index.status_code == 200
    body = index.json()
    assert body["service"] == "scriptguard"
    assert body["version"] == VERSION
    assert body["report_schema"] == "scriptguard.report.v1"
    assert body["docs"] == "/api/docs"
    assert body["openapi"] == "/api/openapi.json"
    assert body["health"] == "/api/health"
    _assert_security_headers(index)
    assert index.headers["cache-control"] == "no-store"

    health = client.get("/api/health")
    assert health.status_code == 200
    h = health.json()
    assert h["status"] == "ok"
    assert h["service"] == "scriptguard"
    assert h["database"] == "ok"
    assert h["worker_alive"] == 1
    assert h["workers_configured"] == 1
    assert h["worker_started"] is True
    assert h["active_jobs"] == []
    assert h["queue_depth"] == 0
    assert h["time"].endswith("Z")
    _assert_security_headers(health)

    docs = client.get("/api/docs")
    assert docs.status_code == 200
    assert "text/html" in docs.headers["content-type"]
    schema = client.get("/api/openapi.json")
    assert schema.status_code == 200
    paths = schema.json()["paths"]
    for path in (
        "/api/health",
        "/api/settings",
        "/api/analyses",
        "/api/analyses/{analysis_id}",
        "/api/analyses/{analysis_id}/cancel",
        "/api/analyses/{analysis_id}/report",
        "/api/analyses/{analysis_id}/pages/{filename}",
        "/api/compare",
    ):
        assert path in paths


def test_idle_worker_reports_not_started(idle_client: TestClient) -> None:
    h = idle_client.get("/api/health").json()
    assert h["status"] == "ok"
    assert h["worker_started"] is False
    assert h["worker_alive"] == 0
    assert h["queue_depth"] == 0


def test_unknown_route_and_wrong_method_use_error_envelope(client: TestClient) -> None:
    missing = client.get("/api/does-not-exist")
    assert missing.status_code == 404
    err = _error(missing)
    assert err["code"] == "http_error"
    assert err["details"]["status"] == 404
    _assert_security_headers(missing)

    wrong = client.delete("/api/health")
    assert wrong.status_code == 405
    assert _error(wrong)["code"] == "http_error"


# --- settings -----------------------------------------------------------


def test_settings_roundtrip_and_validation(client: TestClient) -> None:
    initial = client.get("/api/settings")
    assert initial.status_code == 200
    assert initial.json() == Settings().model_dump()

    payload = Settings().model_dump()
    payload.update(
        {
            "render_dpi": 72,
            "max_preview_pages": 3,
            "reference_diff_threshold": 0.05,
            "max_upload_mb": 8,
            "timeout_seconds": 30,
        }
    )
    updated = client.put("/api/settings", json=payload)
    assert updated.status_code == 200
    assert updated.json() == payload
    assert client.get("/api/settings").json() == payload

    # Persisted values also show up on subsequent analyses.
    bad = client.put("/api/settings", json={**payload, "render_dpi": 9999})
    assert bad.status_code == 422
    err = _error(bad)
    assert err["code"] == "request_validation_error"
    assert any("render_dpi" in issue["loc"] for issue in err["details"]["issues"])

    extra = client.put("/api/settings", json={**payload, "unknown_setting": 1})
    assert extra.status_code == 422
    assert _error(extra)["code"] == "request_validation_error"

    not_json = client.put("/api/settings", content=b"not json", headers={"content-type": "application/json"})
    assert not_json.status_code == 422
    assert _error(not_json)["code"] == "request_validation_error"

    # Failed updates must not overwrite the stored settings.
    assert client.get("/api/settings").json() == payload


def test_settings_change_affects_rendered_page(client: TestClient) -> None:
    payload = Settings().model_dump()
    payload["render_dpi"] = 48
    assert client.put("/api/settings", json=payload).status_code == 200
    created = _upload(client, "text/nepali_clean.txt", rendered_pdf="pdf/clean_noto.pdf")
    assert created.status_code == 202
    detail = _wait(client, created.json()["id"])
    assert detail["status"] == "completed"
    rendering = detail["report"]["rendering"]
    assert rendering["dpi"] == 48
    page = rendering["pages"][0]
    assert (page["width"], page["height"]) == (397, 562)


# --- clean and failing analyses ----------------------------------------


def test_clean_txt_with_rendered_pdf_end_to_end(client: TestClient) -> None:
    created = _upload(client, "text/nepali_clean.txt", rendered_pdf="pdf/clean_noto.pdf")
    assert created.status_code == 202
    _assert_security_headers(created)
    assert created.headers["cache-control"] == "no-store"
    body = created.json()
    analysis_id = body["id"]
    assert analysis_id.startswith("an_") and len(analysis_id) == 19
    assert created.headers["location"] == f"/api/analyses/{analysis_id}"
    assert body["links"]["self"] == f"/api/analyses/{analysis_id}"
    assert body["links"]["pages"] == f"/api/analyses/{analysis_id}/pages"
    assert body["links"]["report_json"] == f"/api/analyses/{analysis_id}/report?format=json"
    assert body["primary"] == {
        "filename": "nepali_clean.txt",
        "format": "txt",
        "size_bytes": (FIXTURES / "text" / "nepali_clean.txt").stat().st_size,
        "sha256": body["primary"]["sha256"],
    }
    assert len(body["primary"]["sha256"]) == 64
    assert [i["role"] for i in body["inputs"]] == ["primary", "rendered_pdf"]
    assert [i["format"] for i in body["inputs"]] == ["txt", "pdf"]
    assert body["settings"] == Settings().model_dump()

    detail = _wait(client, analysis_id)
    assert detail["status"] == "completed"
    assert detail["stage"] == "completed"
    assert detail["progress"] == 1.0
    assert detail["completed_at"] is not None
    assert detail["started_at"] is not None
    assert detail["cancel_requested"] is False
    assert detail["error"] is None
    assert detail["summary"] == {
        "status": "PASS",
        "complete": True,
        "findings_count": 0,
        "needs_ocr": False,
    }

    report = detail["report"]
    assert report["schema_version"] == "scriptguard.report.v1"
    assert report["analysis_id"] == analysis_id
    assert report["status"] == "PASS"
    assert report["complete"] is True
    assert [c["id"] for c in report["checks"]] == CHECK_ORDER
    assert {c["id"]: c["status"] for c in report["checks"]} == {
        "extraction": "PASS",
        "unicode": "PASS",
        "shaping": "PASS",
        "pdf_structure": "PASS",
        "pdf_fonts": "PASS",
        "pdf_text": "PASS",
        "comparison": "PASS",
        "rendering": "PASS",
        "visual_regression": "NOT_TESTED",
    }
    assert report["findings"] == []
    assert report["comparison"]["exact_equal"] is True
    assert report["extraction"]["needs_ocr"] is False
    assert report["unsupported_checks"]
    assert any("ocr" in item["id"] for item in report["unsupported_checks"])

    clean_text = json.loads((FIXTURES / "expected" / "manifest.json").read_text(encoding="utf-8"))["clean_primary_text"]
    assert detail["texts"] == {"primary": clean_text, "source": clean_text, "pdf": clean_text}

    assert detail["assets"]["reference_diff"] is None
    pages = detail["assets"]["pages"]
    assert len(pages) == 1
    assert pages[0]["filename"] == "page-001.png"
    assert pages[0]["page"] == 1
    assert pages[0]["url"] == f"/api/analyses/{analysis_id}/pages/page-001.png"
    assert (pages[0]["width"], pages[0]["height"]) == (794, 1123)

    page = client.get(pages[0]["url"])
    assert page.status_code == 200
    assert page.headers["content-type"] == "image/png"
    assert page.content.startswith(b"\x89PNG\r\n\x1a\n")
    assert "private" in page.headers["cache-control"]
    assert "inline" in page.headers["content-disposition"]

    # Missing or disallowed preview names return the JSON envelope.
    for bad in ("diff-page-001.png", "page-002.png", "evil.png"):
        missing = client.get(f"/api/analyses/{analysis_id}/pages/{bad}")
        assert missing.status_code == 404, bad
        assert _error(missing)["code"] == "not_found"
    # Encoded slashes are rejected by routing before the handler; still a 404 envelope.
    traversal = client.get(f"/api/analyses/{analysis_id}/pages/..%2F..%2Fscriptguard.sqlite3")
    assert traversal.status_code == 404
    assert _error(traversal)["code"] in {"not_found", "http_error"}

    # Report downloads.
    report_json = client.get(f"/api/analyses/{analysis_id}/report")
    assert report_json.status_code == 200
    assert report_json.headers["content-type"].startswith("application/json")
    assert "inline" in report_json.headers["content-disposition"]
    assert f"scriptguard-{analysis_id}.json" in report_json.headers["content-disposition"]
    parsed = report_json.json()
    assert parsed == report

    report_html = client.get(f"/api/analyses/{analysis_id}/report?format=html&download=true")
    assert report_html.status_code == 200
    assert report_html.headers["content-type"].startswith("text/html")
    assert report_html.headers["content-disposition"].startswith("attachment;")
    assert f"scriptguard-{analysis_id}.html" in report_html.headers["content-disposition"]
    assert "<html" in report_html.text.lower()
    assert "PASS" in report_html.text

    summary = client.get(f"/api/analyses/{analysis_id}/report?format=summary&download=1")
    assert summary.status_code == 200
    assert summary.headers["content-type"].startswith("text/plain")
    assert summary.headers["content-disposition"].startswith("attachment;")
    assert f"scriptguard-{analysis_id}.txt" in summary.headers["content-disposition"]
    assert "PASS" in summary.text

    invalid_format = client.get(f"/api/analyses/{analysis_id}/report?format=xml")
    assert invalid_format.status_code == 422
    assert _error(invalid_format)["code"] == "request_validation_error"


def test_altered_pdf_fails_comparison(client: TestClient) -> None:
    created = _upload(client, "text/nepali_clean.txt", rendered_pdf="pdf/nepali_altered.pdf")
    assert created.status_code == 202
    detail = _wait(client, created.json()["id"])
    assert detail["status"] == "completed"
    assert detail["summary"] == {"status": "FAIL", "complete": True, "findings_count": 1, "needs_ocr": False}
    report = detail["report"]
    assert report["status"] == "FAIL"
    assert len(report["findings"]) == 1
    finding = report["findings"][0]
    assert finding["code"] == "extracted-text-mismatch"
    assert finding["severity"] == "FAIL"
    assert finding["check_id"] == "comparison"
    checks = {c["id"]: c["status"] for c in report["checks"]}
    assert checks["comparison"] == "FAIL"
    assert checks["unicode"] == "PASS"
    assert report["comparison"]["stats"]["deleted"] == 1
    assert report["comparison"]["diffs"][0]["kind"] == "delete"
    # primary/source text stays clean; only the PDF extraction is altered.
    manifest = json.loads((FIXTURES / "expected" / "manifest.json").read_text(encoding="utf-8"))
    assert detail["texts"]["primary"] == manifest["clean_primary_text"]
    assert detail["texts"]["source"] == manifest["clean_primary_text"]
    assert detail["texts"]["pdf"] == manifest["altered_primary_text"]

    failed_ledger = client.get("/api/analyses?status=completed")
    assert failed_ledger.status_code == 200
    assert failed_ledger.json()["total"] == 1
    assert failed_ledger.json()["items"][0]["summary"]["status"] == "FAIL"


def test_ocr_scan_pdf_is_not_tested_and_incomplete(client: TestClient) -> None:
    created = _upload(client, "pdf/nepali_ocr_scan.pdf")
    assert created.status_code == 202
    detail = _wait(client, created.json()["id"])
    assert detail["status"] == "completed"
    assert detail["summary"] == {"status": "NOT_TESTED", "complete": False, "findings_count": 1, "needs_ocr": True}
    report = detail["report"]
    assert report["status"] == "NOT_TESTED"
    assert report["complete"] is False
    assert report["extraction"]["needs_ocr"] is True
    checks = {c["id"]: c["status"] for c in report["checks"]}
    assert checks == {
        "extraction": "NOT_TESTED",
        "unicode": "NOT_TESTED",
        "shaping": "NOT_TESTED",
        "pdf_structure": "PASS",
        "pdf_fonts": "NOT_TESTED",
        "pdf_text": "NOT_TESTED",
        "comparison": "NOT_TESTED",
        "rendering": "PASS",
        "visual_regression": "NOT_TESTED",
    }
    finding = report["findings"][0]
    assert finding["code"] == "ocr-required"
    assert finding["severity"] == "WARNING"
    assert finding["check_id"] == "pdf_text"
    assert detail["texts"]["primary"] == ""
    assert detail["texts"]["source"] is None
    # Preview pages are still rasterized even though no text layer exists.
    assert len(detail["assets"]["pages"]) == 1
    preview = client.get(detail["assets"]["pages"][0]["url"])
    assert preview.status_code == 200
    # The rendered comparison check is not tested without a source document.
    assert report["checks"][7]["status"] == "PASS"
    assert report["checks"][8]["status"] == "NOT_TESTED"


def test_pdf_primary_with_reference_document_and_changed_image(client: TestClient) -> None:
    created = _upload(
        client,
        "pdf/clean_noto.pdf",
        reference_document="text/nepali_clean.txt",
        reference_image="reference/clean_page_001_changed.png",
    )
    assert created.status_code == 202
    detail = _wait(client, created.json()["id"])
    assert detail["status"] == "completed"
    assert detail["summary"] == {"status": "WARNING", "complete": True, "findings_count": 1, "needs_ocr": False}
    report = detail["report"]
    checks = {c["id"]: c["status"] for c in report["checks"]}
    assert checks["comparison"] == "PASS"
    assert checks["visual_regression"] == "WARNING"
    assert checks["rendering"] == "PASS"
    finding = report["findings"][0]
    assert finding["code"] == "visual-difference"
    assert finding["severity"] == "WARNING"
    assert finding["check_id"] == "visual_regression"
    diff = detail["assets"]["reference_diff"]
    assert diff == {"filename": "diff-page-001.png", "url": f"/api/analyses/{detail['id']}/pages/diff-page-001.png"}
    diff_response = client.get(diff["url"])
    assert diff_response.status_code == 200
    assert diff_response.headers["content-type"] == "image/png"
    assert diff_response.content.startswith(b"\x89PNG\r\n\x1a\n")
    assert client.get(detail["assets"]["pages"][0]["url"]).status_code == 200


def test_reference_image_identical_passes(client: TestClient) -> None:
    created = _upload(
        client,
        "text/nepali_clean.txt",
        rendered_pdf="pdf/clean_noto.pdf",
        reference_image="reference/clean_page_001.png",
    )
    assert created.status_code == 202
    detail = _wait(client, created.json()["id"])
    assert detail["status"] == "completed"
    assert detail["summary"] == {"status": "PASS", "complete": True, "findings_count": 0, "needs_ocr": False}
    visual = next(c for c in detail["report"]["checks"] if c["id"] == "visual_regression")
    assert visual["required"] is False
    assert visual["status"] == "PASS"
    assert detail["assets"]["reference_diff"]["filename"] == "diff-page-001.png"


# --- upload validation and error envelopes -----------------------------


def test_missing_document_field_is_request_validation_error(client: TestClient) -> None:
    response = client.post("/api/analyses", files=[("rendered_pdf", ("x.pdf", b"%PDF-1.7", "application/pdf"))])
    assert response.status_code == 422
    err = _error(response)
    assert err["code"] == "request_validation_error"
    assert any("document" in issue["loc"] for issue in err["details"]["issues"])


def test_disallowed_role_combinations_are_rejected_before_queueing(client: TestClient) -> None:
    cases = [
        dict(primary="pdf/clean_noto.pdf", rendered_pdf="pdf/clean_noto.pdf"),
        dict(primary="text/nepali_clean.txt", reference_document="text/nepali_clean.txt"),
        dict(primary="text/nepali_clean.txt", reference_image="reference/clean_page_001.png"),
        dict(primary="pdf/clean_noto.pdf", reference_document="pdf/clean_noto.pdf"),
        dict(primary="text/nepali_clean.txt", rendered_pdf="text/nepali_clean.txt"),
        dict(primary="text/nepali_clean.txt", rendered_pdf="pdf/clean_noto.pdf", reference_image="text/nepali_clean.txt"),
    ]
    for case in cases:
        primary = case.pop("primary")
        response = _upload(client, primary, **case)
        assert response.status_code == 400, (primary, case, response.text)
        err = _error(response)
        assert err["code"] == "validation_error"
        assert err["details"] == {}
    # Nothing was created by the rejected uploads.
    assert client.get("/api/analyses").json()["total"] == 0


def test_unsupported_and_malformed_primary_formats(client: TestClient, tmp_path: Path) -> None:
    exe = client.post("/api/analyses", files={"document": ("setup.exe", b"MZ\x90\x00", "application/octet-stream")})
    assert exe.status_code == 415
    err = _error(exe)
    assert err["code"] == "unsupported_format"
    assert "TXT, DOCX, HTML, PDF" in err["message"]

    fake = client.post("/api/analyses", files={"document": ("fake.pdf", b"not really a pdf", "application/pdf")})
    assert fake.status_code == 422
    err = _error(fake)
    assert err["code"] == "extraction_failed"

    # Magic bytes match the ZIP signature, so the upload is accepted and the
    # failure surfaces asynchronously from the worker.
    bad_docx = _upload(client, "docx/malformed.docx")
    assert bad_docx.status_code == 202
    bad_detail = _wait(client, bad_docx.json()["id"])
    assert bad_detail["status"] == "failed"
    assert bad_detail["error"]["code"] == "extraction_failed"

    assert client.get("/api/analyses").json()["total"] == 1


def test_upload_filename_is_sanitised(client: TestClient) -> None:
    data = _bytes("text/nepali_clean.txt")
    created = client.post(
        "/api/analyses",
        files={"document": ("../../evil dir\\nepali_clean.txt", data, "text/plain")},
    )
    assert created.status_code == 202
    body = created.json()
    assert body["primary"]["filename"] == "nepali_clean.txt"
    detail = _wait(client, body["id"])
    assert detail["status"] == "completed"


def test_extraction_failure_marks_job_failed_and_cleans_directory(client: TestClient) -> None:
    data = _bytes("text/invalid_utf8.txt")
    created = client.post("/api/analyses", files={"document": ("invalid_utf8.txt", data, "text/plain")})
    assert created.status_code == 202
    analysis_id = created.json()["id"]
    detail = _wait(client, analysis_id)
    assert detail["status"] == "failed"
    assert detail["stage"] == "failed"
    assert detail["report"] is None
    assert detail["error"]["code"] == "extraction_failed"
    assert "not valid UTF-8" in detail["error"]["message"]
    assert detail["summary"]["status"] is None
    jobs_dir = Path(client.app.state.config.jobs_dir)
    assert not (jobs_dir / analysis_id).exists()

    report = client.get(f"/api/analyses/{analysis_id}/report")
    assert report.status_code == 409
    assert _error(report)["code"] == "conflict"
    page = client.get(f"/api/analyses/{analysis_id}/pages/page-001.png")
    assert page.status_code == 404
    assert client.get(f"/api/analyses/{analysis_id}").json()["status"] == "failed"


def test_upload_limit_returns_413(client: TestClient) -> None:
    payload = Settings().model_dump()
    payload["max_upload_mb"] = 1
    assert client.put("/api/settings", json=payload).status_code == 200
    big = (b"a" * (1024 * 1024 + 1)) + b"\n"
    response = client.post("/api/analyses", files={"document": ("big.txt", big, "text/plain")})
    assert response.status_code == 413
    err = _error(response)
    assert err["code"] == "file_too_large"
    assert "1 MB" in err["message"]
    empty = client.post("/api/analyses", files={"document": ("empty.txt", b"", "text/plain")})
    assert empty.status_code == 202
    detail = _wait(client, empty.json()["id"])
    assert detail["status"] == "completed"
    assert detail["summary"]["status"] == "WARNING"
    assert detail["summary"]["complete"] is False


# --- list, history, cancellation, delete --------------------------------


def test_list_pagination_ordering_and_status_filter(client: TestClient) -> None:
    ids: list[str] = []
    for name in ("nepali_clean.txt", "latin_source.txt", "empty.txt"):
        created = _upload(client, f"text/{name}")
        assert created.status_code == 202
        ids.append(created.json()["id"])
    for analysis_id in ids:
        _wait(client, analysis_id)

    listing = client.get("/api/analyses")
    assert listing.status_code == 200
    body = listing.json()
    assert body["total"] == 3
    assert body["limit"] == 20 and body["offset"] == 0
    assert {item["id"] for item in body["items"]} == set(ids)
    item = body["items"][0]
    assert set(item) == {"id", "status", "stage", "progress", "created_at", "started_at", "completed_at", "primary", "summary", "links"}
    assert "report" not in item and "texts" not in item

    page1 = client.get("/api/analyses?limit=2&offset=0").json()
    page2 = client.get("/api/analyses?limit=2&offset=2").json()
    assert page1["total"] == page2["total"] == 3
    assert len(page1["items"]) == 2 and len(page2["items"]) == 1
    assert {i["id"] for i in page1["items"]} | {i["id"] for i in page2["items"]} == set(ids)

    completed = client.get("/api/analyses?status=completed").json()
    assert completed["total"] == 3
    queued = client.get("/api/analyses?status=queued").json()
    assert queued == {"items": [], "total": 0, "limit": 20, "offset": 0}
    failed = client.get("/api/analyses?status=failed").json()
    assert failed["total"] == 0

    for query in ("status=bogus", "limit=0", "limit=101", "offset=-1"):
        bad = client.get(f"/api/analyses?{query}")
        assert bad.status_code == 422, query
        assert _error(bad)["code"] == "request_validation_error"


def test_unknown_analysis_returns_not_found(client: TestClient) -> None:
    for method, path in (
        ("GET", "/api/analyses/an_missing"),
        ("GET", "/api/analyses/an_missing/report"),
        ("DELETE", "/api/analyses/an_missing"),
        ("GET", "/api/analyses/an_missing/pages/page-001.png"),
    ):
        response = client.request(method, path)
        assert response.status_code == 404, (method, path)
        assert _error(response)["code"] == "not_found"
    cancel = client.post("/api/analyses/an_missing/cancel")
    assert cancel.status_code == 404
    assert _error(cancel)["code"] == "not_found"


def test_delete_completed_analysis_removes_row_and_artifacts(client: TestClient) -> None:
    created = _upload(client, "text/nepali_clean.txt", rendered_pdf="pdf/clean_noto.pdf")
    analysis_id = created.json()["id"]
    _wait(client, analysis_id)
    jobs_dir = Path(client.app.state.config.jobs_dir)
    assert (jobs_dir / analysis_id).is_dir()

    deleted = client.delete(f"/api/analyses/{analysis_id}")
    assert deleted.status_code == 204
    assert deleted.content == b""
    assert client.get(f"/api/analyses/{analysis_id}").status_code == 404
    assert client.get(f"/api/analyses/{analysis_id}/pages/page-001.png").status_code == 404
    assert not (jobs_dir / analysis_id).exists()
    assert client.get("/api/analyses").json()["total"] == 0
    assert client.delete(f"/api/analyses/{analysis_id}").status_code == 404


def test_queued_cancel_and_conflicts_without_worker(idle_client: TestClient) -> None:
    created = _upload(idle_client, "text/nepali_clean.txt")
    assert created.status_code == 202
    body = created.json()
    analysis_id = body["id"]
    assert body["status"] == "queued"
    assert body["links"]["self"] == f"/api/analyses/{analysis_id}"
    assert idle_client.get("/api/health").json()["queue_depth"] == 1

    cancelled = idle_client.post(f"/api/analyses/{analysis_id}/cancel")
    assert cancelled.status_code == 200
    cancelled_body = cancelled.json()
    assert cancelled_body["status"] == "cancelled"
    assert cancelled_body["cancel_requested"] is True
    assert cancelled_body["completed_at"] is not None
    assert idle_client.get("/api/health").json()["queue_depth"] == 0

    # Terminal analyses cannot be cancelled again or produce reports.
    again = idle_client.post(f"/api/analyses/{analysis_id}/cancel")
    assert again.status_code == 409
    assert _error(again)["code"] == "conflict"
    report = idle_client.get(f"/api/analyses/{analysis_id}/report")
    assert report.status_code == 409
    assert _error(report)["code"] == "conflict"

    # Queued analyses cancel by deletion as well.
    created2 = _upload(idle_client, "text/nepali_clean.txt")
    assert idle_client.delete(f"/api/analyses/{created2.json()['id']}").status_code == 204


# --- compare endpoint ---------------------------------------------------


def test_compare_endpoint_modes(client: TestClient) -> None:
    composed, decomposed = "caf\u00e9", "cafe\u0301"
    exact = client.post("/api/compare", json={"original": composed, "extracted": decomposed})
    assert exact.status_code == 200
    body = exact.json()
    assert body["mode"] == "exact"
    assert body["normalized_to"] is None
    assert body["status"] == "WARNING"
    assert body["raw_equal"] is False
    assert body["nfc_equal"] is True
    assert body["exact_equal"] is False
    assert body["integrity_equal"] is True
    assert body["stats"]["normalization_only"] == 1
    assert body["diffs"][0]["kind"] == "normalization_only"

    normalized = client.post(
        "/api/compare",
        json={"original": composed, "extracted": decomposed, "mode": "normalization"},
    )
    assert normalized.status_code == 200
    nbody = normalized.json()
    assert nbody["mode"] == "normalization"
    assert nbody["normalized_to"] == "NFC"
    assert nbody["status"] == "PASS"
    assert nbody["raw_equal"] is False
    assert nbody["raw_nfc_equal"] is True
    assert nbody["exact_equal"] is True
    assert nbody["diffs"] == []

    identical = client.post("/api/compare", json={"original": "नेपाली", "extracted": "नेपाली"})
    assert identical.status_code == 200
    assert identical.json()["status"] == "PASS"
    assert identical.json()["mode"] == "exact"

    changed = client.post("/api/compare", json={"original": "नेपाली क्षेत्र", "extracted": "नेपाली क्षत्र"})
    assert changed.status_code == 200
    assert changed.json()["status"] == "FAIL"
    assert changed.json()["stats"]["deleted"] == 1


@pytest.mark.parametrize(
    "payload",
    [
        {"original": "a"},
        {"extracted": "a"},
        {"original": "a", "extracted": "b", "mode": "fuzzy"},
        {"original": "a", "extracted": "b", "extra": True},
        {"original": 5, "extracted": "b"},
        {"original": "a", "extracted": "b", "mode": None},
    ],
)
def test_compare_endpoint_validation_errors(client: TestClient, payload: dict) -> None:
    response = client.post("/api/compare", json=payload)
    assert response.status_code == 422, payload
    err = _error(response)
    assert err["code"] == "request_validation_error"
    assert isinstance(err["details"]["issues"], list) and err["details"]["issues"]


def test_compare_endpoint_length_limits(client: TestClient) -> None:
    too_long = "a" * 2_000_001
    response = client.post("/api/compare", json={"original": too_long, "extracted": too_long})
    assert response.status_code == 422
    err = _error(response)
    assert err["code"] == "request_validation_error"

    not_json = client.post("/api/compare", content=b"hello", headers={"content-type": "application/json"})
    assert not_json.status_code == 422
    assert _error(not_json)["code"] == "request_validation_error"
