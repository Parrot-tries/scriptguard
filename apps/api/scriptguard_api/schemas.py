"""Request/response schemas specific to the HTTP API."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

MAX_COMPARE_CHARS = 2_000_000


class CompareRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    original: str = Field(max_length=MAX_COMPARE_CHARS, description="Original/source text.")
    extracted: str = Field(max_length=MAX_COMPARE_CHARS, description="Extracted/candidate text.")
    mode: Literal["exact", "normalization"] = Field(
        default="exact",
        description=(
            "exact compares the supplied code-point sequences and classifies normalization/whitespace-only spans; "
            "normalization applies Unicode NFC to both sides in memory before comparing (inputs are never rewritten)."
        ),
    )
