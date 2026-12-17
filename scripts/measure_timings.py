#!/usr/bin/env python3
"""Measure real SCRIPTGUARD timings and write the landing page dataset.

Every scenario is timed two ways from the same machine:

  * ``cli``      - end-to-end wall clock of a fresh subprocess running
                   ``python -m scriptguard_cli inspect ... --format summary``
  * ``pipeline`` - in-process wall clock of ``run_pipeline`` with a
                   checkpoint breakdown of each processing stage

Warm-up runs are discarded. The JSON written here is embedded into the Rust
landing page and served at ``/api/timings``; nothing on the page is invented.

Usage:
  .\\.venv\\Scripts\\python.exe scripts/measure_timings.py
  .\\.venv\\Scripts\\python.exe scripts/measure_timings.py --runs 7 --warmups 2
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "fixtures"
FONT_DIR = FIXTURES / "fonts"
DEFAULT_OUT = ROOT / "landing" / "web" / "timings.json"
MANIFEST = FIXTURES / "expected" / "manifest.json"

# Make the project packages importable when the script runs from a checkout.
for _src in (
    ROOT / "packages" / "core",
    ROOT / "packages" / "unicode",
    ROOT / "packages" / "document",
    ROOT / "packages" / "rendering",
    ROOT / "apps" / "cli",
):
    _text = str(_src)
    if _text not in sys.path:
        sys.path.insert(0, _text)

from scriptguard_core import __version__ as ENGINE_VERSION  # noqa: E402
from scriptguard_core.config import Settings  # noqa: E402
from scriptguard_document import InputFile, PipelineInput, run_pipeline  # noqa: E402

STATUS_EXIT = {"PASS": 0, "FAIL": 1, "WARNING": 2, "NOT_TESTED": 3}

STAGE_LABELS = {
    "validate": "Validate inputs",
    "ingest-primary": "Ingest source",
    "ingest-rendered-pdf": "Ingest PDF",
    "ingest-reference": "Ingest reference",
    "extraction": "Extraction check",
    "unicode": "Unicode analysis",
    "shaping": "HarfBuzz shaping",
    "pdf": "PDF structure + fonts",
    "comparison": "Text comparison",
    "rendering": "Rasterize + visual diff",
    "finalize": "Finalize report",
}

# Checked-in fixtures + expected statuses (see fixtures/expected/manifest.json).
SCENARIOS: list[dict[str, Any]] = [
    {
        "id": "clean_txt_pdf",
        "title": "Clean TXT + PDF",
        "manifest_case": "clean_txt_pdf",
        "blurb": "Authored Nepali TXT paired with its Noto-embedded exported PDF.",
        "primary": "text/nepali_clean.txt",
        "rendered_pdf": "pdf/clean_noto.pdf",
    },
    {
        "id": "altered_extraction",
        "title": "Altered PDF",
        "manifest_case": "altered_extraction",
        "blurb": "Same TXT, exported PDF whose text layer lost one Devanagari vowel sign.",
        "primary": "text/nepali_clean.txt",
        "rendered_pdf": "pdf/nepali_altered.pdf",
    },
    {
        "id": "docx_pdf",
        "title": "Clean DOCX + PDF",
        "manifest_case": "clean_docx_pdf",
        "blurb": "Authored DOCX paragraphs paired with the exported PDF.",
        "primary": "docx/clean_nepali.docx",
        "rendered_pdf": "pdf/clean_noto.pdf",
    },
    {
        "id": "html_pdf",
        "title": "Clean HTML + PDF",
        "manifest_case": "clean_html_pdf",
        "blurb": "Authored HTML (scripts/styles ignored) paired with the exported PDF.",
        "primary": "html/clean_nepali.html",
        "rendered_pdf": "pdf/clean_noto.pdf",
    },
    {
        "id": "visual_reference",
        "title": "Visual reference pass",
        "manifest_case": "visual_pass",
        "blurb": "Clean TXT + PDF plus a reference PNG of the approved first page; all nine checks run.",
        "primary": "text/nepali_clean.txt",
        "rendered_pdf": "pdf/clean_noto.pdf",
        "reference_image": "reference/clean_page_001.png",
    },
    {
        "id": "ocr_scan",
        "title": "OCR-only scan PDF",
        "manifest_case": "ocr_scan_pdf_only",
        "blurb": "Image-only PDF with no text layer; reported as needing OCR, never guessed.",
        "primary": "pdf/nepali_ocr_scan.pdf",
    },
    {
        "id": "pdf_primary",
        "title": "PDF + reference source",
        "manifest_case": "pdf_primary_with_reference_txt",
        "blurb": "PDF as the primary document checked against an independent TXT source.",
        "primary": "pdf/clean_noto.pdf",
        "reference_document": "text/nepali_clean.txt",
    },
    {
        "id": "large_txt",
        "title": "Large TXT (120 KB)",
        "manifest_case": None,
        "expected_status": "NOT_TESTED",
        "blurb": "900 repetitions of the Nepali block (~120 KB); source-only bounded ingestion.",
        "primary": "text/large_nepali.txt",
    },
]

FLAG_FOR_ROLE = {
    "rendered_pdf": "--rendered-pdf",
    "reference_document": "--reference-document",
    "reference_image": "--reference-image",
}


def _round(value: float, digits: int = 2) -> float:
    return round(float(value), digits)


def _percentile(sorted_values: list[float], fraction: float) -> float:
    """Linear-interpolation percentile (numpy default method)."""
    if not sorted_values:
        return 0.0
    if len(sorted_values) == 1:
        return sorted_values[0]
    position = (len(sorted_values) - 1) * fraction
    lower = int(position)
    upper = min(lower + 1, len(sorted_values) - 1)
    weight = position - lower
    return sorted_values[lower] * (1 - weight) + sorted_values[upper] * weight


def _stats(runs_ms: list[float], digits: int = 2) -> dict[str, Any]:
    ordered = sorted(runs_ms)
    return {
        "runs_ms": [_round(v, digits) for v in runs_ms],
        "min_ms": _round(ordered[0], digits),
        "median_ms": _round(statistics.median(ordered), digits),
        "mean_ms": _round(statistics.fmean(ordered), digits),
        "p95_ms": _round(_percentile(ordered, 0.95), digits),
        "max_ms": _round(ordered[-1], digits),
        "stdev_ms": _round(statistics.stdev(ordered) if len(ordered) > 1 else 0.0, digits),
    }


def _cpu_name() -> str:
    if sys.platform == "win32":
        try:
            import winreg

            with winreg.OpenKey(
                winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0"
            ) as key:
                name, _ = winreg.QueryValueEx(key, "ProcessorNameString")
                return " ".join(str(name).split())
        except OSError:
            pass
    try:
        cpuinfo = Path("/proc/cpuinfo")
        if cpuinfo.is_file():
            for line in cpuinfo.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.lower().startswith("model name"):
                    return line.split(":", 1)[1].strip()
    except OSError:
        pass
    return platform.processor() or platform.machine() or "unknown"


def _memory_bytes() -> int | None:
    if sys.platform == "win32":
        try:

            class _MemoryStatusEx(ctypes.Structure):
                _fields_ = [
                    ("dwLength", ctypes.c_ulong),
                    ("dwMemoryLoad", ctypes.c_ulong),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]

            status = _MemoryStatusEx()
            status.dwLength = ctypes.sizeof(_MemoryStatusEx)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):  # type: ignore[attr-defined]
                return int(status.ullTotalPhys)
        except Exception:
            return None
    if hasattr(os, "sysconf"):
        try:
            return int(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"))
        except (ValueError, OSError):
            return None
    return None


def _environment() -> dict[str, Any]:
    mem = _memory_bytes()
    uname = platform.uname()
    return {
        "os": f"{uname.system} {uname.release}",
        "os_build": uname.version,
        "architecture": uname.machine,
        "cpu": _cpu_name(),
        "logical_cpus": os.cpu_count() or 0,
        "memory_gb": round(mem / (1024**3), 1) if mem else None,
        "python": platform.python_version(),
        "python_implementation": platform.python_implementation(),
        "scriptguard": ENGINE_VERSION,
    }


def _clean_env() -> dict[str, str]:
    """Subprocess environment with SCRIPTGUARD_* overrides removed, fonts pinned."""
    env = {
        key: value
        for key, value in os.environ.items()
        if not key.startswith("SCRIPTGUARD_")
    }
    env["SCRIPTGUARD_FONT_DIR"] = str(FONT_DIR)
    env["PYTHONUTF8"] = "1"
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    return env


def _fixture(rel: str) -> Path:
    return FIXTURES / rel


def _cli_command(scenario: dict[str, Any]) -> list[str]:
    command = [
        sys.executable,
        "-m",
        "scriptguard_cli",
        "inspect",
        str(_fixture(scenario["primary"])),
    ]
    for role, flag in FLAG_FOR_ROLE.items():
        if role in scenario:
            command += [flag, str(_fixture(scenario[role]))]
    command += ["--format", "summary"]
    return command


def _run_cli(command: list[str], env: dict[str, str]) -> tuple[float, int, str]:
    started = time.perf_counter()
    completed = subprocess.run(
        command,
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    elapsed_ms = (time.perf_counter() - started) * 1000.0
    output = (completed.stdout or "") + (completed.stderr or "")
    return elapsed_ms, int(completed.returncode), output


def _build_payload(scenario: dict[str, Any]) -> PipelineInput:
    def load(role: str) -> InputFile | None:
        if role not in scenario:
            return None
        path = _fixture(scenario[role])
        return InputFile(filename=path.name, data=path.read_bytes())

    return PipelineInput(
        primary=load("primary"),  # type: ignore[arg-type]
        rendered_pdf=load("rendered_pdf"),
        reference_document=load("reference_document"),
        reference_image=load("reference_image"),
        settings=Settings(),
        font_dir=FONT_DIR,
        analysis_id="measure-timings",
    )


def _run_pipeline_once(scenario: dict[str, Any]) -> dict[str, Any]:
    payload = _build_payload(scenario)
    ticks: list[tuple[str, float]] = []

    def checkpoint(stage: str) -> None:
        ticks.append((stage, time.perf_counter()))

    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="scriptguard-timings-") as temp_dir:
        output = run_pipeline(payload, Path(temp_dir), checkpoint=checkpoint)
    ended = time.perf_counter()

    stages: dict[str, float] = {}
    for index, (stage, tick_time) in enumerate(ticks):
        next_time = ticks[index + 1][1] if index + 1 < len(ticks) else ended
        stages[stage] = stages.get(stage, 0.0) + (next_time - tick_time) * 1000.0
    report = output.report
    return {
        "total_ms": (ended - started) * 1000.0,
        "stages_ms": stages,
        "status": report.status.value,
        "complete": bool(report.complete),
        "checks": {check.id: check.status.value for check in report.checks},
        "findings_count": len(report.findings),
        "extracted_chars": report.extraction.text_char_count,
        "needs_ocr": bool(report.extraction.needs_ocr),
        "primary_script": report.language.primary_script,
    }


def _load_manifest() -> dict[str, Any]:
    return json.loads(MANIFEST.read_text(encoding="utf-8"))


def measure_scenario(
    scenario: dict[str, Any],
    manifest: dict[str, Any],
    *,
    runs: int,
    warmups: int,
    env: dict[str, str],
) -> dict[str, Any]:
    manifest_case = scenario.get("manifest_case")
    expected_status = (
        manifest["cases"][manifest_case]["expected"]["status"]
        if manifest_case
        else scenario["expected_status"]
    )
    expected_exit = STATUS_EXIT[expected_status]
    command = _cli_command(scenario)

    for _ in range(warmups):
        _run_pipeline_once(scenario)
        _, code, _ = _run_cli(command, env)
        if code != expected_exit:
            raise SystemExit(
                f"warm-up exit-code mismatch for {scenario['id']}: expected {expected_exit}, got {code}"
            )

    cli_runs: list[float] = []
    pipeline_runs: list[float] = []
    stage_runs: dict[str, list[float]] = {}
    status = ""
    first_pipeline: dict[str, Any] | None = None

    for _ in range(runs):
        cli_ms, code, output = _run_cli(command, env)
        if code != expected_exit:
            raise SystemExit(
                f"CLI exit-code mismatch for {scenario['id']}: expected {expected_exit}, got {code}\n{output[:400]}"
            )
        pipeline_result = _run_pipeline_once(scenario)
        if pipeline_result["status"] != expected_status:
            raise SystemExit(
                f"pipeline status mismatch for {scenario['id']}: expected {expected_status}, "
                f"got {pipeline_result['status']}"
            )
        cli_runs.append(cli_ms)
        pipeline_runs.append(pipeline_result["total_ms"])
        for stage, duration in pipeline_result["stages_ms"].items():
            stage_runs.setdefault(stage, []).append(duration)
        if first_pipeline is None:
            first_pipeline = pipeline_result
            status = pipeline_result["status"]
        print(
            f"  {scenario['id']}: cli={cli_ms:.0f} ms  pipeline={pipeline_result['total_ms']:.0f} ms",
            flush=True,
        )

    assert first_pipeline is not None
    cli_stats = _stats(cli_runs)
    pipeline_stats = _stats(pipeline_runs)
    stage_medians = {
        stage: _round(statistics.median(values), 2) for stage, values in stage_runs.items()
    }
    median_cli = cli_stats["median_ms"]
    median_pipeline = pipeline_stats["median_ms"]

    inputs = []
    for role in ("primary", "rendered_pdf", "reference_document", "reference_image"):
        if role in scenario:
            rel = scenario[role]
            inputs.append({"role": role, "path": f"fixtures/{rel}", "bytes": _fixture(rel).stat().st_size})

    ordered_stages = list(stage_medians)
    return {
        "id": scenario["id"],
        "title": scenario["title"],
        "blurb": scenario["blurb"],
        "inputs": inputs,
        "status": status,
        "exit_code": expected_exit,
        "complete": first_pipeline["complete"],
        "checks": first_pipeline["checks"],
        "findings_count": first_pipeline["findings_count"],
        "extracted_chars": first_pipeline["extracted_chars"],
        "primary_script": first_pipeline["primary_script"],
        "cli": cli_stats,
        "pipeline": pipeline_stats,
        "startup_overhead_median_ms": _round(median_cli - median_pipeline, 2),
        "stage_order": ordered_stages,
        "stages_ms": stage_medians,
        "pipeline_share_of_cli_pct": _round(median_pipeline / median_cli * 100.0, 1) if median_cli else 0.0,
    }


def build_document(args: argparse.Namespace) -> dict[str, Any]:
    env = _clean_env()
    manifest = _load_manifest()
    selected = set(args.only.split(",")) if args.only else None
    scenarios = [s for s in SCENARIOS if selected is None or s["id"] in selected]
    if not scenarios:
        raise SystemExit(f"No scenarios matched --only {args.only!r}")

    print(
        f"Measuring {len(scenarios)} scenario(s): {args.warmups} warm-up + {args.runs} measured runs each",
        flush=True,
    )
    results = []
    for scenario in scenarios:
        print(f"[{scenario['id']}]", flush=True)
        results.append(
            measure_scenario(
                scenario, manifest, runs=args.runs, warmups=args.warmups, env=env
            )
        )

    cli_medians = [r["cli"]["median_ms"] for r in results]
    pipeline_medians = [r["pipeline"]["median_ms"] for r in results]
    settings = Settings()
    return {
        "schema": "scriptguard.timings.v1",
        "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "engine": {"name": "scriptguard", "version": ENGINE_VERSION},
        "environment": _environment(),
        "settings": {
            "render_dpi": settings.render_dpi,
            "max_preview_pages": settings.max_preview_pages,
            "timeout_seconds": settings.timeout_seconds,
            "max_upload_mb": settings.max_upload_mb,
            "reference_diff_threshold": settings.reference_diff_threshold,
            "font_dir": "fixtures/fonts",
            "output_format": "summary",
        },
        "protocol": {
            "warmups_discarded": args.warmups,
            "measured_runs": args.runs,
            "cli": (
                "Fresh subprocess per run: python -m scriptguard_cli inspect <fixtures> --format summary. "
                "Wall clock from process launch to exit; stdout/stderr captured and discarded. "
                "Includes Python start-up, imports, argument parsing, pipeline, summary formatting, and temp-dir cleanup."
            ),
            "pipeline": (
                "In-process run_pipeline() over the same fixture payload with default Settings(). "
                "Wall clock around the call only; excludes interpreter start-up and report formatting. "
                "Stage durations are deltas between pipeline checkpoints, median across runs."
            ),
            "warmups": "Discarded runs before measurement to warm the OS file cache and Python bytecode.",
            "statistics": "Median, mean, min, max, p95 (linear interpolation), sample standard deviation across measured runs.",
        },
        "totals": {
            "scenarios": len(results),
            "fastest_cli_median_ms": min(cli_medians),
            "slowest_cli_median_ms": max(cli_medians),
            "median_cli_ms": _round(statistics.median(cli_medians), 2),
            "median_pipeline_ms": _round(statistics.median(pipeline_medians), 2),
        },
        "stage_labels": STAGE_LABELS,
        "scenarios": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Measure real SCRIPTGUARD timings.")
    parser.add_argument("--runs", type=int, default=7, help="Measured runs per scenario (default: 7)")
    parser.add_argument("--warmups", type=int, default=2, help="Discarded warm-up runs (default: 2)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help="Output JSON path")
    parser.add_argument("--only", default="", help="Comma-separated scenario ids to measure")
    args = parser.parse_args()
    if args.runs < 1:
        raise SystemExit("--runs must be at least 1")
    if args.warmups < 0:
        raise SystemExit("--warmups cannot be negative")

    document = build_document(args)
    out_path = args.out if args.out.is_absolute() else ROOT / args.out
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"\nWrote {out_path} ({out_path.stat().st_size:,} bytes)")
    print(f"CLI median range: {document['totals']['fastest_cli_median_ms']} - {document['totals']['slowest_cli_median_ms']} ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
