"""Format detection and TXT / HTML / DOCX / PDF ingestion tests."""

from __future__ import annotations

import codecs
from pathlib import Path

import pytest

from scriptguard_core.errors import (
    ExtractionError,
    FileTooLargeError,
    UnsupportedFormatError,
)
from scriptguard_document import detect_format, format_from_filename, ingest_document


# --- format detection ---------------------------------------------------


@pytest.mark.parametrize(
    ("filename", "expected"),
    [
        ("a.txt", "txt"),
        ("a.TEXT", "txt"),
        ("a.docx", "docx"),
        ("a.html", "html"),
        ("a.HTM", "html"),
        ("a.pdf", "pdf"),
    ],
)
def test_format_from_filename_supported(filename: str, expected: str) -> None:
    assert format_from_filename(filename) == expected


@pytest.mark.parametrize(
    "filename",
    ["a.png", "a.jpg", "a.jpeg", "a.exe", "a.rtf", "noextension", "a.pdf.txt.exe", ""],
)
def test_format_from_filename_rejects_other_extensions(filename: str) -> None:
    with pytest.raises(UnsupportedFormatError) as exc_info:
        format_from_filename(filename)
    assert exc_info.value.code == "unsupported_format"
    assert exc_info.value.status_code == 415
    assert "TXT, DOCX, HTML, PDF" in exc_info.value.message


def test_detect_format_without_extension_raises_unsupported() -> None:
    with pytest.raises(UnsupportedFormatError):
        detect_format("payload", b"hello")


def test_detect_format_rejects_disguised_content() -> None:
    with pytest.raises(ExtractionError):
        detect_format("fake.docx", b"not a zip")
    with pytest.raises(ExtractionError):
        detect_format("fake.pdf", b"not a pdf")
    with pytest.raises(ExtractionError):
        detect_format("fake.html", b"")
    with pytest.raises(ExtractionError):
        detect_format("fake.html", b"%PDF-1.7 embedded")
    with pytest.raises(ExtractionError):
        detect_format("fake.html", b"PK\x03\x04 zip")
    with pytest.raises(ExtractionError):
        detect_format("fake.txt", b"%PDF-1.7 embedded")
    with pytest.raises(ExtractionError):
        detect_format("fake.txt", b"PK\x03\x04 zip")


def test_detect_format_accepts_valid_signatures() -> None:
    assert detect_format("a.docx", b"PK\x03\x04rest") == "docx"
    assert detect_format("a.pdf", b"%PDF-1.7 rest") == "pdf"
    assert detect_format("a.html", b"<!doctype html><p>x</p>") == "html"
    assert detect_format("a.txt", b"hello") == "txt"


# --- TXT ---------------------------------------------------------------


def test_txt_clean(fixtures_dir: Path, clean_text: str) -> None:
    data = (fixtures_dir / "text" / "nepali_clean.txt").read_bytes()
    doc = ingest_document("nepali_clean.txt", data)
    assert doc.format == "txt"
    assert doc.text == clean_text
    assert doc.encoding == "utf-8"
    assert doc.method == "UTF text decode (strict)"
    assert doc.needs_ocr is False
    assert doc.warnings == []
    assert doc.metadata["characters"] == str(len(clean_text))
    assert doc.metadata["lines"] == "2"
    assert doc.size_bytes == len(data)
    assert len(doc.sha256) == 64


def test_txt_bom_variants_are_consumed_with_warning() -> None:
    text = "नमस्ते café"
    utf8_bom = ingest_document("bom.txt", codecs.BOM_UTF8 + text.encode("utf-8"))
    assert utf8_bom.text == text
    assert utf8_bom.encoding == "utf-8-sig"
    assert utf8_bom.warnings and "byte order mark" in utf8_bom.warnings[0]

    utf16 = ingest_document("utf16.txt", text.encode("utf-16"))
    assert utf16.text == text
    assert utf16.encoding == "utf-16"
    assert utf16.warnings and "UTF-16" in utf16.warnings[0]

    utf32 = ingest_document("utf32.txt", text.encode("utf-32"))
    assert utf32.text == text
    assert utf32.encoding == "utf-32"


def test_txt_invalid_utf8_raises_extraction_error(fixtures_dir: Path) -> None:
    data = (fixtures_dir / "text" / "invalid_utf8.txt").read_bytes()
    with pytest.raises(ExtractionError) as exc_info:
        ingest_document("invalid_utf8.txt", data)
    assert exc_info.value.code == "extraction_failed"
    assert exc_info.value.status_code == 422
    assert "not valid UTF-8" in exc_info.value.message
    assert "offset" in exc_info.value.message


def test_txt_empty_file_is_allowed() -> None:
    doc = ingest_document("empty.txt", b"")
    assert doc.text == ""
    assert doc.size_bytes == 0
    assert doc.warnings == []


def test_ingest_max_bytes_limit() -> None:
    with pytest.raises(FileTooLargeError) as exc_info:
        ingest_document("big.txt", b"a" * 2048, max_bytes=1024)
    assert exc_info.value.status_code == 413
    assert exc_info.value.code == "file_too_large"


def test_large_nepali_fixture(fixtures_dir: Path) -> None:
    data = (fixtures_dir / "text" / "large_nepali.txt").read_bytes()
    doc = ingest_document("large_nepali.txt", data)
    assert len(doc.text) > 50_000
    assert doc.text.count("\n") > 1000
    assert doc.metadata["lines"] == str(doc.text.count("\n") + 1)


# --- HTML --------------------------------------------------------------


def test_html_clean_extracts_only_visible_text(fixtures_dir: Path, clean_text: str) -> None:
    data = (fixtures_dir / "html" / "clean_nepali.html").read_bytes()
    doc = ingest_document("clean_nepali.html", data)
    assert doc.format == "html"
    assert doc.text == clean_text
    assert doc.method.startswith("BeautifulSoup html.parser")
    for marker in ("NOT_EXTRACTED_STYLE", "NOT_EXTRACTED_SCRIPT", "NOT_EXTRACTED_COMMENT", "NOT_EXTRACTED_NOSCRIPT"):
        assert marker not in doc.text
    assert "window.__noise" not in doc.text
    assert ".noise" not in doc.text
    assert doc.needs_ocr is False


def test_html_br_and_block_boundaries_preserve_lines() -> None:
    html = b"<html><body><p>one<br>two</p><div>three</div><ul><li>four</li><li>five</li></ul><p>six</p></body></html>"
    doc = ingest_document("lines.html", html)
    assert [line for line in doc.text.splitlines() if line.strip()] == ["one", "two", "three", "four", "five", "six"]
    assert "\n" in doc.text


def test_html_entities_are_decoded() -> None:
    html = "<p>caf&eacute; &amp; &#2344;&#2350;&#2360;&#2381;&#2340;&#2375; &#x915;</p>".encode("utf-8")
    doc = ingest_document("entities.html", html)
    assert doc.text == "café & नमस्ते क"


def test_html_utf16_bom_and_invalid_encoding() -> None:
    html = "<p>नमस्ते</p>".encode("utf-16")
    doc = ingest_document("utf16.html", html)
    assert doc.text == "नमस्ते"
    assert doc.encoding == "utf-16"
    doc32 = ingest_document("utf32.html", "<p>नमस्ते</p>".encode("utf-32"))
    assert doc32.text == "नमस्ते"
    assert doc32.encoding == "utf-32"
    with pytest.raises(ExtractionError):
        ingest_document("bad.html", b"<p>\xff\xfe\xfa invalid</p>")


def test_html_meta_charset_fallback() -> None:
    html = '<html><head><meta charset="utf-8"></head><body><p>café</p></body></html>'.encode("utf-8")
    doc = ingest_document("charset.html", html)
    assert doc.text == "café"
    assert doc.encoding == "utf-8"


def test_html_body_only_in_script_is_empty_text() -> None:
    doc = ingest_document("script.html", b"<html><head><script>var x = 'hidden';</script></head><body></body></html>")
    assert doc.text == ""


# --- DOCX --------------------------------------------------------------


def test_docx_clean(fixtures_dir: Path, clean_text: str) -> None:
    data = (fixtures_dir / "docx" / "clean_nepali.docx").read_bytes()
    doc = ingest_document("clean_nepali.docx", data)
    assert doc.format == "docx"
    assert doc.text == clean_text
    assert "python-docx" in doc.method
    assert doc.encoding is None
    assert doc.needs_ocr is False


def test_docx_tables_are_extracted_row_major(fixtures_dir: Path) -> None:
    data = (fixtures_dir / "docx" / "table_nepali.docx").read_bytes()
    doc = ingest_document("table_nepali.docx", data)
    lines = doc.text.splitlines()
    assert any("\t" in line for line in lines)
    table_lines = [line for line in lines if "\t" in line]
    assert len(table_lines) == 2
    assert all(len(line.split("\t")) == 2 for line in table_lines)
    assert "नेपाल" in doc.text
    assert lines[0] == "तालिका परीक्षण"
    assert table_lines[0] == "नाम\tमान"
    assert table_lines[1] == "क्षेत्र\tनेपाल"


def test_docx_malformed_raises_extraction_error(fixtures_dir: Path) -> None:
    data = (fixtures_dir / "docx" / "malformed.docx").read_bytes()
    with pytest.raises(ExtractionError) as exc_info:
        ingest_document("malformed.docx", data)
    assert exc_info.value.code == "extraction_failed"


# --- PDF ---------------------------------------------------------------


def test_pdf_clean(fixtures_dir: Path, clean_text: str) -> None:
    data = (fixtures_dir / "pdf" / "clean_noto.pdf").read_bytes()
    doc = ingest_document("clean_noto.pdf", data)
    assert doc.format == "pdf"
    assert doc.text == clean_text
    assert doc.page_count == 1
    assert doc.needs_ocr is False
    assert doc.encrypted is False
    assert doc.method.startswith("PyMuPDF text-layer extraction")
    assert len(doc.pdf_pages) == 1
    page = doc.pdf_pages[0]
    assert page.page == 1
    # MuPDF's per-page character count includes the trailing newline that the
    # document-level join strips.
    assert page.char_count == len(clean_text) + 1
    assert page.image_count == 0
    assert page.needs_ocr is False
    assert page.width == pytest.approx(595.27, abs=0.1) or page.width == pytest.approx(595.0, abs=1.0)
    assert page.height == pytest.approx(841.89, abs=0.1) or page.height == pytest.approx(842.0, abs=1.0)
    assert len(doc.pdf_fonts) == 2
    assert any("depends on the PDF" in warning for warning in doc.warnings)


def test_pdf_ocr_scan_needs_ocr_and_has_no_text(fixtures_dir: Path) -> None:
    data = (fixtures_dir / "pdf" / "nepali_ocr_scan.pdf").read_bytes()
    doc = ingest_document("nepali_ocr_scan.pdf", data)
    assert doc.text == ""
    assert doc.needs_ocr is True
    assert doc.page_count == 1
    assert doc.pdf_pages[0].needs_ocr is True
    assert doc.pdf_pages[0].image_count >= 1
    assert any("OCR is required" in warning for warning in doc.warnings)
    assert any("OCR was not performed" in warning for warning in doc.warnings)


def test_pdf_altered_extracts_shortened_text(fixtures_dir: Path, clean_text: str, altered_text: str) -> None:
    data = (fixtures_dir / "pdf" / "nepali_altered.pdf").read_bytes()
    doc = ingest_document("nepali_altered.pdf", data)
    assert doc.text == altered_text
    assert doc.text != clean_text
    assert len(doc.text) == len(clean_text) - 1


def test_pdf_normalization_mixed_text(fixtures_dir: Path) -> None:
    data = (fixtures_dir / "pdf" / "normalization_mixed.pdf").read_bytes()
    doc = ingest_document("normalization_mixed.pdf", data)
    assert "cafe\u0301" in doc.text
    assert "caf\u00e9" not in doc.text


def test_pdf_malformed_raises_extraction_error(fixtures_dir: Path) -> None:
    data = (fixtures_dir / "pdf" / "malformed_truncated.pdf").read_bytes()
    with pytest.raises(ExtractionError) as exc_info:
        ingest_document("malformed_truncated.pdf", data)
    assert exc_info.value.code == "extraction_failed"


def test_ingest_never_raises_for_path_traversal_filename(fixtures_dir: Path) -> None:
    data = (fixtures_dir / "text" / "nepali_clean.txt").read_bytes()
    doc = ingest_document("../../evil/../nepali_clean.txt", data)
    assert doc.filename == "nepali_clean.txt"
