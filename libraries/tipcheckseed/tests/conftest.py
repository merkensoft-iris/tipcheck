"""The two-company slice of the study inputs the seed tests build from."""

from __future__ import annotations

import pytest

from seedtest import NO_PERIODS, RECOVERED, STAGED
from tipcheckseed.build import Builder
from tipcheckseed.inputs import Inputs


@pytest.fixture(scope="session")
def fixture_pack():
    """The pack built from the fixture tree: NAZARA and PVRINOX, every input file in miniature."""
    return Builder(Inputs(STAGED, RECOVERED), period_lengths=NO_PERIODS).run()
