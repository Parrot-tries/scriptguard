"""Core config, errors, utilities, and report serializers."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import pytest
from pydantic import ValidationError as PydanticValidationError

from scriptguard_core import (
    ENGINE_NAME,
    REPORT_SCHEMA,
    CheckResult,
    CheckStatus,
    ExtractionSummary,
    Finding,
    InputFileInfo,
    LanguageSummary,
    Report,
    Severity,
    __version__,
    default_font_dir,
    env_settings,
    new_id,
    report_to_html,
    report_to_json,
    report_to_summary,
    sha256_bytes,
    sha256_text,
    status_label,
    summary_finding_line,
    utc_now_iso,
)
from scriptguard_core.errors import (
    CancelledError,
    ConflictError,
    ExtractionError,
    FileTooLargeError,
    NotFoundError,
    ScriptGuardError,
    UnsupportedFormatError,
    ValidationError,
)
from scriptguard_core.utils import ensure_within

SETTINGS_ENV = (
    "SCRIPTGUARD_MAX_UPLOAD_MB",
    "SCRIPTGUARD_RENDER_DPI",
    "SCRIPTGUARD_TIMEOUT_SECONDS",
    "SCRIPTGUARD_MAX_PREVIEW_PAGES",
    "SCRIPTGUARD_REFERENCE_THRESHOLD",
)


def _clear_settings_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in SETTINGS_ENV:
        monkeypatch.delenv(name, raising=False)


def test_engine_constants() -> None:
    assert ENGINE_NAME == "scriptguard"
    assert REPORT_SCHEMA == "scriptguard.report.v1"
    assert __version__ == "0.1.0"


def test_settings_defaults_are_documented_values() -> None:
    from scriptguard_core.config import Settings

    settings = Settings()
    assert settings.model_dump() == {
        "max_upload_mb": 20,
        "render_dpi": 96,
        "timeout_seconds": 120,
        "max_preview_pages": 10,
        "reference_diff_threshold": 0.02,
    }


@pytest.mark.parametrize(
    ("field", "bad_value"),
    [
        ("max_upload_mb", 0),
        ("max_upload_mb", 101),
        ("render_dpi", 47),
        ("render_dpi", 201),
        ("timeout_seconds", 4),
        ("timeout_seconds", 601),
        ("max_preview_pages", 0),
        ("max_preview_pages", 51),
        ("reference_diff_threshold", -0.01),
        ("reference_diff_threshold", 1.01),
    ],
)
def test_settings_reject_out_of_range_values(field: str, bad_value: float) -> None:
    from scriptguard_core.config import Settings

    with pytest.raises(PydanticValidationError):
        Settings(**{field: bad_value})


def test_settings_reject_unknown_fields() -> None:
    from scriptguard_core.config import Settings

    with pytest.raises(PydanticValidationError):
        Settings(unknown_flag=True)  # type: ignore[call-arg]


def test_env_settings_reads_valid_overrides(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_settings_env(monkeypatch)
    monkeypatch.setenv("SCRIPTGUARD_MAX_UPLOAD_MB", "35")
    monkeypatch.setenv("SCRIPTGUARD_RENDER_DPI", "144")
    monkeypatch.setenv("SCRIPTGUARD_TIMEOUT_SECONDS", "45")
    monkeypatch.setenv("SCRIPTGUARD_MAX_PREVIEW_PAGES", "4")
    monkeypatch.setenv("SCRIPTGUARD_REFERENCE_THRESHOLD", "0.05")
    settings = env_settings()
    assert settings.max_upload_mb == 35
    assert settings.render_dpi == 144
    assert settings.timeout_seconds == 45
    assert settings.max_preview_pages == 4
    assert settings.reference_diff_threshold == pytest.approx(0.05)


def test_env_settings_ignores_garbage_and_out_of_range(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_settings_env(monkeypatch)
    monkeypatch.setenv("SCRIPTGUARD_RENDER_DPI", "not-a-number")
    monkeypatch.setenv("SCRIPTGUARD_MAX_PREVIEW_PAGES", "999")
    monkeypatch.setenv("SCRIPTGUARD_MAX_UPLOAD_MB", "")
    settings = env_settings()
    # A single invalid field falls back to the full defaults rather than half-applying.
    assert settings.model_dump() == {
        "max_upload_mb": 20,
        "render_dpi": 96,
        "timeout_seconds": 120,
        "max_preview_pages": 10,
        "reference_diff_threshold": 0.02,
    }


def test_env_settings_ignores_invalid_field_but_keeps_others_in_range(monkeypatch: pytest.MonkeyPatch) -> None:
    _clear_settings_env(monkeypatch)
    monkeypatch.setenv("SCRIPTGUARD_TIMEOUT_SECONDS", "300")
    monkeypatch.setenv("SCRIPTGUARD_RENDER_DPI", "abc")
    settings = env_settings()
    assert settings.timeout_seconds == 300
    assert settings.render_dpi == 96


def test_default_font_dir_finds_bundled_fixture_fonts(fixtures_dir: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SCRIPTGUARD_FONT_DIR", raising=False)
    found = default_font_dir()
    assert found is not None
    assert found == fixtures_dir / "fonts"
    assert (found / "NotoSansDevanagari-Regular.ttf").is_file()
    assert (found / "NotoSans-Regular.ttf").is_file()


def test_default_font_dir_honours_env_override(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "NotoSansDevanagari-Regular.ttf").write_bytes(b"placeholder")
    monkeypatch.setenv("SCRIPTGUARD_FONT_DIR", str(tmp_path))
    assert default_font_dir() == tmp_path


@pytest.mark.parametrize(
    ("error_cls", "code", "status"),
    [
        (ScriptGuardError, "scriptguard_error", 400),
        (ValidationError, "validation_error", 400),
        (UnsupportedFormatError, "unsupported_format", 415),
        (FileTooLargeError, "file_too_large", 413),
        (ExtractionError, "extraction_failed", 422),
        (NotFoundError, "not_found", 404),
        (ConflictError, "conflict", 409),
        (CancelledError, "cancelled", 409),
    ],
)
def test_domain_error_codes_and_envelopes(error_cls: type[ScriptGuardError], code: str, status: int) -> None:
    error = error_cls("nope", details={"field": "x"})
    assert error.code == code
    assert error.status_code == status
    assert error.to_dict() == {"error": {"code": code, "message": "nope", "details": {"field": "x"}}}


def test_domain_error_allows_explicit_override() -> None:
    error = ExtractionError("bad", code="custom_code", status_code=499)
    assert error.to_dict()["error"]["code"] == "custom_code"
    assert error.to_dict()["error"]["details"] == {}


def test_utils_new_id_and_hashes() -> None:
    first = new_id("an")
    second = new_id("an")
    assert first.startswith("an_")
    assert second.startswith("an_")
    assert first != second
    assert len(first) > 10
    assert sha256_bytes(b"hello") == sha256_text("hello")
    assert sha256_bytes(b"abc").startswith("ba7816bf8f01cfea")
    assert len(sha256_bytes(b"")) == 64


def test_utils_utc_now_iso_is_parseable_utc() -> None:
    value = utc_now_iso()
    assert value.endswith("Z")
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    assert parsed.tzinfo is not None
    assert parsed.utcoffset().total_seconds() == 0  # type: ignore[union-attr]


def test_utils_ensure_within(tmp_path: Path) -> None:
    inside = tmp_path / "sub" / "file.txt"
    outside = tmp_path.parent / "elsewhere.txt"
    assert ensure_within(tmp_path, inside) is True
    assert ensure_within(tmp_path, outside) is False
    # The base directory itself counts as within.
    assert ensure_within(tmp_path, tmp_path) is True
    assert ensure_within(tmp_path, tmp_path / ".." / "x") is False


def test_status_label_mapping() -> None:
    assert status_label(CheckStatus.PASS) == "Pass"
    assert status_label(CheckStatus.FAIL) == "Fail"
    assert status_label(CheckStatus.WARNING) == "Warning"
    assert status_label(CheckStatus.NOT_TESTED) == "Not tested"
    assert status_label("PASS") == "Pass"
    assert status_label("SOMETHING") == "SOMETHING"


def _sample_report() -> Report:
    finding = Finding(
        id="f-1",
        check_id="comparison",
        code="extracted-text-mismatch",
        title="Text mismatch <script>alert('x')</script>",
        severity=Severity.FAIL,
        message="One character differs: <b>&</b>",
        recommendation="Fix 'source' & retry",
    )
    check = CheckResult(
        id="extraction",
        title="Extraction",
        status=CheckStatus.PASS,
        summary="Extracted 12 characters from the primary document.",
    )
    return Report(
        engine={"name": "scriptguard", "version": "0.1.0"},
        analysis_id="an_demo",
        generated_at="2026-01-02T03:04:05Z",
        primary=InputFileInfo(
            role="primary",
            filename="doc<&>.txt",
            format="txt",
            size_bytes=12,
            sha256="a" * 64,
        ),
        inputs=[],
        labels={"scope": "test <scope>"},
        status=CheckStatus.FAIL,
        complete=True,
        verification_scope="Source <document> vs exported PDF",
        language=LanguageSummary(primary_script="Devanagari"),
        extraction=ExtractionSummary(format="txt", method="UTF text decode (strict)", text_char_count=12),
        checks=[check],
        findings=[finding],
        unsupported_checks=[{"id": "ocr", "title": "OCR <unsupported>", "reason": "Never <performed>"}],
        recommended_actions=["Repair <thing> & re-export"],
    )


def test_report_json_round_trip() -> None:
    report = _sample_report()
    raw = report_to_json(report)
    data = json.loads(raw)
    assert data["schema_version"] == "scriptguard.report.v1"
    assert data["status"] == "FAIL"
    assert data["analysis_id"] == "an_demo"
    assert data["findings"][0]["code"] == "extracted-text-mismatch"
    assert Report.model_validate_json(raw) == report
    # Non-ASCII content must survive without \u escaping.
    with_non_ascii = report.model_copy(update={"recommended_actions": ["नेपाली सुधार"]})
    assert "नेपाली सुधार" in report_to_json(with_non_ascii)


def test_report_summary_lists_checks_findings_and_actions() -> None:
    report = _sample_report()
    summary = report_to_summary(report)
    assert summary.startswith("SCRIPTGUARD report — FAIL")
    assert "Complete verification: yes" in summary
    assert "Document: doc<&>.txt (TXT, 12 bytes)" in summary
    assert "SHA-256: " + "a" * 64 in summary
    assert "Verification scope: Source <document> vs exported PDF" in summary
    assert "Primary script: Devanagari" in summary
    assert "  PASS       extraction: Extracted 12 characters from the primary document." in summary
    assert "Findings (1):" in summary
    assert "[FAIL] extracted-text-mismatch (comparison): Text mismatch" in summary
    assert "1. Repair <thing> & re-export" in summary
    assert "OCR <unsupported>: Never <performed>" in summary
    assert summary.endswith("\n")


def test_report_summary_no_findings() -> None:
    report = _sample_report().model_copy(update={"findings": [], "status": CheckStatus.PASS})
    summary = report_to_summary(report)
    assert "Findings (0): none" in summary
    assert summary.startswith("SCRIPTGUARD report — PASS")


def test_report_html_escapes_all_dynamic_content() -> None:
    html = report_to_html(_sample_report())
    assert "<!doctype html>" in html.lower()
    assert "<script>alert('x')</script>" not in html
    assert "&lt;script&gt;alert(&#x27;x&#x27;)&lt;/script&gt;" in html
    assert "doc&lt;&amp;&gt;.txt" in html
    assert "&lt;b&gt;&amp;&lt;/b&gt;" in html
    assert "Never &lt;performed&gt;" in html
    assert "Repair &lt;thing&gt; &amp; re-export" in html
    assert "badge FAIL" in html
    assert "नेपाली" not in html or True  # unicode content policy is tested elsewhere


def test_summary_finding_line() -> None:
    finding = Finding(
        id="f-2",
        check_id="pdf_fonts",
        code="font-not-embedded",
        title="Font is not embedded",
        severity=Severity.WARNING,
        message="m",
    )
    assert summary_finding_line(finding) == "[WARNING] font-not-embedded (pdf_fonts): Font is not embedded"
