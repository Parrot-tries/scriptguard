"""CLI integration tests: argument handling, exit codes, output files, and real fixtures."""

from __future__ import annotations

import io
import json
from pathlib import Path

import pytest

from scriptguard_cli.main import main

FIXTURES = Path(__file__).resolve().parents[2] / "fixtures"


def _run(*argv: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    code = main(list(argv), stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue()


def _fx(rel: str) -> str:
    return str(FIXTURES / rel)


def _clean_args() -> list[str]:
    return [
        "inspect",
        _fx("text/nepali_clean.txt"),
        "--rendered-pdf",
        _fx("pdf/clean_noto.pdf"),
        "--font-dir",
        _fx("fonts"),
    ]


# --- version, help, usage ------------------------------------------------


def test_version_subcommand_and_flag() -> None:
    code, out, err = _run("version")
    assert code == 0 and err == ""
    assert out.startswith("scriptguard ")
    assert out.strip().split()[1]

    code, out, err = _run("version", "--json")
    payload = json.loads(out)
    assert payload["name"] == "scriptguard"
    assert payload["version"]
    assert payload["report_schema"] == "scriptguard.report.v1"

    code, out, err = _run("--version")
    assert code == 0
    assert out.startswith("scriptguard ")


def test_no_arguments_prints_help() -> None:
    code, out, err = _run()
    assert code == 0
    assert "usage: scriptguard" in out
    assert "inspect" in out and "compare" in out and "fonts" in out
    assert err == ""


def test_subcommand_help() -> None:
    code, out, err = _run("inspect", "--help")
    assert code == 0
    assert "usage: scriptguard inspect" in out
    assert "--rendered-pdf" in out
    assert "--reference-image" in out
    assert "--out" in out


@pytest.mark.parametrize(
    "argv",
    [
        ("bogus",),
        ("inspect",),
        ("inspect", _fx("text/nepali_clean.txt"), "--format", "xml"),
        ("inspect", _fx("text/nepali_clean.txt"), "--dpi", "9999"),
        ("inspect", _fx("text/nepali_clean.txt"), "--dpi", "abc"),
        ("inspect", _fx("text/nepali_clean.txt"), "--max-preview-pages", "0"),
        ("inspect", _fx("text/nepali_clean.txt"), "--reference-threshold", "2"),
        ("inspect", _fx("text/nepali_clean.txt"), "--max-upload-mb", "0"),
        ("inspect", _fx("text/nepali_clean.txt"), "--timeout", "1"),
        ("inspect", _fx("text/nepali_clean.txt"), "--font-dir", _fx("missing-dir")),
        ("compare",),
        ("fonts",),
    ],
)
def test_usage_errors_exit_64(argv: tuple[str, ...]) -> None:
    code, out, err = _run(*argv)
    assert code == 64, (argv, out, err)
    assert "usage" in err.lower() or "usage error" in err.lower()


# --- inspect / report ---------------------------------------------------


def test_inspect_clean_summary_and_verbose() -> None:
    code, out, err = _run(*_clean_args(), "-v")
    assert code == 0, err
    assert "SCRIPTGUARD" in out
    assert "PASS" in out
    assert "Page previews were rendered to a temporary directory" in out
    assert "stage: validate" in err
    assert "stage: finalize" in err


def test_inspect_progress_events_emit_ndjson_on_stderr() -> None:
    code, out, err = _run(*_clean_args(), "--progress-events")
    assert code == 0, err
    assert "SCRIPTGUARD" in out and "PASS" in out
    assert "[scriptguard] stage:" not in err
    events = [json.loads(line) for line in err.splitlines() if line.strip()]
    assert all(event["schema"] == "scriptguard.progress.v1" for event in events)
    assert all(isinstance(event["elapsed_ms"], int) and event["elapsed_ms"] >= 0 for event in events)
    stages = [event["stage"] for event in events if event["event"] == "stage"]
    assert stages[0] == "validate"
    assert {"ingest-primary", "extraction", "unicode", "shaping", "pdf", "comparison", "rendering", "finalize"} <= set(stages)
    complete = events[-1]
    assert complete["event"] == "complete"
    assert complete["status"] == "PASS"
    assert complete["exit_code"] == 0


def test_progress_events_report_failure_status_and_input_error() -> None:
    code, out, err = _run(
        "inspect",
        _fx("text/nepali_clean.txt"),
        "--rendered-pdf",
        _fx("pdf/nepali_altered.pdf"),
        "--progress-events",
        "--format",
        "json",
    )
    assert code == 1, err
    assert json.loads(out)["status"] == "FAIL"
    events = [json.loads(line) for line in err.splitlines() if line.strip()]
    assert events[-1]["event"] == "complete"
    assert events[-1]["status"] == "FAIL"
    assert events[-1]["exit_code"] == 1

    code, out, err = _run("inspect", _fx("text/does-not-exist.txt"), "--progress-events")
    assert code == 65
    error_events = [json.loads(line) for line in err.splitlines() if line.strip().startswith("{")]
    assert error_events == [
        {
            "schema": "scriptguard.progress.v1",
            "event": "error",
            "kind": "input",
            "exit_code": 65,
            "message": error_events[0]["message"],
            "elapsed_ms": error_events[0]["elapsed_ms"],
        }
    ]
    assert error_events[0]["message"].startswith("Primary document not found")


def test_progress_events_conflicts_with_verbose() -> None:
    code, out, err = _run(*_clean_args(), "--verbose", "--progress-events")
    assert code == 64
    assert "not allowed with argument" in err or "usage error" in err


def test_inspect_clean_json_output_file(tmp_path: Path) -> None:
    target = tmp_path / "reports" / "clean.json"
    code, out, err = _run(*_clean_args(), "--format", "json", "-o", str(target))
    assert code == 0, err
    assert "Wrote " in out and str(target) in out
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["schema_version"] == "scriptguard.report.v1"
    assert payload["status"] == "PASS"
    assert payload["complete"] is True
    assert payload["analysis_id"].startswith("cli_")
    assert payload["extraction"]["needs_ocr"] is False
    assert len(payload["checks"]) == 9
    assert (target.parent / "page-001.png").exists() is False  # temp previews are discarded


def test_inspect_html_output_and_artifacts(tmp_path: Path) -> None:
    out_dir = tmp_path / "artifacts"
    code, out, err = _run(
        "inspect",
        _fx("text/nepali_clean.txt"),
        "--rendered-pdf",
        _fx("pdf/clean_noto.pdf"),
        "--reference-image",
        _fx("reference/clean_page_001_changed.png"),
        "--format",
        "html",
        "--out",
        str(out_dir),
    )
    assert code == 2, err  # changed reference image is a warning
    assert "<html" in out.lower()
    assert "WARNING" in out
    assert (out_dir / "page-001.png").is_file()
    assert (out_dir / "diff-page-001.png").is_file()
    text = (out_dir / "page-001.png").read_bytes()
    assert text.startswith(b"\x89PNG\r\n\x1a\n")
    assert (out_dir / "diff-page-001.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


def test_inspect_altered_pdf_exits_fail() -> None:
    code, out, err = _run(
        "inspect",
        _fx("text/nepali_clean.txt"),
        "--rendered-pdf",
        _fx("pdf/nepali_altered.pdf"),
    )
    assert code == 1, err
    assert "FAIL" in out
    assert "extracted-text-mismatch" in out


def test_inspect_ocr_scan_exits_not_tested() -> None:
    code, out, err = _run("inspect", _fx("pdf/nepali_ocr_scan.pdf"), "--format", "json")
    assert code == 3, err
    payload = json.loads(out)
    assert payload["status"] == "NOT_TESTED"
    assert payload["complete"] is False
    assert payload["extraction"]["needs_ocr"] is True
    assert payload["findings"][0]["code"] == "ocr-required"


def test_inspect_txt_only_exits_not_tested() -> None:
    code, out, err = _run("inspect", _fx("text/nepali_clean.txt"))
    assert code == 3, err
    assert "NOT TESTED" in out


def test_report_command_writes_summary(tmp_path: Path) -> None:
    target = tmp_path / "summary.txt"
    code, out, err = _run("report", _fx("text/nepali_clean.txt"), "-o", str(target))
    assert code == 3, err
    assert "Wrote " in out
    assert "SCRIPTGUARD" in target.read_text(encoding="utf-8")


# --- input errors -------------------------------------------------------


def test_missing_and_invalid_inputs_exit_65(tmp_path: Path) -> None:
    code, out, err = _run("inspect", str(tmp_path / "nope.txt"))
    assert code == 65
    assert "not found" in err

    code, out, err = _run("inspect", str(tmp_path))
    assert code == 65
    assert "not a regular file" in err

    bad = tmp_path / "bad.txt"
    bad.write_bytes(b"hello \xff")
    code, out, err = _run("inspect", str(bad))
    assert code == 65
    assert "not valid UTF-8" in err

    image = tmp_path / "image.png"
    image.write_bytes((FIXTURES / "reference" / "clean_page_001.png").read_bytes())
    code, out, err = _run("inspect", str(image))
    assert code == 65
    assert "TXT, DOCX, HTML, PDF" in err

    target_is_dir = tmp_path / "outdir"
    target_is_dir.mkdir()
    code, out, err = _run(*_clean_args(), "-o", str(target_is_dir))
    assert code == 65
    assert "directory" in err

    file_target = tmp_path / "file.txt"
    file_target.write_text("x", encoding="utf-8")
    code, out, err = _run(*_clean_args(), "--out", str(file_target))
    assert code == 65
    assert "not a directory" in err


# --- compare ------------------------------------------------------------


def test_compare_identical_passes(tmp_path: Path) -> None:
    a = tmp_path / "a.txt"
    b = tmp_path / "b.txt"
    a.write_text("नेपाली भाषा\n", encoding="utf-8")
    b.write_text("नेपाली भाषा\n", encoding="utf-8")
    code, out, err = _run("compare", str(a), str(b))
    assert code == 0, err
    assert "PASS" in out
    assert "Code-point diffs: none" in out


def test_compare_normalization_modes(tmp_path: Path) -> None:
    composed = tmp_path / "composed.txt"
    decomposed = tmp_path / "decomposed.txt"
    composed.write_text("caf\u00e9", encoding="utf-8")
    decomposed.write_text("cafe\u0301", encoding="utf-8")

    code, out, err = _run("compare", str(composed), str(decomposed))
    assert code == 2, err
    assert "WARNING" in out
    assert "normalization_only" in out

    code, out, err = _run("compare", str(composed), str(decomposed), "--normalization-aware")
    assert code == 0, err
    assert "PASS" in out
    assert "normalized both sides to NFC" in out

    code, out, err = _run("compare", str(composed), str(decomposed), "--format", "json")
    assert code == 2
    payload = json.loads(out)
    assert payload["mode"] == "exact"
    assert payload["stats"]["normalization_only"] == 1


def test_compare_devanagari_change_fails_and_writes_file(tmp_path: Path) -> None:
    a = tmp_path / "source.txt"
    b = tmp_path / "extracted.txt"
    a.write_text("नेपाली भाषा क्षेत्र श्री ज्ञान विद्यालय।\n", encoding="utf-8")
    b.write_text("नेपाली भाषा क्षत्र श्री ज्ञान विद्यालय।\n", encoding="utf-8")
    target = tmp_path / "diff.json"
    code, out, err = _run("compare", str(a), str(b), "--format", "json", "-o", str(target))
    assert code == 1, err
    assert "Wrote " in out
    payload = json.loads(target.read_text(encoding="utf-8"))
    assert payload["status"] == "FAIL"
    assert payload["stats"]["deleted"] == 1
    assert payload["diffs"][0]["original"] == "\u0947"


def test_compare_input_errors(tmp_path: Path) -> None:
    code, out, err = _run("compare", str(tmp_path / "missing.txt"), str(tmp_path / "missing2.txt"))
    assert code == 65
    assert "not found" in err

    bad = tmp_path / "bad.txt"
    bad.write_bytes(b"\xff\xfe\xff")
    good = tmp_path / "good.txt"
    good.write_text("ok", encoding="utf-8")
    code, out, err = _run("compare", str(bad), str(good))
    assert code == 65
    assert "not valid UTF-8" in err


# --- fonts --------------------------------------------------------------


def test_fonts_ttf_pass_and_json() -> None:
    code, out, err = _run("fonts", _fx("fonts/NotoSansDevanagari-Regular.ttf"))
    assert code == 0, err
    assert "PASS" in out
    assert "Noto Sans Devanagari" in out
    assert "GSUB" not in out  # summary stays human-readable

    code, out, err = _run("fonts", _fx("fonts/NotoSansDevanagari-Regular.ttf"), "--json")
    assert code == 0
    payload = json.loads(out)
    assert payload["format"] == "ttf"
    assert payload["status"] == "PASS"
    font = payload["fonts"][0]
    assert font["family"] == "Noto Sans Devanagari"
    assert font["parses"] is True
    assert font["embedded"] is None


def test_fonts_pdf_variants() -> None:
    code, out, err = _run("fonts", _fx("pdf/clean_noto.pdf"))
    assert code == 0, err
    assert "Fonts inspected: 2" in out
    assert "Noto Sans Devanagari" in out

    code, out, err = _run("fonts", _fx("pdf/unembedded_latin.pdf"))
    assert code == 2, err
    assert "WARNING" in out
    assert "embedded=no" in out

    code, out, err = _run("fonts", _fx("pdf/nepali_ocr_scan.pdf"), "--json")
    assert code == 3, err
    payload = json.loads(out)
    assert payload["status"] == "NOT_TESTED"
    assert payload["needs_ocr"] is True
    assert payload["fonts"] == []


def test_fonts_corrupt_and_unsupported(tmp_path: Path) -> None:
    corrupt = tmp_path / "broken.ttf"
    corrupt.write_bytes(b"not a font")
    code, out, err = _run("fonts", str(corrupt))
    assert code == 1
    assert "FAIL" in out
    assert "could not be parsed" in out

    other = tmp_path / "file.txt"
    other.write_text("x", encoding="utf-8")
    code, out, err = _run("fonts", str(other))
    assert code == 65
    assert "Unsupported font target" in err

    code, out, err = _run("fonts", str(tmp_path / "missing.ttf"))
    assert code == 65
    assert "not found" in err
