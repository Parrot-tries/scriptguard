"""Document ingestion, font inspection, and analysis pipeline for SCRIPTGUARD."""

from .fonts import inspect_font_bytes, inspect_pdf_fonts
from .ingest import ExtractedDocument, detect_format, format_from_filename, ingest_document
from .pipeline import (
    CHECK_ORDER,
    REQUIRED_CHECKS,
    InputFile,
    PipelineInput,
    PipelineOutput,
    ResolvedInputs,
    combine_status,
    preflight_submission,
    resolve_submission,
    run_pipeline,
)

__all__ = [
    "ExtractedDocument",
    "detect_format",
    "format_from_filename",
    "ingest_document",
    "inspect_font_bytes",
    "inspect_pdf_fonts",
    "CHECK_ORDER",
    "REQUIRED_CHECKS",
    "InputFile",
    "PipelineInput",
    "PipelineOutput",
    "ResolvedInputs",
    "combine_status",
    "preflight_submission",
    "resolve_submission",
    "run_pipeline",
]
