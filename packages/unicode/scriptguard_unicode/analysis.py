"""Deterministic Unicode integrity analysis.

The engine inspects the text as supplied. It never normalizes or rewrites the
source; it reports what a normalization or a different rendering path could do.
"""

from __future__ import annotations

import bisect
import re
import unicodedata
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from functools import lru_cache

import regex

from scriptguard_core.models import (
    CheckStatus,
    DevanagariSummary,
    IssueGroup,
    LanguageSummary,
    Occurrence,
    ScriptSummary,
    Severity,
    UnicodeReport,
)

from .constants import (
    BIDI_CONTROLS,
    BOM,
    COMMON_SCRIPTS,
    NAME_PREFIX_SCRIPTS,
    REPLACEMENT_CHAR,
    SOFT_HYPHEN,
    VISIBLE_CONTROL_NAMES,
    ZERO_WIDTH_SPACE,
    ZWJ,
    ZWNJ,
    context_around,
    display_safe,
    display_safe_char,
    is_consonant,
    is_dependent_vowel_sign,
    is_devanagari_codepoint,
    is_devanagari_digit,
    is_independent_vowel,
    is_nukta,
    is_vedic_mark,
    is_virama,
)

MAX_OCCURRENCES_PER_ISSUE = 20
MAX_CODEPOINTS_PER_ISSUE = 12

_SCRIPT_PATTERNS = {name: regex.compile(rf"\p{{Script={name}}}") for name in COMMON_SCRIPTS}
_GRAPHEME_RE = regex.compile(r"\X")
_CONJUNCT_RE = regex.compile("[\u094d][\u200c\u200d]?[\u0915-\u0939\u0958-\u095f\u0978-\u097f]")
_LM_CATEGORIES = ("L", "M")

_ISSUE_TEXT: dict[str, dict[str, str]] = {
    "replacement-character": {
        "title": "Replacement character U+FFFD present",
        "message": "U+FFFD means a character could not be represented when the text was decoded or extracted.",
        "recommendation": "Trace the replacement back to decoding, font mapping, or PDF extraction before publishing.",
    },
    "bidi-control": {
        "title": "Bidirectional formatting control present",
        "message": "Bidirectional controls are legitimate in bidirectional text. They are listed because they are invisible and affect display order.",
        "recommendation": "Confirm each control is intentional and required for the document's language direction.",
    },
    "orphan-devanagari-vowel-sign": {
        "title": "Devanagari vowel sign without a valid base",
        "message": "A dependent vowel sign should follow a consonant (or nukta) inside the same orthographic cluster.",
        "recommendation": "Inspect the surrounding cluster and restore the intended consonant-vowel sequence.",
    },
    "reordered-devanagari-vowel-sequence": {
        "title": "Devanagari i/ii vowel sign precedes its consonant",
        "message": "U+093F or U+0940 before a consonant matches a visual-order extraction pattern. Unicode stores these signs after the consonant and HarfBuzz reorders them at shaping time.",
        "recommendation": "Compare with the source text and re-extract from the PDF using logical-order text or the original source.",
    },
    "standalone-virama": {
        "title": "Virama without a preceding consonant",
        "message": "A virama (halant) must follow a consonant or nukta inside a cluster to form a conjunct or an explicit halant form.",
        "recommendation": "Inspect the cluster; this is often a partial extraction or a missing base glyph.",
    },
    "orphan-combining-mark": {
        "title": "Combining mark without a base character",
        "message": "A combining mark appears at the start of a grapheme cluster, so it has no base to attach to.",
        "recommendation": "Inspect the extraction boundary and restore the base character or separate the mark intentionally.",
    },
    "control-character": {
        "title": "Non-printable control character present",
        "message": "A C0/C1 control other than tab or line break is present. These characters often come from malformed extraction or copy/paste.",
        "recommendation": "Identify the source of the control and remove it from the publishing copy after review.",
    },
    "normalization-nfc": {
        "title": "Text is not in Unicode NFC",
        "message": "Unicode NFC would change this text. Different normalization forms can cause byte-level mismatches in search, deduplication, and comparisons.",
        "recommendation": "Review the canonical composition of the text before exporting. SCRIPTGUARD never normalizes your source for you.",
    },
    "private-use-character": {
        "title": "Private-use character present",
        "message": "Private-use code points render only with fonts that define the same glyphs; another system may show tofu or a different symbol.",
        "recommendation": "Replace private-use code points with standard characters or embed and validate the specific font.",
    },
    "unassigned-codepoint": {
        "title": "Unassigned Unicode code point present",
        "message": "The code point has no assigned character in this Python Unicode database and may indicate truncated data or a newer code point.",
        "recommendation": "Verify the intended character against the source.",
    },
    "format-character": {
        "title": "Other invisible format character present",
        "message": "An invisible format character is present. Some are required by shaping or layout; they are recorded for review.",
        "recommendation": "Confirm the character is intentional and required.",
    },
    "zero-width-joiner": {
        "title": "Zero width joiner U+200D present",
        "message": "ZWJ is legitimate in Devanagari conjunct control and other scripts. It is recorded so downstream copies can preserve it.",
        "recommendation": "No action if the joiner is intentional; ensure copy/paste and conversion paths preserve it.",
    },
    "zero-width-non-joiner": {
        "title": "Zero width non-joiner U+200C present",
        "message": "ZWNJ is legitimate in Devanagari to block conjunct formation. It is recorded so downstream copies can preserve it.",
        "recommendation": "No action if the non-joiner is intentional; ensure copy/paste and conversion paths preserve it.",
    },
    "zero-width-space": {
        "title": "Zero width space U+200B present",
        "message": "U+200B permits a line break without a visible space. Its presence is not classified as damage.",
        "recommendation": "Confirm the break opportunity is intentional.",
    },
    "byte-order-mark-in-text": {
        "title": "Byte order mark at start of text",
        "message": "A U+FEFF BOM appears at the start of the text. The text decoder may or may not have removed it.",
        "recommendation": "Decode source text as UTF-8 with BOM handling when the BOM is not part of the content.",
    },
    "unexpected-bom": {
        "title": "Byte order mark inside text",
        "message": "U+FEFF appears after the start of the text, where it is zero-width and invisible.",
        "recommendation": "Review whether the embedded U+FEFF is intentional.",
    },
    "soft-hyphen": {
        "title": "Soft hyphen U+00AD present",
        "message": "A soft hyphen is an invisible discretionary hyphen. It can disappear or become visible under different layout engines.",
        "recommendation": "Confirm the hyphenation opportunity is intentional for the target publishing format.",
    },
    "variation-selector": {
        "title": "Variation selector present",
        "message": "A variation selector requests an alternate glyph or emoji presentation. It must be preserved by the font and pipeline.",
        "recommendation": "Verify the selected glyph renders as intended in the target font.",
    },
}


@lru_cache(maxsize=8192)
def script_of_char(ch: str) -> str:
    """Best-effort Unicode Script property lookup with cached per-character results."""
    if not ch:
        return "Common"
    cat = unicodedata.category(ch)
    if cat in ("Zl", "Zp") or ch.isspace():
        return "Common"
    if cat in ("Cc", "Cf", "Cs", "Co", "Cn"):
        return "Common"
    if cat.startswith(("P", "S")):
        return "Common"
    for name, pattern in _SCRIPT_PATTERNS.items():
        if pattern.match(ch):
            return name
    if cat.startswith(("L", "M", "N")):
        try:
            uname = unicodedata.name(ch)
        except ValueError:
            return "Unknown"
        first = uname.split(" ", 1)[0]
        if first in NAME_PREFIX_SCRIPTS:
            return NAME_PREFIX_SCRIPTS[first]
        if first in ("COMBINING", "VARIATION"):
            return "Inherited"
        return first.title()
    return "Common"


def line_col_at(text: str, index: int) -> tuple[int, int]:
    """1-based line and column for a code-point offset."""
    safe_index = max(0, min(index, len(text)))
    prefix = text[:safe_index]
    line = prefix.count("\n") + 1
    last_nl = prefix.rfind("\n")
    column = safe_index - last_nl if last_nl != -1 else safe_index + 1
    return line, column


def _skip_format(text: str, index: int, step: int) -> int | None:
    j = index + step
    while 0 <= j < len(text) and text[j] in (ZWJ, ZWNJ):
        j += step
    if 0 <= j < len(text):
        return ord(text[j])
    return None


def _change_count(before: str, after: str) -> int:
    """Count codepoints touched by a bounded diff. Used only for presentation stats."""
    if before == after:
        return 0
    prefix = 0
    limit = min(len(before), len(after))
    while prefix < limit and before[prefix] == after[prefix]:
        prefix += 1
    suffix = 0
    while suffix < limit - prefix and before[len(before) - 1 - suffix] == after[len(after) - 1 - suffix]:
        suffix += 1
    a = before[prefix : len(before) - suffix]
    b = after[prefix : len(after) - suffix]
    if len(a) * len(b) > 4_000_000:
        return max(len(a), len(b))
    matcher = SequenceMatcher(None, a, b, autojunk=False)
    total = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag != "equal":
            total += max(i2 - i1, j2 - j1)
    return total


def _first_change_index(before: str, after: str) -> int:
    limit = min(len(before), len(after))
    for index in range(limit):
        if before[index] != after[index]:
            return index
    return min(limit, max(0, len(before) - 1))


@dataclass
class _IssueBucket:
    code: str
    severity: Severity
    count: int = 0
    codepoints: list[str] = field(default_factory=list)
    occurrences: list[Occurrence] = field(default_factory=list)

    def add(self, *, codepoint: str, occurrence: Occurrence) -> None:
        self.count += 1
        if codepoint not in self.codepoints and len(self.codepoints) < MAX_CODEPOINTS_PER_ISSUE:
            self.codepoints.append(codepoint)
        if len(self.occurrences) < MAX_OCCURRENCES_PER_ISSUE:
            self.occurrences.append(occurrence)


class _IssueCollector:
    def __init__(self, text: str, grapheme_offsets: list[int]):
        self.text = text
        self.grapheme_offsets = grapheme_offsets
        self.buckets: dict[str, _IssueBucket] = {}

    def _grapheme_index(self, index: int) -> int:
        if not self.grapheme_offsets:
            return 0
        clamped = max(0, min(index, len(self.text)))
        return max(0, bisect.bisect_right(self.grapheme_offsets, clamped) - 1)

    def add(self, code: str, index: int, *, severity: Severity | None = None, codepoint: str | None = None) -> None:
        meta = _ISSUE_TEXT[code]
        default_severity = (
            Severity.FAIL
            if code == "replacement-character"
            else Severity.INFO
            if code
            in (
                "zero-width-joiner",
                "zero-width-non-joiner",
                "zero-width-space",
                "byte-order-mark-in-text",
                "unexpected-bom",
                "soft-hyphen",
                "variation-selector",
                "format-character",
                "private-use-character",
                "unassigned-codepoint",
            )
            else Severity.WARNING
        )
        chosen = severity or default_severity
        safe_index = max(0, min(index, max(0, len(self.text) - 1)))
        ch = self.text[safe_index] if self.text else ""
        cp_value = ord(ch) if ch else 0
        cp_label = codepoint or (f"U+{cp_value:04X}" if ch else "n/a")
        try:
            name = unicodedata.name(ch)
        except ValueError:
            name = "UNNAMED"
        line, column = line_col_at(self.text, index)
        occurrence = Occurrence(
            index=index,
            codepoint=cp_label,
            character=ch if ch else "",
            name=name,
            line=line,
            column=column,
            grapheme_index=self._grapheme_index(index),
            context=context_around(self.text, safe_index) if self.text else "",
        )
        bucket = self.buckets.get(code)
        if bucket is None:
            bucket = _IssueBucket(code=code, severity=chosen)
            self.buckets[code] = bucket
        # Explicit severity wins over the default for this bucket.
        if severity is not None:
            bucket.severity = severity
        bucket.add(codepoint=cp_label, occurrence=occurrence)

    def models(self) -> list[IssueGroup]:
        rank = {Severity.FAIL: 0, Severity.WARNING: 1, Severity.INFO: 2}
        ordered = sorted(self.buckets.values(), key=lambda b: (rank[b.severity], b.code))
        result: list[IssueGroup] = []
        for bucket in ordered:
            meta = _ISSUE_TEXT[bucket.code]
            result.append(
                IssueGroup(
                    code=bucket.code,
                    title=meta["title"],
                    severity=bucket.severity,
                    message=meta["message"],
                    count=bucket.count,
                    codepoints=bucket.codepoints,
                    occurrences=bucket.occurrences,
                    truncated=bucket.count > len(bucket.occurrences),
                    recommendation=meta.get("recommendation"),
                )
            )
        return result


def _normalization_form(nfc_equal: bool, nfd_equal: bool) -> str:
    if nfc_equal and nfd_equal:
        return "NFC/NFD-stable"
    if nfc_equal:
        return "NFC"
    if nfd_equal:
        return "NFD"
    return "Mixed / not normalized"


def unicode_failure_level(report: UnicodeReport) -> Severity | None:
    """Highest severity among the Unicode issue groups, or None when only INFO/PASS."""
    found: Severity | None = None
    for issue in report.issues:
        if issue.severity == Severity.FAIL:
            return Severity.FAIL
        if issue.severity == Severity.WARNING:
            found = Severity.WARNING
    return found


def unicode_check_status(report: UnicodeReport) -> CheckStatus:
    level = unicode_failure_level(report)
    if level == Severity.FAIL:
        return CheckStatus.FAIL
    if level == Severity.WARNING:
        return CheckStatus.WARNING
    return CheckStatus.PASS


def analyze_unicode(text: str) -> UnicodeReport:
    """Run deterministic Unicode, script, and Devanagari cluster analysis."""
    matches = list(_GRAPHEME_RE.finditer(text))
    graphemes = [m.group(0) for m in matches]
    offsets = [m.start() for m in matches]
    collector = _IssueCollector(text, offsets)

    nfc = unicodedata.normalize("NFC", text)
    nfd = unicodedata.normalize("NFD", text)
    nfkc = unicodedata.normalize("NFKC", text)
    nfc_equal = nfc == text
    nfd_equal = nfd == text
    nfkc_equal = nfkc == text
    nfc_change_count = _change_count(text, nfc)
    nfd_change_count = _change_count(text, nfd)

    script_codepoints: dict[str, int] = {}
    script_graphemes: dict[str, int] = {}
    dev = DevanagariSummary()
    combining_mark_count = 0
    non_ascii = 0
    replacement_count = 0
    bidi_count = 0
    invisible_format_count = 0
    notes: list[str] = []

    for index, ch in enumerate(text):
        cp = ord(ch)
        cat = unicodedata.category(ch)
        if cp > 127:
            non_ascii += 1
        if cat.startswith("M"):
            combining_mark_count += 1
        if ch == REPLACEMENT_CHAR:
            replacement_count += 1
            collector.add("replacement-character", index, severity=Severity.FAIL)
        if ch in BIDI_CONTROLS:
            bidi_count += 1
            invisible_format_count += 1
            collector.add("bidi-control", index)
        elif ch == ZWJ:
            dev.zwj += 1
            invisible_format_count += 1
            collector.add("zero-width-joiner", index)
        elif ch == ZWNJ:
            dev.zwnj += 1
            invisible_format_count += 1
            collector.add("zero-width-non-joiner", index)
        elif ch == ZERO_WIDTH_SPACE:
            invisible_format_count += 1
            collector.add("zero-width-space", index)
        elif ch == BOM:
            invisible_format_count += 1
            collector.add("byte-order-mark-in-text" if index == 0 else "unexpected-bom", index)
        elif ch == SOFT_HYPHEN:
            invisible_format_count += 1
            collector.add("soft-hyphen", index)
        elif 0xFE00 <= cp <= 0xFE0F or 0xE0100 <= cp <= 0xE01EF:
            invisible_format_count += 1
            collector.add("variation-selector", index)
        elif cat == "Cc" and ch not in VISIBLE_CONTROL_NAMES:
            collector.add("control-character", index)
        elif cat == "Cf":
            invisible_format_count += 1
            collector.add("format-character", index)
        elif cat == "Co":
            collector.add("private-use-character", index)
        elif cat == "Cn":
            collector.add("unassigned-codepoint", index)

        if is_devanagari_codepoint(cp):
            dev.present = True
        if is_consonant(cp):
            dev.consonants += 1
        elif is_independent_vowel(cp):
            dev.independent_vowels += 1
        elif is_dependent_vowel_sign(cp):
            dev.dependent_vowel_signs += 1
        elif is_virama(cp):
            dev.virama += 1
        elif is_nukta(cp):
            dev.nukta += 1
        elif cp == 0x0902:
            dev.anusvara += 1
        elif cp == 0x0903:
            dev.visarga += 1
        elif cp == 0x0901:
            dev.candrabindu += 1
        elif cp == 0x093D:
            dev.avagraha += 1
        elif cp == 0x0964:
            dev.danda += 1
        elif cp == 0x0965:
            dev.double_danda += 1
        elif is_devanagari_digit(cp):
            dev.digits += 1
        elif is_vedic_mark(cp):
            dev.vedic_marks += 1

        if cat.startswith(_LM_CATEGORIES):
            script = script_of_char(ch)
            script_codepoints[script] = script_codepoints.get(script, 0) + 1

        # Dependent vowel signs must follow a consonant or nukta.
        if is_dependent_vowel_sign(cp):
            prev_cp = _skip_format(text, index, -1)
            prev_allowed = prev_cp is not None and (is_consonant(prev_cp) or is_nukta(prev_cp))
            if not prev_allowed:
                dev.orphan_dependent_signs += 1
                next_cp = _skip_format(text, index, 1)
                if cp in (0x093F, 0x0940) and next_cp is not None and is_consonant(next_cp):
                    dev.reordered_clusters += 1
                    collector.add("reordered-devanagari-vowel-sequence", index)
                else:
                    collector.add("orphan-devanagari-vowel-sign", index)

        # A virama needs a consonant/nukta immediately before it.
        if is_virama(cp):
            prev_cp = _skip_format(text, index, -1)
            if prev_cp is None or not (is_consonant(prev_cp) or is_nukta(prev_cp)):
                dev.standalone_viramas += 1
                collector.add("standalone-virama", index)

    # Grapheme-cluster inspection.
    for grapheme_index, cluster in enumerate(graphemes):
        base_offset = offsets[grapheme_index]
        cluster_scripts: list[str] = []
        has_devanagari = False
        for local, ch in enumerate(cluster):
            cp = ord(ch)
            if is_devanagari_codepoint(cp):
                has_devanagari = True
            if unicodedata.category(ch).startswith(_LM_CATEGORIES):
                script = script_of_char(ch)
                if script not in cluster_scripts:
                    cluster_scripts.append(script)
        if cluster_scripts:
            dominant = cluster_scripts[0]
            script_graphemes[dominant] = script_graphemes.get(dominant, 0) + 1

        first = cluster[0]
        if unicodedata.category(first).startswith("M"):
            first_cp = ord(first)
            if not (is_devanagari_codepoint(first_cp) and (is_dependent_vowel_sign(first_cp) or is_virama(first_cp))):
                collector.add("orphan-combining-mark", base_offset)

        if has_devanagari and len(dev.cluster_examples) < 12 and len(cluster.strip()) > 0:
            dev.cluster_examples.append(display_safe(cluster))
        if _CONJUNCT_RE.search(cluster):
            dev.conjunct_clusters += 1

    if not nfc_equal:
        collector.add("normalization-nfc", _first_change_index(text, nfc))

    total_lm = sum(script_codepoints.values())
    ordered_scripts = sorted(script_codepoints.items(), key=lambda item: (-item[1], item[0]))
    script_summaries = [
        ScriptSummary(
            script=name,
            codepoints=count,
            graphemes=script_graphemes.get(name, 0),
            percentage=round((count / total_lm) * 100.0, 2) if total_lm else 0.0,
        )
        for name, count in ordered_scripts
    ]
    primary_script = ordered_scripts[0][0] if ordered_scripts else "None"
    language = LanguageSummary(
        primary_script=primary_script,
        scripts=script_summaries,
        devanagari_present=dev.present,
        total_letters_marks=total_lm,
        non_ascii_codepoints=non_ascii,
        mixed_script=len(ordered_scripts) > 1,
    )

    issues = collector.models()
    if not text:
        notes.append("Text is empty; Unicode counters are zero and no character-level issue can be evaluated.")
    if not nfc_equal:
        notes.append(
            f"Unicode NFC differs at {nfc_change_count} codepoint(s). The source text was not modified; only the effect of normalization was measured."
        )
    if dev.zwj or dev.zwnj:
        notes.append("ZWJ/ZWNJ are recorded as informational context, not automatically as damage; they are required in some Devanagari conjuncts.")
    if bidi_count:
        notes.append("Bidirectional controls can be legitimate. Review occurrences in context rather than treating presence alone as corruption.")
    if nfd_equal and not nfc_equal and unicodedata.normalize("NFD", text) == text:
        notes.append("Text is canonically decomposed (NFD) or uncomposed.")
    if not nfkc_equal:
        notes.append("NFKC would also change this text (compatibility normalization differs from NFC/NFD). NFKC is not applied automatically.")
    if text and not any(is_devanagari_codepoint(ord(ch)) for ch in text):
        notes.append("No Devanagari code points were found; Devanagari-specific counters are zero.")

    return UnicodeReport(
        codepoint_count=len(text),
        grapheme_count=len(graphemes),
        line_count=(text.count("\n") + 1) if text else 0,
        non_ascii_codepoints=non_ascii,
        combining_mark_count=combining_mark_count,
        replacement_count=replacement_count,
        bidi_control_count=bidi_count,
        invisible_format_count=invisible_format_count,
        normalized_nfc=nfc_equal,
        normalized_nfd=nfd_equal,
        normalized_nfkc=nfkc_equal,
        nfc_change_count=nfc_change_count,
        nfd_change_count=nfd_change_count,
        normalization_form=_normalization_form(nfc_equal, nfd_equal),
        language=language,
        devanagari=dev,
        issues=issues,
        notes=notes,
    )
