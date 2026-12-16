"""Serializable domain models used by the engine, API, CLI, and report schema."""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class CheckStatus(str, Enum):
    PASS = "PASS"
    FAIL = "FAIL"
    WARNING = "WARNING"
    NOT_TESTED = "NOT_TESTED"


class Severity(str, Enum):
    FAIL = "FAIL"
    WARNING = "WARNING"
    INFO = "INFO"


class Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Evidence(Base):
    label: str
    value: str


class CheckResult(Base):
    id: str
    title: str
    required: bool = True
    status: CheckStatus
    summary: str
    evidence: list[Evidence] = Field(default_factory=list)
    metrics: dict[str, Any] = Field(default_factory=dict)
    recommendation: str | None = None


class Finding(Base):
    id: str
    check_id: str
    code: str
    title: str
    severity: Severity
    message: str
    evidence: list[Evidence] = Field(default_factory=list)
    recommendation: str | None = None


class InputFileInfo(Base):
    role: str
    filename: str
    format: str
    size_bytes: int
    sha256: str


class ScriptSummary(Base):
    script: str
    codepoints: int
    graphemes: int
    percentage: float


class LanguageSummary(Base):
    primary_script: str
    scripts: list[ScriptSummary] = Field(default_factory=list)
    devanagari_present: bool = False
    total_letters_marks: int = 0
    non_ascii_codepoints: int = 0
    mixed_script: bool = False


class Occurrence(Base):
    index: int
    codepoint: str
    character: str
    name: str
    line: int
    column: int
    grapheme_index: int
    context: str


class IssueGroup(Base):
    code: str
    title: str
    severity: Severity
    message: str
    count: int
    codepoints: list[str] = Field(default_factory=list)
    occurrences: list[Occurrence] = Field(default_factory=list)
    truncated: bool = False
    recommendation: str | None = None


class DevanagariSummary(Base):
    present: bool = False
    consonants: int = 0
    independent_vowels: int = 0
    dependent_vowel_signs: int = 0
    virama: int = 0
    nukta: int = 0
    anusvara: int = 0
    visarga: int = 0
    candrabindu: int = 0
    avagraha: int = 0
    danda: int = 0
    double_danda: int = 0
    digits: int = 0
    vedic_marks: int = 0
    zwj: int = 0
    zwnj: int = 0
    conjunct_clusters: int = 0
    reordered_clusters: int = 0
    orphan_dependent_signs: int = 0
    standalone_viramas: int = 0
    cluster_examples: list[str] = Field(default_factory=list)


class UnicodeReport(Base):
    codepoint_count: int
    grapheme_count: int
    line_count: int
    non_ascii_codepoints: int
    combining_mark_count: int
    replacement_count: int
    bidi_control_count: int
    invisible_format_count: int
    normalized_nfc: bool
    normalized_nfd: bool
    normalized_nfkc: bool
    nfc_change_count: int
    nfd_change_count: int
    normalization_form: str
    language: LanguageSummary
    devanagari: DevanagariSummary
    issues: list[IssueGroup] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class ShapedCluster(Base):
    text: str
    font: str | None = None
    codepoints: list[str] = Field(default_factory=list)
    script: str = "Common"
    glyph_count: int = 0
    glyphs: list[int] = Field(default_factory=list)
    glyph_names: list[str] = Field(default_factory=list)
    missing_glyphs: int = 0
    occurrences: int = 1


class FontReport(Base):
    source: str
    role: str = "inspected"
    embedded: bool | None = None
    parses: bool = False
    error: str | None = None
    family: str | None = None
    subfamily: str | None = None
    full_name: str | None = None
    postscript_name: str | None = None
    version: str | None = None
    sfnt_version: str | None = None
    units_per_em: int | None = None
    glyph_count: int | None = None
    unicode_cmap_count: int = 0
    cmap_tables: list[str] = Field(default_factory=list)
    tables: list[str] = Field(default_factory=list)
    fs_type: int | None = None
    fs_type_flags: list[str] = Field(default_factory=list)
    is_variable: bool = False
    sha256: str | None = None
    used_codepoints: int = 0
    used_missing_codepoints: list[str] = Field(default_factory=list)
    pdf_subtype: str | None = None
    pdf_extension: str | None = None
    pdf_encoding: str | None = None
    pages_used_on: list[int] = Field(default_factory=list)


class ShapingReport(Base):
    cluster_count: int = 0
    shaped_cluster_count: int = 0
    glyph_count: int = 0
    missing_glyph_count: int = 0
    missing_clusters: list[ShapedCluster] = Field(default_factory=list)
    clusters: list[ShapedCluster] = Field(default_factory=list)
    clusters_truncated: bool = False
    fonts_used: dict[str, FontReport] = Field(default_factory=dict)
    notes: list[str] = Field(default_factory=list)


class TextDiff(Base):
    kind: Literal["insert", "delete", "substitute", "normalization_only", "line_ending_only", "reflow_only"]
    unit: Literal["codepoint", "grapheme"] = "codepoint"
    original: str
    extracted: str
    original_codepoints: list[str] = Field(default_factory=list)
    extracted_codepoints: list[str] = Field(default_factory=list)
    original_start: int = 0
    extracted_start: int = 0
    line_original: int | None = None
    line_extracted: int | None = None


class ComparisonStats(Base):
    original_codepoints: int = 0
    extracted_codepoints: int = 0
    original_graphemes: int = 0
    extracted_graphemes: int = 0
    inserted: int = 0
    deleted: int = 0
    substituted: int = 0
    normalization_only: int = 0
    line_ending_only: int = 0
    reflow_only: int = 0
    unchanged: int = 0


class ComparisonReport(Base):
    mode: Literal["exact"] = "exact"
    exact_equal: bool
    nfc_equal: bool
    integrity_equal: bool
    stats: ComparisonStats
    diffs: list[TextDiff] = Field(default_factory=list)
    grapheme_diffs: list[TextDiff] = Field(default_factory=list)
    diffs_truncated: bool = False
    grapheme_diffs_truncated: bool = False
    notes: list[str] = Field(default_factory=list)


class PdfPageInfo(Base):
    page: int
    width: float
    height: float
    char_count: int
    image_count: int
    needs_ocr: bool


class PdfInspection(Base):
    parsed: bool = True
    page_count: int = 0
    encrypted: bool = False
    metadata: dict[str, str] = Field(default_factory=dict)
    needs_ocr: bool = False
    pages: list[PdfPageInfo] = Field(default_factory=list)
    fonts: list[FontReport] = Field(default_factory=list)
    text_char_count: int = 0
    text_extracted: bool = False
    producer: str | None = None
    creator: str | None = None
    notes: list[str] = Field(default_factory=list)


class LayoutIssue(Base):
    page: int
    kind: Literal["clipping", "overlap"]
    detail: str
    text: str
    bbox: list[float] = Field(default_factory=list)
    related_bbox: list[float] | None = None


class RenderedPage(Base):
    page: int
    filename: str
    width: int
    height: int


class VisualComparison(Base):
    executed: bool = False
    status: CheckStatus = CheckStatus.NOT_TESTED
    summary: str = "No reference image supplied."
    changed_ratio: float | None = None
    threshold: float = 0.02
    width: int | None = None
    height: int | None = None
    reference_width: int | None = None
    reference_height: int | None = None
    size_mismatch: bool = False
    changed_bbox: list[int] | None = None
    diff_image: str | None = None


class RenderingReport(Base):
    pages: list[RenderedPage] = Field(default_factory=list)
    pages_available: int = 0
    rendered_pages: int = 0
    dpi: int = 96
    layout_issues: list[LayoutIssue] = Field(default_factory=list)
    visual_comparison: VisualComparison | None = None
    notes: list[str] = Field(default_factory=list)


class ExtractionSummary(Base):
    format: str
    method: str
    encoding: str | None = None
    text_char_count: int = 0
    needs_ocr: bool = False
    warnings: list[str] = Field(default_factory=list)


class AssetInfo(Base):
    render_pages: list[RenderedPage] = Field(default_factory=list)
    reference_diff: str | None = None


class Report(Base):
    schema_version: str = "scriptguard.report.v1"
    engine: dict[str, str]
    analysis_id: str | None = None
    generated_at: str
    primary: InputFileInfo
    inputs: list[InputFileInfo] = Field(default_factory=list)
    labels: dict[str, str] = Field(default_factory=dict)
    status: CheckStatus
    complete: bool
    verification_scope: str
    language: LanguageSummary
    extraction: ExtractionSummary
    checks: list[CheckResult] = Field(default_factory=list)
    findings: list[Finding] = Field(default_factory=list)
    unsupported_checks: list[dict[str, Any]] = Field(default_factory=list)
    recommended_actions: list[str] = Field(default_factory=list)
    comparison: ComparisonReport | None = None
    unicode: UnicodeReport | None = None
    shaping: ShapingReport | None = None
    pdf: PdfInspection | None = None
    rendering: RenderingReport | None = None
    assets: AssetInfo = Field(default_factory=AssetInfo)
