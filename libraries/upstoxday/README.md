# upstoxday

Upstox day candles in the TipCheck store, for a company or for a benchmark: the Nifty, or
one of NSE's sector indices. Each answer is kept as served, then its bars go into `price_series` and `price_bar`.

```python
from upstoxday import NIFTY_50, company_instrument, refresh

done = refresh("data/tipcheck.sqlite", "data", NIFTY_50, token)
done.what          # first_pull | topped_up | repulled | nothing_new
done.reason        # why the history was pulled again, in words; None otherwise
done.bars_added    # and first_date, last_date, bars, added_from, added_to, requests ...
```

The sidecar's two refresh routes are the only callers of `refresh` (`sidecar/README.md`). `source_locators`
says how an instrument's `source` rows are found again.

| Module | What it is |
|---|---|
| `instruments.py` | A company's current instrument key, the benchmarks' keys, which sector index a company is read against, and a key's folder name |
| `vendor.py` | One request and its answer: the fetch, the pacing, the parse, and every failure in our own words |
| `raw.py` | The answers as served, gzipped, written once |
| `refresh.py` | The top-up and re-pull rule, and the only writes |

## The rule

Upstox adjusts its whole history after a split or a bonus, so bars pulled before one and after one
do not belong in one series. A refresh works up to the **last finished session**:

| What it finds | What it does |
|---|---|
| No series yet | pulls from 1 Jan 2013: the seed's earliest dated answer is a breakout of 12 Feb 2014, and a breakout looks back 250 sessions |
| A split or bonus in `corporate_action` that went ex since the last pull | pulls the whole history again, even though the overlap may still agree. It waits for the ex-date's own session to finish, because Upstox may adjust at any time that day |
| The last finished session is already stored | nothing: no request, no row |
| Otherwise | asks from the 10th-last stored session to the last finished one, and compares those 10 |
| - the 10 agree | appends the new bars to the same series. A gap longer than the overlap is the same one request |
| - a price has moved, with or without a recorded split | pulls the whole history again |
| - a stored day is gone, or a day not stored has appeared | pulls the whole history again |
| - only a volume differs | tops up, counts it in `volume_differences` and on the `source` row, and leaves the stored bar as it is: a split moves every price, so this is one late correction |

**Ten sessions**, because they come in the same single request and still catch Upstox adjusting its
history some days after the ex-date. **The tolerance is half a paisa (0.005)**: prices move in
whole paise, so any real change is at least twice that, while the same price read back as a float or
written with more decimals is far inside it.

A re-pull writes a whole new series and sets `superseded_by` on the old one in the same
transaction. The old bars stay. It is refused, and the old series stays current, if the new history
is empty, starts later, ends earlier, has fewer sessions, or lacks a session the old one has. One
exception: a session that the overlap answer had also left out counts as withdrawn by Upstox, and
the re-pull goes through as soon as the new history is no shorter than the old.

**Today's candle.** A session counts as finished from 20:00 IST. The usual one is over by 16:00, but
the Diwali (Muhurat) session has run into the evening, and one hour serves both. Later dates are
never asked for, and are dropped if they are served anyway.

**An ISIN change is a new instrument.** Its key is new, so its series starts afresh; the old ISIN's
series is neither joined to it nor superseded by it.

## What is written

- **Raw answers:** `raw/upstox/day/<folder>/<fetched_at>.json.gz` under the data folder, one per
  request. The time is spelled `2026-12-24T210000+0530`, because Windows allows no colon in a file
  name. A file is on disk before its rows are committed and is never written over.
  `source.sha256` is of the answer itself, not of the gzip around it.
- **Keys** are stored exactly as Upstox spells them. The folder replaces `|` and spaces with `_`:
  `NSE_EQ_INE418L01047`, `NSE_INDEX_Nifty_50`. (The comment in the store's `schema.sql` spells the
  index key with an underscore; the stored key has a space.)
- **`source` rows:** one per answer, `kind = upstox_day`. `content` was read into a series (or kept
  from a pull that did not finish, which `detail` says), `unchanged` held nothing new, and `absent`,
  `refused` and `failed` say why in words. An answer that is byte for byte one already in the store
  and adds nothing writes nothing.
- **`price_series.fetched_at`** is when the refresh that last added bars started. It moves on a
  top-up, because a check's inputs digest is over it.

All rows of a refresh are one transaction, opened only after every answer is on disk. It first
checks that the series is still the one read at the start. A second refresh of the same instrument
in the same process raises `RefreshRunning`.

## The sector indices

`SECTOR_INDICES` maps the sector the store holds for a company to NSE's index of that sector, and
`company_sector` looks a company's up. The store's sectors are NSE's own industry names, and only an
index of the **whole** sector is listed: eleven of the store's 21. A company in any other, such as
Capital Goods or Power, has none rather than the nearest one, and a bank is read against Nifty Financial
Services, not Nifty Bank.

| Sector | Index, and where its key was read |
|---|---|
| Automobile and Auto Components, Fast Moving Consumer Goods, Information Technology, Metals & Mining, Realty, Financial Services | `Nifty Auto`, `Nifty FMCG`, `Nifty IT`, `Nifty Metal`, `Nifty Realty`, `Nifty Fin Service`: [Upstox's own SDK example](https://github.com/upstox/upstox-python/blob/8fe5aef48d12ec5813a69dfdc38d446bc72b483f/interactive_examples/streamlit_app.py) |
| Chemicals, Consumer Durables, Healthcare, Media Entertainment & Publication, Oil Gas & Consumable Fuels | `Nifty Chemicals`, `NIFTY CONSR DURBL`, `NIFTY HEALTHCARE`, `Nifty Media`, `NIFTY OIL AND GAS`: [a copy of Upstox's instrument list, 4 June 2026](https://github.com/bh1rg1v/algorithmic-trading/blob/b7830242421ea6eb2bb4d1bf7a40d86215342e6e/broker/upstox/instruments/index.csv), not Upstox's own page |

That the constituents of a sector index come from its own sector is in [NSE Indices' methodology,
February 2022](https://www.amfiindia.com/Themes/Theme1/downloads/circulars/SEBI/13c.%20Methodology%20Document%20-%20NSE%20Indices.pdf)
("Companies should form part of respective sector universe"). Nifty Chemicals is newer than that document,
so for it only the name says so. None of these keys has been asked for live.

## The access token

An argument of `refresh`, sent only in the `Authorization` header, with redirects not followed.
Nothing Upstox or the network layer wrote is repeated in an error or a row, since an exception can
quote a header and Upstox's error answer has a field for the refused value; only a documented
`UDAPI...` code is. An error answer's body is not kept, and an answer that carries the token is not
kept either.

## Where the request and its answer come from

Read off Upstox's documentation on 29 Dec 2026. **No live pull has succeeded, or been tried with a
real access token.** One refresh with a fake token reached Upstox during validation on 29 December
2026 and was refused. The tests never reach Upstox: they answer from made-up candles in the
documented shape.

| Fact | Page |
|---|---|
| The path, `days/1`, the candle's seven fields, history from January 2000, at most "1 decade leading up to the to_date" per request (a longer pull is split) | [Historical Candle Data V3](https://upstox.com/developer/api-documentation/v3/get-historical-candle-data/) |
| The error answer: `errors[].error_code`, `message`, `invalid_value` | [Response Structure](https://upstox.com/developer/api-documentation/response-structure/) |
| 401 and the common codes | [Error Codes](https://upstox.com/developer/api-documentation/error-codes/) |
| 429 with `UDAPI10005`, and that repeated breaches can suspend access. Requests here are at least 3 seconds apart across the whole process, and none is retried | [Rate Limits](https://upstox.com/developer/api-documentation/rate-limiting/) |
| The form of an instrument key | [Field Pattern](https://upstox.com/developer/api-documentation/appendix/field-pattern/) |
| `NSE_INDEX\|Nifty 50`, with a space | [Option Contracts](https://upstox.com/developer/api-documentation/get-option-contracts/) |
| NIFTYBEES is `INF204KB14I2` | [NSE's list of ETFs](https://nsearchives.nseindia.com/content/equities/eq_etfseclist.csv); the committed seed's `company_alias.csv` has the same |

```sh
python -m pytest libraries/upstoxday
```
