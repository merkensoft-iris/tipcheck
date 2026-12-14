"""The two-company slice of the study inputs the seed tests build from."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
for package in ("tipcheckstore", "tipcheckseed"):
    sys.path.insert(0, str(ROOT / "libraries" / package / "src"))

FIXTURES = Path(__file__).resolve().parent / "fixtures"
STAGED = FIXTURES / "staged"
RECOVERED = FIXTURES / "recovered"

from tipcheckseed.build import Builder  # noqa: E402
from tipcheckseed.inputs import Inputs  # noqa: E402


@pytest.fixture(scope="session")
def fixture_pack():
    """The pack built from the fixture tree: NAZARA and PVRINOX, every input file in miniature."""
    return Builder(Inputs(STAGED, RECOVERED)).run()
