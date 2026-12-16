"""Deterministic analysis pipeline: ingest -> Unicode -> shaping -> PDF checks -> report.

Every check is evidence-backed. SCRIPTGUARD never synthesizes a PDF and never
executes document content. Optional companion files are always explicit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from scriptguard_core import ENGINE_NAME, REPORT_SCHEMA, __version__
from scriptguard_core.config import Settings, default_font_dir
from scriptguard_core.errors import ExtractionError, ValidationError
from scriptguard_core.models import (
    AssetInfo,
    CheckResult,
    CheckStatus,
    ComparisonReport,
    Evidence,
    ExtractionSummary,
    Finding,
    InputFileInfo,
    LanguageSummary,
    PdfInspection,
    RenderingReport,
    Report,
    Severity,
    ShapingReport,
    UnicodeReport,
)
from scriptguard_core.utils import new_id, sha256_bytes, utc_now_iso
from scriptguard_rendering import render_pdf_pages, validate_reference_image
from scriptguard_unicode import analyze_shaping, analyze_unicode, compare_texts, unicode_check_status

from .ingest import ExtractedDocument, detect_format, ingest_document

Checkpoint = Callable[[str], None]

CHECK_ORDER = (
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

REQUIRED_CHECKS = frozenset(
    {
        "extraction",
        "unicode",
        "shaping",
        "pdf_structure",
        "pdf_fonts",
        "pdf_text",
        "comparison",
        "rendering",
    }
)

UNSUPPORTED_CHECKS: list[dict[str, str]] = [
    {
        "id": "pdf-generation",
        "title": "PDF generation / document conversion",
        "reason": "SCRIPTGUARD inspects PDFs supplied by the user. It does not synthesize PDFs from TXT, DOCX, or HTML.",
    },
    {
        "id": "ocr",
        "title": "OCR and scanned-page text reconstruction",
        "reason": "Pages without a text layer are reported as requiring OCR; SCRIPTGUARD never treats OCR output as verified original text.",
    },
    {
        "id": "font-substitution-trace",
        "title": "Exact font-substitution tracing",
        "reason": "SCRIPTGUARD inspects embedded font programs and non-embedded font resources; it does not reconstruct an external font-substitution log.",
    },
    {
        "id": "semantic-equivalence",
        "title": "Semantic / meaning-level comparison",
        "reason": "Comparison is deterministic at code-point and grapheme level. Paraphrase, translation, or meaning equivalence is not evaluated.",
    },
]


@dataclass
class InputFile:
    filename: str
    data: bytes

    @property
    def size_bytes(self) -> int:
        return len(self.data)


@dataclass
class PipelineInput:
    primary: InputFile
    rendered_pdf: InputFile | None = None
    reference_document: InputFile | None = None
    reference_image: InputFile | None = None
    settings: Settings = field(default_factory=Settings)
    font_dir: Path | None = None
    analysis_id: str | None = None


@dataclass
class PipelineOutput:
    report: Report
    primary_text: str
    source_text: str | None
    pdf_text: str | None
    artifact_files: list[str] = field(default_factory=list)


@dataclass
class ResolvedInputs:
    primary_format: str
    pdf_format: str | None
    roles: list[tuple[str, InputFile, str]]
    has_reference_document: bool
    has_rendered_pdf: bool
    reference_image_size: tuple[int, int] | None


def _max_bytes(settings: Settings) -> int:
    return settings.max_upload_mb * 1024 * 1024


def _file_format(filename: str) -> str:
    try:
        return _extension_format(filename)
    except Exception:
        return "unknown"


def _extension_format(filename: str) -> str:
    from scriptguard_document.ingest import format_from_filename

    return format_from_filename(filename)


def resolve_submission(payload: PipelineInput) -> ResolvedInputs:
    """Validate file roles, extensions, magic bytes, image decodability, and limits."""
    settings = payload.settings
    limit = _max_bytes(settings)
    primary = payload.primary
    if primary is None:
        raise ValidationError("A primary document is required.")
    if len(primary.data) > limit:
        raise ValidationError(
            f"Primary document '{primary.filename}' is {len(primary.data):,} bytes, above the {limit:,}-byte upload limit."
        )
    primary_format = detect_format(primary.filename, primary.data)

    roles: list[tuple[str, InputFile, str]] = [("primary", primary, primary_format)]
    reference_image_size: tuple[int, int] | None = None
    has_rendered_pdf = payload.rendered_pdf is not None
    has_reference_document = payload.reference_document is not None

    if primary_format == "pdf":
        if payload.rendered_pdf is not None:
            raise ValidationError(
                "rendered_pdf is only accepted when the primary document is TXT, DOCX, or HTML. "
                "For a PDF primary document, use reference_document for an optional TXT/DOCX/HTML source."
            )
        if payload.reference_document is not None:
            ref = payload.reference_document
            if len(ref.data) > limit:
                raise ValidationError(f"Reference document '{ref.filename}' exceeds the {limit:,}-byte upload limit.")
            ref_format = detect_format(ref.filename, ref.data)
            if ref_format == "pdf":
                raise ValidationError(
                    "reference_document must be TXT, DOCX, or HTML source text; a second PDF cannot serve as the reference."
                )
            roles.append(("reference_document", ref, ref_format))
        pdf_format: str | None = "pdf"
    else:
        if payload.reference_document is not None:
            raise ValidationError(
                "reference_document is only accepted when the primary document is a PDF. "
                "For TXT, DOCX, or HTML, supply the exported PDF as rendered_pdf."
            )
        if payload.rendered_pdf is not None:
            pdf = payload.rendered_pdf
            if len(pdf.data) > limit:
                raise ValidationError(f"Rendered PDF '{pdf.filename}' exceeds the {limit:,}-byte upload limit.")
            pdf_format = detect_format(pdf.filename, pdf.data)
            if pdf_format != "pdf":
                raise ValidationError(
                    f"rendered_pdf must be a .pdf file. Received '{pdf.filename}' ({_file_format(pdf.filename)})."
                )
            roles.append(("rendered_pdf", pdf, "pdf"))
        else:
            pdf_format = None

    if payload.reference_image is not None:
        image = payload.reference_image
        if len(image.data) > limit:
            raise ValidationError(f"Reference image '{image.filename}' exceeds the {limit:,}-byte upload limit.")
        if not image.data:
            raise ValidationError("Reference image is empty.")
        try:
            reference_image_size = validate_reference_image(image.data)
        except ValueError as exc:
            raise ValidationError(f"Reference image is not a valid PNG or JPEG: {exc}") from exc
        if pdf_format is None:
            raise ValidationError("reference_image requires a PDF to render and compare (rendered_pdf or a PDF primary).")
        roles.append(("reference_image", image, "image"))

    return ResolvedInputs(
        primary_format=primary_format,
        pdf_format=pdf_format,
        roles=roles,
        has_reference_document=has_reference_document,
        has_rendered_pdf=has_rendered_pdf,
        reference_image_size=reference_image_size,
    )


def preflight_submission(payload: PipelineInput) -> ResolvedInputs:
    """Public preflight used by the API before queuing and by the CLI before analysis."""
    return resolve_submission(payload)


def _input_info(role: str, file: InputFile, fmt: str) -> InputFileInfo:
    return InputFileInfo(
        role=role,
        filename=Path(file.filename or "document").name,
        format=fmt,
        size_bytes=len(file.data),
        sha256=sha256_bytes(file.data),
    )


def _check(
    check_id: str,
    title: str,
    status: CheckStatus,
    summary: str,
    *,
    required: bool | None = None,
    evidence: list[Evidence] | None = None,
    metrics: dict | None = None,
    recommendation: str | None = None,
) -> CheckResult:
    return CheckResult(
        id=check_id,
        title=title,
        required=check_id in REQUIRED_CHECKS if required is None else required,
        status=status,
        summary=summary,
        evidence=evidence or [],
        metrics=metrics or {},
        recommendation=recommendation,
    )


def _finding(
    check_id: str,
    code: str,
    title: str,
    severity: Severity,
    message: str,
    *,
    evidence: list[Evidence] | None = None,
    recommendation: str | None = None,
) -> Finding:
    return Finding(
        id=new_id("finding"),
        check_id=check_id,
        code=code,
        title=title,
        severity=severity,
        message=message,
        evidence=evidence or [],
        recommendation=recommendation,
    )


def _format_evidence(doc: ExtractedDocument) -> list[Evidence]:
    evidence = [
        Evidence(label="format", value=doc.format),
        Evidence(label="extraction_method", value=doc.method),
        Evidence(label="characters", value=str(doc.char_count)),
        Evidence(label="size_bytes", value=str(doc.size_bytes)),
    ]
    if doc.encoding:
        evidence.append(Evidence(label="encoding", value=doc.encoding))
    if doc.page_count is not None:
        evidence.append(Evidence(label="pdf_pages", value=str(doc.page_count)))
    return evidence


def _resolve_fonts(font_dir: Path | None) -> dict[str, Path]:
    directory = Path(font_dir) if font_dir is not None else default_font_dir()
    if directory is None or not directory.is_dir():
        return {}
    mapping = {
        "Devanagari": directory / "NotoSansDevanagari-Regular.ttf",
        "Latin": directory / "NotoSans-Regular.ttf",
    }
    return {label: path for label, path in mapping.items() if path.is_file()}


def _pdf_inspection(doc: ExtractedDocument) -> PdfInspection:
    metadata = dict(doc.metadata or {})
    return PdfInspection(
        parsed=True,
        page_count=doc.page_count or 0,
        encrypted=bool(doc.encrypted),
        metadata=metadata,
        needs_ocr=bool(doc.needs_ocr),
        pages=list(doc.pdf_pages),
        fonts=list(doc.pdf_fonts),
        text_char_count=doc.char_count,
        text_extracted=bool(doc.text.strip()),
        producer=metadata.get("producer"),
        creator=metadata.get("creator"),
        notes=list(doc.warnings),
    )


def _extraction_check(primary_doc: ExtractedDocument, primary_format: str) -> tuple[CheckResult, list[Finding]]:
    status = CheckStatus.PASS
    summary = f"Extracted {primary_doc.char_count:,} characters from the primary {primary_format.upper()} document."
    recommendation = None
    if primary_format == "pdf" and primary_doc.needs_ocr:
        # The primary extraction check is NOT_TESTED; the warning-level
        # ocr-required finding is attached to the pdf_text check by _pdf_checks.
        status = CheckStatus.NOT_TESTED
        summary = "The PDF has image-only page(s) without a text layer; OCR is required and was not performed."
        recommendation = "Upload a PDF with a searchable text layer or extract text with OCR separately and verify it against the source."
    elif not primary_doc.text.strip():
        status = CheckStatus.WARNING
        summary = "The primary document was decoded but contains no non-whitespace text."
        recommendation = "Confirm the document is intentionally empty before publishing or comparing it."
    return (
        _check(
            "extraction",
            "Primary extraction",
            status,
            summary,
            evidence=_format_evidence(primary_doc),
            metrics={"characters": primary_doc.char_count, "warnings": len(primary_doc.warnings)},
            recommendation=recommendation,
        ),
        [],
    )


def _unicode_check(
    analysis_text: str,
    *,
    primary_ocr: bool,
) -> tuple[UnicodeReport | None, CheckResult, list[Finding]]:
    if primary_ocr:
        return (
            None,
            _check(
                "unicode",
                "Unicode integrity",
                CheckStatus.NOT_TESTED,
                "No text layer was available, so Unicode integrity could not be evaluated.",
                recommendation="Provide a PDF text layer or a source document reference.",
            ),
            [],
        )
    report = analyze_unicode(analysis_text)
    status = unicode_check_status(report)
    findings: list[Finding] = []
    for issue in report.issues:
        evidence = [Evidence(label="codepoint", value=cp) for cp in issue.codepoints[:6]]
        for occ in issue.occurrences[:3]:
            evidence.append(
                Evidence(
                    label=f"line {occ.line}, col {occ.column}",
                    value=f"{occ.codepoint} {occ.name} — {occ.context}",
                )
            )
        if issue.truncated:
            evidence.append(Evidence(label="occurrences", value=f"{issue.count} total; first {len(issue.occurrences)} shown"))
        findings.append(
            _finding(
                "unicode",
                issue.code,
                issue.title,
                issue.severity,
                issue.message,
                evidence=evidence,
                recommendation=issue.recommendation,
            )
        )
    if not report.issues:
        summary = (
            f"No Unicode issues across {report.codepoint_count:,} code points and {report.grapheme_count:,} grapheme clusters."
        )
    else:
        fail_count = sum(1 for i in report.issues if i.severity == Severity.FAIL)
        warn_count = sum(1 for i in report.issues if i.severity == Severity.WARNING)
        info_count = sum(1 for i in report.issues if i.severity == Severity.INFO)
        summary = (
            f"{len(report.issues)} issue group(s) across {report.codepoint_count:,} code points: "
            f"{fail_count} fail-level, {warn_count} warning-level, {info_count} informational."
        )
    evidence = [
        Evidence(label="normalization_form", value=report.normalization_form),
        Evidence(label="normalized_nfc", value=str(report.normalized_nfc).lower()),
        Evidence(label="normalized_nfd", value=str(report.normalized_nfd).lower()),
        Evidence(label="primary_script", value=report.language.primary_script),
        Evidence(label="non_ascii_codepoints", value=str(report.non_ascii_codepoints)),
        Evidence(label="combining_marks", value=str(report.combining_mark_count)),
    ]
    recommendation = (
        "Review the flagged code points and restore the intended characters in the source."
        if status == CheckStatus.FAIL
        else "Review warning-level groups before publishing; informational invisible characters are recorded, not automatically classified as defects."
        if status == CheckStatus.WARNING
        else None
    )
    check = _check(
        "unicode",
        "Unicode integrity",
        status,
        summary,
        evidence=evidence,
        metrics={
            "codepoint_count": report.codepoint_count,
            "grapheme_count": report.grapheme_count,
            "issue_groups": len(report.issues),
            "devanagari_conjuncts": report.devanagari.conjunct_clusters,
        },
        recommendation=recommendation,
    )
    return report, check, findings


def _shaping_check(
    analysis_text: str,
    fonts: dict[str, Path],
    *,
    primary_ocr: bool,
) -> tuple[ShapingReport | None, CheckResult, list[Finding]]:
    if primary_ocr:
        return (
            None,
            _check(
                "shaping",
                "Devanagari & complex-script shaping",
                CheckStatus.NOT_TESTED,
                "No text layer was available, so cluster shaping could not be evaluated.",
                recommendation="Provide a PDF text layer or a source document reference.",
            ),
            [],
        )
    elif not analysis_text:
        return (
            None,
            _check(
                "shaping",
                "Devanagari & complex-script shaping",
                CheckStatus.NOT_TESTED,
                "The primary text is empty, so there are no clusters to shape.",
                recommendation="Supply a document with text to run shaping diagnostics.",
            ),
            [],
        )
    report = analyze_shaping(analysis_text, fonts)
    findings: list[Finding] = []
    if not report.fonts_used:
        return (
            report,
            _check(
                "shaping",
                "Devanagari & complex-script shaping",
                CheckStatus.NOT_TESTED,
                "No usable shaping font was found, so HarfBuzz cluster shaping did not run.",
                recommendation="Set SCRIPTGUARD_FONT_DIR to a directory containing NotoSansDevanagari-Regular.ttf and NotoSans-Regular.ttf.",
            ),
            [],
        )
    font_labels = ", ".join(sorted(report.fonts_used))
    if report.missing_glyph_count > 0:
        status = CheckStatus.WARNING
        samples = [c.text for c in report.missing_clusters[:5]]
        findings.append(
            _finding(
                "shaping",
                "missing-glyphs",
                "Glyph coverage missing for some clusters",
                Severity.WARNING,
                f"HarfBuzz shaping produced {report.missing_glyph_count} .notdef (glyph 0) glyph occurrence(s) across {report.cluster_count} shaped clusters with the bundled font(s).",
                evidence=[
                    Evidence(label="fonts", value=font_labels),
                    Evidence(label="missing_occurrences", value=str(report.missing_glyph_count)),
                    Evidence(label="examples", value=", ".join(samples) or "(whitespace only)"),
                ],
                recommendation="Install a font that covers every script in the text or restrict the copy to covered writing systems, then re-run.",
            )
        )
        summary = (
            f"Shaped {report.cluster_count:,} cluster occurrences ({report.shaped_cluster_count:,} distinct forms) with {font_labels}; "
            f"{report.missing_glyph_count} glyph(s) are missing."
        )
    else:
        status = CheckStatus.PASS
        summary = (
            f"Shaped {report.cluster_count:,} cluster occurrences ({report.shaped_cluster_count:,} distinct forms, "
            f"{report.glyph_count:,} glyphs) with {font_labels}; no missing glyphs."
        )
    evidence = [
        Evidence(label="fonts_used", value=font_labels),
        Evidence(label="clusters", value=f"{report.cluster_count} occurrences / {report.shaped_cluster_count} distinct"),
        Evidence(label="glyphs", value=str(report.glyph_count)),
        Evidence(label="missing_glyphs", value=str(report.missing_glyph_count)),
    ]
    for label, font_report in sorted(report.fonts_used.items()):
        evidence.append(
            Evidence(
                label=f"font:{label}",
                value=f"{font_report.family or font_report.source} — {font_report.glyph_count or 0} glyphs, {font_report.unicode_cmap_count} cmap entries",
            )
        )
    return (
        report,
        _check(
            "shaping",
            "Devanagari & complex-script shaping",
            status,
            summary,
            evidence=evidence,
            metrics={
                "cluster_occurrences": report.cluster_count,
                "distinct_clusters": report.shaped_cluster_count,
                "glyphs": report.glyph_count,
                "missing_glyphs": report.missing_glyph_count,
            },
            recommendation="Review the missing clusters and the shaping font coverage." if status == CheckStatus.WARNING else None,
        ),
        findings,
    )


def _not_tested_pdf_check(check_id: str, title: str, reason: str, recommendation: str) -> CheckResult:
    return _check(check_id, title, CheckStatus.NOT_TESTED, reason, recommendation=recommendation)


def _pdf_checks(
    pdf_doc: ExtractedDocument | None,
    *,
    is_primary_pdf: bool,
) -> tuple[CheckResult, CheckResult, CheckResult, list[Finding]]:
    if pdf_doc is None:
        recommendation = "Supply a PDF exported from your document as rendered_pdf (or analyze a PDF directly)."
        return (
            _not_tested_pdf_check("pdf_structure", "PDF structure", "No PDF was supplied; PDF structure was not tested.", recommendation),
            _not_tested_pdf_check("pdf_fonts", "PDF fonts", "No PDF was supplied; embedded fonts were not inspected.", recommendation),
            _not_tested_pdf_check("pdf_text", "PDF text layer", "No PDF was supplied; PDF text extraction was not tested.", recommendation),
            [],
        )

    findings: list[Finding] = []
    if pdf_doc.needs_ocr:
        evidence = [
            Evidence(
                label="image_only_pages",
                value=", ".join(str(p.page) for p in pdf_doc.pdf_pages if p.needs_ocr)[:300],
            ),
            Evidence(label="pages", value=str(pdf_doc.page_count or 0)),
        ]
        findings.append(
            _finding(
                "pdf_text",
                "ocr-required",
                "OCR required for image-only PDF page(s)",
                Severity.WARNING,
                "At least one PDF page contains images but no extractable text layer. OCR was not performed, so the text content of those pages is unverified.",
                evidence=evidence,
                recommendation="Export a PDF with an embedded text layer or OCR the scanned pages separately, then compare the result with the original source.",
            )
        )

    structure_evidence = [
        Evidence(label="pages", value=str(pdf_doc.page_count or 0)),
        Evidence(label="encrypted", value=str(bool(pdf_doc.encrypted)).lower()),
    ]
    if pdf_doc.metadata.get("producer"):
        structure_evidence.append(Evidence(label="producer", value=pdf_doc.metadata["producer"]))
    if pdf_doc.metadata.get("creator"):
        structure_evidence.append(Evidence(label="creator", value=pdf_doc.metadata["creator"]))
    structure_status = CheckStatus.WARNING if pdf_doc.encrypted else CheckStatus.PASS
    if pdf_doc.encrypted:
        findings.append(
            _finding(
                "pdf_structure",
                "pdf-encrypted",
                "PDF has encryption flags",
                Severity.WARNING,
                "The PDF opened without a password but carries encryption metadata; some readers or extraction tools may treat it differently.",
                evidence=structure_evidence,
                recommendation="Decide whether encryption is required for distribution and confirm downstream extraction with a reader that matches your audience.",
            )
        )
    structure = _check(
        "pdf_structure",
        "PDF structure",
        structure_status,
        f"PDF parsed with {pdf_doc.page_count or 0} page(s); metadata and page geometry are readable.",
        evidence=structure_evidence,
        metrics={"pages": pdf_doc.page_count or 0, "text_characters": pdf_doc.char_count},
        recommendation="Review encryption handling before distribution." if pdf_doc.encrypted else None,
    )

    # Font inspection.
    font_findings: list[Finding] = []
    fonts = pdf_doc.pdf_fonts or []
    if pdf_doc.needs_ocr and not fonts:
        fonts_check = _check(
            "pdf_fonts",
            "PDF fonts",
            CheckStatus.NOT_TESTED,
            "The PDF has no text layer or embedded text fonts to inspect.",
            evidence=[Evidence(label="fonts_found", value="0")],
            recommendation="Supply a PDF with a text layer.",
        )
    elif not fonts:
        fonts_check = _check(
            "pdf_fonts",
            "PDF fonts",
            CheckStatus.NOT_TESTED,
            "No text-rendering fonts were referenced by extracted text spans.",
            evidence=[Evidence(label="fonts_found", value="0")],
            recommendation="Confirm the PDF has a text layer; if text is vector outlines, font coverage cannot be inspected.",
        )
    else:
        unembedded = [f for f in fonts if f.embedded is False]
        uninspectable = [f for f in fonts if f.embedded is not False and not f.parses]
        missing_cov = [f for f in fonts if f.used_missing_codepoints]
        for f in unembedded:
            font_findings.append(
                _finding(
                    "pdf_fonts",
                    "font-not-embedded",
                    "PDF font program is not embedded",
                    Severity.WARNING,
                    f"Font '{f.source}' is referenced by text spans but has no embedded font program. Rendering depends on the reader's local fonts and substitution is possible.",
                    evidence=[
                        Evidence(label="font", value=f.source),
                        Evidence(label="pdf_subtype", value=f.pdf_subtype or "unknown"),
                        Evidence(label="pages_used_on", value=", ".join(map(str, f.pages_used_on)) or "unknown"),
                    ],
                    recommendation=f"Embed the font program for '{f.source}' (or a licensed equivalent) in the exporting application before publishing.",
                )
            )
        for f in uninspectable:
            font_findings.append(
                _finding(
                    "pdf_fonts",
                    "font-not-inspectable",
                    "PDF font program could not be parsed",
                    Severity.WARNING,
                    f"Embedded font '{f.source}' could not be parsed with fontTools: {f.error or 'unknown reason'}.",
                    evidence=[Evidence(label="font", value=f.source), Evidence(label="pdf_subtype", value=f.pdf_subtype or "unknown")],
                    recommendation="Re-embed a standard TrueType/OpenType font and re-export the PDF.",
                )
            )
        for f in missing_cov:
            font_findings.append(
                _finding(
                    "pdf_fonts",
                    "font-missing-codepoints",
                    "Embedded PDF font lacks code points used by its text spans",
                    Severity.WARNING,
                    f"Font '{f.source}' is used for text containing code points outside its Unicode cmap: {', '.join(f.used_missing_codepoints[:8])}.",
                    evidence=[
                        Evidence(label="font", value=f.source),
                        Evidence(label="missing_codepoints", value=", ".join(f.used_missing_codepoints[:24])),
                        Evidence(label="used_codepoints", value=str(f.used_codepoints)),
                    ],
                    recommendation="Confirm the glyphs render from the embedded font program; if not, choose a covering font and re-export.",
                )
            )
        if unembedded:
            fonts_status = CheckStatus.WARNING
            fonts_summary = f"{len(unembedded)} of {len(fonts)} used PDF font resource(s) are not embedded."
            fonts_rec = "Embed every font used for visible text in the PDF."
        elif uninspectable or missing_cov:
            fonts_status = CheckStatus.WARNING
            fonts_summary = f"{len(fonts)} font resource(s) inspected; {len(uninspectable)} not parseable and {len(missing_cov)} with codepoint coverage gaps."
            fonts_rec = "Review the font warnings and re-export with a fully embedded, covering font."
        else:
            fonts_status = CheckStatus.PASS
            fonts_summary = f"All {len(fonts)} used PDF font resource(s) are embedded and parse cleanly."
            fonts_rec = None
        font_evidence = [
            Evidence(
                label=f.source,
                value=(
                    f"embedded={'n/a' if f.embedded is None else str(f.embedded).lower()}, parsed={'yes' if f.parses else 'no'}, "
                    f"family={f.family or 'unknown'}, glyphs={f.glyph_count if f.glyph_count is not None else 'unknown'}, "
                    f"pages={','.join(map(str, f.pages_used_on)) or 'unknown'}"
                ),
            )
            for f in fonts[:12]
        ]
        fonts_check = _check(
            "pdf_fonts",
            "PDF fonts",
            fonts_status,
            fonts_summary,
            evidence=font_evidence,
            metrics={
                "font_resources": len(fonts),
                "not_embedded": len(unembedded),
                "unparseable": len(uninspectable),
                "coverage_gaps": len(missing_cov),
            },
            recommendation=fonts_rec,
        )
    findings.extend(font_findings)

    # PDF text layer.
    if pdf_doc.needs_ocr:
        pdf_text_check = _check(
            "pdf_text",
            "PDF text layer",
            CheckStatus.NOT_TESTED,
            "OCR is required for image-only page(s); the PDF text layer is incomplete and was not treated as verified text.",
            evidence=[
                Evidence(label="extractable_characters", value=str(pdf_doc.char_count)),
                Evidence(label="image_only_pages", value=", ".join(str(p.page) for p in pdf_doc.pdf_pages if p.needs_ocr)[:300]),
            ],
            recommendation="OCR the scanned pages separately or export a searchable PDF, then re-run verification.",
        )
    elif not pdf_doc.text.strip():
        pdf_text_check = _check(
            "pdf_text",
            "PDF text layer",
            CheckStatus.WARNING,
            "The PDF opened but contains no extractable text and no scanned image pages.",
            evidence=[Evidence(label="pages", value=str(pdf_doc.page_count or 0))],
            recommendation="Confirm the PDF has extractable text; if it is built from vector outlines, no text layer can be checked.",
        )
        findings.append(
            _finding(
                "pdf_text",
                "pdf-text-empty",
                "PDF text layer is empty",
                Severity.WARNING,
                "No characters could be extracted from the PDF even though it is not flagged as an image-only scan.",
                evidence=[Evidence(label="pages", value=str(pdf_doc.page_count or 0))],
                recommendation="Export the PDF with selectable text so extraction can be verified.",
            )
        )
    else:
        partial_pages = [p.page for p in pdf_doc.pdf_pages if p.char_count == 0]
        if partial_pages:
            pdf_text_check = _check(
                "pdf_text",
                "PDF text layer",
                CheckStatus.WARNING,
                f"Text extracted from the PDF, but {len(partial_pages)} page(s) have no extractable characters.",
                evidence=[
                    Evidence(label="extractable_characters", value=str(pdf_doc.char_count)),
                    Evidence(label="pages_without_text", value=", ".join(map(str, partial_pages))[:300]),
                ],
                recommendation="Inspect the pages without text; provide a complete text layer or source reference.",
            )
            findings.append(
                _finding(
                    "pdf_text",
                    "pdf-partial-text-layer",
                    "Some PDF pages have no extractable text",
                    Severity.WARNING,
                    f"{len(partial_pages)} PDF page(s) yielded no text layer: {', '.join(map(str, partial_pages[:20]))}.",
                    evidence=[Evidence(label="pages_without_text", value=", ".join(map(str, partial_pages))[:300])],
                    recommendation="Check those pages for rasterized text or export them with a searchable text layer.",
                )
            )
        else:
            pdf_text_check = _check(
                "pdf_text",
                "PDF text layer",
                CheckStatus.PASS,
                f"Extracted {pdf_doc.char_count:,} characters from the PDF text layer on all {pdf_doc.page_count or 0} page(s).",
                evidence=[
                    Evidence(label="extractable_characters", value=str(pdf_doc.char_count)),
                    Evidence(label="pages", value=str(pdf_doc.page_count or 0)),
                    Evidence(label="extraction_method", value=pdf_doc.method),
                ],
                metrics={"characters": pdf_doc.char_count, "pages": pdf_doc.page_count or 0},
            )
    return structure, fonts_check, pdf_text_check, findings


def _comparison_check(
    source_doc: ExtractedDocument | None,
    pdf_doc: ExtractedDocument | None,
    *,
    source_label: str,
    primary_ocr: bool,
) -> tuple[ComparisonReport | None, CheckResult, list[Finding]]:
    if source_doc is None and pdf_doc is None:
        return (
            None,
            _check(
                "comparison",
                "Source vs extracted text",
                CheckStatus.NOT_TESTED,
                "No source document and PDF pair was available for comparison.",
                recommendation="Provide a source document (TXT, DOCX, HTML) with its exported PDF, or analyze a PDF with an optional reference_document.",
            ),
            [],
        )
    if pdf_doc is None:
        return (
            None,
            _check(
                "comparison",
                "Source vs extracted text",
                CheckStatus.NOT_TESTED,
                "The source document was analyzed, but no PDF was supplied; source-vs-extracted comparison was not tested.",
                recommendation="Upload the exported PDF as rendered_pdf to compare against the source text.",
            ),
            [],
        )
    if source_doc is None:
        return (
            None,
            _check(
                "comparison",
                "Source vs extracted text",
                CheckStatus.NOT_TESTED,
                "The PDF was analyzed on its own. Without an independent source document, source-to-extraction integrity is not tested.",
                recommendation="Attach the original TXT, DOCX, or HTML as reference_document to verify that the PDF preserved the source text.",
            ),
            [],
        )
    if primary_ocr or pdf_doc.needs_ocr or not pdf_doc.text.strip():
        return (
            None,
            _check(
                "comparison",
                "Source vs extracted text",
                CheckStatus.NOT_TESTED,
                "The PDF text layer is missing or incomplete (OCR required or empty), so a meaningful comparison was not possible.",
                recommendation="Provide a searchable PDF text layer, then re-run the comparison.",
            ),
            [],
        )

    report = compare_texts(source_doc.text, pdf_doc.text)
    stats = report.stats
    findings: list[Finding] = []
    corrupting = stats.inserted + stats.deleted + stats.substituted
    benign = stats.normalization_only + stats.line_ending_only + stats.reflow_only
    evidence = [
        Evidence(label="source_document", value=source_label),
        Evidence(label="source_codepoints", value=str(stats.original_codepoints)),
        Evidence(label="extracted_codepoints", value=str(stats.extracted_codepoints)),
        Evidence(label="inserted", value=str(stats.inserted)),
        Evidence(label="deleted", value=str(stats.deleted)),
        Evidence(label="substituted", value=str(stats.substituted)),
        Evidence(label="normalization_only_spans", value=str(stats.normalization_only)),
        Evidence(label="line_ending_only_spans", value=str(stats.line_ending_only)),
        Evidence(label="reflow_only_spans", value=str(stats.reflow_only)),
        Evidence(label="exact_equal", value=str(report.exact_equal).lower()),
        Evidence(label="nfc_equal", value=str(report.nfc_equal).lower()),
    ]
    example_evidence = []
    for diff in [d for d in report.diffs if d.kind in ("insert", "delete", "substitute")][:5]:
        example_evidence.append(
            Evidence(
                label=f"line {diff.line_original or '?'} → {diff.line_extracted or '?'} ({diff.kind})",
                value=f"source={diff.original!r} extracted={diff.extracted!r}",
            )
        )

    if corrupting > 0:
        status = CheckStatus.FAIL
        summary = (
            f"Extracted PDF text differs from the source in {corrupting} code point(s): "
            f"{stats.inserted} inserted, {stats.deleted} deleted, {stats.substituted} substituted."
        )
        findings.append(
            _finding(
                "comparison",
                "extracted-text-mismatch",
                "Extracted PDF text does not match the source",
                Severity.FAIL,
                "Code-point-level differences that are not explained by normalization, line endings, or whitespace reflow were found between the source text and the PDF text layer.",
                evidence=evidence + example_evidence,
                recommendation="Inspect the flagged spans, fix the PDF export/extraction path (for example ligature or matra ToUnicode issues), and re-export before publishing.",
            )
        )
    elif not report.exact_equal:
        status = CheckStatus.WARNING
        summary = (
            "No inserted, deleted, or substituted code points were found, but the text is not byte-for-byte identical: "
            f"{stats.normalization_only} normalization-only, {stats.line_ending_only} line-ending-only, {stats.reflow_only} reflow-only span(s)."
        )
        if stats.normalization_only:
            findings.append(
                _finding(
                    "comparison",
                    "normalization-only-difference",
                    "Source and extracted text differ only by Unicode normalization",
                    Severity.WARNING,
                    "The strings match after NFC normalization but not as raw code-point sequences. Search, deduplication, or byte-exact comparisons downstream can still treat them as different.",
                    evidence=evidence,
                    recommendation="Decide on one normalization form for the publishing workflow and keep source and export consistent; do not change the source text without approval.",
                )
            )
        if stats.line_ending_only or stats.reflow_only:
            findings.append(
                _finding(
                    "comparison",
                    "whitespace-only-difference",
                    "Source and extracted text differ only in line endings or whitespace reflow",
                    Severity.WARNING,
                    "Whitespace-only differences are not counted as text corruption, but they can affect exact diffing, line-based review, or copy/paste.",
                    evidence=evidence,
                    recommendation="Treat line wrapping and line endings as expected export behavior unless exact whitespace is required by the publishing target.",
                )
            )
    else:
        status = CheckStatus.PASS
        summary = f"Exact match: all {stats.original_codepoints:,} source code points appear unchanged in the extracted PDF text."
    return (
        report,
        _check(
            "comparison",
            "Source vs extracted text",
            status,
            summary,
            evidence=evidence,
            metrics=stats.model_dump(),
            recommendation="Inspect the failing spans and re-export from the source." if status == CheckStatus.FAIL else None,
        ),
        findings,
    )


def _rendering_check(
    rendering: RenderingReport | None,
    rendering_available: bool,
) -> tuple[CheckResult, list[Finding]]:
    if not rendering_available or rendering is None:
        return (
            _check(
                "rendering",
                "Rendering & layout",
                CheckStatus.NOT_TESTED,
                "No PDF was rendered, so clipping, overlap, and page rasterization were not tested.",
                recommendation="Supply a PDF exported from the document to rasterize pages and inspect layout.",
            ),
            [],
        )
    findings: list[Finding] = []
    if rendering.rendered_pages == 0 and rendering.pages_available > 0:
        return (
            _check(
                "rendering",
                "Rendering & layout",
                CheckStatus.NOT_TESTED,
                "The PDF opened, but no page could be rasterized for preview or layout inspection.",
                recommendation="Re-export the PDF and try again; check the server log for rasterization details.",
            ),
            [],
        )
    if rendering.layout_issues:
        clips = [i for i in rendering.layout_issues if i.kind == "clipping"]
        overlaps = [i for i in rendering.layout_issues if i.kind == "overlap"]
        for issue in rendering.layout_issues[:10]:
            findings.append(
                _finding(
                    "rendering",
                    f"layout-{issue.kind}",
                    "Text block clipped at page bounds" if issue.kind == "clipping" else "Overlapping text blocks detected",
                    Severity.WARNING,
                    issue.detail,
                    evidence=[
                        Evidence(label="page", value=str(issue.page)),
                        Evidence(label="text", value=issue.text or "(empty)"),
                        Evidence(label="bbox", value=", ".join(f"{v:.1f}" for v in issue.bbox)),
                    ],
                    recommendation="Inspect the page preview and adjust margins, text boxes, or line spacing before publishing.",
                )
            )
        status = CheckStatus.WARNING
        summary = (
            f"Rasterized {rendering.rendered_pages} of {rendering.pages_available} page(s) at {rendering.dpi} DPI; "
            f"detected {len(clips)} clipping and {len(overlaps)} overlap issue(s) across all pages."
        )
        rec = "Inspect the layout warnings on the rendered preview and fix the export layout."
    else:
        status = CheckStatus.PASS
        summary = (
            f"Rasterized {rendering.rendered_pages} of {rendering.pages_available} page(s) at {rendering.dpi} DPI; "
            "no text-block clipping or overlap was detected."
        )
        rec = None
    return (
        _check(
            "rendering",
            "Rendering & layout",
            status,
            summary,
            evidence=[
                Evidence(label="pages_available", value=str(rendering.pages_available)),
                Evidence(label="pages_rendered", value=str(rendering.rendered_pages)),
                Evidence(label="dpi", value=str(rendering.dpi)),
                Evidence(label="layout_issues", value=str(len(rendering.layout_issues))),
            ],
            metrics={
                "pages_available": rendering.pages_available,
                "pages_rendered": rendering.rendered_pages,
                "layout_issues": len(rendering.layout_issues),
            },
            recommendation=rec,
        ),
        findings,
    )


def _visual_check(rendering: RenderingReport | None) -> tuple[CheckResult, list[Finding]]:
    comparison = rendering.visual_comparison if rendering else None
    if comparison is None or not comparison.executed:
        reason = comparison.summary if comparison else "No PDF was rendered, so no reference image comparison ran."
        return (
            _check(
                "visual_regression",
                "Visual regression vs reference image",
                CheckStatus.NOT_TESTED,
                reason if reason.startswith("No ") else f"Visual regression was not tested: {reason}",
                required=False,
                recommendation="Optionally attach a reference PNG/JPEG of the expected first page to compare against the rendered PDF.",
            ),
            [],
        )
    findings: list[Finding] = []
    if comparison.status == CheckStatus.WARNING:
        code = "visual-size-mismatch" if comparison.size_mismatch else "visual-difference"
        title = "Reference image dimensions differ" if comparison.size_mismatch else "Rendered page differs from reference image"
        findings.append(
            _finding(
                "visual_regression",
                code,
                title,
                Severity.WARNING,
                comparison.summary,
                evidence=[
                    Evidence(label="changed_ratio", value=f"{(comparison.changed_ratio or 0) * 100:.2f}%"),
                    Evidence(label="threshold", value=f"{comparison.threshold * 100:.2f}%"),
                    Evidence(
                        label="dimensions",
                        value=f"rendered {comparison.width}×{comparison.height}; reference {comparison.reference_width}×{comparison.reference_height}",
                    ),
                ],
                recommendation="Inspect the reference diff image and confirm whether the visual change is intentional.",
            )
        )
    return (
        _check(
            "visual_regression",
            "Visual regression vs reference image",
            comparison.status,
            comparison.summary,
            required=False,
            evidence=[
                Evidence(label="changed_pixels_ratio", value=f"{(comparison.changed_ratio or 0) * 100:.2f}%"),
                Evidence(label="threshold", value=f"{comparison.threshold * 100:.2f}%"),
                Evidence(label="page_compared", value="1"),
            ],
            metrics={"changed_ratio": comparison.changed_ratio, "threshold": comparison.threshold},
            recommendation="Inspect the diff image and confirm the visual shift." if comparison.status == CheckStatus.WARNING else None,
        ),
        findings,
    )


def combine_status(checks: list[CheckResult]) -> CheckStatus:
    """FAIL beats WARNING beats required NOT_TESTED beats PASS."""
    if any(c.status == CheckStatus.FAIL for c in checks):
        return CheckStatus.FAIL
    if any(c.status == CheckStatus.WARNING for c in checks):
        return CheckStatus.WARNING
    if any(c.required and c.status == CheckStatus.NOT_TESTED for c in checks):
        return CheckStatus.NOT_TESTED
    return CheckStatus.PASS


def run_pipeline(
    payload: PipelineInput,
    artifact_dir: Path,
    *,
    checkpoint: Checkpoint | None = None,
) -> PipelineOutput:
    """Run the full deterministic pipeline and write page previews/diff images to artifact_dir."""
    def tick(stage: str) -> None:
        if checkpoint is not None:
            checkpoint(stage)

    tick("validate")
    resolved = resolve_submission(payload)
    settings = payload.settings
    artifact_dir = Path(artifact_dir)
    artifact_dir.mkdir(parents=True, exist_ok=True)

    inputs: list[InputFileInfo] = []
    for role, file, fmt in resolved.roles:
        inputs.append(_input_info(role, file, fmt))
    labels: dict[str, str] = {}

    tick("ingest-primary")
    primary_doc = ingest_document(payload.primary.filename, payload.primary.data)
    primary_format = primary_doc.format
    is_primary_pdf = primary_format == "pdf"
    labels["primary"] = "PDF document" if is_primary_pdf else f"{primary_format.upper()} source document"

    pdf_doc: ExtractedDocument | None = None
    source_doc: ExtractedDocument | None = None
    reference_doc: ExtractedDocument | None = None
    source_label = ""

    if is_primary_pdf:
        pdf_doc = primary_doc
        labels["pdf"] = payload.primary.filename
        if payload.reference_document is not None:
            tick("ingest-reference")
            reference_doc = ingest_document(payload.reference_document.filename, payload.reference_document.data)
            source_doc = reference_doc
            source_label = payload.reference_document.filename
            labels["reference_document"] = f"reference source ({reference_doc.format.upper()})"
    else:
        source_doc = primary_doc
        source_label = payload.primary.filename
        labels["source"] = f"{primary_format.upper()} source"
        if payload.rendered_pdf is not None:
            tick("ingest-rendered-pdf")
            pdf_doc = ingest_document(payload.rendered_pdf.filename, payload.rendered_pdf.data)
            labels["rendered_pdf"] = "exported PDF"
            labels["pdf"] = payload.rendered_pdf.filename

    primary_text = primary_doc.text
    pdf_text = pdf_doc.text if pdf_doc is not None else None
    source_text = source_doc.text if source_doc is not None else None

    primary_ocr = bool(primary_doc.needs_ocr)

    tick("extraction")
    extraction_check, extraction_findings = _extraction_check(primary_doc, primary_format)

    tick("unicode")
    unicode_report, unicode_check, unicode_findings = _unicode_check(primary_text, primary_ocr=primary_ocr)
    language = unicode_report.language if unicode_report is not None else LanguageSummary(primary_script="Unknown")

    tick("shaping")
    shaper_fonts = _resolve_fonts(payload.font_dir)
    shaping_report, shaping_check, shaping_findings = _shaping_check(primary_text, shaper_fonts, primary_ocr=primary_ocr)

    tick("pdf")
    structure_check, fonts_check, pdf_text_check, pdf_findings = _pdf_checks(pdf_doc, is_primary_pdf=is_primary_pdf)
    pdf_inspection = _pdf_inspection(pdf_doc) if pdf_doc is not None else None
    if pdf_inspection is not None and pdf_text_check.status == CheckStatus.PASS and len(pdf_inspection.pages) > 1:
        no_text_pages = [p.page for p in pdf_inspection.pages if p.char_count == 0]
        if no_text_pages:
            pdf_inspection.notes.append(f"Pages without extracted characters: {', '.join(map(str, no_text_pages))}.")

    tick("comparison")
    comparison_report, comparison_check, comparison_findings = _comparison_check(
        source_doc,
        pdf_doc,
        source_label=source_label,
        primary_ocr=primary_ocr,
    )

    tick("rendering")
    rendering_report: RenderingReport | None = None
    diff_png: bytes | None = None
    if pdf_doc is not None and payload.rendered_pdf is not None:
        pdf_bytes = payload.rendered_pdf.data
    elif is_primary_pdf:
        pdf_bytes = payload.primary.data
    else:
        pdf_bytes = None
    if pdf_bytes is not None:
        rendering_report, diff_png = render_pdf_pages(
            pdf_bytes,
            artifact_dir,
            dpi=settings.render_dpi,
            max_pages=settings.max_preview_pages,
            reference_image_bytes=payload.reference_image.data if payload.reference_image is not None else None,
            reference_threshold=settings.reference_diff_threshold,
        )
    rendering_check, rendering_findings = _rendering_check(rendering_report, pdf_bytes is not None)
    visual_check, visual_findings = _visual_check(rendering_report)

    # Persist the reference diff visualization when it was generated.
    reference_diff_name: str | None = None
    if diff_png is not None and rendering_report is not None and rendering_report.visual_comparison is not None:
        diff_name = rendering_report.visual_comparison.diff_image
        if diff_name:
            (artifact_dir / diff_name).write_bytes(diff_png)
            reference_diff_name = diff_name

    tick("finalize")
    checks = [
        extraction_check,
        unicode_check,
        shaping_check,
        structure_check,
        fonts_check,
        pdf_text_check,
        comparison_check,
        rendering_check,
        visual_check,
    ]
    checks.sort(key=lambda c: CHECK_ORDER.index(c.id))
    findings = (
        extraction_findings
        + unicode_findings
        + shaping_findings
        + pdf_findings
        + comparison_findings
        + rendering_findings
        + visual_findings
    )
    # Checks themselves also carry recommendations; merge unique actions.
    actions: list[str] = []
    for rec in [c.recommendation for c in checks] + [f.recommendation for f in findings]:
        if rec and rec not in actions:
            actions.append(rec)

    status = combine_status(checks)
    complete = not any(c.required and c.status == CheckStatus.NOT_TESTED for c in checks)

    if source_doc is not None and pdf_doc is not None:
        if is_primary_pdf:
            scope = "PDF document vs independent reference source (extraction, Unicode, shaping, embedding, layout, comparison)"
        else:
            scope = "Source document vs exported PDF (extraction, Unicode, shaping, embedding, layout, comparison)"
    elif pdf_doc is not None:
        scope = "PDF only — no independent source document supplied; extracted-text Unicode/shaping, embedding, and layout only"
    else:
        scope = "Source document only — no PDF supplied; export, text-layer extraction, embedding, rendering, and comparison not tested"

    primary_info = inputs[0]
    assets = AssetInfo(
        render_pages=list(rendering_report.pages) if rendering_report is not None else [],
        reference_diff=reference_diff_name,
    )
    report = Report(
        schema_version=REPORT_SCHEMA,
        engine={"name": ENGINE_NAME, "version": __version__, "report_schema": REPORT_SCHEMA},
        analysis_id=payload.analysis_id,
        generated_at=utc_now_iso(),
        primary=primary_info,
        inputs=inputs,
        labels=labels,
        status=status,
        complete=complete,
        verification_scope=scope,
        language=language,
        extraction=ExtractionSummary(
            format=primary_doc.format,
            method=primary_doc.method,
            encoding=primary_doc.encoding,
            text_char_count=primary_doc.char_count,
            needs_ocr=bool(primary_doc.needs_ocr),
            warnings=list(primary_doc.warnings),
        ),
        checks=checks,
        findings=findings,
        unsupported_checks=list(UNSUPPORTED_CHECKS),
        recommended_actions=actions,
        comparison=comparison_report,
        unicode=unicode_report,
        shaping=shaping_report,
        pdf=pdf_inspection,
        rendering=rendering_report,
        assets=assets,
    )

    artifact_files: list[str] = []
    if assets.render_pages:
        artifact_files.extend(p.filename for p in assets.render_pages)
    if assets.reference_diff:
        artifact_files.append(assets.reference_diff)
    return PipelineOutput(
        report=report,
        primary_text=primary_text,
        source_text=source_text,
        pdf_text=pdf_text,
        artifact_files=artifact_files,
    )
