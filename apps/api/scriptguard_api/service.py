"""Text-comparison service used by the compare endpoint."""

from __future__ import annotations

from typing import Any

from scriptguard_unicode import compare_with_mode


def run_comparison(original: str, extracted: str, mode: str = "exact") -> dict[str, Any]:
    """Compare two texts without mutating or persisting either input."""
    return compare_with_mode(original, extracted, mode)
