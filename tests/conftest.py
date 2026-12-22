from __future__ import annotations

import shutil
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def temp_root(tmp_path: Path) -> Path:
    """A throw-away USB-like root with the real app/ tree copied in."""
    shutil.copytree(REPO_ROOT / "app", tmp_path / "app")
    (tmp_path / "reports").mkdir()
    return tmp_path