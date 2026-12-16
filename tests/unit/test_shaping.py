"""HarfBuzz shaping diagnostics with the bundled Noto fonts."""

from __future__ import annotations

from pathlib import Path

from scriptguard_unicode import analyze_shaping


def _fonts(fixtures_dir: Path) -> dict[str, Path]:
    font_dir = fixtures_dir / "fonts"
    return {
        "Devanagari": font_dir / "NotoSansDevanagari-Regular.ttf",
        "Latin": font_dir / "NotoSans-Regular.ttf",
    }


def test_empty_text() -> None:
    report = analyze_shaping("", {})
    assert report.cluster_count == 0
    assert report.shaped_cluster_count == 0
    assert report.clusters == []
    assert any("Text is empty" in note for note in report.notes)


def test_no_fonts_available_is_reported(clean_text: str) -> None:
    report = analyze_shaping(clean_text, {})
    assert report.cluster_count == 0
    assert report.glyph_count == 0
    assert report.fonts_used == {}
    assert any("No readable shaping font was found" in note for note in report.notes)


def test_missing_font_file_is_ignored(tmp_path: Path, clean_text: str) -> None:
    report = analyze_shaping(clean_text, {"Devanagari": tmp_path / "does-not-exist.ttf"})
    assert report.cluster_count == 0
    assert any("No readable shaping font was found" in note for note in report.notes)


def test_clean_nepali_text_shapes_without_missing_glyphs(fixtures_dir: Path, clean_text: str) -> None:
    report = analyze_shaping(clean_text, _fonts(fixtures_dir))
    assert report.cluster_count > 0
    assert report.cluster_count == 32  # 41 graphemes minus 9 whitespace clusters
    assert report.shaped_cluster_count > 0
    assert report.shaped_cluster_count <= report.cluster_count
    assert report.glyph_count >= report.cluster_count
    assert report.missing_glyph_count == 0
    assert report.missing_clusters == []
    assert report.clusters_truncated is False
    assert set(report.fonts_used) == {"Devanagari", "Latin"}
    assert report.clusters, "expected a populated cluster table"
    assert len(report.clusters) == report.shaped_cluster_count
    scripts = {cluster.script for cluster in report.clusters}
    assert "Devanagari" in scripts
    assert "Latin" in scripts
    for cluster in report.clusters:
        assert cluster.glyph_count == len(cluster.glyphs) > 0
        assert cluster.missing_glyphs == 0
        assert cluster.occurrences >= 1
        assert cluster.font in {"Devanagari", "Latin"}
        assert cluster.glyph_names
    assert sum(c.occurrences for c in report.clusters) == report.cluster_count

    deva = report.fonts_used["Devanagari"]
    assert deva.role == "text-shaping-font"
    assert deva.parses is True
    assert deva.embedded is None
    assert deva.family == "Noto Sans Devanagari"
    assert deva.used_codepoints > 0
    assert deva.used_missing_codepoints == []
    assert deva.unicode_cmap_count > 0
    assert "GSUB" in deva.tables

    latin = report.fonts_used["Latin"]
    assert latin.family == "Noto Sans"
    assert latin.used_codepoints > 0
    assert latin.used_missing_codepoints == []


def test_conjunct_clusters_are_shaped_independently(fixtures_dir: Path) -> None:
    report = analyze_shaping("क्षेत्र श्री ज्ञान", _fonts(fixtures_dir))
    texts = {cluster.text: cluster for cluster in report.clusters}
    # "क्षे" is a conjunct (ka + virama + ssa + vowel sign e); it must shape to
    # fewer glyphs than its 4 code points would produce one-by-one.
    conjunct = next(c for c in report.clusters if "क्ष" in c.text)
    assert conjunct.script == "Devanagari"
    assert conjunct.glyph_count <= len(conjunct.codepoints)
    assert conjunct.missing_glyphs == 0
    assert report.missing_glyph_count == 0
    # Repeated text must increment occurrence counters instead of adding rows.
    repeated = analyze_shaping("कि कि", _fonts(fixtures_dir))
    ki = next(c for c in repeated.clusters if c.text == "कि")
    assert ki.occurrences == 2
    assert repeated.cluster_count == 2
    assert repeated.shaped_cluster_count == 1


def test_missing_glyph_is_reported(fixtures_dir: Path) -> None:
    # U+1F600 is in neither Noto Sans nor Noto Sans Devanagari.
    report = analyze_shaping("ok \U0001F600", _fonts(fixtures_dir))
    assert report.cluster_count == 3
    assert report.missing_glyph_count == 1
    assert len(report.missing_clusters) == 1
    missing = report.missing_clusters[0]
    assert missing.missing_glyphs == 1
    assert "U+1F600" in missing.codepoints
    assert report.fonts_used["Latin"].used_missing_codepoints == ["U+1F600"]


def test_cluster_table_is_capped_but_totals_complete(fixtures_dir: Path) -> None:
    base = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"
    extended = "ÀÁÂÃÄÅÆÇÈÉÊËÌÍÎÏÐÑÒÓÔÕÖØÙÚÛÜÝÞßàáâãäåæçèéêëìíîï"
    chars = list(dict.fromkeys(base + extended))
    assert len(chars) >= 100
    # 100 distinct single-character grapheme clusters separated by spaces.
    text = " ".join(chars[:100])
    report = analyze_shaping(text, _fonts(fixtures_dir))
    assert report.cluster_count == 100
    assert report.shaped_cluster_count == 100
    assert report.glyph_count == 100
    assert report.missing_glyph_count == 0
    assert len(report.clusters) == 80
    assert report.clusters_truncated is True
    assert any("capped" in note for note in report.notes)
    assert sum(c.occurrences for c in report.clusters) == 80


def test_devanagari_only_font_fallback_note(fixtures_dir: Path) -> None:
    font_dir = fixtures_dir / "fonts"
    report = analyze_shaping("क ख", {"Devanagari": font_dir / "NotoSansDevanagari-Regular.ttf"})
    assert report.cluster_count == 2
    assert set(report.fonts_used) == {"Devanagari"}
    assert any("Latin shaping font not found" in note for note in report.notes)


def test_corrupt_font_file_is_skipped(tmp_path: Path, clean_text: str) -> None:
    bad = tmp_path / "bad.ttf"
    bad.write_bytes(b"not a font")
    report = analyze_shaping(clean_text, {"Devanagari": bad})
    assert report.cluster_count == 0
    assert any("No readable shaping font was found" in note for note in report.notes)


def test_whitespace_only_text_has_no_clusters(fixtures_dir: Path) -> None:
    report = analyze_shaping(" \n\t ", _fonts(fixtures_dir))
    assert report.cluster_count == 0
    assert report.glyph_count == 0
    assert report.clusters == []
