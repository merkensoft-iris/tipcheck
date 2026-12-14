"""The TipCheck results store: the database the app reads, and the only code that writes it.

`connect` opens (and migrates) the one database file per installation; `save_run` is the only
writer of `result`, `measure`, `result_input`, `result_superseded` and `check_run`; the `read`
module holds the queries the screens call. `docs/store.md` states the rules all three keep.
"""

from .migrate import SCHEMA_VERSION, connect, migrate, schema_meta, set_schema_meta
from .save import Answer, Measure, RunSpec, RunOutcome, save_run

__all__ = [
    "SCHEMA_VERSION",
    "connect",
    "migrate",
    "schema_meta",
    "set_schema_meta",
    "Answer",
    "Measure",
    "RunSpec",
    "RunOutcome",
    "save_run",
]
