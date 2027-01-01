# tipcheckstore

The TipCheck results store: the database the app reads, and the only code that writes it.

```python
from tipcheckstore import connect, read
from tipcheckstore.loadseed import load_newer_seed, load_seed

conn = connect("data/tipcheck.sqlite")      # creates or migrates the file
load_seed(conn, "seed/2026-12-v2")          # first start; a second call writes nothing
load_newer_seed(conn, "seed/2026-12-v2")    # a later start: only if the pack is newer than the store's

company_id = read.find_company(conn, "PVR")[0]["company_id"]   # the old symbol still finds it
card = read.card_price_reaction(conn, company_id)
card["tally"].counts        # {'followed': 4, 'ignored': 2, 'opposed': 1, 'not judged': 1}
read.history(conn, company_id, "price_reaction")               # the History control's rows
```

| Module | What it is |
|---|---|
| `schema.sql`, `migrate.py` | The five layers, and `PRAGMA user_version` migrations. A file from a newer TipCheck is refused, not opened |
| `save.py` | The save routine and the run log: **the only writer** of `result`, `measure`, `result_input`, `result_superseded` and `check_run`. Its ten rules are in `docs/store.md` |
| `read.py` | The eight cards, `latest_run`, History, lineage, corrections and `held` (what is held, for "Pull the data"), as plain functions the screens will call |
| `quarter.py` | What a card shows for a quarter whose filing reports only a longer period, and the one switch that decides it |
| `pack.py` | The seed pack format: one CSV per table, `MANIFEST.json`, `SHA256SUMS`. Deterministic to write, checked before it is read |
| `loadseed.py` | The seed load, first or newer, which runs the pack through `save.py` as `study_import` runs |
| `evidence.py`, `evidence-dec-2026.json` | The evidence pack: the dated "what this has meant before" lines, checked against their header and loaded with their version and date |

The rules this package keeps — what a re-run does to an old answer, what a card shows, and what is
computed at read time rather than stored — are written out in `docs/store.md`. Read that before
changing anything here.

```sh
python -m pytest libraries/tipcheckstore
```

The suite runs with the network off. `test_committed_seed.py` loads the real `seed/2026-12-v2` and
checks the counts and the Phase 1 figures; it skips if the pack is not there.
