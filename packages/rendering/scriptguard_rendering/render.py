"""PDF rendering and visual inspection helpers."""

from __future__ import annotations

import io
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image, ImageChops, UnidentifiedImageError

from scriptguard_core.errors import ExtractionError
from scriptguard_core.models import (
    CheckStatus,
    LayoutIssue,
    RenderedPage,
    RenderingReport,
    VisualComparison,
)

MAX_REFERENCE_PIXELS = 30_000_000
PIXEL_DIFF_CUTOFF = 24
MAX_OVERLAP_ISSUES_PER_PAGE = 20
MAX_CLIP_ISSUES_PER_PAGE = 20


def validate_reference_image(data: bytes) -> tuple[int, int]:
    """Decode-check an uploaded reference image before a job is queued."""
    if not data:
        raise ValueError("Reference image is empty.")
    try:
        with Image.open(io.BytesIO(data)) as image:
            width, height = image.size
            if width <= 0 or height <= 0 or width * height > MAX_REFERENCE_PIXELS:
                raise ValueError(f"Reference image dimensions are out of range ({width}x{height}).")
            image.load()
            return width, height
    except (UnidentifiedImageError, OSError) as exc:
        raise ValueError("Reference image could not be decoded as PNG or JPEG.") from exc


def _snippet(text: str, limit: int = 72) -> str:
    compact = " ".join(text.split())
    return compact if len(compact) <= limit else compact[:limit] + "…"


def _inspect_layout(page: Any, page_number: int) -> list[LayoutIssue]:
    issues: list[LayoutIssue] = []
    rect = page.rect
    width, height = float(rect.width), float(rect.height)
    tolerance = 1.5
    blocks: list[tuple[list[float], str]] = []
    try:
        raw_blocks = page.get_text("blocks")
    except Exception:
        return issues
    for block in raw_blocks:
        if len(block) < 5:
            continue
        if len(block) >= 7 and block[6] != 0:
            continue
        text = str(block[4]).strip()
        if not text:
            continue
        bbox = [float(block[0]), float(block[1]), float(block[2]), float(block[3])]
        blocks.append((bbox, text))

    clips = 0
    for bbox, text in blocks:
        x0, y0, x1, y1 = bbox
        if x0 < -tolerance or y0 < -tolerance or x1 > width + tolerance or y1 > height + tolerance:
            if clips < MAX_CLIP_ISSUES_PER_PAGE:
                issues.append(
                    LayoutIssue(
                        page=page_number,
                        kind="clipping",
                        detail=(
                            "Text block extends beyond the page rectangle "
                            f"(block {x0:.1f},{y0:.1f}–{x1:.1f},{y1:.1f}; page {width:.1f}×{height:.1f} pt)."
                        ),
                        text=_snippet(text),
                        bbox=[round(v, 2) for v in bbox],
                    )
                )
            clips += 1

    overlaps = 0
    for i in range(len(blocks)):
        ax0, ay0, ax1, ay1 = blocks[i][0]
        area_a = max(0.0, ax1 - ax0) * max(0.0, ay1 - ay0)
        if area_a <= 0:
            continue
        for j in range(i + 1, len(blocks)):
            bx0, by0, bx1, by1 = blocks[j][0]
            area_b = max(0.0, bx1 - bx0) * max(0.0, by1 - by0)
            if area_b <= 0:
                continue
            ix = max(0.0, min(ax1, bx1) - max(ax0, bx0))
            iy = max(0.0, min(ay1, by1) - max(ay0, by0))
            if ix < 3.0 or iy < 3.0:
                continue
            intersection = ix * iy
            ratio = intersection / min(area_a, area_b)
            if ratio < 0.30:
                continue
            if overlaps < MAX_OVERLAP_ISSUES_PER_PAGE:
                issues.append(
                    LayoutIssue(
                        page=page_number,
                        kind="overlap",
                        detail=f"Two text blocks overlap by {ratio * 100:.0f}% of the smaller block area ({ix:.1f}×{iy:.1f} pt).",
                        text=_snippet(blocks[i][1]),
                        bbox=[round(v, 2) for v in blocks[i][0]],
                        related_bbox=[round(v, 2) for v in blocks[j][0]],
                    )
                )
            overlaps += 1
    return issues


def compare_images(
    page_png_bytes: bytes,
    reference_bytes: bytes,
    *,
    threshold: float = 0.02,
    diff_filename: str | None = None,
) -> tuple[VisualComparison, bytes | None]:
    """Compare a rendered page with a reference image.

    Images that differ in size are resized for a rough diff and flagged with a
    size mismatch; a resized comparison is never treated as a clean PASS.
    """
    try:
        page_img = Image.open(io.BytesIO(page_png_bytes)).convert("RGB")
        ref_img = Image.open(io.BytesIO(reference_bytes)).convert("RGB")
    except (UnidentifiedImageError, OSError) as exc:
        return (
            VisualComparison(executed=False, status=CheckStatus.NOT_TESTED, summary=f"Image comparison could not run: {type(exc).__name__}.", threshold=threshold),
            None,
        )

    width, height = page_img.size
    ref_width, ref_height = ref_img.size
    size_mismatch = (width, height) != (ref_width, ref_height)
    ref_for_diff = ref_img.resize((width, height), Image.Resampling.LANCZOS) if size_mismatch else ref_img

    diff = ImageChops.difference(page_img, ref_for_diff).convert("L")
    mask = diff.point(lambda p: 255 if p > PIXEL_DIFF_CUTOFF else 0)
    histogram = mask.histogram()
    total = width * height
    changed = total - histogram[0]
    changed_ratio = changed / total if total else 0.0
    bbox = mask.getbbox()

    diff_png: bytes | None = None
    if diff_filename:
        # White page with changed pixels in red makes drift easy to locate.
        visualization = Image.new("RGB", (width, height), (248, 248, 244))
        red = Image.new("RGB", (width, height), (200, 46, 38))
        visualization.paste(red, mask=mask)
        buf = io.BytesIO()
        visualization.save(buf, format="PNG")
        diff_png = buf.getvalue()

    over_threshold = changed_ratio > threshold
    if size_mismatch:
        status = CheckStatus.WARNING
        summary = (
            f"Reference image dimensions differ ({ref_width}×{ref_height}) from the rendered page ({width}×{height}); "
            f"reference was resized for an approximate diff, {changed_ratio * 100:.2f}% pixels changed beyond ±{PIXEL_DIFF_CUTOFF}/255."
        )
    elif over_threshold:
        status = CheckStatus.WARNING
        summary = f"{changed_ratio * 100:.2f}% of pixels changed beyond ±{PIXEL_DIFF_CUTOFF}/255 (threshold {threshold * 100:.2f}%)."
    else:
        status = CheckStatus.PASS
        summary = f"{changed_ratio * 100:.2f}% of pixels changed beyond ±{PIXEL_DIFF_CUTOFF}/255 (within threshold {threshold * 100:.2f}%)."

    comparison = VisualComparison(
        executed=True,
        status=status,
        summary=summary,
        changed_ratio=round(changed_ratio, 6),
        threshold=threshold,
        width=width,
        height=height,
        reference_width=ref_width,
        reference_height=ref_height,
        size_mismatch=size_mismatch,
        changed_bbox=list(bbox) if bbox else None,
        diff_image=diff_filename if diff_png else None,
    )
    return comparison, diff_png


def render_pdf_pages(
    pdf_bytes: bytes,
    output_dir: Path,
    *,
    dpi: int = 96,
    max_pages: int = 10,
    reference_image_bytes: bytes | None = None,
    reference_threshold: float = 0.02,
) -> tuple[RenderingReport, bytes | None]:
    """Render pages to PNG, check text-block geometry, and optionally diff page 1.

    Returns (report, diff_png_bytes_or_none). The caller persists the diff PNG.
    """
    try:
        doc = pymupdf.open(stream=pdf_bytes, filetype="pdf")
    except Exception as exc:
        raise ExtractionError(f"PDF could not be opened for rendering: {type(exc).__name__}") from exc

    report = RenderingReport(pages_available=doc.page_count, dpi=dpi)
    diff_png: bytes | None = None
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
        limit = min(doc.page_count, max_pages)
        if doc.page_count > max_pages:
            report.notes.append(f"Rendered and previewed the first {max_pages} of {doc.page_count} pages (max_preview_pages setting).")

        for index in range(doc.page_count):
            page = doc.load_page(index)
            page_number = index + 1
            if index < limit:
                try:
                    pixmap = page.get_pixmap(dpi=dpi, alpha=False)
                    filename = f"page-{page_number:03d}.png"
                    out_path = output_dir / filename
                    pixmap.save(str(out_path))
                    report.pages.append(RenderedPage(page=page_number, filename=filename, width=pixmap.width, height=pixmap.height))
                    report.rendered_pages += 1
                except Exception as exc:
                    report.notes.append(f"Page {page_number} could not be rasterized: {type(exc).__name__}.")
            report.layout_issues.extend(_inspect_layout(page, page_number))

        if reference_image_bytes is not None:
            if report.pages:
                first_path = output_dir / report.pages[0].filename
                diff_filename = f"diff-page-{report.pages[0].page:03d}.png"
                comparison, diff_png = compare_images(
                    first_path.read_bytes(),
                    reference_image_bytes,
                    threshold=reference_threshold,
                    diff_filename=diff_filename,
                )
                report.visual_comparison = comparison
            else:
                report.visual_comparison = VisualComparison(
                    executed=False,
                    status=CheckStatus.NOT_TESTED,
                    summary="No page was rendered, so the reference image could not be compared.",
                    threshold=reference_threshold,
                )
        else:
            report.visual_comparison = VisualComparison(
                executed=False,
                status=CheckStatus.NOT_TESTED,
                summary="No reference image supplied; visual regression was not tested.",
                threshold=reference_threshold,
            )

        if report.rendered_pages == 0 and doc.page_count > 0:
            report.notes.append("No page previews were produced.")
    finally:
        doc.close()
    return report, diff_png
