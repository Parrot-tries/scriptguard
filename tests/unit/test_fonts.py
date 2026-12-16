"""Font-file and PDF-embedded font inspection tests."""

from __future__ import annotations

from pathlib import Path

import pymupdf
import pytest

from scriptguard_core.errors import ExtractionError
from scriptguard_document import ingest_document, inspect_font_bytes, inspect_pdf_fonts


def test_inspect_ttf_noto_devanagari(fixtures_dir: Path) -> None:
    path = fixtures_dir / "fonts" / "NotoSansDevanagari-Regular.ttf"
    report = inspect_font_bytes(
        path.read_bytes(),
        source="NotoSansDevanagari-Regular.ttf",
        role="test-font",
        embedded=None,
        used_codepoints={0x0915, 0x093E, 0x094D},
    )
    assert report.parses is True
    assert report.error is None
    assert report.embedded is None
    assert report.role == "test-font"
    assert report.family == "Noto Sans Devanagari"
    assert report.subfamily == "Regular"
    assert report.postscript_name == "NotoSansDevanagari-Regular"
    assert report.glyph_count is not None and report.glyph_count > 100
    assert report.units_per_em == 1000
    assert report.unicode_cmap_count > 100
    assert "cmap" in report.tables and "GSUB" in report.tables and "GPOS" in report.tables
    assert report.is_variable is False
    assert report.sha256 is not None and len(report.sha256) == 64
    assert report.fs_type_flags
    assert "installable-embedding" in report.fs_type_flags
    assert report.used_codepoints == 3
    assert report.used_missing_codepoints == []


def test_inspect_otf_style_latin_font(fixtures_dir: Path) -> None:
    path = fixtures_dir / "fonts" / "NotoSans-Regular.ttf"
    report = inspect_font_bytes(path.read_bytes(), source=path.name)
    assert report.parses is True
    assert report.family == "Noto Sans"
    assert report.subfamily == "Regular"
    assert report.unicode_cmap_count > 500
    assert report.used_codepoints == 0
    assert report.used_missing_codepoints == []
    assert report.is_variable is False


def test_used_codepoints_missing_from_cmap_are_reported(fixtures_dir: Path) -> None:
    path = fixtures_dir / "fonts" / "NotoSans-Regular.ttf"
    report = inspect_font_bytes(
        bytes(path.read_bytes()),
        source="NotoSans-Regular.ttf",
        used_codepoints={ord("A"), 0x1F600, 0x0939},
    )
    assert report.parses is True
    assert report.used_codepoints == 3
    assert report.used_missing_codepoints == ["U+0939", "U+1F600"]  # sorted by code point


@pytest.mark.parametrize("payload", [b"", b"not a font", b"\x00\x01\x02\x03" * 40, b"%PDF-1.7 fake"])
def test_corrupt_font_bytes_do_not_raise(payload: bytes) -> None:
    report = inspect_font_bytes(payload, source="broken.ttf")
    assert report.parses is False
    assert report.family is None
    assert report.glyph_count is None
    assert report.error is not None
    if payload:
        assert report.error.startswith("Font could not be parsed")
    else:
        assert report.error == "No font data available."
    assert report.sha256 == (None if not payload else report.sha256)
    assert len(report.sha256 or "") == (0 if not payload else 64)


def test_pdf_fonts_clean_noto(fixtures_dir: Path) -> None:
    doc = ingest_document("clean_noto.pdf", (fixtures_dir / "pdf" / "clean_noto.pdf").read_bytes())
    fonts = doc.pdf_fonts
    assert len(fonts) == 2
    by_family = {font.family: font for font in fonts}
    assert set(by_family) == {"Noto Sans Devanagari", "Noto Sans"}
    for font in fonts:
        assert font.source.startswith("AAAAAA+")
        assert font.role == "pdf-embedded-font"
        assert font.embedded is True
        assert font.parses is True
        assert font.pdf_subtype is not None
        assert font.used_codepoints > 0
        assert font.pages_used_on == [1]
        assert font.used_missing_codepoints == []
        assert len(font.sha256 or "") == 64
        assert font.version
    deva = by_family["Noto Sans Devanagari"]
    assert deva.used_codepoints >= 20
    latin = by_family["Noto Sans"]
    assert latin.used_codepoints >= 12


def test_pdf_fonts_unembedded_latin(fixtures_dir: Path) -> None:
    doc = ingest_document("unembedded_latin.pdf", (fixtures_dir / "pdf" / "unembedded_latin.pdf").read_bytes())
    assert len(doc.pdf_fonts) == 1
    font = doc.pdf_fonts[0]
    assert "Helvetica" in font.source
    assert font.embedded is False
    assert font.parses is False
    assert font.used_codepoints > 0
    assert font.pages_used_on == [1]


def test_pdf_fonts_ocr_scan_has_no_fonts_in_use(fixtures_dir: Path) -> None:
    doc = ingest_document("nepali_ocr_scan.pdf", (fixtures_dir / "pdf" / "nepali_ocr_scan.pdf").read_bytes())
    assert doc.needs_ocr is True
    assert doc.pdf_fonts == []


def test_inspect_pdf_fonts_accepts_open_document(fixtures_dir: Path) -> None:
    data = (fixtures_dir / "pdf" / "clean_noto.pdf").read_bytes()
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        fonts = inspect_pdf_fonts(doc)
    finally:
        doc.close()
    assert len(fonts) == 2
    assert all(font.embedded is True for font in fonts)


def test_pdf_font_span_name_prefix_matching(clean_text: str) -> None:
    """MuPDF truncates span font names; resource names must still be matched."""
    pdf = pymupdf.open()
    page = pdf.new_page(width=595, height=842)
    page.insert_font(fontname="F0", fontfile=str(Path(__file__).resolve().parents[2] / "fixtures" / "fonts" / "NotoSansDevanagari-Regular.ttf"))
    page.insert_text((72, 100), clean_text.splitlines()[0], fontname="F0", fontsize=14)
    data = pdf.tobytes()
    pdf.close()
    doc = ingest_document("generated.pdf", data)
    assert doc.text.startswith("नेपाली")
    assert len(doc.pdf_fonts) == 1
    font = doc.pdf_fonts[0]
    assert font.embedded is True
    assert font.parses is True
    assert font.family == "Noto Sans Devanagari"
    assert font.used_codepoints > 0


def test_ingest_rejects_pdf_without_magic() -> None:
    with pytest.raises(ExtractionError):
        ingest_document("fake.pdf", b"hello world")
