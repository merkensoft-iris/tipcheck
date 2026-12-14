"""Where the seed tests' two-company slice of the study inputs lives.

Kept out of conftest.py so it cannot be confused with the store tests' conftest."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
for package in ("tipcheckstore", "tipcheckseed"):
    sys.path.insert(0, str(ROOT / "libraries" / package / "src"))

FIXTURES = Path(__file__).resolve().parent / "fixtures"
STAGED = FIXTURES / "staged"
RECOVERED = FIXTURES / "recovered"
