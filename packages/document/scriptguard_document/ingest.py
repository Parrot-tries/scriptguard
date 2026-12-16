"""Document ingestion and text extraction for TXT, DOCX, HTML, and PDF."""

from __future__ import annotations

import codecs
import io
import re
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pymupdf
from bs4 import BeautifulSoup, Comment, NavigableString, Tag
from docx import Document as DocxDocument
from docx.oxml.ns import qn
from docx.table import Table
from docx.text.paragraph import Paragraph

from scriptguard_core.config import SUPPORTED_EXTENSIONS
from scriptguard_core.errors import ExtractionError, FileTooLargeError, UnsupportedFormatError
from scriptguard_core.models import FontReport, PdfPageInfo
from scriptguard_core.utils import sha256_bytes

from .fonts import inspect_pdf_fonts

MAX_TEXT_CHARS = 2_000_000
MAX_PDF_PAGES = 200
MAX_DOCX_ENTRIES = 3000
MAX_DOCX_UNCOMPRESSED_BYTES = 80 * 1024 * 1024
MAX_PDF_IMAGE_SCAN = 500

HTML_BLOCK_TAGS = {
    "address", "article", "aside", "blockquote", "dd", "div", "dl", "dt",
    "fieldset", "figcaption", "figure", "footer", "form", "h1", "h2", "h3",
    "h4", "h5", "h6", "header", "hr", "li", "main", "nav", "ol", "p", "pre",
    "section", "table", "tr", "td", "th", "ul", "tbody", "thead", "tfoot",
}
HTML_SKIP_TAGS = {"script", "style", "noscript", "template", "svg", "canvas", "iframe", "object", "embed"}
ALLOWED_HTML_CHARSETS = {"windows-1252", "cp1252", "iso-8859-1", "latin-1", "latin1", "utf-16", "utf-16-le", "utf-16-be"}


@dataclass
class ExtractedDocument:
    filename: str
    format: str
    size_bytes: int
    sha256: str
    text: str
    method: str
    encoding: str | None = None
    warnings: list[str] = field(default_factory=list)
    needs_ocr: bool = False
    metadata: dict[str, str] = field(default_factory=dict)
    pdf_pages: list[PdfPageInfo] = field(default_factory=list)
    pdf_fonts: list[FontReport] = field(default_factory=list)
    page_count: int | None = None
    encrypted: bool = False

    @property
    def char_count(self) -> int:
        return len(self.text)


def format_from_filename(filename: str) -> str:
    ext = Path(filename or "").suffix.lower()
    fmt = SUPPORTED_EXTENSIONS.get(ext)
    if fmt not in ("txt", "docx", "html", "pdf"):
        raise UnsupportedFormatError(
            f"Unsupported document extension '{ext or '(none)'}'. Supported formats: TXT, DOCX, HTML, PDF.",
            details={"filename": Path(filename or "").name, "supported": ["txt", "docx", "html", "pdf"]},
        )
    return fmt


def detect_format(filename: str, data: bytes) -> str:
    """Validate extension + basic magic bytes before queuing extraction."""
    fmt = format_from_filename(filename)
    if fmt == "docx":
        if not data.startswith(b"PK"):
            raise ExtractionError("File extension is .docx but content is not a ZIP/OOXML package.")
    elif fmt == "pdf":
        if not data.startswith(b"%PDF-"):
            raise ExtractionError("File extension is .pdf but content does not start with %PDF-.")
    elif fmt == "html":
        if not data or data.lstrip()[:1] == b"":
            raise ExtractionError("HTML file is empty.")
        if data.startswith(b"%PDF-") or data.startswith(b"PK\x03\x04"):
            raise ExtractionError("File extension is .html but content appears to be a PDF or ZIP archive.")
    elif fmt == "txt":
        if data.startswith(b"%PDF-") or data.startswith(b"PK\x03\x04"):
            raise ExtractionError("Text file content appears to be a PDF or ZIP archive, not plain text.")
    return fmt


def _decode_text(data: bytes) -> tuple[str, str, list[str]]:
    warnings: list[str] = []
    if data.startswith(codecs.BOM_UTF32_LE) or data.startswith(codecs.BOM_UTF32_BE):
        return data.decode("utf-32"), "utf-32", warnings
    if data.startswith(codecs.BOM_UTF8):
        warnings.append("UTF-8 byte order mark at the start of the file was consumed by the decoder.")
        return data.decode("utf-8-sig"), "utf-8-sig", warnings
    if data.startswith(codecs.BOM_UTF16_LE) or data.startswith(codecs.BOM_UTF16_BE):
        warnings.append("UTF-16 byte order mark at the start of the file was consumed by the decoder.")
        return data.decode("utf-16"), "utf-16", warnings
    try:
        return data.decode("utf-8"), "utf-8", warnings
    except UnicodeDecodeError as exc:
        raise ExtractionError(
            f"Text is not valid UTF-8 (invalid byte at offset {exc.start}). Convert the file to UTF-8 before analysis; decoding was not guessed."
        ) from exc


def _extract_txt(filename: str, data: bytes) -> ExtractedDocument:
    text, encoding, warnings = _decode_text(data)
    if len(text) > MAX_TEXT_CHARS:
        raise ExtractionError(f"Extracted text exceeds the {MAX_TEXT_CHARS:,} character limit.")
    return ExtractedDocument(
        filename=filename, format="txt", size_bytes=len(data), sha256=sha256_bytes(data),
        text=text, method="UTF text decode (strict)", encoding=encoding, warnings=warnings,
        metadata={"characters": str(len(text)), "lines": str(text.count("\n") + 1 if text else 0)},
    )


def _extract_html(filename: str, data: bytes) -> ExtractedDocument:
    encoding: str
    try:
        if data.startswith(codecs.BOM_UTF8):
            html_text = data.decode("utf-8-sig")
            encoding = "utf-8-sig"
        elif data.startswith(codecs.BOM_UTF32_LE) or data.startswith(codecs.BOM_UTF32_BE):
            html_text = data.decode("utf-32")
            encoding = "utf-32"
        elif data.startswith(codecs.BOM_UTF16_LE) or data.startswith(codecs.BOM_UTF16_BE):
            html_text = data.decode("utf-16")
            encoding = "utf-16"
        else:
            html_text = data.decode("utf-8")
            encoding = "utf-8"
    except UnicodeDecodeError as initial_error:
        probe = data[:4096]
        meta = re.search(rb"charset\s*=\s*['\"]?([A-Za-z0-9_\-]+)", probe, flags=re.IGNORECASE)
        declared = meta.group(1).decode("ascii", errors="ignore").lower() if meta else ""
        if declared in ALLOWED_HTML_CHARSETS:
            try:
                html_text = data.decode(declared)
                encoding = declared
            except (UnicodeDecodeError, LookupError) as exc:
                raise ExtractionError(f"HTML declared charset '{declared}' could not decode the file.") from exc
        else:
            raise ExtractionError(f"HTML is not valid UTF-8 (invalid byte at offset {initial_error.start}) and no supported meta charset was found.") from initial_error

    try:
        soup = BeautifulSoup(html_text, "html.parser")
    except Exception as exc:
        raise ExtractionError(f"HTML could not be parsed: {type(exc).__name__}.") from exc

    title = ""
    if soup.title and soup.title.string:
        title = " ".join(soup.title.string.split())[:300]
    for tag in soup.find_all(HTML_SKIP_TAGS):
        tag.decompose()
    for comment in soup.find_all(string=lambda value: isinstance(value, Comment)):
        comment.extract()

    root = soup.body or soup

    def walk(node: Any) -> str:
        if isinstance(node, NavigableString):
            # Collapse source indentation in inline text but keep <br> and
            # block boundaries as real newlines.
            return re.sub(r"[ \t\r\n\f\v]+", " ", str(node))
        if not isinstance(node, Tag):
            return ""
        name = (node.name or "").lower()
        if name == "br":
            return "\n"
        if name == "pre":
            return "\n" + node.get_text() + "\n"
        inner = "".join(walk(child) for child in node.children)
        if name in HTML_BLOCK_TAGS:
            return "\n" + inner.strip(" \t\r\n") + "\n"
        return inner

    raw_text = walk(root)
    text = re.sub(r"[ \t\f\v]+", " ", raw_text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) > MAX_TEXT_CHARS:
        raise ExtractionError(f"Extracted text exceeds the {MAX_TEXT_CHARS:,} character limit.")
    warnings: list[str] = []
    if len(data) > 0 and data[:1] != b"<" and "<html" not in html_text[:2048].lower() and not re.search(r"<[a-zA-Z]", html_text[:2048]):
        warnings.append("HTML input does not look like markup; the literal text was extracted.")
    removed = ", ".join(sorted(HTML_SKIP_TAGS))
    warnings.append(f"Active/embedded elements were not executed or fetched; skipped element types: {removed}.")
    return ExtractedDocument(
        filename=filename, format="html", size_bytes=len(data), sha256=sha256_bytes(data),
        text=text, method="BeautifulSoup html.parser tree walk (no external resource loading)", encoding=encoding,
        warnings=warnings,
        metadata={"title": title, "characters": str(len(text)), "lines": str(text.count("\n") + 1 if text else 0)},
    )


def _safe_zip_check(data: bytes) -> set[str]:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            infos = zf.infolist()
            if len(infos) > MAX_DOCX_ENTRIES:
                raise ExtractionError(f"DOCX package has too many entries ({len(infos)} > {MAX_DOCX_ENTRIES}).")
            total_uncompressed = 0
            names: set[str] = set()
            for info in infos:
                name = info.filename.replace("\\", "/")
                if name.startswith("/") or any(segment == ".." for segment in name.split("/")):
                    raise ExtractionError("DOCX package contains an unsafe archive entry path and was rejected.")
                if info.flag_bits & 0x1:
                    raise ExtractionError("Encrypted DOCX entries are not supported.")
                total_uncompressed += info.file_size
                if total_uncompressed > MAX_DOCX_UNCOMPRESSED_BYTES:
                    raise ExtractionError("DOCX package expands beyond the configured safety limit and was rejected.")
                names.add(name)
            if "word/document.xml" not in names:
                raise ExtractionError("DOCX package is missing word/document.xml.")
            return names
    except zipfile.BadZipFile as exc:
        raise ExtractionError("DOCX file is not a valid ZIP/OOXML package.") from exc


def _paragraph_text(paragraph: Any) -> str:
    try:
        return "".join(item.text for item in paragraph.iter_inner_content())
    except Exception:
        return paragraph.text or ""


def _extract_docx(filename: str, data: bytes) -> ExtractedDocument:
    names = _safe_zip_check(data)
    warnings: list[str] = []
    if "word/vbaProject.bin" in names:
        warnings.append("VBA macro project found in the DOCX package and ignored; no macro was executed.")
    try:
        document = DocxDocument(io.BytesIO(data))
    except Exception as exc:
        raise ExtractionError(f"DOCX document could not be parsed: {type(exc).__name__}.") from exc

    lines: list[str] = []
    paragraph_count = 0
    table_count = 0
    try:
        body = document.element.body
        for child in body.iterchildren():
            if child.tag == qn("w:p"):
                paragraph_count += 1
                lines.append(_paragraph_text(Paragraph(child, document)))
            elif child.tag == qn("w:tbl"):
                table_count += 1
                table = Table(child, document)
                for row in table.rows:
                    cells: list[str] = []
                    for cell in row.cells:
                        try:
                            cell_text = " ".join(_paragraph_text(p) for p in cell.paragraphs)
                        except Exception:
                            cell_text = cell.text
                        cells.append(" ".join(cell_text.split()))
                    lines.append("\t".join(cells))
                lines.append("")
        xml = document.element.xml
        if any(marker in xml for marker in ("w:txbxContent", "w:drawing", "w:pict", "w:object")):
            warnings.append("Text boxes, drawings, or embedded objects were not extracted; only body paragraphs and tables are read.")
    except ExtractionError:
        raise
    except Exception as exc:
        raise ExtractionError(f"DOCX body could not be extracted: {type(exc).__name__}.") from exc

    text = "\n".join(lines).strip("\n")
    text = re.sub(r"\n{3,}", "\n\n", text)
    if len(text) > MAX_TEXT_CHARS:
        raise ExtractionError(f"Extracted text exceeds the {MAX_TEXT_CHARS:,} character limit.")
    if table_count:
        warnings.append(f"{table_count} table(s) were flattened row-by-row with tab-separated cells.")
    warnings.append("Headers, footers, footnotes, and comments are not part of the body extraction.")
    try:
        props = document.core_properties
        meta_extra = {
            "title": props.title or "",
            "author": props.author or "",
            "subject": props.subject or "",
        }
    except Exception:
        meta_extra = {}
    return ExtractedDocument(
        filename=filename, format="docx", size_bytes=len(data), sha256=sha256_bytes(data),
        text=text, method="OOXML body walk with python-docx (paragraphs + tables, in body order)", warnings=warnings,
        metadata={"paragraphs": str(paragraph_count), "tables": str(table_count), "characters": str(len(text)), **meta_extra},
    )


def _extract_pdf(filename: str, data: bytes) -> ExtractedDocument:
    try:
        doc = pymupdf.open(stream=data, filetype="pdf")
    except Exception as exc:
        raise ExtractionError(f"PDF is malformed, truncated, or encrypted: {type(exc).__name__}.") from exc
    try:
        if doc.needs_pass:
            raise ExtractionError("PDF is password protected. Remove the password before analysis.")
        if doc.page_count <= 0:
            raise ExtractionError("PDF contains no pages.")
        if doc.page_count > MAX_PDF_PAGES:
            raise ExtractionError(f"PDF has {doc.page_count} pages, above the {MAX_PDF_PAGES}-page limit.")
        raw_meta = doc.metadata or {}
        metadata: dict[str, str] = {}
        for key in ("title", "author", "subject", "keywords", "creator", "producer", "creationDate", "modDate", "format"):
            value = raw_meta.get(key)
            if value:
                metadata[key] = str(value)[:500]
        pages: list[PdfPageInfo] = []
        texts: list[str] = []
        any_images = False
        for index in range(doc.page_count):
            page = doc.load_page(index)
            try:
                page_text = page.get_text("text") or ""
            except Exception as exc:
                raise ExtractionError(f"Text extraction failed on PDF page {index + 1}: {type(exc).__name__}.") from exc
            try:
                image_count = len(page.get_images(full=True))
            except Exception:
                image_count = 0
            if image_count:
                any_images = True
            stripped = page_text.strip()
            needs_ocr = len(stripped) == 0 and image_count > 0
            pages.append(
                PdfPageInfo(
                    page=index + 1,
                    width=round(float(page.rect.width), 2),
                    height=round(float(page.rect.height), 2),
                    char_count=len(page_text),
                    image_count=image_count,
                    needs_ocr=needs_ocr,
                )
            )
            texts.append(page_text.rstrip("\n"))
        text = "\n".join(t for t in texts if t != "")
        # A single trailing newline is conventional for page text extraction.
        if text and len(pages) == 1 and texts and texts[0] != "":
            pass
        if len(text) > MAX_TEXT_CHARS:
            raise ExtractionError(f"Extracted text exceeds the {MAX_TEXT_CHARS:,} character limit.")
        fonts = inspect_pdf_fonts(doc)
        pages_with_text = [p for p in pages if p.char_count > 0 and not p.needs_ocr]
        needs_ocr = any(p.needs_ocr for p in pages) or (len(text.strip()) == 0 and any_images)
        page_count = doc.page_count
        encrypted = bool(getattr(doc, "is_encrypted", False))
    finally:
        doc.close()

    warnings: list[str] = []
    if needs_ocr:
        no_text_pages = [p.page for p in pages if p.needs_ocr]
        warnings.append(
            f"OCR is required: page(s) {', '.join(map(str, no_text_pages[:20]))} contain images but no extractable text layer. OCR was not performed."
        )
    elif not text.strip():
        warnings.append("PDF has no extractable text layer.")
    if encrypted:
        warnings.append("PDF is encrypted but opened without a password; encryption metadata is recorded.")
    if pages_with_text and len(pages_with_text) < len(pages):
        warnings.append("Some PDF pages have no extractable text.")
    warnings.append("PDF text extraction depends on the PDF's text layer and ToUnicode maps; SCRIPTGUARD does not claim every PDF extracts faithfully.")
    return ExtractedDocument(
        filename=filename, format="pdf", size_bytes=len(data), sha256=sha256_bytes(data),
        text=text, method="PyMuPDF text-layer extraction (page.get_text('text')); no OCR", page_count=page_count,
        warnings=warnings, needs_ocr=needs_ocr, metadata=metadata, pdf_pages=pages, pdf_fonts=fonts, encrypted=encrypted,
    )


def ingest_document(filename: str, data: bytes, *, max_bytes: int | None = None) -> ExtractedDocument:
    """Detect, validate, and extract a supported document. Never executes content."""
    if max_bytes is not None and len(data) > max_bytes:
        raise FileTooLargeError(
            f"File '{Path(filename).name}' is {len(data):,} bytes, above the configured limit of {max_bytes:,} bytes."
        )
    safe_name = Path(filename or "document").name
    fmt = detect_format(safe_name, data)
    if fmt == "txt":
        return _extract_txt(safe_name, data)
    if fmt == "html":
        return _extract_html(safe_name, data)
    if fmt == "docx":
        return _extract_docx(safe_name, data)
    if fmt == "pdf":
        return _extract_pdf(safe_name, data)
    raise UnsupportedFormatError(f"Unsupported format: {fmt}")
