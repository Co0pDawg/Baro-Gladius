"""Shared fixtures: the real base sub, the committed built sub and the game's prefabs."""

from __future__ import annotations

from pathlib import Path
import sys

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools import build, check, subfile


@pytest.fixture(scope="session")
def base_xml() -> str:
    """Return the decompressed XML of the unmodified `base/Gladius 1.0.2.sub`."""
    return subfile.read_sub(build.BASE_SUB_PATH)


@pytest.fixture(scope="session")
def built_xml() -> str:
    """Return the decompressed XML of the committed `Gladius/Gladius.sub`."""
    return subfile.read_sub(build.OUTPUT_SUB_PATH)


@pytest.fixture(scope="session")
def prefabs() -> dict[str, dict[str, object]]:
    """Return the item prefabs scanned from `BAROTRAUMA_DIR` (or `PREFABS_CACHE`)."""
    return check.load_prefabs()
