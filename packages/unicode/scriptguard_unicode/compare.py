"""Source-vs-extracted text comparison at code-point and grapheme-cluster level."""

from __future__ import annotations

import re
import unicodedata
from difflib import SequenceMatcher

import regex

from scriptguard_core.models import CheckStatus, ComparisonReport, ComparisonStats, TextDiff

MAX_DIFF_ITEMS = 120
MAX_DIFF_DISPLAY = 240
MAX_DIFF_CODEPOINTS = 64

LineEndingKind = str


def _line_normalize(value: str) -> str:
    return value.replace("\r\n", "\n").replace("\r", "\n")


def _collapse_whitespace(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def _classify_hunk(original: str, extracted: str) -> str | None:
    """Classify a non-equal hunk when it has a known benign explanation."""
    if original == extracted:
        return None
    # A lone CR removed next to an unchanged LF is a CRLF -> LF change.
    if original and extracted == "" and set(original) <= {"\r"}:
        return "line_ending_only"
    if extracted and original == "" and set(extracted) <= {"\r"}:
        return "line_ending_only"
    if _line_normalize(original) == _line_normalize(extracted):
        return "line_ending_only"
    if _collapse_whitespace(original) == _collapse_whitespace(extracted):
        return "reflow_only"
    if unicodedata.normalize("NFC", original) == unicodedata.normalize("NFC", extracted):
        return "normalization_only"
    return None


def _line_of(text: str, offset: int) -> int:
    if not text:
        return 1
    return text.count("\n", 0, max(0, min(offset, len(text)))) + 1


def _trimmed_opcodes(a: list[str], b: list[str]):
    """SequenceMatcher opcodes after stripping the common prefix and suffix."""
    len_a, len_b = len(a), len(b)
    prefix = 0
    limit = min(len_a, len_b)
    while prefix < limit and a[prefix] == b[prefix]:
        prefix += 1
    suffix = 0
    while suffix < limit - prefix and a[len_a - 1 - suffix] == b[len_b - 1 - suffix]:
        suffix += 1
    if prefix:
        yield ("equal", 0, prefix, 0, prefix)
    mid_a = a[prefix : len_a - suffix]
    mid_b = b[prefix : len_b - suffix]
    if mid_a or mid_b:
        # Pathological all-different megabyte documents are summarized as one
        # replacement instead of burning quadratic time inside difflib.
        if len(mid_a) * len(mid_b) > 400_000_000:
            yield ("replace", prefix, len_a - suffix, prefix, len_b - suffix)
        else:
            matcher = SequenceMatcher(None, mid_a, mid_b, autojunk=False)
            for tag, i1, i2, j1, j2 in matcher.get_opcodes():
                yield (tag, prefix + i1, prefix + i2, prefix + j1, prefix + j2)
    if suffix:
        yield ("equal", len_a - suffix, len_a, len_b - suffix, len_b)


def _clip_text(value: str) -> str:
    if len(value) <= MAX_DIFF_DISPLAY:
        return value
    return value[:MAX_DIFF_DISPLAY] + f"… (+{len(value) - MAX_DIFF_DISPLAY} more)"


def _cp_list(value: str) -> list[str]:
    return [f"U+{ord(ch):04X}" for ch in value[:MAX_DIFF_CODEPOINTS]]


def _diff_text(original_units: list[str], extracted_units: list[str], *, unit: str, source_original: str, source_extracted: str, max_items: int) -> tuple[list[TextDiff], bool]:
    diffs: list[TextDiff] = []
    truncated = False

    def push(kind: str, a_text: str, b_text: str, a_units: list[str], b_units: list[str], a_start: int, b_start: int, original_start_cp: int, extracted_start_cp: int) -> None:
        nonlocal truncated
        if len(diffs) >= max_items:
            truncated = True
            return
        a_cp = _cp_list(a_text)
        b_cp = _cp_list(b_text)
        if unit == "codepoint":
            line_a = _line_of(source_original, a_start)
            line_b = _line_of(source_extracted, b_start)
        else:
            line_a = _line_of(source_original, _grapheme_char_offset(source_original, a_start))
            line_b = _line_of(source_extracted, _grapheme_char_offset(source_extracted, b_start))
        diffs.append(
            TextDiff(
                kind=kind,  # type: ignore[arg-type]
                unit=unit,  # type: ignore[arg-type]
                original=_clip_text(a_text),
                extracted=_clip_text(b_text),
                original_codepoints=a_cp,
                extracted_codepoints=b_cp,
                original_start=a_start if unit == "grapheme" else original_start_cp,
                extracted_start=b_start if unit == "grapheme" else extracted_start_cp,
                line_original=line_a,
                line_extracted=line_b,
            )
        )

    hunk_chunks: list[tuple[str, int, int, int, int]] = []

    def flush_hunk() -> None:
        nonlocal truncated
        if not hunk_chunks:
            return
        start_a = hunk_chunks[0][1]
        end_a = hunk_chunks[-1][2]
        start_b = hunk_chunks[0][3]
        end_b = hunk_chunks[-1][4]
        a_text = "".join(original_units[start_a:end_a])
        b_text = "".join(extracted_units[start_b:end_b])
        if unit == "grapheme":
            # For grapheme diffs "text" still joins the cluster strings.
            pass
        kind = _classify_hunk(a_text, b_text)
        if kind is not None:
            push(kind, a_text, b_text, original_units[start_a:end_a], extracted_units[start_b:end_b], start_a, start_b, start_a, start_b)
            hunk_chunks.clear()
            return
        for tag, i1, i2, j1, j2 in hunk_chunks:
            if tag == "replace":
                push("substitute", "".join(original_units[i1:i2]), "".join(extracted_units[j1:j2]), original_units[i1:i2], extracted_units[j1:j2], i1, j1, i1, j1)
            elif tag == "delete":
                push("delete", "".join(original_units[i1:i2]), "", original_units[i1:i2], [], i1, j1, i1, j1)
            elif tag == "insert":
                push("insert", "", "".join(extracted_units[j1:j2]), [], extracted_units[j1:j2], i1, j1, i1, j1)
        hunk_chunks.clear()

    for opcode in _trimmed_opcodes(original_units, extracted_units):
        tag = opcode[0]
        if tag == "equal":
            flush_hunk()
            continue
        hunk_chunks.append(opcode)  # type: ignore[arg-type]
    flush_hunk()
    return diffs, truncated


_GRAPHEME_OFFSETS_CACHE: dict[str, list[int]] = {}


def _grapheme_char_offset(text: str, grapheme_index: int) -> int:
    offsets = _GRAPHEME_OFFSETS_CACHE.get(text)
    if offsets is None:
        if len(_GRAPHEME_OFFSETS_CACHE) > 16:
            _GRAPHEME_OFFSETS_CACHE.clear()
        offsets = [m.start() for m in regex.finditer(r"\X", text)]
        _GRAPHEME_OFFSETS_CACHE[text] = offsets
    if not offsets:
        return 0
    if grapheme_index >= len(offsets):
        return len(text)
    return offsets[max(0, grapheme_index)]


def _codepoint_hunks(original: str, extracted: str) -> tuple[ComparisonStats, list[TextDiff], bool, bool]:
    """Build codepoint-level diffs and stats. Returns (stats, diffs, truncated, clipped)."""
    a = list(original)
    b = list(extracted)
    stats = ComparisonStats(
        original_codepoints=len(original),
        extracted_codepoints=len(extracted),
    )
    diffs: list[TextDiff] = []
    truncated = False
    clipped = False

    hunk: list[tuple[str, int, int, int, int]] = []

    def push(kind: str, a_text: str, b_text: str, a_start: int, b_start: int) -> None:
        nonlocal truncated, clipped
        if len(a_text) > MAX_DIFF_DISPLAY or len(b_text) > MAX_DIFF_DISPLAY:
            clipped = True
        if len(diffs) >= MAX_DIFF_ITEMS:
            truncated = True
            return
        diffs.append(
            TextDiff(
                kind=kind,  # type: ignore[arg-type]
                unit="codepoint",
                original=_clip_text(a_text),
                extracted=_clip_text(b_text),
                original_codepoints=_cp_list(a_text),
                extracted_codepoints=_cp_list(b_text),
                original_start=a_start,
                extracted_start=b_start,
                line_original=_line_of(original, a_start),
                line_extracted=_line_of(extracted, b_start),
            )
        )

    def flush() -> None:
        nonlocal truncated
        if not hunk:
            return
        a_start, a_end = hunk[0][1], hunk[-1][2]
        b_start, b_end = hunk[0][3], hunk[-1][4]
        a_text = original[a_start:a_end]
        b_text = extracted[b_start:b_end]
        kind = _classify_hunk(a_text, b_text)
        if kind is not None:
            if kind == "normalization_only":
                stats.normalization_only += 1
            elif kind == "line_ending_only":
                stats.line_ending_only += 1
            elif kind == "reflow_only":
                stats.reflow_only += 1
            push(kind, a_text, b_text, a_start, b_start)
            hunk.clear()
            return
        for tag, i1, i2, j1, j2 in hunk:
            if tag == "replace":
                stats.substituted += max(i2 - i1, j2 - j1)
                push("substitute", original[i1:i2], extracted[j1:j2], i1, j1)
            elif tag == "delete":
                stats.deleted += i2 - i1
                push("delete", original[i1:i2], "", i1, j1)
            elif tag == "insert":
                stats.inserted += j2 - j1
                push("insert", "", extracted[j1:j2], i1, j1)
        hunk.clear()

    for opcode in _trimmed_opcodes(a, b):
        tag, i1, i2, j1, j2 = opcode
        if tag == "equal":
            flush()
            stats.unchanged += i2 - i1
        else:
            hunk.append((tag, i1, i2, j1, j2))
    flush()
    return stats, diffs, truncated, clipped


def _grapheme_diffs(original: str, extracted: str) -> tuple[list[TextDiff], bool, bool]:
    """Grapheme-cluster diff list (display capped), without duplicating report stats."""
    a = [m.group(0) for m in regex.finditer(r"\X", original)]
    b = [m.group(0) for m in regex.finditer(r"\X", extracted)]
    diffs, truncated = _diff_text(a, b, unit="grapheme", source_original=original, source_extracted=extracted, max_items=MAX_DIFF_ITEMS)
    return diffs, truncated, False


def comparison_status(report: ComparisonReport) -> CheckStatus:
    """FAIL for inserted/deleted/substituted text; WARNING for benign-only differences."""
    stats = report.stats
    if stats.inserted or stats.deleted or stats.substituted:
        return CheckStatus.FAIL
    if not report.exact_equal:
        return CheckStatus.WARNING
    return CheckStatus.PASS


def compare_texts(original: str, extracted: str) -> ComparisonReport:
    """Compare source/original text with extracted text.

    Exact raw equality, NFC equality, and "integrity equality" are reported
    separately. Whitespace-only reflow, line-ending changes, and canonical
    normalization-only spans do not count as textual corruption.
    """
    stats, diffs, truncated, clipped = _codepoint_hunks(original, extracted)
    grapheme_original = list(regex.finditer(r"\X", original))
    grapheme_extracted = list(regex.finditer(r"\X", extracted))
    stats.original_graphemes = len(grapheme_original)
    stats.extracted_graphemes = len(grapheme_extracted)

    exact_equal = original == extracted
    nfc_equal = unicodedata.normalize("NFC", original) == unicodedata.normalize("NFC", extracted)
    integrity_diffs = [d for d in diffs if d.kind in ("insert", "delete", "substitute")]
    # A clipped diff list could hide later diffs; stats are computed over all hunks.
    integrity_equal = stats.inserted == 0 and stats.deleted == 0 and stats.substituted == 0

    graph_diffs, graph_truncated, _ = _grapheme_diffs(original, extracted)
    notes: list[str] = []
    if exact_equal:
        notes.append("Original and extracted strings are identical at code-point level.")
    elif nfc_equal:
        notes.append("Strings differ at raw code-point level but are identical after Unicode NFC; see normalization-only spans.")
    if stats.reflow_only or stats.line_ending_only:
        notes.append("Whitespace-only differences (line wrapping, line endings, or spacing) are reported separately and do not count as integrity differences.")
    if stats.normalization_only:
        notes.append("Normalization-only spans are canonically equivalent under NFC. They can still break byte-exact search or deduplication.")
    if not integrity_diffs and not nfc_equal and not exact_equal:
        # Could happen only if stats say no insert/delete/substitute yet NFC differs.
        notes.append("NFC is not equal despite no inserted, deleted, or substituted codepoint being recorded.")
    if clipped:
        notes.append(f"Long diff spans are abbreviated to {MAX_DIFF_DISPLAY} characters in the report; statistics cover the complete text.")
    if truncated or graph_truncated:
        notes.append(f"The reported diff list is capped at {MAX_DIFF_ITEMS} items; statistics cover the complete text.")
    if exact_equal and not original:
        notes.append("Both texts are empty.")

    return ComparisonReport(
        mode="exact",
        exact_equal=exact_equal,
        nfc_equal=nfc_equal,
        integrity_equal=integrity_equal,
        stats=stats,
        diffs=diffs,
        grapheme_diffs=graph_diffs,
        diffs_truncated=truncated,
        grapheme_diffs_truncated=graph_truncated,
        notes=notes,
    )


def compare_with_mode(original: str, extracted: str, mode: str = "exact") -> dict:
    """Return a JSON-ready comparison with exact or NFC-aware semantics.

    ``exact`` compares the supplied code points and classifies normalization-only
    spans without treating them as corruption. ``normalization`` normalizes both
    sides to NFC in memory, then compares; inputs are never modified on disk.
    """
    if mode not in ("exact", "normalization"):
        raise ValueError(f"Unsupported comparison mode: {mode}")
    raw_equal = original == extracted
    raw_nfc_equal = unicodedata.normalize("NFC", original) == unicodedata.normalize("NFC", extracted)
    if mode == "normalization":
        left = unicodedata.normalize("NFC", original)
        right = unicodedata.normalize("NFC", extracted)
        normalized_to: str | None = "NFC"
    else:
        left, right = original, extracted
        normalized_to = None
    report = compare_texts(left, right)
    status = comparison_status(report)
    return {
        "mode": mode,
        "normalized_to": normalized_to,
        "status": status.value,
        "raw_equal": raw_equal,
        "raw_nfc_equal": raw_nfc_equal,
        "exact_equal": report.exact_equal,
        "nfc_equal": report.nfc_equal,
        "integrity_equal": report.integrity_equal,
        "stats": report.stats.model_dump(),
        "diffs": [d.model_dump() for d in report.diffs],
        "grapheme_diffs": [d.model_dump() for d in report.grapheme_diffs],
        "diffs_truncated": report.diffs_truncated,
        "grapheme_diffs_truncated": report.grapheme_diffs_truncated,
        "notes": list(report.notes),
    }
