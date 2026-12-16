"""Page rasterization, layout geometry, and reference-image comparison tests."""

from __future__ import annotations

import io
from pathlib import Path

import pymupdf
import pytest
from PIL import Image

from scriptguard_core.errors import ExtractionError
from scriptguard_core.models import CheckStatus
from scriptguard_rendering import compare_images, render_pdf_pages, validate_reference_image


def _png(width: int, height: int, color: tuple[int, int, int] = (255, 255, 255)) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), color).save(buffer, format="PNG")
    return buffer.getvalue()


def test_validate_reference_image_png_and_jpeg() -> None:
    assert validate_reference_image(_png(20, 10)) == (20, 10)
    buffer = io.BytesIO()
    Image.new("RGB", (32, 16), (250, 250, 250)).save(buffer, format="JPEG")
    assert validate_reference_image(buffer.getvalue()) == (32, 16)


@pytest.mark.parametrize("payload", [b"", b"not an image", b"\x89PNG\r\n\x1a\n truncated"])
def test_validate_reference_image_rejects_invalid(payload: bytes) -> None:
    with pytest.raises(ValueError):
        validate_reference_image(payload)


def test_render_clean_pdf(fixtures_dir: Path, tmp_path: Path) -> None:
    pdf_bytes = (fixtures_dir / "pdf" / "clean_noto.pdf").read_bytes()
    out = tmp_path / "pages"
    report, diff_png = render_pdf_pages(pdf_bytes, out, dpi=96, max_pages=10)
    assert report.pages_available == 1
    assert report.rendered_pages == 1
    assert report.dpi == 96
    assert diff_png is None
    # Without a reference image the visual comparison is explicitly not tested.
    assert report.visual_comparison is not None
    assert report.visual_comparison.executed is False
    assert report.visual_comparison.status == CheckStatus.NOT_TESTED
    assert report.visual_comparison.summary == "No reference image supplied; visual regression was not tested."
    assert report.visual_comparison.diff_image is None
    assert len(report.pages) == 1
    page = report.pages[0]
    assert page.page == 1
    assert page.filename == "page-001.png"
    assert (page.width, page.height) == (794, 1123)
    rendered = out / "page-001.png"
    assert rendered.is_file()
    with Image.open(rendered) as img:
        assert img.size == (794, 1123)
        assert img.format == "PNG"
    assert report.layout_issues == []


def test_render_max_pages_caps_multi_page_pdf(tmp_path: Path) -> None:
    pdf = pymupdf.open()
    for index in range(3):
        page = pdf.new_page(width=595, height=842)
        page.insert_text((72, 100), f"Page {index + 1}", fontsize=14)
    data = pdf.tobytes()
    pdf.close()
    report, diff_png = render_pdf_pages(data, tmp_path / "pages", dpi=72, max_pages=2)
    assert report.pages_available == 3
    assert report.rendered_pages == 2
    assert [p.filename for p in report.pages] == ["page-001.png", "page-002.png"]
    assert not (tmp_path / "pages" / "page-003.png").exists()
    assert any("first 2 of 3 pages" in note for note in report.notes)
    assert diff_png is None


def test_render_invalid_pdf_raises_extraction_error(tmp_path: Path) -> None:
    with pytest.raises(ExtractionError) as exc_info:
        render_pdf_pages(b"%PDF-1.7 broken", tmp_path / "pages")
    assert exc_info.value.code == "extraction_failed"


def test_reference_image_identical_passes(fixtures_dir: Path, tmp_path: Path) -> None:
    pdf_bytes = (fixtures_dir / "pdf" / "clean_noto.pdf").read_bytes()
    reference = (fixtures_dir / "reference" / "clean_page_001.png").read_bytes()
    report, diff_png = render_pdf_pages(pdf_bytes, tmp_path / "pages", dpi=96, reference_image_bytes=reference)
    comparison = report.visual_comparison
    assert comparison is not None
    assert comparison.executed is True
    assert comparison.status == CheckStatus.PASS
    assert comparison.changed_ratio == 0.0
    assert comparison.threshold == pytest.approx(0.02)
    assert comparison.width == comparison.reference_width == 794
    assert comparison.height == comparison.reference_height == 1123
    assert comparison.size_mismatch is False
    assert comparison.changed_bbox is None
    assert comparison.diff_image == "diff-page-001.png"
    assert diff_png is not None
    with Image.open(io.BytesIO(diff_png)) as img:
        assert img.size == (794, 1123)


def test_reference_image_changed_warns(fixtures_dir: Path, tmp_path: Path) -> None:
    pdf_bytes = (fixtures_dir / "pdf" / "clean_noto.pdf").read_bytes()
    reference = (fixtures_dir / "reference" / "clean_page_001_changed.png").read_bytes()
    out = tmp_path / "pages"
    report, diff_png = render_pdf_pages(pdf_bytes, out, dpi=96, reference_image_bytes=reference)
    comparison = report.visual_comparison
    assert comparison is not None
    assert comparison.executed is True
    assert comparison.status == CheckStatus.WARNING
    assert comparison.changed_ratio is not None and comparison.changed_ratio > 0.02
    assert comparison.size_mismatch is False
    assert comparison.changed_bbox is not None and len(comparison.changed_bbox) == 4
    assert "changed beyond" in comparison.summary
    assert "threshold 2.00%" in comparison.summary
    assert diff_png is not None and diff_png.startswith(b"\x89PNG")
    # diff PNG is written by the caller; render_pdf_pages returns bytes only.
    assert not (out / "diff-page-001.png").exists()


def test_reference_image_resized_warns_for_size_mismatch(fixtures_dir: Path, tmp_path: Path) -> None:
    pdf_bytes = (fixtures_dir / "pdf" / "clean_noto.pdf").read_bytes()
    reference = (fixtures_dir / "reference" / "clean_page_001_resized.png").read_bytes()
    report, diff_png = render_pdf_pages(pdf_bytes, tmp_path / "pages", dpi=96, reference_image_bytes=reference)
    comparison = report.visual_comparison
    assert comparison is not None
    assert comparison.executed is True
    assert comparison.status == CheckStatus.WARNING
    assert comparison.size_mismatch is True
    assert (comparison.reference_width, comparison.reference_height) != (comparison.width, comparison.height)
    assert "dimensions differ" in comparison.summary
    assert diff_png is not None


def test_compare_images_threshold_controls_verdict() -> None:
    page = _png(40, 30, (255, 255, 255))
    changed = Image.open(io.BytesIO(page)).convert("RGB")
    for x in range(10):
        for y in range(10):
            changed.putpixel((x, y), (0, 0, 0))
    buffer = io.BytesIO()
    changed.save(buffer, format="PNG")
    reference = buffer.getvalue()

    strict, _ = compare_images(page, reference, threshold=0.01)
    # 100 of 1200 pixels differ = 8.33%, over the 1% threshold.
    assert strict.executed is True
    assert strict.status == CheckStatus.WARNING
    assert strict.changed_ratio == pytest.approx(100 / 1200, abs=0.005)
    assert strict.changed_bbox == [0, 0, 10, 10]

    lenient, _ = compare_images(page, reference, threshold=0.5)
    assert lenient.status == CheckStatus.PASS


def test_compare_images_invalid_bytes_not_tested() -> None:
    comparison, diff_png = compare_images(b"junk", b"junk", diff_filename="diff-page-001.png")
    assert comparison.executed is False
    assert comparison.status == CheckStatus.NOT_TESTED
    assert comparison.diff_image is None
    assert diff_png is None
    assert "could not run" in comparison.summary


def test_compare_images_no_diff_filename_returns_no_png() -> None:
    page = _png(16, 16)
    comparison, diff_png = compare_images(page, page, threshold=0.02)
    assert comparison.status == CheckStatus.PASS
    assert comparison.diff_image is None
    assert diff_png is None


def test_clipping_layout_issue_detected(tmp_path: Path) -> None:
    pdf = pymupdf.open()
    page = pdf.new_page(width=300, height=400)
    page.insert_text((200, 100), "This text extends far beyond the right edge", fontsize=14)
    data = pdf.tobytes()
    pdf.close()
    report, _ = render_pdf_pages(data, tmp_path / "pages", dpi=72)
    assert any(issue.kind == "clipping" for issue in report.layout_issues)
    clipping = next(issue for issue in report.layout_issues if issue.kind == "clipping")
    assert clipping.page == 1
    assert "beyond the page rectangle" in clipping.detail
    assert len(clipping.bbox) == 4


def test_dpi_changes_rendered_dimensions(fixtures_dir: Path, tmp_path: Path) -> None:
    pdf_bytes = (fixtures_dir / "pdf" / "clean_noto.pdf").read_bytes()
    low, _ = render_pdf_pages(pdf_bytes, tmp_path / "low", dpi=48)
    high, _ = render_pdf_pages(pdf_bytes, tmp_path / "high", dpi=144)
    assert low.pages[0].width < high.pages[0].width
    assert low.pages[0].height < high.pages[0].height
    assert low.dpi == 48 and high.dpi == 144
