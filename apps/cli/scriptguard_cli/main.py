"""SCRIPTGUARD command-line interface: inspect, compare, fonts, report, version."""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Sequence

from pydantic import ValidationError as PydanticValidationError

from scriptguard_core import REPORT_SCHEMA, __version__
from scriptguard_core.config import Settings, env_settings
from scriptguard_core.errors import ScriptGuardError
from scriptguard_core.models import Report
from scriptguard_core.models import FontReport
from scriptguard_core.reporting import report_to_html, report_to_json, report_to_summary
from scriptguard_core.utils import new_id
from scriptguard_document import InputFile, PipelineInput, ingest_document, run_pipeline
from scriptguard_document.fonts import inspect_font_bytes
from scriptguard_unicode import compare_with_mode

EXIT_OK = 0
EXIT_FAIL = 1
EXIT_WARNING = 2
EXIT_NOT_TESTED = 3
EXIT_USAGE = 64
EXIT_INPUT = 65
EXIT_INTERNAL = 70

STATUS_EXIT = {"PASS": EXIT_OK, "FAIL": EXIT_FAIL, "WARNING": EXIT_WARNING, "NOT_TESTED": EXIT_NOT_TESTED}


class CliUsageError(Exception):
    """Bad command-line arguments (exit 64)."""


class CliInputError(Exception):
    """Missing/unsupported/unprocessable input data (exit 65)."""


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:  # type: ignore[override]
        raise CliUsageError(message)


@dataclass
class _Runtime:
    stdout: Any
    stderr: Any


def _status_label(value: str) -> str:
    return {"PASS": "PASS", "FAIL": "FAIL", "WARNING": "WARNING", "NOT_TESTED": "NOT TESTED"}.get(value, value)


def build_parser() -> argparse.ArgumentParser:
    parser = _Parser(
        prog="scriptguard",
        description=(
            "SCRIPTGUARD — multilingual document integrity and publishing QA. "
            "Deterministic checks only: no OCR, no PDF generation, no fake AI analysis."
        ),
        epilog=(
            "Exit codes: 0 PASS, 1 FAIL, 2 WARNING, 3 NOT TESTED, 64 usage, 65 input/data error, 70 internal error. "
            "See README.md or docs/CLI.md for examples."
        ),
    )
    parser.add_argument("--version", action="version", version=f"scriptguard {__version__}")
    sub = parser.add_subparsers(dest="command", metavar="COMMAND", parser_class=_Parser)

    p_version = sub.add_parser("version", help="Print the SCRIPTGUARD version")
    p_version.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    p_version.set_defaults(handler=_cmd_version)

    for name, summary in (
        ("inspect", "Run the full verification pipeline and print a summary/JSON/HTML result"),
        ("report", "Run the pipeline and write a JSON, HTML, or plain-text report"),
    ):
        p = sub.add_parser(name, help=summary, description=summary)
        _add_pipeline_arguments(p, formats=("summary", "json", "html"))
        p.set_defaults(handler=_cmd_pipeline)
    p_inspect = sub.choices["inspect"]
    p_inspect.description = (
        "Analyze a primary TXT/DOCX/HTML/PDF document. Supply --rendered-pdf for a TXT/DOCX/HTML source, "
        "or --reference-document when the primary is a PDF. Exit code follows the report status. "
        "Use --out DIR to keep rendered page previews and diff images."
    )

    p_compare = sub.add_parser("compare", help="Compare two UTF-8 text files (exact or normalization-aware)")
    p_compare.add_argument("original", type=Path, help="Original/source UTF-8 text file")
    p_compare.add_argument("extracted", type=Path, help="Extracted/candidate UTF-8 text file")
    p_compare.add_argument("--normalization-aware", action="store_true", help="Normalize both sides to NFC in memory before comparing")
    p_compare.add_argument("--format", choices=("summary", "json"), default="summary")
    p_compare.add_argument("-o", "--output", type=Path, help="Write output to this file instead of stdout")
    p_compare.set_defaults(handler=_cmd_compare)

    p_fonts = sub.add_parser("fonts", help="Inspect fonts in a PDF or a TTF/OTF file")
    p_fonts.add_argument("target", type=Path, help="PDF, TTF, or OTF file")
    p_fonts.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    p_fonts.set_defaults(handler=_cmd_fonts)

    return parser


def _add_pipeline_arguments(parser: argparse.ArgumentParser, *, formats: tuple[str, ...]) -> None:
    parser.add_argument("document", type=Path, help="Primary document (.txt, .docx, .html, .htm, .pdf)")
    parser.add_argument("--rendered-pdf", type=Path, help="Exported PDF for a TXT/DOCX/HTML primary")
    parser.add_argument("--reference-document", type=Path, help="Independent TXT/DOCX/HTML source for a PDF primary")
    parser.add_argument("--reference-image", type=Path, help="Reference PNG/JPEG of the expected first page (requires a PDF)")
    parser.add_argument("--font-dir", type=Path, help="Directory containing NotoSansDevanagari-Regular.ttf and NotoSans-Regular.ttf")
    parser.add_argument("--format", choices=formats, default="summary", help="Output format (default: summary)")
    parser.add_argument("--out", type=Path, help="Directory to keep rendered page previews and diff images")
    parser.add_argument("-o", "--output", type=Path, help="Write output to a file instead of stdout")
    parser.add_argument("--dpi", type=int, help="Rasterization DPI (48-200, default 96 or env)")
    parser.add_argument("--max-preview-pages", type=int, help="Maximum pages to rasterize (1-50)")
    parser.add_argument("--reference-threshold", type=float, help="Changed-pixel ratio threshold for reference comparison (0-1)")
    parser.add_argument("--max-upload-mb", type=int, help="Per-file upload limit in MB (1-100)")
    parser.add_argument("--timeout", type=int, help="Processing timeout in seconds (5-600)")
    verbosity = parser.add_mutually_exclusive_group()
    verbosity.add_argument("-v", "--verbose", action="store_true", help="Print pipeline stages to stderr")
    verbosity.add_argument(
        "--progress-events",
        action="store_true",
        help="Emit NDJSON progress events (schema scriptguard.progress.v1) on stderr for CI integrations",
    )


def _read_input_file(path: Path, label: str) -> InputFile:
    path = Path(path)
    if not path.exists():
        raise CliInputError(f"{label} not found: {path}")
    if not path.is_file():
        raise CliInputError(f"{label} is not a regular file: {path}")
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise CliInputError(f"{label} could not be read: {exc}") from exc
    return InputFile(filename=path.name, data=data)


def _read_utf8_file(path: Path, label: str) -> str:
    path = Path(path)
    if not path.exists() or not path.is_file():
        raise CliInputError(f"{label} file not found: {path}")
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise CliInputError(f"{label} file could not be read: {exc}") from exc
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise CliInputError(f"{label} file is not valid UTF-8 (invalid byte at offset {exc.start}).") from exc


def _settings_from_args(args: argparse.Namespace) -> Settings:
    raw = env_settings().model_dump()
    overrides = {
        "render_dpi": args.dpi,
        "max_preview_pages": args.max_preview_pages,
        "reference_diff_threshold": args.reference_threshold,
        "max_upload_mb": args.max_upload_mb,
        "timeout_seconds": args.timeout,
    }
    for key, value in overrides.items():
        if value is not None:
            raw[key] = value
    try:
        return Settings.model_validate(raw)
    except PydanticValidationError as exc:
        messages = "; ".join(f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()[:5])
        raise CliUsageError(f"invalid option value ({messages})") from exc


def _emit(content: str, output: Path | None, stdout: Any) -> None:
    text = content if content.endswith("\n") else content + "\n"
    if output is not None:
        target = Path(output)
        if target.exists() and target.is_dir():
            raise CliInputError(f"Output path is a directory: {target}")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", newline="\n")
        except OSError as exc:
            raise CliInputError(f"Output could not be written: {exc}") from exc
        stdout.write(f"Wrote {len(text.encode('utf-8')):,} bytes to {target}\n")
    else:
        stdout.write(text)


PROGRESS_SCHEMA = "scriptguard.progress.v1"


class ProgressReporter:
    """NDJSON progress events written to stderr when --progress-events is enabled."""

    def __init__(self, stream: Any, *, enabled: bool) -> None:
        self._stream = stream
        self.enabled = enabled
        self._started = time.monotonic()

    def _emit(self, event: dict[str, Any]) -> None:
        if not self.enabled:
            return
        payload = {"schema": PROGRESS_SCHEMA, **event, "elapsed_ms": int((time.monotonic() - self._started) * 1000)}
        self._stream.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self._stream.flush()

    def stage(self, stage: str) -> None:
        self._emit({"event": "stage", "stage": stage})

    def complete(self, *, status: str, exit_code: int) -> None:
        self._emit({"event": "complete", "status": status, "exit_code": exit_code})

    def error(self, *, kind: str, exit_code: int, message: str) -> None:
        self._emit({"event": "error", "kind": kind, "exit_code": exit_code, "message": message})


def _cmd_pipeline(args: argparse.Namespace, rt: _Runtime) -> int:
    reporter = ProgressReporter(rt.stderr, enabled=bool(getattr(args, "progress_events", False)))
    try:
        return _run_pipeline(args, rt, reporter)
    except CliUsageError as exc:
        reporter.error(kind="usage", exit_code=EXIT_USAGE, message=str(exc))
        raise
    except CliInputError as exc:
        reporter.error(kind="input", exit_code=EXIT_INPUT, message=str(exc))
        raise
    except Exception as exc:
        reporter.error(kind="internal", exit_code=EXIT_INTERNAL, message=f"{type(exc).__name__}: {exc}")
        raise


def _run_pipeline(args: argparse.Namespace, rt: _Runtime, reporter: ProgressReporter) -> int:
    settings = _settings_from_args(args)
    primary = _read_input_file(args.document, "Primary document")
    rendered_pdf = _read_input_file(args.rendered_pdf, "Rendered PDF") if args.rendered_pdf else None
    reference_document = _read_input_file(args.reference_document, "Reference document") if args.reference_document else None
    reference_image = _read_input_file(args.reference_image, "Reference image") if args.reference_image else None
    font_dir: Path | None = None
    if args.font_dir is not None:
        font_dir = Path(args.font_dir).expanduser().resolve()
        if not font_dir.is_dir():
            raise CliUsageError(f"--font-dir is not a directory: {font_dir}")

    payload = PipelineInput(
        primary=primary,
        rendered_pdf=rendered_pdf,
        reference_document=reference_document,
        reference_image=reference_image,
        settings=settings,
        font_dir=font_dir,
        analysis_id=new_id("cli"),
    )
    deadline = time.monotonic() + float(settings.timeout_seconds)

    class _TimedOut(Exception):
        pass

    def checkpoint(stage: str) -> None:
        reporter.stage(stage)
        if args.verbose:
            print(f"[scriptguard] stage: {stage}", file=rt.stderr)
        if time.monotonic() > deadline:
            raise _TimedOut(f"processing exceeded the {settings.timeout_seconds}s timeout")

    temporary: tempfile.TemporaryDirectory[str] | None = None
    try:
        if args.out is not None:
            out_dir = Path(args.out)
            if out_dir.exists() and not out_dir.is_dir():
                raise CliInputError(f"--out path exists and is not a directory: {out_dir}")
            try:
                out_dir.mkdir(parents=True, exist_ok=True)
            except OSError as exc:
                raise CliInputError(f"--out directory could not be created: {exc}") from exc
        else:
            temporary = tempfile.TemporaryDirectory(prefix="scriptguard-cli-")
            out_dir = Path(temporary.name)
        try:
            output = run_pipeline(payload, out_dir, checkpoint=checkpoint)
        except _TimedOut as exc:
            raise CliInputError(str(exc)) from exc
        except ScriptGuardError as exc:
            raise CliInputError(exc.message) from exc
        report: Report = output.report
        if args.format == "json":
            content = report_to_json(report)
        elif args.format == "html":
            content = report_to_html(report)
        else:
            content = report_to_summary(report)
            if args.out is None and report.rendering and report.rendering.pages:
                content += "\nPage previews were rendered to a temporary directory and discarded; pass --out DIR to keep them.\n"
            elif args.out is not None and report.rendering and report.rendering.pages:
                content += f"\nPreview artifacts saved under: {out_dir.resolve()}\n"
        _emit(content, args.output, rt.stdout)
        exit_code = STATUS_EXIT[report.status.value]
        reporter.complete(status=report.status.value, exit_code=exit_code)
        return exit_code
    finally:
        if temporary is not None:
            temporary.cleanup()


def _comparison_summary(result: dict[str, Any]) -> str:
    stats = result["stats"]
    lines = [
        f"SCRIPTGUARD comparison — {_status_label(result['status'])}",
        f"Mode: {result['mode']}" + (f" (normalized both sides to {result['normalized_to']} in memory)" if result.get("normalized_to") else " (raw code points)"),
        f"Raw equal: {'yes' if result['raw_equal'] else 'no'} | NFC equal: {'yes' if result['raw_nfc_equal'] else 'no'} | "
        f"Exact compare equal: {'yes' if result['exact_equal'] else 'no'} | Integrity equal: {'yes' if result['integrity_equal'] else 'no'}",
        f"Original: {stats['original_codepoints']} code points, {stats['original_graphemes']} graphemes | "
        f"Extracted: {stats['extracted_codepoints']} code points, {stats['extracted_graphemes']} graphemes",
        f"inserted={stats['inserted']} deleted={stats['deleted']} substituted={stats['substituted']} "
        f"normalization_only={stats['normalization_only']} line_ending_only={stats['line_ending_only']} "
        f"reflow_only={stats['reflow_only']} unchanged={stats['unchanged']}",
    ]
    diffs = result["diffs"]
    if diffs:
        lines.append(f"Code-point diffs ({len(diffs)} shown{' — truncated' if result.get('diffs_truncated') else ''}):")
        for diff in diffs[:30]:
            where = ""
            if diff.get("line_original") or diff.get("line_extracted"):
                where = f" (line {diff.get('line_original') or '?'} → {diff.get('line_extracted') or '?'})"
            lines.append(f"  [{diff['kind']}] original={diff['original']!r} extracted={diff['extracted']!r}{where}")
        if len(diffs) > 30:
            lines.append(f"  … {len(diffs) - 30} more in JSON output")
    else:
        lines.append("Code-point diffs: none")
    if result.get("notes"):
        lines.append("Notes:")
        for note in result["notes"]:
            lines.append(f"  - {note}")
    return "\n".join(lines) + "\n"


def _cmd_compare(args: argparse.Namespace, rt: _Runtime) -> int:
    original = _read_utf8_file(args.original, "Original")
    extracted = _read_utf8_file(args.extracted, "Extracted")
    mode = "normalization" if args.normalization_aware else "exact"
    result = compare_with_mode(original, extracted, mode)
    if args.format == "json":
        content = json.dumps(result, ensure_ascii=False, indent=2)
    else:
        content = _comparison_summary(result)
    _emit(content, args.output, rt.stdout)
    return STATUS_EXIT[result["status"]]


def _font_status(fonts: list[FontReport], *, pdf: bool) -> str:
    if not fonts:
        return "NOT_TESTED"
    if any(f.embedded is False or not f.parses or f.used_missing_codepoints for f in fonts):
        return "WARNING"
    return "PASS"


def _fonts_summary(name: str, kind: str, fonts: list[FontReport], status: str) -> str:
    lines = [f"SCRIPTGUARD font inspection — {_status_label(status)}", f"Source: {name} ({kind})", f"Fonts inspected: {len(fonts)}"]
    for index, font in enumerate(fonts, start=1):
        embedded = "n/a" if font.embedded is None else ("yes" if font.embedded else "no")
        parsed = "yes" if font.parses else "no"
        lines.append(f"  [{index}] {font.source}")
        lines.append(
            f"      embedded={embedded} parsed={parsed} family={font.family or 'unknown'} subfamily={font.subfamily or 'unknown'} "
            f"glyphs={font.glyph_count if font.glyph_count is not None else 'unknown'} cmap={font.unicode_cmap_count} "
            f"used={font.used_codepoints} pages={','.join(map(str, font.pages_used_on)) or 'n/a'}"
        )
        if font.postscript_name or font.version:
            lines.append(f"      postscript={font.postscript_name or 'unknown'} version={font.version or 'unknown'}")
        if font.fs_type_flags:
            lines.append(f"      embedding flags: {', '.join(font.fs_type_flags)}")
        if font.used_missing_codepoints:
            lines.append(f"      used code points missing from font cmap: {', '.join(font.used_missing_codepoints[:24])}")
        if font.error:
            lines.append(f"      note: {font.error}")
    return "\n".join(lines) + "\n"


def _cmd_fonts(args: argparse.Namespace, rt: _Runtime) -> int:
    target: Path = Path(args.target)
    if not target.exists() or not target.is_file():
        raise CliInputError(f"Font target not found: {target}")
    suffix = target.suffix.lower()
    if suffix == ".pdf":
        source = _read_input_file(target, "PDF")
        try:
            doc = ingest_document(source.filename, source.data)
        except ScriptGuardError as exc:
            raise CliInputError(exc.message) from exc
        fonts = list(doc.pdf_fonts)
        status = _font_status(fonts, pdf=True)
        kind = "PDF"
        payload = {"source": source.filename, "format": "pdf", "status": status, "needs_ocr": bool(doc.needs_ocr), "fonts": [f.model_dump(mode="json") for f in fonts]}
    elif suffix in (".ttf", ".otf"):
        source = _read_input_file(target, "Font")
        font = inspect_font_bytes(source.data, source=source.filename, role="inspected-font", embedded=None)
        fonts = [font]
        status = "PASS" if font.parses else "FAIL"
        kind = "font file"
        payload = {"source": source.filename, "format": suffix.lstrip("."), "status": status, "fonts": [f.model_dump(mode="json") for f in fonts]}
    else:
        raise CliInputError(f"Unsupported font target '{target.name}'. Supply a PDF, TTF, or OTF file.")
    if args.json:
        content = json.dumps(payload, ensure_ascii=False, indent=2)
    else:
        content = _fonts_summary(payload["source"], kind, fonts, status)
    _emit(content, None, rt.stdout)
    return STATUS_EXIT[status]


def _cmd_version(args: argparse.Namespace, rt: _Runtime) -> int:
    if args.json:
        rt.stdout.write(json.dumps({"name": "scriptguard", "version": __version__, "report_schema": REPORT_SCHEMA}) + "\n")
    else:
        rt.stdout.write(f"scriptguard {__version__}\n")
    return EXIT_OK


def main(argv: Sequence[str] | None = None, *, stdout: Any = None, stderr: Any = None) -> int:
    """CLI entry point. Returns a process exit code matching the documented table."""
    args_list = list(sys.argv[1:] if argv is None else argv)
    out = stdout if stdout is not None else sys.stdout
    err = stderr if stderr is not None else sys.stderr
    rt = _Runtime(out, err)
    parser = build_parser()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            ns = parser.parse_args(args_list)
        except CliUsageError as exc:
            print(f"scriptguard: usage error: {exc}", file=err)
            print("Run 'scriptguard --help' for usage.", file=err)
            return EXIT_USAGE
        except SystemExit as exc:
            # --help and --version exit 0 from argparse; treat other exits as usage.
            return int(exc.code) if isinstance(exc.code, int) else EXIT_OK
        if not getattr(ns, "command", None):
            parser.print_help(out)
            return EXIT_OK
        handler = ns.handler
        try:
            return int(handler(ns, rt))
        except CliUsageError as exc:
            print(f"scriptguard: usage error: {exc}", file=err)
            return EXIT_USAGE
        except CliInputError as exc:
            print(f"scriptguard: error: {exc}", file=err)
            return EXIT_INPUT
        except BrokenPipeError:
            return EXIT_OK
        except Exception as exc:  # pragma: no cover - defensive
            print(f"scriptguard: internal error: {type(exc).__name__}: {exc}", file=err)
            return EXIT_INTERNAL
