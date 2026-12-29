"""The recompute of the 550's releases: design-report.md section 2.10, step 1 only.

Results direction from `financials.csv`, no network: profit against the same quarter a year
earlier on the same basis, else the previous quarter, flat inside +/-5%. Everything this package
writes goes through `tipcheckstore.save_run`; nothing here opens a second path to `result`,
`measure`, `result_input` or `check_run`.
"""

from .answers import CHECK_ID, ORIGIN, PARAMS, STUDY_ID, VERSION
from .run import RecomputeReport, recompute_results_direction

__all__ = [
    "CHECK_ID",
    "ORIGIN",
    "PARAMS",
    "STUDY_ID",
    "VERSION",
    "RecomputeReport",
    "recompute_results_direction",
]
