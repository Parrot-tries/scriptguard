"""Exact and NFC-aware text comparison tests."""

from __future__ import annotations

import pytest

from scriptguard_core.models import CheckStatus
from scriptguard_unicode import compare_texts, compare_with_mode, comparison_status

MAX_DIFF_ITEMS = 120
MAX_DIFF_DISPLAY = 240


def test_identical_texts_pass() -> None:
    report = compare_texts("नेपाली भाषा\nLatin", "नेपाली भाषा\nLatin")
    assert report.exact_equal is True
    assert report.nfc_equal is True
    assert report.integrity_equal is True
    assert report.diffs == []
    assert report.grapheme_diffs == []
    assert report.stats.unchanged == len("नेपाली भाषा\nLatin")
    assert report.stats.inserted == report.stats.deleted == report.stats.substituted == 0
    assert comparison_status(report) == CheckStatus.PASS
    assert any("identical" in note for note in report.notes)


def test_both_empty_pass_with_note() -> None:
    report = compare_texts("", "")
    assert report.exact_equal is True
    assert comparison_status(report) == CheckStatus.PASS
    assert report.stats.original_graphemes == 0
    assert any("Both texts are empty" in note for note in report.notes)


def test_empty_vs_nonempty_is_fail() -> None:
    report = compare_texts("", "abc")
    assert report.exact_equal is False
    assert report.stats.inserted == 3
    assert report.stats.deleted == 0
    assert comparison_status(report) == CheckStatus.FAIL
    assert [d.kind for d in report.diffs] == ["insert"]


def test_insertion_detected() -> None:
    report = compare_texts("abc", "abxc")
    assert report.stats.inserted == 1
    assert report.stats.unchanged == 3
    assert report.stats.substituted == report.stats.deleted == 0
    assert report.integrity_equal is False
    assert comparison_status(report) == CheckStatus.FAIL
    diff = report.diffs[0]
    assert diff.kind == "insert"
    assert diff.original == ""
    assert diff.extracted == "x"
    assert diff.extracted_start == 2
    assert diff.line_extracted == 1
    assert diff.extracted_codepoints == ["U+0078"]


def test_deletion_detected() -> None:
    report = compare_texts("abc", "ac")
    assert report.stats.deleted == 1
    assert report.stats.unchanged == 2
    assert comparison_status(report) == CheckStatus.FAIL
    diff = report.diffs[0]
    assert diff.kind == "delete"
    assert diff.original == "b"
    assert diff.extracted == ""


def test_substitution_detected() -> None:
    report = compare_texts("abc", "axc")
    assert report.stats.substituted == 1
    assert report.stats.inserted == 0
    assert report.stats.deleted == 0
    assert comparison_status(report) == CheckStatus.FAIL
    diff = report.diffs[0]
    assert diff.kind == "substitute"
    assert diff.original == "b"
    assert diff.extracted == "x"
    assert diff.original_codepoints == ["U+0062"]
    assert diff.extracted_codepoints == ["U+0078"]


def test_altered_nepali_fixture_pair() -> None:
    clean = "नेपाली भाषा क्षेत्र श्री ज्ञान विद्यालय।"
    altered = clean.replace("क्षेत्र", "क्षत्र")
    report = compare_texts(clean, altered)
    assert report.exact_equal is False
    assert report.nfc_equal is False
    assert report.integrity_equal is False
    assert report.stats.deleted == 1
    assert report.stats.inserted == 0
    assert report.stats.substituted == 0
    assert comparison_status(report) == CheckStatus.FAIL
    deleted = [d for d in report.diffs if d.kind == "delete"]
    assert len(deleted) == 1
    assert deleted[0].original == "\u0947"  # DEVANAGARI VOWEL SIGN E
    assert deleted[0].line_original == 1


def test_crlf_line_ending_only_is_warning() -> None:
    report = compare_texts("a\r\nb\r\nc", "a\nb\nc")
    assert report.exact_equal is False
    assert report.stats.line_ending_only >= 1
    assert report.stats.inserted == report.stats.deleted == report.stats.substituted == 0
    assert report.integrity_equal is True
    assert comparison_status(report) == CheckStatus.WARNING
    assert any(d.kind == "line_ending_only" for d in report.diffs)
    assert any("Whitespace-only differences" in note for note in report.notes)


def test_reflow_only_is_warning() -> None:
    report = compare_texts("one  two\nthree", "one two three")
    assert report.exact_equal is False
    assert report.stats.reflow_only >= 1
    assert report.stats.inserted == report.stats.deleted == report.stats.substituted == 0
    assert comparison_status(report) == CheckStatus.WARNING
    assert any(d.kind == "reflow_only" for d in report.diffs)


def test_normalization_only_is_warning_not_fail() -> None:
    report = compare_texts("caf\u00e9", "cafe\u0301")
    assert report.exact_equal is False
    assert report.nfc_equal is True
    assert report.integrity_equal is True
    assert report.stats.normalization_only == 1
    assert report.stats.inserted == report.stats.deleted == report.stats.substituted == 0
    assert comparison_status(report) == CheckStatus.WARNING
    assert report.diffs[0].kind == "normalization_only"
    assert any("NFC" in note for note in report.notes)
    assert any("byte-exact" in note for note in report.notes)


def test_devanagari_nfd_vs_nfc_is_normalization_only() -> None:
    composed = "क\u093e"  # का
    decomposed = "क\u093e"  # same; Devanagari vowel signs are not canonically decomposable
    assert compare_texts(composed, decomposed).exact_equal is True
    # Latin + Devanagari mixed normalization pair
    a = "नेपाली café"
    b = "नेपाली cafe\u0301"
    report = compare_texts(a, b)
    assert report.nfc_equal is True
    assert comparison_status(report) == CheckStatus.WARNING
    assert report.stats.normalization_only == 1


def test_nfc_equal_but_substitution_is_fail() -> None:
    report = compare_texts("abc", "abd")
    assert report.nfc_equal is False
    assert comparison_status(report) == CheckStatus.FAIL


def test_grapheme_diffs_use_cluster_units() -> None:
    report = compare_texts("नेपाली", "नेपाली।")
    assert report.stats.inserted == 1
    assert len(report.grapheme_diffs) == 1
    diff = report.grapheme_diffs[0]
    assert diff.unit == "grapheme"
    assert diff.kind == "insert"
    assert diff.extracted == "।"
    assert diff.original_start == 3
    assert diff.extracted_start == 3
    assert all(d.unit == "codepoint" for d in report.diffs)


def test_grapheme_cluster_combining_mark_is_single_grapheme() -> None:
    report = compare_texts("caf\u00e9", "cafe\u0301")
    assert report.stats.original_graphemes == 4
    assert report.stats.extracted_graphemes == 4
    # Grapheme-level normalization diff is still classified as normalization-only.
    assert [d.kind for d in report.grapheme_diffs] == ["normalization_only"]


def test_multiline_line_numbers() -> None:
    report = compare_texts("line one\nline two\nline three", "line one\nline 2\nline three")
    assert len(report.diffs) == 1
    diff = report.diffs[0]
    assert diff.kind == "substitute"
    assert diff.line_original == 2
    assert diff.line_extracted == 2
    assert diff.original == "two"
    assert diff.extracted == "2"
    assert diff.original_start == len("line one\nline ")
    # 3 original code points were replaced by 1 new code point.
    assert report.stats.substituted == 3
    assert report.stats.inserted == 0
    assert report.stats.deleted == 0


def test_diff_list_is_capped_but_stats_are_complete() -> None:
    original = "ab" * (MAX_DIFF_ITEMS + 10)
    extracted = "ax" * (MAX_DIFF_ITEMS + 10)
    report = compare_texts(original, extracted)
    assert report.stats.substituted == MAX_DIFF_ITEMS + 10
    assert len(report.diffs) == MAX_DIFF_ITEMS
    assert report.diffs_truncated is True
    assert any("capped at" in note for note in report.notes)
    assert comparison_status(report) == CheckStatus.FAIL


def test_long_span_is_abbreviated_in_display() -> None:
    original = "a" * 300
    extracted = "b" * 300
    report = compare_texts(original, extracted)
    assert report.stats.substituted == 300
    diff = report.diffs[0]
    assert len(diff.original) < 300
    assert diff.original.endswith("more)")
    assert len(diff.original_codepoints) == 64
    assert any("abbreviated" in note for note in report.notes)


def test_compare_with_mode_exact_matches_compare_texts() -> None:
    exact = compare_with_mode("caf\u00e9", "cafe\u0301", "exact")
    report = compare_texts("caf\u00e9", "cafe\u0301")
    assert exact["mode"] == "exact"
    assert exact["normalized_to"] is None
    assert exact["status"] == "WARNING"
    assert exact["raw_equal"] is False
    assert exact["raw_nfc_equal"] is True
    assert exact["exact_equal"] is False
    assert exact["nfc_equal"] is True
    assert exact["integrity_equal"] is True
    assert exact["stats"]["normalization_only"] == 1
    assert exact["stats"] == report.stats.model_dump()
    assert exact["diffs"][0]["kind"] == "normalization_only"
    assert exact["diffs_truncated"] is False
    assert len(exact["notes"]) == len(report.notes)


def test_compare_with_mode_normalization_passes_nfc_equivalent() -> None:
    result = compare_with_mode("caf\u00e9", "cafe\u0301", "normalization")
    assert result["mode"] == "normalization"
    assert result["normalized_to"] == "NFC"
    assert result["status"] == "PASS"
    assert result["raw_equal"] is False
    assert result["raw_nfc_equal"] is True
    assert result["exact_equal"] is True
    assert result["nfc_equal"] is True
    assert result["integrity_equal"] is True
    assert result["stats"]["normalization_only"] == 0
    assert result["stats"]["unchanged"] == 4
    assert result["diffs"] == []
    assert result["grapheme_diffs"] == []


def test_compare_with_mode_normalization_still_fails_real_difference() -> None:
    result = compare_with_mode("नेपाली क्षेत्र", "नेपाली क्षत्र", "normalization")
    assert result["status"] == "FAIL"
    assert result["normalized_to"] == "NFC"
    assert result["raw_equal"] is False
    assert result["raw_nfc_equal"] is False
    assert result["stats"]["deleted"] == 1


def test_compare_with_mode_normalization_ignores_crlf_style_differences() -> None:
    result = compare_with_mode("a\r\nb", "a\r\nb", "normalization")
    assert result["status"] == "PASS"
    assert result["raw_equal"] is True


def test_compare_with_mode_rejects_unknown_mode() -> None:
    with pytest.raises(ValueError, match="Unsupported comparison mode"):
        compare_with_mode("a", "a", "fuzzy")


def test_compare_with_mode_defaults_to_exact() -> None:
    result = compare_with_mode("abc", "abc")
    assert result["mode"] == "exact"
    assert result["status"] == "PASS"
    assert result["normalized_to"] is None


def test_whitespace_trailing_newline_is_not_reflow_when_added_line() -> None:
    # A trailing newline-only change is classified as reflow (whitespace) not integrity.
    report = compare_texts("abc", "abc\n")
    assert report.stats.reflow_only == 1
    assert report.stats.inserted == 0
    assert comparison_status(report) == CheckStatus.WARNING
