# tipcheckmarket

What the average stock and the median stock did if bought at a day's close: the market side of "against
the market". It reads a folder of NSE's whole-market daily files and NSE's list of splits and bonuses,
and keeps the closes and the answers in a file of its own, `market.sqlite`.

```sh
bin/tipcheck-market <folder> --data data             # --to YYYY-MM-DD stops at a date
```

```python
from tipcheckmarket import MarketFile

market = MarketFile.read("data")            # or a Missing, with why
market.average("2025-02-14", 21)            # an Average, or a Missing with a status and a reason
```

**It never asks NSE for anything.** The folder is already on the computer and is only read.

| Module | What it is |
|---|---|
| `rule.py` | The rule below, over plain lists: no file, no database |
| `actions.py` | The ratio in NSE's own words, and the two lists |
| `load.py` | The folder into the file, whole or not at all |
| `marketfile.py` | `market.sqlite`: what is in it, and reading one average back |

## The rule

Shares are those of series `EQ`, `BE` and `BZ` with an ordinary share's ISIN (`INE…01…`), one price per
share and day, in that order of series. Every share counts the same.

1. **NSE's listed ratio** undoes a split, a bonus or a consolidation that was still listed at its
   ex-date. Two on one day multiply. A ratio that would itself leave a move of -30% or lower, or +43% or
   higher, did not happen that day and is not used.
2. **Such a move left after that is unexplained.** The share is left out of every window that spans it,
   and counted. No ratio is ever worked out from the price.
3. **A share under 1 rupee on the buying day is left out**, and counted: one 5-paise tick is 5% there.
4. **No price on the last day** (suspended, delisted): its last price is used.
5. **A new ISIN** is followed by the list of changes, never by a similar name.

Dividends are not added, as in the Nifty 50 price index. Rights issues and demergers are not corrected: a
fall of 30% or more leaves the share out, a smaller one counts as a loss. An unlisted bonus under about
2:5 is a fall of under 30%, so it is not seen and makes the average slightly too low.

A ratio is read from NSE's text, or not at all. A bonus of preference shares or debentures (`NCRPS`,
`DEBT`) is not a bonus of shares, and a text NSE cut off before the end of its ratio is unreadable.

## What an answer holds

`average` and `median` in percent, from the close of `bought` to the close of `sold`, `window` sessions
later; `stocks` averaged; `unexplained` and `under_one_rupee` left out; and `on_last_price`, how many of
those averaged had no price on the last day. The windows are `rule.WINDOWS`: 1, 5, 10, 21, 42 and 63
sessions. One more is a number added there and the folder loaded again. Until it is, a file made before
says so for that window alone (`MarketFile.without`), and its other averages stand.

Where there is none, `Missing` says so in the store's own status words: the day is before the files held,
is not a session, or the files end before the window does.

## The folder

Files are found anywhere inside it, by name:

| File | |
|---|---|
| `cm<DDMONYYYY>bhav.csv`, `BhavCopy_NSE_CM_0_0_0_<YYYYMMDD>_F_0000.csv` | NSE's daily files, older and newer layout, zipped or not |
| `<date>.csv`, `<date>.corrected-<time>.csv` | the same as `tipcheck-bhavcopy` keeps them, so `data/raw/nse/bhavcopy` is a folder that tops the file up |
| `corporate-actions.csv` | NSE's daily lists of coming ex-dates (the `Bc` file in its PR zip), merged: `symbol`, `series`, `ex_date`, `purpose` as NSE wrote it, `last_listed`, and `listed_at_ex`, which is `yes` when NSE still listed it just before the ex-date |
| `isin-changes-derived.csv` | `first_date_new_isin`, `old_isin`, `new_isin` |

The two lists go together. A folder without them leaves those already held in place, which is what a
top-up of a few days does; the command says when the list ends before the prices do. A split after that is
left out as unexplained until a newer list is loaded.

**A hole is refused.** With one session missing, every window over it would be a day too long and nothing
would show it. NSE's file carries each share's previous close, so each new session is checked against the
one before it, and a session that does not follow on stops the load. So does a file or a row that cannot be
read. Nothing is written then. A day earlier than the first one held needs a fresh file: delete
`market.sqlite` and load the whole folder.

## Size and time

Measured on NSE's files from 1 January 2018 to 9 November 2026 (2,195 sessions, 2,963 companies, 4.05
million prices): the load takes about a minute on four processes, a load with nothing new 6 seconds, and
the file is 36.6 MB. All the averages are worked out again on any change, which is about 25 seconds of it.
The one-session window added 0.13 MB and no time that can be told from one load to the next; loading the
same folder again to bring it to a file made before takes about 20 seconds.
Reading 180 averages, a company's whole history, takes about 15 milliseconds.

It is not in the store because the store is opened at every start and this is not. It has no migrations:
a file of another version is refused, and is made again from the folder.

```sh
python -m pytest libraries/tipcheckmarket
```

The tests write a made-up market as NSE's files in both layouts. No real price is in this repository.
