"""Font file and embedded-PDF-font inspection using fontTools."""

from __future__ import annotations

import io
import re
from hashlib import sha256
from typing import Any, Iterable

from fontTools.ttLib import TTFont

from scriptguard_core.models import FontReport

SUBSET_PREFIX_RE = re.compile(r"^[A-Z]{6}\+")


def _clean_name(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = " ".join(value.replace("\x00", "").split())
    return cleaned or None


def _decode_fs_type(fs_type: int | None) -> list[str]:
    if fs_type is None:
        return []
    flags: list[str] = []
    if fs_type & 0x0002:
        flags.append("restricted-license-embedding")
    if fs_type & 0x0004:
        flags.append("preview-and-print-embedding")
    if fs_type & 0x0008:
        flags.append("editable-embedding")
    if fs_type & 0x0100:
        flags.append("no-subsetting")
    if fs_type & 0x0200:
        flags.append("bitmap-embedding-only")
    low = fs_type & 0x000F
    if low == 0:
        flags.append("installable-embedding")
    if fs_type == 0:
        flags.append("no-embedding-restriction-bits")
    return flags


def inspect_font_bytes(
    data: bytes,
    *,
    source: str,
    role: str = "inspected-font",
    embedded: bool | None = None,
    used_codepoints: Iterable[int] | None = None,
    pdf_subtype: str | None = None,
    pdf_extension: str | None = None,
    pdf_encoding: str | None = None,
    pages_used_on: list[int] | None = None,
) -> FontReport:
    """Inspect a single sfnt font. Malformed fonts return parses=False, never raise."""
    report = FontReport(
        source=source,
        role=role,
        embedded=embedded,
        parses=False,
        sha256=sha256(data).hexdigest() if data else None,
        pdf_subtype=pdf_subtype,
        pdf_extension=pdf_extension,
        pdf_encoding=pdf_encoding,
        pages_used_on=sorted(pages_used_on or []),
        used_codepoints=len(set(used_codepoints or [])),
    )
    if not data:
        report.error = "No font data available."
        return report
    try:
        tt = TTFont(io.BytesIO(data), fontNumber=0, lazy=False)
    except Exception as exc:
        report.error = f"Font could not be parsed with fontTools ({type(exc).__name__})."
        return report

    try:
        report.tables = sorted(str(tag) for tag in tt.keys())
        try:
            names = tt["name"]
            report.family = _clean_name(names.getDebugName(16)) or _clean_name(names.getDebugName(1))
            report.subfamily = _clean_name(names.getDebugName(17)) or _clean_name(names.getDebugName(2))
            report.full_name = _clean_name(names.getDebugName(4))
            report.postscript_name = _clean_name(names.getDebugName(6))
            report.version = _clean_name(names.getDebugName(5))
        except Exception:
            pass
        if "head" in tt:
            report.sfnt_version = str(getattr(tt, "sfntVersion", "")) or None
            report.units_per_em = int(tt["head"].unitsPerEm)
        if "maxp" in tt:
            report.glyph_count = int(tt["maxp"].numGlyphs)
        report.is_variable = "fvar" in tt
        if "OS/2" in tt:
            try:
                report.fs_type = int(tt["OS/2"].fsType)
                report.fs_type_flags = _decode_fs_type(report.fs_type)
            except Exception:
                pass

        cmap_codepoints: set[int] = set()
        if "cmap" in tt:
            try:
                for table in tt["cmap"].tables:
                    report.cmap_tables.append(f"platform={table.platformID},encoding={table.platEncID},format={table.format}")
                best = tt.getBestCmap() or {}
                cmap_codepoints = {int(cp) for cp in best.keys()}
                report.unicode_cmap_count = len(cmap_codepoints)
            except Exception:
                pass

        if used_codepoints is not None and cmap_codepoints:
            missing = sorted({int(cp) for cp in used_codepoints if int(cp) not in cmap_codepoints and not (0xD800 <= int(cp) <= 0xDFFF)})
            report.used_missing_codepoints = [f"U+{cp:04X}" for cp in missing[:64]]
        report.parses = True
    finally:
        try:
            tt.close()
        except Exception:
            pass
    return report


def _normalized_font_name(name: str) -> str:
    """Canonical form for matching PDF resource names against truncated span names.

    Writers disagree on separators ("NotoSansDevanagari-Regular" vs "Noto Sans
    Devanagari Regular") and MuPDF truncates span names, so compare canonical
    alphanumeric tokens and fall back to prefix matching in the caller.
    """
    stripped = SUBSET_PREFIX_RE.sub("", name or "").strip()
    return re.sub(r"[^a-z0-9]+", "", stripped.lower())


def inspect_pdf_fonts(doc: Any) -> list[FontReport]:
    """Inspect fonts that are actually referenced by extracted text spans.

    `doc` is an open PyMuPDF Document. Unused resource fonts are skipped when
    span information is available (reportlab, for example, keeps an unused
    Helvetica resource in some files).
    """
    used_by_font: dict[str, dict[str, Any]] = {}
    page_spans_found = False
    for page_index in range(doc.page_count):
        page = doc.load_page(page_index)
        try:
            page_dict = page.get_text("dict")
        except Exception:
            continue
        for block in page_dict.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    text = span.get("text", "")
                    if not text:
                        continue
                    page_spans_found = True
                    font_name = str(span.get("font", ""))
                    key = _normalized_font_name(font_name)
                    if not key:
                        continue
                    bucket = used_by_font.setdefault(key, {"codepoints": set(), "pages": set()})
                    bucket["pages"].add(page_index + 1)
                    for ch in text:
                        if ch.isspace():
                            continue
                        bucket["codepoints"].add(ord(ch))

    seen_resources: set[str] = set()
    results: list[FontReport] = []
    for page_index in range(doc.page_count):
        page = doc.load_page(page_index)
        try:
            resources = page.get_fonts(full=True)
        except Exception:
            continue
        for entry in resources:
            if len(entry) < 6:
                continue
            xref = int(entry[0])
            ext = str(entry[1])
            subtype = str(entry[2])
            basefont = str(entry[3])
            resource_name = str(entry[4])
            encoding = str(entry[5]) if entry[5] is not None else None
            key = _normalized_font_name(basefont)
            # MuPDF truncates span font names (for example to 20 characters),
            # so match a span key by prefix when the subset-stripped names agree.
            usage_key: str | None = None
            for candidate in used_by_font:
                if candidate == key or (len(candidate) >= 5 and key.startswith(candidate)) or (len(key) >= 5 and candidate.startswith(key)):
                    usage_key = candidate
                    break
            # When span data exists, only inspect fonts that text actually uses.
            if page_spans_found and usage_key is None:
                continue
            dedupe = f"{xref}|{basefont}|{resource_name}"
            if dedupe in seen_resources:
                continue
            seen_resources.add(dedupe)
            usage = used_by_font.get(usage_key, {"codepoints": set(), "pages": set()})

            content = b""
            embedded: bool | None = False
            if xref > 0:
                try:
                    extracted = doc.extract_font(xref)
                    content = extracted[3] if len(extracted) > 3 and extracted[3] else b""
                    embedded = bool(content) or subtype == "Type3"
                except Exception:
                    embedded = False
            if subtype == "Type3":
                embedded = True
            if embedded and content:
                report = inspect_font_bytes(
                    content,
                    source=basefont,
                    role="pdf-embedded-font",
                    embedded=True,
                    used_codepoints=usage["codepoints"],
                    pdf_subtype=subtype,
                    pdf_extension=ext,
                    pdf_encoding=encoding,
                    pages_used_on=sorted(usage["pages"] | {page_index + 1}),
                )
            else:
                report = FontReport(
                    source=basefont,
                    role="pdf-embedded-font",
                    embedded=embedded,
                    parses=False,
                    error=(
                        "Type 3 font: glyph procedures are embedded in PDF content streams and are not inspectable with fontTools."
                        if subtype == "Type3"
                        else "Font program is not embedded in the PDF; glyph coverage cannot be inspected from this file."
                    ),
                    pdf_subtype=subtype,
                    pdf_extension=ext,
                    pdf_encoding=encoding,
                    pages_used_on=sorted(usage["pages"] | {page_index + 1}),
                    used_codepoints=len(usage["codepoints"]),
                )
            results.append(report)
    return results
