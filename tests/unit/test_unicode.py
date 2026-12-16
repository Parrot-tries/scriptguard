"""Deterministic Unicode, script, and Devanagari analysis tests."""

from __future__ import annotations

from pathlib import Path

import pytest

from scriptguard_core.models import CheckStatus, Severity
from scriptguard_unicode import analyze_unicode, line_col_at, script_of_char, unicode_check_status
from scriptguard_unicode.analysis import unicode_failure_level


def _issue_codes(report) -> dict[str, tuple[Severity, int]]:
    return {issue.code: (issue.severity, issue.count) for issue in report.issues}


def test_clean_nepali_text_analysis(clean_text: str) -> None:
    report = analyze_unicode(clean_text)
    assert report.codepoint_count == len(clean_text) == 61
    assert report.grapheme_count == 41
    assert report.line_count == 2
    assert report.non_ascii_codepoints > 0
    assert report.replacement_count == 0
    assert report.bidi_control_count == 0
    assert report.invisible_format_count == 0
    assert report.normalized_nfc is True
    assert report.normalized_nfd is False
    assert report.normalization_form == "NFC"
    assert report.issues == []
    assert report.language.primary_script == "Devanagari"
    assert report.language.devanagari_present is True
    assert report.language.mixed_script is True
    scripts = {s.script: s for s in report.language.scripts}
    assert "Devanagari" in scripts and "Latin" in scripts
    assert scripts["Devanagari"].percentage > 50.0
    assert round(sum(s.percentage for s in report.language.scripts), 1) == pytest.approx(100.0, abs=0.2)

    dev = report.devanagari
    assert dev.present is True
    assert dev.consonants > 0
    assert dev.dependent_vowel_signs > 0
    assert dev.virama > 0
    assert dev.danda == 1
    assert dev.zwj == 0 and dev.zwnj == 0
    assert dev.orphan_dependent_signs == 0
    assert dev.standalone_viramas == 0
    assert dev.reordered_clusters == 0
    assert dev.conjunct_clusters >= 1
    assert len(dev.cluster_examples) > 0
    assert unicode_check_status(report) == CheckStatus.PASS
    assert unicode_failure_level(report) is None


def test_nfd_fixture_reports_normalization_warning(fixtures_dir: Path) -> None:
    text = (fixtures_dir / "text" / "nepali_nfd.txt").read_text(encoding="utf-8")
    report = analyze_unicode(text)
    assert report.normalized_nfc is False
    assert report.normalized_nfd is True
    assert report.normalization_form == "NFD"
    assert report.nfc_change_count >= 1
    assert report.nfd_change_count == 0
    issues = _issue_codes(report)
    assert issues["normalization-nfc"][0] == Severity.WARNING
    assert unicode_check_status(report) == CheckStatus.WARNING
    assert unicode_failure_level(report) == Severity.WARNING
    assert any("NFC differs" in note for note in report.notes)
    assert any("canonically decomposed" in note for note in report.notes)
    # Analysis must never mutate or normalize the input it measures.
    assert text != __import__("unicodedata").normalize("NFC", text)


def test_invisible_format_fixture_is_informational(fixtures_dir: Path) -> None:
    text = (fixtures_dir / "text" / "nepali_invisible.txt").read_text(encoding="utf-8")
    report = analyze_unicode(text)
    issues = _issue_codes(report)
    expected_codes = {
        "format-character",
        "soft-hyphen",
        "zero-width-joiner",
        "zero-width-non-joiner",
        "zero-width-space",
    }
    assert expected_codes <= set(issues)
    for code in expected_codes:
        assert issues[code][0] == Severity.INFO
    assert report.devanagari.zwj == 1
    assert report.devanagari.zwnj == 1
    # ZWJ, ZWNJ, SHY, WORD JOINER, ZWSP and NBSP are all invisible/format code points.
    assert report.invisible_format_count >= 5
    assert unicode_check_status(report) == CheckStatus.PASS
    assert unicode_failure_level(report) is None
    assert any("ZWJ/ZWNJ" in note for note in report.notes)
    # Occurrences carry 1-based line/column evidence.
    for issue in report.issues:
        assert issue.occurrences, issue.code
        assert issue.occurrences[0].line >= 1
        assert issue.occurrences[0].column >= 1
        assert issue.occurrences[0].index >= 0


def test_replacement_character_is_fail() -> None:
    report = analyze_unicode("abc\ufffddef")
    assert report.replacement_count == 1
    issues = _issue_codes(report)
    assert issues["replacement-character"] == (Severity.FAIL, 1)
    assert unicode_check_status(report) == CheckStatus.FAIL
    assert unicode_failure_level(report) == Severity.FAIL


def test_bidi_control_is_warning() -> None:
    report = analyze_unicode("\u202eabc\u202c")
    assert report.bidi_control_count == 2
    issues = _issue_codes(report)
    assert issues["bidi-control"][0] == Severity.WARNING
    assert issues["bidi-control"][1] == 2
    assert unicode_check_status(report) == CheckStatus.WARNING
    assert any("Bidirectional controls" in note for note in report.notes)


def test_orphan_devanagari_vowel_sign() -> None:
    report = analyze_unicode("\u093e")
    assert report.devanagari.orphan_dependent_signs == 1
    issues = _issue_codes(report)
    assert "orphan-devanagari-vowel-sign" in issues
    assert issues["orphan-devanagari-vowel-sign"][0] == Severity.WARNING
    assert "orphan-combining-mark" not in issues
    assert unicode_check_status(report) == CheckStatus.WARNING


def test_standalone_virama() -> None:
    report = analyze_unicode("\u0905\u094d")
    assert report.devanagari.standalone_viramas == 1
    issues = _issue_codes(report)
    assert "standalone-virama" in issues
    assert issues["standalone-virama"][0] == Severity.WARNING
    assert unicode_check_status(report) == CheckStatus.WARNING


def test_reordered_prebase_vowel_sign_sequence() -> None:
    report = analyze_unicode("\u093f\u0915")
    assert report.devanagari.orphan_dependent_signs == 1
    assert report.devanagari.reordered_clusters == 1
    issues = _issue_codes(report)
    assert "reordered-devanagari-vowel-sequence" in issues
    assert issues["reordered-devanagari-vowel-sequence"][0] == Severity.WARNING


def test_zwj_between_consonant_and_vowel_sign_is_not_orphan() -> None:
    # क + ZWJ + ् + ष ... a joined conjunct with ZWJ must not be flagged as orphan.
    report = analyze_unicode("\u0915\u094d\u200d\u0937")
    assert report.devanagari.conjunct_clusters >= 1
    assert report.devanagari.orphan_dependent_signs == 0
    assert report.devanagari.standalone_viramas == 0
    assert unicode_check_status(report) == CheckStatus.PASS


def test_latin_combining_mark_normalization_warning() -> None:
    report = analyze_unicode("a\u0301b")
    assert report.normalized_nfc is False
    assert report.normalized_nfd is True
    assert report.combining_mark_count == 1
    issues = _issue_codes(report)
    assert "normalization-nfc" in issues
    assert issues["normalization-nfc"][0] == Severity.WARNING
    assert report.language.primary_script == "Latin"
    assert report.devanagari.present is False
    assert any("No Devanagari code points" in note for note in report.notes)


def test_private_use_and_control_characters() -> None:
    report = analyze_unicode("x\ue000y\x01z\u200b")
    issues = _issue_codes(report)
    assert "private-use-character" in issues
    assert "control-character" in issues
    assert "zero-width-space" in issues
    # Private-use code points are informational; control characters are warnings.
    assert issues["private-use-character"][0] == Severity.INFO
    assert issues["control-character"][0] == Severity.WARNING
    assert issues["zero-width-space"][0] == Severity.INFO
    assert unicode_check_status(report) == CheckStatus.WARNING


def test_empty_text_analysis() -> None:
    report = analyze_unicode("")
    assert report.codepoint_count == 0
    assert report.grapheme_count == 0
    assert report.line_count == 0
    assert report.language.primary_script == "None"
    assert report.language.scripts == []
    assert report.normalized_nfc is True
    assert report.normalization_form == "NFC/NFD-stable"
    assert report.issues == []
    assert any("Text is empty" in note for note in report.notes)
    assert unicode_check_status(report) == CheckStatus.PASS


def test_occurrence_limits_and_truncation() -> None:
    text = "\ufffd" * 30
    report = analyze_unicode(text)
    issue = next(i for i in report.issues if i.code == "replacement-character")
    assert issue.count == 30
    assert len(issue.occurrences) == 20
    assert issue.truncated is True
    assert issue.recommendation
    assert issue.occurrences[0].codepoint == "U+FFFD"


def test_line_col_at() -> None:
    assert line_col_at("ab\ncd", 0) == (1, 1)
    assert line_col_at("ab\ncd", 2) == (1, 3)
    assert line_col_at("ab\ncd", 3) == (2, 1)
    assert line_col_at("ab\ncd", 4) == (2, 2)
    assert line_col_at("ab\ncd", 999) == (2, 3)
    assert line_col_at("", 5) == (1, 1)


def test_script_of_char() -> None:
    assert script_of_char("क") == "Devanagari"
    assert script_of_char("a") == "Latin"
    # Outside letters/marks the helper falls back to Unicode name prefixes;
    # script summaries only call it for L/M categories.
    assert script_of_char("1") == "Digit"
    assert script_of_char(" ") == "Common"
    assert script_of_char("।") == "Common"
    assert script_of_char("") == "Common"


def test_unicode_check_status_matrix() -> None:
    assert unicode_check_status(analyze_unicode("hello")) == CheckStatus.PASS
    assert unicode_check_status(analyze_unicode("hello\u200b")) == CheckStatus.PASS
    assert unicode_check_status(analyze_unicode("cafe\u0301")) == CheckStatus.WARNING
    assert unicode_check_status(analyze_unicode("bad\ufffd")) == CheckStatus.FAIL
