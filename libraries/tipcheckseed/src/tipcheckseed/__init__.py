"""The one-time seed builder: what the studies already found, turned into a loadable pack.

It reads the studies' own output files from a path given on the command line and **never
fetches**. Its output is the committed `seed/<version>/` pack that `tipcheckstore.loadseed`
loads through the save routine, so the store itself never sees a study file.

The parsing and the correction rules are the studies' own, reused rather than rewritten:
`factors` carries the split and bonus factors from `results-reaction-18-v4/scripts/factors.py:15`,
and `correct` applies the share count the shareholding filings report, which is how the studies'
EPS-implied valuations are put right at import.
"""

from .build import SEED_VERSION, build_seed

__all__ = ["SEED_VERSION", "build_seed"]
