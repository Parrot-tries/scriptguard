"""Small, side-effect free helpers shared across packages."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timezone
from pathlib import Path


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def new_id(prefix: str) -> str:
    return f"{prefix}_{secrets.token_hex(8)}"


def safe_filename(name: str, fallback: str = "document") -> str:
    """Keep a display-only base name. Never use the result as a filesystem path."""
    base = (name or "").replace("\\", "/").split("/")[-1].strip()
    cleaned = "".join(ch for ch in base if ch.isprintable() and ch not in '<>:"|?*')
    cleaned = cleaned[:180].strip(". ")
    return cleaned or fallback


def ensure_within(base: Path, candidate: Path) -> bool:
    """True when candidate resolves inside base (or equals base)."""
    try:
        base_resolved = base.resolve()
        cand_resolved = candidate.resolve()
        return cand_resolved == base_resolved or base_resolved in cand_resolved.parents
    except OSError:
        return False
