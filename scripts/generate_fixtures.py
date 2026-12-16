"""Generate SCRIPTGUARD's deterministic fixtures and expected-result records.

Usage:  .\\.venv\\Scripts\\python.exe scripts\\generate_fixtures.py

The generated PDFs are intentionally simple, single-page, reportlab exports so
text extraction is reproducible. Some fixtures are deliberately damaged; they
are labelled in fixtures/README.md and in fixtures/expected/manifest.json.
"""

from __future__ import annotations

import io
import json
import shutil
import sys
import tempfile
from pathlib import Path

from docx import Document as DocxDocument
from fontTools.ttLib import TTFont
from PIL import Image, ImageDraw
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont as RLTTFont
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parents[1]
FIX = ROOT / "fixtures"
FONT_DIR = FIX / "fonts"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scriptguard_core.config import Settings  # noqa: E402
from scriptguard_core.models import CheckStatus  # noqa: E402
from scriptguard_document import InputFile, PipelineInput, ingest_document, run_pipeline  # noqa: E402
from scriptguard_rendering import render_pdf_pages  # noqa: E402

CLEAN_LINE_1 = "नेपाली भाषा क्षेत्र श्री ज्ञान विद्यालय।"
CLEAN_LINE_2 = "Latin text café 123."
CLEAN_TEXT = f"{CLEAN_LINE_1}\n{CLEAN_LINE_2}"
ALTERED_LINE_1 = CLEAN_LINE_1.replace("क्षेत्र", "क्षत्र")  # missing dependent vowel sign े
ALTERED_TEXT = f"{ALTERED_LINE_1}\n{CLEAN_LINE_2}"
NORMALIZATION_LINE_2 = "Latin text cafe\u0301 123."  # decomposed e + combining acute
LATIN_TEXT = "Latin text 123."
INVISIBLE_TEXT = "नेपाली\u200d भाषा\u200c क्षेत्र\u00ad श्री\u2060 ज्ञान विद्यालय\u200b।\nLatin text café\u00a0 123.\n"
LARGE_REPEAT = 900


def _write_bytes(rel: str, data: bytes) -> Path:
    path = FIX / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


def _write_text(rel: str, text: str) -> Path:
    return _write_bytes(rel, text.encode("utf-8"))


def _register_fonts() -> None:
    pdfmetrics.registerFont(RLTTFont("SGCleanDeva", str(FONT_DIR / "NotoSansDevanagari-Regular.ttf")))
    pdfmetrics.registerFont(RLTTFont("SGCleanLatin", str(FONT_DIR / "NotoSans-Regular.ttf")))


def _reportlab_pdf(rel: str, lines: list[str], *, title: str, embedded: bool = True) -> Path:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=A4, invariant=1)
    c.setTitle(title)
    c.setAuthor("SCRIPTGUARD fixtures")
    c.setSubject("Intentional fixture for deterministic tests")
    y = A4[1] - 72
    for line in lines:
        if embedded:
            has_deva = any("\u0900" <= ch <= "\u097f" for ch in line)
            c.setFont("SGCleanDeva" if has_deva else "SGCleanLatin", 13)
        else:
            c.setFont("Helvetica", 13)
        c.drawString(54, y, line)
        y -= 28
    c.showPage()
    c.save()
    return _write_bytes(rel, buf.getvalue())


def _write_html(rel: str) -> Path:
    html = f"""<!doctype html>
<html lang="ne">
<head>
  <meta charset="utf-8">
  <title>SCRIPTGUARD clean Nepali fixture</title>
  <style>.noise {{ color: red; }} /* NOT_EXTRACTED_STYLE */</style>
  <script>window.__noise = "NOT_EXTRACTED_SCRIPT";</script>
</head>
<body>
  <!-- NOT_EXTRACTED_COMMENT -->
  <article>
    <p>{CLEAN_LINE_1}<br>{CLEAN_LINE_2}</p>
    <noscript>NOT_EXTRACTED_NOSCRIPT</noscript>
  </article>
</body>
</html>
"""
    return _write_text(rel, html)


def _write_docx(rel: str) -> Path:
    doc = DocxDocument()
    doc.core_properties.title = "SCRIPTGUARD clean Nepali DOCX fixture"
    doc.core_properties.author = "SCRIPTGUARD fixtures"
    doc.add_paragraph(CLEAN_LINE_1)
    doc.add_paragraph(CLEAN_LINE_2)
    path = FIX / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path


def _write_table_docx(rel: str) -> Path:
    doc = DocxDocument()
    doc.add_paragraph("तालिका परीक्षण")
    table = doc.add_table(rows=2, cols=2)
    table.cell(0, 0).text = "नाम"
    table.cell(0, 1).text = "मान"
    table.cell(1, 0).text = "क्षेत्र"
    table.cell(1, 1).text = "नेपाल"
    path = FIX / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(path))
    return path


def _write_font_notice() -> None:
    lines = [
        "Noto fonts bundled as SCRIPTGUARD test fixtures",
        "==============================================",
        "",
        "NotoSansDevanagari-Regular.ttf — Version 2.007",
        "  Copyright 2022 The Noto Project Authors (https://github.com/notofonts/devanagari)",
        "  Family: Noto Sans Devanagari",
        "",
        "NotoSans-Regular.ttf — Version 2.015",
        "  Copyright 2022 The Noto Project Authors (https://github.com/notofonts/latin-greek-cyrillic)",
        "  Family: Noto Sans",
        "",
        "Both font files are licensed under the SIL Open Font License, Version 1.1.",
        "License text: https://openfontlicense.org/open-font-license-official-text/",
        "License FAQ: https://openfontlicense.org/ofl-faq/",
        "The fonts are unmodified upstream release files and are used only for shaping tests.",
        "",
    ]
    _write_text("fonts/NOTICE.txt", "\n".join(lines))


def _pipeline_summary(report, *, description: str, inputs: dict[str, str]) -> dict:
    return {
        "fixture": description,
        "inputs": inputs,
        "expected": {
            "status": report.status.value,
            "complete": report.complete,
            "needs_ocr": report.extraction.needs_ocr,
            "checks": {c.id: c.status.value for c in report.checks},
            "findings": [
                {"check_id": f.check_id, "code": f.code, "severity": f.severity.value}
                for f in report.findings
            ],
            "recommended_action_count": len(report.recommended_actions),
            "evidence": {
                "extraction_method": report.extraction.method,
                "primary_format": report.primary.format,
                "comparison_stats": report.comparison.stats.model_dump() if report.comparison else None,
                "pdf_page_count": report.pdf.page_count if report.pdf else None,
                "pdf_fonts": [
                    {"source": f.source, "embedded": f.embedded, "parses": f.parses, "family": f.family}
                    for f in (report.pdf.fonts if report.pdf else [])
                ],
            },
        },
    }


def _assert_case(name: str, summary: dict, *, status: str, complete: bool, findings: list[tuple[str, str, str]] | None = None, overrides: dict[str, str] | None = None) -> None:
    exp = summary["expected"]
    if exp["status"] != status or exp["complete"] != complete:
        raise AssertionError(f"{name}: expected status={status} complete={complete}, got {exp['status']} {exp['complete']}")
    if overrides:
        for check_id, want in overrides.items():
            if exp["checks"][check_id] != want:
                raise AssertionError(f"{name}: check {check_id} expected {want}, got {exp['checks'][check_id]}")
    if findings is not None:
        got = [(f["check_id"], f["code"], f["severity"]) for f in exp["findings"]]
        if sorted(got) != sorted(findings):
            raise AssertionError(f"{name}: expected findings {findings}, got {got}")


def _run_case(files: dict[str, str], tmp_root: Path, name: str) -> dict:
    """Files keys: primary, rendered_pdf, reference_document, reference_image."""

    def load(role: str) -> InputFile | None:
        rel = files.get(role)
        if rel is None:
            return None
        path = FIX / rel
        return InputFile(path.name, path.read_bytes())

    payload = PipelineInput(
        primary=load("primary"),
        rendered_pdf=load("rendered_pdf"),
        reference_document=load("reference_document"),
        reference_image=load("reference_image"),
        settings=Settings(),
        font_dir=FONT_DIR,
        analysis_id=f"fixture_{name}",
    )
    out = run_pipeline(payload, tmp_root / name)
    return _pipeline_summary(out.report, description=name, inputs=files)


def generate() -> None:
    # Clean fixture directories first so stale files do not linger.
    for child in ("text", "html", "docx", "pdf", "reference", "expected"):
        target = FIX / child
        if target.exists():
            shutil.rmtree(target)
    for child in ("text", "html", "docx", "pdf", "reference", "expected"):
        (FIX / child).mkdir(parents=True, exist_ok=True)

    _write_font_notice()

    # --- Text fixtures -----------------------------------------------------
    _write_text("text/nepali_clean.txt", CLEAN_TEXT)
    _write_text("text/nepali_nfd.txt", "नेपाली भाषा क्षेत्र श्री ज्ञान विद्यालय।\nLatin text cafe\u0301 123.\n")
    _write_text("text/nepali_invisible.txt", INVISIBLE_TEXT)
    _write_text("text/latin_source.txt", LATIN_TEXT)
    _write_text("text/empty.txt", "")
    _write_bytes("text/invalid_utf8.txt", b"Hello \xff\xfe invalid UTF-8 bytes\n")
    large = "\n\n".join([CLEAN_TEXT] * LARGE_REPEAT) + "\n"
    _write_text("text/large_nepali.txt", large)

    # --- HTML and DOCX fixtures -------------------------------------------
    _write_html("html/clean_nepali.html")
    _write_docx("docx/clean_nepali.docx")
    _write_table_docx("docx/table_nepali.docx")
    _write_bytes("docx/malformed.docx", b"PK\x03\x04" + b"this is not a valid docx zip archive" * 4)

    # --- PDF fixtures ------------------------------------------------------
    _register_fonts()
    clean_pdf = _reportlab_pdf("pdf/clean_noto.pdf", [CLEAN_LINE_1, CLEAN_LINE_2], title="Clean Nepali Noto export")
    _reportlab_pdf(
        "pdf/nepali_altered.pdf",
        [ALTERED_LINE_1, CLEAN_LINE_2],
        title="DAMAGED FIXTURE: missing dependent vowel sign",
    )
    _reportlab_pdf(
        "pdf/normalization_mixed.pdf",
        [CLEAN_LINE_1, NORMALIZATION_LINE_2],
        title="Normalization-mixed export fixture",
    )
    _reportlab_pdf(
        "pdf/unembedded_latin.pdf",
        [LATIN_TEXT],
        title="Unembedded Helvetica font fixture",
        embedded=False,
    )
    _write_bytes(
        "pdf/malformed_truncated.pdf",
        # Truncated in the middle of the /Pages object: no xref, no trailer, no
        # closing delimiters. MuPDF cannot repair a document with no page tree.
        b"%PDF-1.7\n1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n2 0 obj\n<< /Type /Pages /Kids [3 0 R]",
    )

    # --- Reference renderings (from the clean PDF) -------------------------
    tmp_root = Path(tempfile.mkdtemp(prefix="sg-fixtures-"))
    try:
        render_dir = tmp_root / "render"
        rep, _ = render_pdf_pages(clean_pdf.read_bytes(), render_dir, dpi=96, max_pages=10)
        if rep.rendered_pages != 1 or not rep.pages:
            raise AssertionError("clean_noto.pdf did not rasterize to exactly one page")
        ref_png = render_dir / rep.pages[0].filename
        ref_bytes = ref_png.read_bytes()
        _write_bytes("reference/clean_page_001.png", ref_bytes)

        img = Image.open(io.BytesIO(ref_bytes)).convert("RGB")
        changed = img.copy()
        draw = ImageDraw.Draw(changed)
        w, h = changed.size
        draw.rectangle([int(w * 0.08), int(h * 0.10), int(w * 0.92), int(h * 0.36)], fill=(18, 24, 32))
        draw.rectangle([int(w * 0.18), int(h * 0.62), int(w * 0.82), int(h * 0.82)], fill=(190, 40, 30))
        changed_path = FIX / "reference/clean_page_001_changed.png"
        changed.save(changed_path, format="PNG")
        resized = img.resize((max(1, w // 2), max(1, h // 2)), Image.Resampling.LANCZOS)
        resized.save(FIX / "reference/clean_page_001_resized.png", format="PNG")

        # Image-only PDF built from the rendered clean page: no text layer.
        import pymupdf

        scan = pymupdf.open()
        page = scan.new_page(width=595.0, height=842.0)
        page.insert_image(page.rect, filename=str(ref_png))
        scan_path = FIX / "pdf/nepali_ocr_scan.pdf"
        scan.save(str(scan_path), garbage=4, deflate=True)
        scan.close()

        # Sanity check ingestion of generated fixtures before writing expected results.
        doc_txt = ingest_document("nepali_clean.txt", (FIX / "text/nepali_clean.txt").read_bytes())
        doc_html = ingest_document("clean_nepali.html", (FIX / "html/clean_nepali.html").read_bytes())
        doc_docx = ingest_document("clean_nepali.docx", (FIX / "docx/clean_nepali.docx").read_bytes())
        for label, doc in (("txt", doc_txt), ("html", doc_html), ("docx", doc_docx)):
            if doc.text != CLEAN_TEXT:
                raise AssertionError(f"{label} extraction mismatch: {doc.text!r} != {CLEAN_TEXT!r}")
        scan_doc = ingest_document("nepali_ocr_scan.pdf", scan_path.read_bytes())
        if not scan_doc.needs_ocr or scan_doc.text.strip():
            raise AssertionError("nepali_ocr_scan.pdf must be image-only with no text layer")
        altered_doc = ingest_document("nepali_altered.pdf", (FIX / "pdf/nepali_altered.pdf").read_bytes())
        if altered_doc.text != ALTERED_TEXT:
            raise AssertionError(f"altered PDF extraction mismatch: {altered_doc.text!r}")
        norm_doc = ingest_document("normalization_mixed.pdf", (FIX / "pdf/normalization_mixed.pdf").read_bytes())
        if norm_doc.text != f"{CLEAN_LINE_1}\n{NORMALIZATION_LINE_2}":
            raise AssertionError(f"normalization PDF extraction mismatch: {norm_doc.text!r}")

        # --- Expected results ---------------------------------------------
        cases: dict[str, dict] = {}
        expected_dir = FIX / "expected"

        cases["clean_txt_pdf"] = _run_case(
            {"primary": "text/nepali_clean.txt", "rendered_pdf": "pdf/clean_noto.pdf"}, tmp_root, "clean_txt_pdf"
        )
        _assert_case(
            "clean_txt_pdf", cases["clean_txt_pdf"], status="PASS", complete=True, findings=[],
            overrides={"visual_regression": "NOT_TESTED", "comparison": "PASS", "pdf_fonts": "PASS"},
        )

        cases["clean_html_pdf"] = _run_case(
            {"primary": "html/clean_nepali.html", "rendered_pdf": "pdf/clean_noto.pdf"}, tmp_root, "clean_html_pdf"
        )
        _assert_case("clean_html_pdf", cases["clean_html_pdf"], status="PASS", complete=True, findings=[])

        cases["clean_docx_pdf"] = _run_case(
            {"primary": "docx/clean_nepali.docx", "rendered_pdf": "pdf/clean_noto.pdf"}, tmp_root, "clean_docx_pdf"
        )
        _assert_case("clean_docx_pdf", cases["clean_docx_pdf"], status="PASS", complete=True, findings=[])

        cases["pdf_only_clean"] = _run_case({"primary": "pdf/clean_noto.pdf"}, tmp_root, "pdf_only_clean")
        _assert_case(
            "pdf_only_clean", cases["pdf_only_clean"], status="NOT_TESTED", complete=False, findings=[],
            overrides={"comparison": "NOT_TESTED", "pdf_fonts": "PASS", "unicode": "PASS", "shaping": "PASS"},
        )

        cases["txt_only_clean"] = _run_case({"primary": "text/nepali_clean.txt"}, tmp_root, "txt_only_clean")
        _assert_case(
            "txt_only_clean", cases["txt_only_clean"], status="NOT_TESTED", complete=False, findings=[],
            overrides={"pdf_structure": "NOT_TESTED", "pdf_fonts": "NOT_TESTED", "pdf_text": "NOT_TESTED", "rendering": "NOT_TESTED"},
        )

        cases["altered_extraction"] = _run_case(
            {"primary": "text/nepali_clean.txt", "rendered_pdf": "pdf/nepali_altered.pdf"}, tmp_root, "altered_extraction"
        )
        _assert_case(
            "altered_extraction", cases["altered_extraction"], status="FAIL", complete=True,
            findings=[("comparison", "extracted-text-mismatch", "FAIL")],
            overrides={"comparison": "FAIL", "unicode": "PASS", "shaping": "PASS"},
        )
        stats = cases["altered_extraction"]["expected"]["evidence"]["comparison_stats"]
        if stats["deleted"] != 1 or stats["inserted"] or stats["substituted"]:
            raise AssertionError(f"altered_extraction expected exactly one deleted code point, got {stats}")

        cases["normalization_only"] = _run_case(
            {"primary": "text/nepali_clean.txt", "rendered_pdf": "pdf/normalization_mixed.pdf"}, tmp_root, "normalization_only"
        )
        _assert_case(
            "normalization_only", cases["normalization_only"], status="WARNING", complete=True,
            findings=[("comparison", "normalization-only-difference", "WARNING")],
            overrides={"comparison": "WARNING"},
        )

        cases["invisible_source"] = _run_case({"primary": "text/nepali_invisible.txt"}, tmp_root, "invisible_source")

        cases["ocr_scan_pdf_only"] = _run_case({"primary": "pdf/nepali_ocr_scan.pdf"}, tmp_root, "ocr_scan_pdf_only")
        _assert_case(
            "ocr_scan_pdf_only", cases["ocr_scan_pdf_only"], status="NOT_TESTED", complete=False,
            findings=[("pdf_text", "ocr-required", "WARNING")],
            overrides={
                "extraction": "NOT_TESTED", "unicode": "NOT_TESTED", "shaping": "NOT_TESTED",
                "pdf_structure": "PASS", "pdf_fonts": "NOT_TESTED", "pdf_text": "NOT_TESTED",
                "comparison": "NOT_TESTED", "rendering": "PASS",
            },
        )
        if not cases["ocr_scan_pdf_only"]["expected"]["needs_ocr"]:
            raise AssertionError("ocr_scan_pdf_only must flag needs_ocr")

        cases["visual_pass"] = _run_case(
            {"primary": "text/nepali_clean.txt", "rendered_pdf": "pdf/clean_noto.pdf", "reference_image": "reference/clean_page_001.png"},
            tmp_root, "visual_pass",
        )
        _assert_case(
            "visual_pass", cases["visual_pass"], status="PASS", complete=True, findings=[],
            overrides={"visual_regression": "PASS"},
        )

        cases["visual_changed"] = _run_case(
            {"primary": "text/nepali_clean.txt", "rendered_pdf": "pdf/clean_noto.pdf", "reference_image": "reference/clean_page_001_changed.png"},
            tmp_root, "visual_changed",
        )
        _assert_case(
            "visual_changed", cases["visual_changed"], status="WARNING", complete=True,
            findings=[("visual_regression", "visual-difference", "WARNING")],
            overrides={"visual_regression": "WARNING"},
        )

        cases["visual_size_mismatch"] = _run_case(
            {"primary": "text/nepali_clean.txt", "rendered_pdf": "pdf/clean_noto.pdf", "reference_image": "reference/clean_page_001_resized.png"},
            tmp_root, "visual_size_mismatch",
        )
        _assert_case(
            "visual_size_mismatch", cases["visual_size_mismatch"], status="WARNING", complete=True,
            findings=[("visual_regression", "visual-size-mismatch", "WARNING")],
            overrides={"visual_regression": "WARNING"},
        )

        cases["unembedded_font"] = _run_case(
            {"primary": "text/latin_source.txt", "rendered_pdf": "pdf/unembedded_latin.pdf"}, tmp_root, "unembedded_font"
        )
        _assert_case(
            "unembedded_font", cases["unembedded_font"], status="WARNING", complete=True,
            findings=[("pdf_fonts", "font-not-embedded", "WARNING")],
            overrides={"pdf_fonts": "WARNING", "comparison": "PASS"},
        )

        cases["empty_txt"] = _run_case({"primary": "text/empty.txt"}, tmp_root, "empty_txt")
        _assert_case(
            "empty_txt", cases["empty_txt"], status="WARNING", complete=False, findings=[],
            overrides={"extraction": "WARNING", "unicode": "PASS", "shaping": "NOT_TESTED", "rendering": "NOT_TESTED"},
        )

        cases["pdf_primary_with_reference_txt"] = _run_case(
            {"primary": "pdf/clean_noto.pdf", "reference_document": "text/nepali_clean.txt"}, tmp_root, "pdf_primary_with_reference_txt"
        )
        _assert_case(
            "pdf_primary_with_reference_txt", cases["pdf_primary_with_reference_txt"], status="PASS", complete=True, findings=[],
            overrides={"comparison": "PASS"},
        )

        # Every case must record expected findings etc. Save each record.
        for name, record in cases.items():
            (expected_dir / f"{name}.json").write_text(json.dumps(record, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

        manifest = {
            "schema": "scriptguard.fixtures.v1",
            "description": "Generated by scripts/generate_fixtures.py. Intentional damage is labelled in fixtures/README.md.",
            "clean_primary_text": CLEAN_TEXT,
            "altered_primary_text": ALTERED_TEXT,
            "cases": {name: {"inputs": rec["inputs"], "expected": rec["expected"]} for name, rec in cases.items()},
            "error_cases": [
                {"id": "invalid_utf8", "role": "primary", "file": "text/invalid_utf8.txt", "error": "ExtractionError"},
                {"id": "malformed_docx", "role": "primary", "file": "docx/malformed.docx", "error": "ExtractionError"},
                {"id": "malformed_pdf", "role": "primary", "file": "pdf/malformed_truncated.pdf", "error": "ExtractionError"},
                {"id": "pdf_with_rendered_pdf", "role": "rendered_pdf", "file": "pdf/clean_noto.pdf", "primary": "pdf/clean_noto.pdf", "error": "ValidationError"},
                {"id": "txt_with_reference_document", "role": "reference_document", "file": "text/nepali_clean.txt", "primary": "text/nepali_clean.txt", "error": "ValidationError"},
                {"id": "reference_image_without_pdf", "role": "reference_image", "file": "reference/clean_page_001.png", "primary": "text/nepali_clean.txt", "error": "ValidationError"},
            ],
        }
        (expected_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    finally:
        shutil.rmtree(tmp_root, ignore_errors=True)

    print(f"Generated fixtures in {FIX}")
    for name, rec in sorted(cases.items()):
        exp = rec["expected"]
        print(f"  {name:<30} {exp['status']:<10} complete={str(exp['complete']):<5} findings={len(exp['findings'])}")


if __name__ == "__main__":
    generate()
