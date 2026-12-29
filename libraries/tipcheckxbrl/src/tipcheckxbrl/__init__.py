"""tipcheckxbrl: step 5 of the recompute of the 550's releases — quality, balance sheet, shares and
valuation, read from the results XBRL files themselves.

`fetch` re-fetches the files the store lists through `nsefilings` into the data folder; `instance`
reads one file; `method` is the v4 method (`xq.py`, `bs.py`, `bsval.py`) as pure functions;
`shares` is the share count from the shareholding filing (`share_count_from_shp/1`); `prices` is
the interface the price layer fills; `run` saves one company's answers through the store's
`save.py`, labelled `recomputed`, study `recompute:v3v4`, version `recompute-v3v4/1`.
"""

from .run import ORIGIN, STUDY_ID, VERSION, recompute_company

__all__ = ["ORIGIN", "STUDY_ID", "VERSION", "recompute_company"]
