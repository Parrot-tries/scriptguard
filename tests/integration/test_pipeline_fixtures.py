"""End-to-end pipeline regression tests against the generated fixture manifest."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scriptguard_core.errors import ExtractionError, ScriptGuardError, ValidationError
from scriptguard_core.models import CheckResult, CheckStatus
from scriptguard_document import (
    CHECK_ORDER,
    REQUIRED_CHECKS,
    InputFile,
    PipelineInput,
    combine_status,
    preflight_submission,
    resolve_submission,
    run_pipeline,
)

ROOT = Path(__file__).resolve().parents[2]
FIXTURES = ROOT / "fixtures"
MANIFEST = json.loads((FIXTURES / "expected" / "manifest.json").read_text(encoding="utf-8"))
STAGES = {
    "validate",
    "ingest-primary",
    "ingest-rendered-pdf",
    "ingest-reference",
    "extraction",
    "unicode",
    "shaping",
    "pdf",
    "comparison",
    "rendering",
    "finalize",
}


def _load(rel: str) -> InputFile:
    return InputFile(filename=Path(rel).name, data=(FIXTURES / rel).read_bytes())


def _payload_for_case(inputs: dict[str, str], analysis_id: str) -> PipelineInput:
    return PipelineInput(
        primary=_load(inputs["primary"]),
        rendered_pdf=_load(inputs["rendered_pdf"]) if "rendered_pdf" in inputs else None,
        reference_document=_load(inputs["reference_document"]) if "reference_document" in inputs else None,
        reference_image=_load(inputs["reference_image"]) if "reference_image" in inputs else None,
        font_dir=FIXTURES / "fonts",
        analysis_id=analysis_id,
    )


def test_manifest_lists_fifteen_cases() -> None:
    assert len(MANIFEST["cases"]) == 15
    assert len(MANIFEST["error_cases"]) == 6
    assert CHECK_ORDER == (
        "extraction",
        "unicode",
        "shaping",
        "pdf_structure",
        "pdf_fonts",
        "pdf_text",
        "comparison",
        "rendering",
        "visual_regression",
    )
    assert REQUIRED_CHECKS == frozenset(CHECK_ORDER) - {"visual_regression"}


@pytest.mark.parametrize("case_name", sorted(MANIFEST["cases"]))
def test_fixture_case_matches_expected_record(case_name: str, tmp_path: Path) -> None:
    case = MANIFEST["cases"][case_name]
    expected = case["expected"]
    expected_record = json.loads((FIXTURES / "expected" / f"{case_name}.json").read_text(encoding="utf-8"))
    assert expected_record["expected"] == expected

    stages: list[str] = []
    out_dir = tmp_path / "artifacts"
    output = run_pipeline(
        _payload_for_case(case["inputs"], f"it_{case_name}"),
        out_dir,
        checkpoint=stages.append,
    )
    report = output.report

    # Top-level status and completeness.
    assert report.schema_version == "scriptguard.report.v1"
    assert report.analysis_id == f"it_{case_name}"
    assert report.engine["name"] == "scriptguard"
    assert report.status.value == expected["status"]
    assert report.complete is expected["complete"]
    assert report.extraction.needs_ocr is expected["needs_ocr"]

    # Checks appear in the documented order with declared requiredness.
    assert [c.id for c in report.checks] == list(CHECK_ORDER)
    assert {c.id: c.status.value for c in report.checks} == expected["checks"]
    for check in report.checks:
        assert check.required is (check.id in REQUIRED_CHECKS)
        assert check.title
        assert check.summary

    # Findings, in order, with exact identity and severity.
    actual_findings = [
        {"check_id": f.check_id, "code": f.code, "severity": f.severity.value}
        for f in report.findings
    ]
    assert actual_findings == expected["findings"]
    assert len(report.recommended_actions) == expected["recommended_action_count"]
    assert len(report.unsupported_checks) == 4
    assert {item["id"] for item in report.unsupported_checks} == {
        "pdf-generation",
        "ocr",
        "font-substitution-trace",
        "semantic-equivalence",
    }

    ev = expected["evidence"]
    assert report.extraction.method == ev["extraction_method"]
    assert report.primary.format == ev["primary_format"]
    if ev["comparison_stats"] is None:
        assert report.comparison is None
    else:
        assert report.comparison is not None
        assert report.comparison.stats.model_dump() == ev["comparison_stats"]
    if ev["pdf_page_count"] is None:
        assert report.pdf is None
    else:
        assert report.pdf is not None
        assert report.pdf.page_count == ev["pdf_page_count"]
    actual_fonts = [
        {
            "source": font.source,
            "embedded": font.embedded,
            "parses": font.parses,
            "family": font.family,
        }
        for font in (report.pdf.fonts if report.pdf is not None else [])
    ]
    assert actual_fonts == ev["pdf_fonts"]

    # Checkpoint stages are emitted in order, beginning with validate and ending with finalize.
    assert stages[0] == "validate"
    assert stages[-1] == "finalize"
    assert set(stages) <= STAGES
    assert len(stages) == len(set(stages))

    # Rendered preview artifacts are reported and present on disk.
    has_pdf = "rendered_pdf" in case["inputs"] or report.primary.format == "pdf"
    if has_pdf:
        assert len(report.assets.render_pages) == 1
        page = report.assets.render_pages[0]
        assert page.filename == "page-001.png"
        artifact = out_dir / page.filename
        assert artifact.is_file()
        assert artifact.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        assert "page-001.png" in output.artifact_files
    else:
        assert report.assets.render_pages == []

    if "reference_image" in case["inputs"]:
        assert report.assets.reference_diff == "diff-page-001.png"
        assert (out_dir / "diff-page-001.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
        assert "diff-page-001.png" in output.artifact_files
    else:
        assert report.assets.reference_diff is None

    # Extracted texts returned alongside the report.
    if case_name in {"clean_txt_pdf", "clean_html_pdf", "clean_docx_pdf"}:
        assert output.primary_text == MANIFEST["clean_primary_text"]
        assert output.source_text == MANIFEST["clean_primary_text"]
        assert output.pdf_text == MANIFEST["clean_primary_text"]
    elif case_name == "altered_extraction":
        assert output.primary_text == MANIFEST["clean_primary_text"]
        assert output.source_text == MANIFEST["clean_primary_text"]
        assert output.pdf_text == MANIFEST["altered_primary_text"]
    elif case_name == "pdf_primary_with_reference_txt":
        assert output.primary_text == MANIFEST["clean_primary_text"]
        assert output.pdf_text == MANIFEST["clean_primary_text"]
        assert output.source_text == MANIFEST["clean_primary_text"]
    elif case_name in {"pdf_only_clean", "ocr_scan_pdf_only"}:
        assert output.source_text is None
        assert output.pdf_text == output.primary_text
        expected_text = "" if case_name == "ocr_scan_pdf_only" else MANIFEST["clean_primary_text"]
        assert output.primary_text == expected_text
    elif case_name in {"txt_only_clean", "empty_txt", "invisible_source"}:
        assert output.pdf_text is None
        assert output.source_text == output.primary_text


def test_altered_case_detects_missing_vowel_sign(tmp_path: Path) -> None:
    case = MANIFEST["cases"]["altered_extraction"]
    output = run_pipeline(_payload_for_case(case["inputs"], "it_altered"), tmp_path / "art")
    report = output.report
    assert report.status == CheckStatus.FAIL
    finding = report.findings[0]
    assert finding.code == "extracted-text-mismatch"
    assert finding.severity.value == "FAIL"
    assert finding.check_id == "comparison"
    assert report.comparison is not None
    assert report.comparison.stats.deleted == 1
    assert report.comparison.stats.substituted == 0
    assert any(d.kind == "delete" and d.original == "\u0947" for d in report.comparison.diffs)
    # The exported PDF was not modified by the comparison.
    assert (FIXTURES / "pdf" / "nepali_altered.pdf").read_bytes() == _load(case["inputs"]["rendered_pdf"]).data


def test_visual_pass_and_diff_cases(tmp_path: Path) -> None:
    passing = run_pipeline(_payload_for_case(MANIFEST["cases"]["visual_pass"]["inputs"], "v_pass"), tmp_path / "pass")
    assert passing.report.status == CheckStatus.PASS
    visual = next(c for c in passing.report.checks if c.id == "visual_regression")
    assert visual.required is False
    assert visual.status == CheckStatus.PASS
    comparison = passing.report.rendering.visual_comparison
    assert comparison is not None and comparison.executed is True and comparison.changed_ratio == 0.0

    changed = run_pipeline(_payload_for_case(MANIFEST["cases"]["visual_changed"]["inputs"], "v_changed"), tmp_path / "changed")
    assert changed.report.status == CheckStatus.WARNING
    assert changed.report.complete is True
    assert changed.report.findings[0].code == "visual-difference"


def test_optional_visual_warning_makes_overall_warning(tmp_path: Path) -> None:
    # A warning on the optional visual check still raises the overall verdict.
    case = MANIFEST["cases"]["visual_size_mismatch"]
    output = run_pipeline(_payload_for_case(case["inputs"], "v_size"), tmp_path / "art")
    assert output.report.status == CheckStatus.WARNING
    checks = {c.id: c.status for c in output.report.checks}
    assert all(status == CheckStatus.PASS for cid, status in checks.items() if cid not in {"visual_regression"})
    assert checks["visual_regression"] == CheckStatus.WARNING


@pytest.mark.parametrize("error_case", MANIFEST["error_cases"], ids=lambda e: e["id"])
def test_manifest_error_cases_raise_declared_error(error_case: dict, tmp_path: Path) -> None:
    expected_cls = {"ExtractionError": ExtractionError, "ValidationError": ValidationError}[error_case["error"]]
    if "primary" in error_case:
        inputs = {"primary": error_case["primary"], error_case["role"]: error_case["file"]}
    else:
        inputs = {"primary": error_case["file"]}
    payload = _payload_for_case(inputs, "err_" + error_case["id"])
    with pytest.raises(expected_cls) as exc_info:
        run_pipeline(payload, tmp_path / "art")
    assert isinstance(exc_info.value, ScriptGuardError)
    assert exc_info.value.status_code in {400, 422}
    assert not (tmp_path / "art" / "report.json").exists()


# --- direct validation unit coverage -----------------------------------


def _clean_payload(**overrides) -> PipelineInput:
    clean = (FIXTURES / "text" / "nepali_clean.txt").read_bytes()
    clean_pdf = (FIXTURES / "pdf" / "clean_noto.pdf").read_bytes()
    kwargs = {"primary": InputFile("nepali_clean.txt", clean)}
    kwargs.update(overrides)
    return PipelineInput(**kwargs)


def test_resolve_submission_valid_combinations() -> None:
    pdf = InputFile("clean.pdf", (FIXTURES / "pdf" / "clean_noto.pdf").read_bytes())
    resolved = resolve_submission(_clean_payload(rendered_pdf=pdf))
    assert resolved.primary_format == "txt"
    assert resolved.pdf_format == "pdf"
    assert [role for role, _, _ in resolved.roles] == ["primary", "rendered_pdf"]
    assert resolved.roles[0][1].filename == "nepali_clean.txt"
    assert resolved.roles[1][1] == pdf
    assert resolved.has_reference_document is False
    assert resolved.has_rendered_pdf is True
    resolved = resolve_submission(
        _clean_payload(rendered_pdf=pdf, reference_image=InputFile("ref.png", (FIXTURES / "reference" / "clean_page_001.png").read_bytes()))
    )
    assert [role for role, _, _ in resolved.roles] == ["primary", "rendered_pdf", "reference_image"]
    assert resolved.reference_image_size == (794, 1123)
    resolved = resolve_submission(
        PipelineInput(primary=pdf, reference_document=InputFile("source.txt", b"hello"))
    )
    assert resolved.primary_format == "pdf"
    assert resolved.pdf_format == "pdf"
    assert [role for role, _, _ in resolved.roles] == ["primary", "reference_document"]
    assert resolved.has_reference_document is True
    assert resolved.has_rendered_pdf is False


def test_resolve_submission_rejects_bad_combinations() -> None:
    pdf = InputFile("clean.pdf", (FIXTURES / "pdf" / "clean_noto.pdf").read_bytes())
    ref_txt = InputFile("ref.txt", b"hello")
    ref_pdf = InputFile("ref.pdf", (FIXTURES / "pdf" / "clean_noto.pdf").read_bytes())
    with pytest.raises(ValidationError, match="rendered_pdf is only accepted"):
        resolve_submission(PipelineInput(primary=pdf, rendered_pdf=pdf))
    with pytest.raises(ValidationError, match="reference_document is only accepted"):
        resolve_submission(_clean_payload(reference_document=ref_txt))
    with pytest.raises(ValidationError, match="second PDF cannot serve as the reference"):
        resolve_submission(PipelineInput(primary=pdf, reference_document=ref_pdf))
    with pytest.raises(ValidationError, match="reference_image requires a PDF"):
        resolve_submission(_clean_payload(reference_image=InputFile("ref.png", (FIXTURES / "reference" / "clean_page_001.png").read_bytes())))
    with pytest.raises(ValidationError, match="rendered_pdf must be a .pdf file"):
        resolve_submission(_clean_payload(rendered_pdf=ref_txt))
    with pytest.raises(ValidationError, match="Reference image is not a valid PNG or JPEG"):
        resolve_submission(_clean_payload(rendered_pdf=pdf, reference_image=InputFile("ref.png", b"junk")))
    with pytest.raises(ValidationError, match="Reference image is empty"):
        resolve_submission(_clean_payload(rendered_pdf=pdf, reference_image=InputFile("ref.png", b"")))


def test_resolve_submission_enforces_upload_limit() -> None:
    from scriptguard_core.config import Settings

    pdf = InputFile("clean.pdf", (FIXTURES / "pdf" / "clean_noto.pdf").read_bytes())
    # Exactly at the limit is accepted; one byte over is rejected.
    settings = Settings(max_upload_mb=1)
    payload = PipelineInput(primary=InputFile("big.txt", b"a" * (1024 * 1024 + 1)), settings=settings)
    with pytest.raises(ValidationError, match="above the"):
        resolve_submission(payload)
    payload = PipelineInput(primary=InputFile("ok.txt", b"a" * (1024 * 1024)), settings=settings)
    assert resolve_submission(payload).primary_format == "txt"
    big_pdf = InputFile("big.pdf", pdf.data + b" " * (1024 * 1024 - len(pdf.data) + 1))
    with pytest.raises(ValidationError, match="Rendered PDF"):
        resolve_submission(PipelineInput(primary=InputFile("small.txt", b"a"), rendered_pdf=big_pdf, settings=settings))


def test_preflight_submission_is_alias_for_resolve() -> None:
    payload = _clean_payload()
    assert preflight_submission(payload).primary_format == resolve_submission(payload).primary_format


def test_resolve_submission_rejects_unsupported_primary_format() -> None:
    from scriptguard_core.errors import UnsupportedFormatError

    with pytest.raises(UnsupportedFormatError):
        resolve_submission(PipelineInput(primary=InputFile("evil.exe", b"MZ")))


def test_combine_status_precedence() -> None:
    def ck(cid: str, status: CheckStatus, required: bool = True) -> CheckResult:
        return CheckResult(id=cid, title=cid, required=required, status=status, summary="s")

    assert combine_status([ck("a", CheckStatus.PASS)]) == CheckStatus.PASS
    assert combine_status([ck("a", CheckStatus.PASS), ck("v", CheckStatus.NOT_TESTED, required=False)]) == CheckStatus.PASS
    assert combine_status([ck("a", CheckStatus.PASS), ck("b", CheckStatus.NOT_TESTED)]) == CheckStatus.NOT_TESTED
    assert combine_status([ck("a", CheckStatus.NOT_TESTED), ck("b", CheckStatus.WARNING)]) == CheckStatus.WARNING
    assert combine_status([ck("a", CheckStatus.WARNING), ck("b", CheckStatus.FAIL)]) == CheckStatus.FAIL
    assert combine_status([ck("a", CheckStatus.NOT_TESTED), ck("b", CheckStatus.FAIL)]) == CheckStatus.FAIL
    assert combine_status([]) == CheckStatus.PASS


def test_checkpoint_abort_stops_pipeline_early(tmp_path: Path) -> None:
    class StopNow(Exception):
        pass

    seen: list[str] = []

    def checkpoint(stage: str) -> None:
        seen.append(stage)
        if stage == "unicode":
            raise StopNow("stop at unicode")

    payload = _payload_for_case(MANIFEST["cases"]["clean_txt_pdf"]["inputs"], "abort")
    with pytest.raises(StopNow):
        run_pipeline(payload, tmp_path / "art", checkpoint=checkpoint)
    assert seen == ["validate", "ingest-primary", "ingest-rendered-pdf", "extraction", "unicode"]


def test_missing_font_dir_does_not_shape(tmp_path: Path) -> None:
    payload = _payload_for_case(MANIFEST["cases"]["clean_txt_pdf"]["inputs"], "nofonts")
    payload.font_dir = tmp_path / "no-fonts-here"
    output = run_pipeline(payload, tmp_path / "art")
    report = output.report
    shaping = next(c for c in report.checks if c.id == "shaping")
    assert shaping.status in {CheckStatus.NOT_TESTED, CheckStatus.WARNING, CheckStatus.FAIL}
    assert report.shaping is not None
    assert report.shaping.cluster_count == 0
    assert any("No readable shaping font was found" in note for note in report.shaping.notes)
