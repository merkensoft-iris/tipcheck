# tipcheckseed

The one-time seed builder: what the fleet's studies already found, turned into the committed pack
the store loads.

```sh
bin/tipcheck-seed --staged <staged-tree> --recovered <recovered-tree> --out seed/2026-12-v2
```

It **reads; it never fetches.** Both trees are given on the command line, because they live wherever
the fleet keeps them. `inputs.py` lists all fourteen study files it expects, what each holds and which
study produced it; a missing one names every missing one at once rather than failing on the first.

| Module | What it is |
|---|---|
| `inputs.py` | Where each study file is, and how to read it |
| `identity.py` | The company register: symbols and ISINs merged only where a file shows them together, with dated aliases |
| `normalise.py` | The four spellings of a quarter, the two of a time, lakh against rupees, and `0.3398` against `33.98` |
| `factors.py` | The split and bonus factors carried over from `results-reaction-18-v4/scripts/factors.py:15` |
| `correct.py` | `share_count_from_shp/1`: the import correction, and what it holds back instead |
| `periods.py`, `period_lengths.csv` | `period_length_from_filing/1`: the filings whose period had to be settled, each with its evidence, and what the pack says about them |
| `measures.py` | Every number an answer can report, with its label, unit and card |
| `answers.py` | One function per study file, turning its rows into answers |
| `evidence.py` | The dated "what this has meant before" lines, each with the file and line it was read off |
| `build.py` | The build itself, and the manifest that says what it was built from |

Building twice over the same inputs gives a byte-identical `SHA256SUMS`. The manifest records the
builder's own `generator_sha256`, so a change here changes the pack: rebuild it in the same commit.

```sh
python -m pytest libraries/tipcheckseed
```

The tests build from `tests/fixtures/`, a two-company slice of the real study files (NAZARA and
PVRINOX, which between them carry a rename, a re-issued ISIN, the share-count correction and a
release both study files answer). They need no network and no large data.

## Note on coverage

1,004 companies were accepted on 14 Dec 2026 ("accept 1,004 now"). 8 companies appear only in the
not-yet-recovered dividend/NSE corporate-action list; they arrive with the first live data pull.
