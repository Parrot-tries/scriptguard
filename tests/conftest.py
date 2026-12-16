from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Callable

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "fixtures"
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def fixture_bytes(rel: str) -> bytes:
    return (FIXTURES / rel).read_bytes()


def fixture_text(rel: str) -> str:
    return fixture_bytes(rel).decode("utf-8")


@pytest.fixture(scope="session")
def root() -> Path:
    return ROOT


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    return FIXTURES


@pytest.fixture(scope="session")
def manifest() -> dict[str, Any]:
    return json.loads((FIXTURES / "expected" / "manifest.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="session")
def clean_text(manifest: dict[str, Any]) -> str:
    return manifest["clean_primary_text"]


@pytest.fixture(scope="session")
def altered_text(manifest: dict[str, Any]) -> str:
    return manifest["altered_primary_text"]


@pytest.fixture
def read_fixture() -> Callable[[str], bytes]:
    return fixture_bytes
