"""Persisted settings and environment resolution."""

from __future__ import annotations

import os
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field


class Settings(BaseModel):
    """Single-user local settings. Bounded so a bad save cannot exhaust the host."""

    model_config = ConfigDict(extra="forbid")

    max_upload_mb: int = Field(default=20, ge=1, le=100)
    render_dpi: int = Field(default=96, ge=48, le=200)
    timeout_seconds: int = Field(default=120, ge=5, le=600)
    max_preview_pages: int = Field(default=10, ge=1, le=50)
    reference_diff_threshold: float = Field(default=0.02, ge=0.0, le=1.0)


DEFAULT_SETTINGS = Settings()

# Extension -> canonical format. Content validation is applied separately.
SUPPORTED_EXTENSIONS: dict[str, str] = {
    ".txt": "txt",
    ".text": "txt",
    ".docx": "docx",
    ".html": "html",
    ".htm": "html",
    ".pdf": "pdf",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
}


def env_settings() -> Settings:
    """Read optional bounded overrides from the environment. Invalid values fall back to defaults."""
    raw = Settings().model_dump()
    mapping = {
        "SCRIPTGUARD_MAX_UPLOAD_MB": ("max_upload_mb", int),
        "SCRIPTGUARD_RENDER_DPI": ("render_dpi", int),
        "SCRIPTGUARD_TIMEOUT_SECONDS": ("timeout_seconds", int),
        "SCRIPTGUARD_MAX_PREVIEW_PAGES": ("max_preview_pages", int),
        "SCRIPTGUARD_REFERENCE_THRESHOLD": ("reference_diff_threshold", float),
    }
    for env_name, (field, caster) in mapping.items():
        value = os.environ.get(env_name)
        if value is None or value == "":
            continue
        try:
            raw[field] = caster(value)
        except ValueError:
            continue
    try:
        return Settings.model_validate(raw)
    except Exception:
        return Settings()


def default_font_dir() -> Path | None:
    """Locate bundled Noto fixtures. SCRIPTGUARD_FONT_DIR overrides discovery."""
    candidates: list[Path] = []
    env_dir = os.environ.get("SCRIPTGUARD_FONT_DIR")
    if env_dir:
        candidates.append(Path(env_dir))
    here = Path(__file__).resolve()
    # Editable/source checkout: .../projects/scriptguard/packages/core/scriptguard_core/config.py
    for parent in list(here.parents)[:7]:
        candidates.append(parent / "fixtures" / "fonts")
    candidates.append(Path.cwd() / "fixtures" / "fonts")
    for candidate in candidates:
        if (candidate / "NotoSansDevanagari-Regular.ttf").is_file():
            return candidate
    return None
