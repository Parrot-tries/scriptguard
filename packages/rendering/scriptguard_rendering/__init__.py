"""Page rasterization, layout geometry checks, and reference-image comparison."""

from .render import (
    compare_images,
    render_pdf_pages,
    validate_reference_image,
)

__all__ = ["compare_images", "render_pdf_pages", "validate_reference_image"]
