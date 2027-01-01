"""The results XBRL files the checks read, fetched once in a run whichever check asks first.

Results quality and the balance sheet read the same files, the company's results filings from
2017 on, so each asks here before it reads. The first ask in a run fetches the files the store lists
and the data folder lacks, through `tipcheckxbrl.fetch` and so through nsefilings: **NSE's public
archive only, never its `/api/`**, its pacing, the host's quiet hours (08:00-16:30 IST on a weekday)
and its stop at NSE's first refusal. A later ask in the same run fetches nothing: what the first
could not bring in is said, and is asked for again in the next run.
"""

from __future__ import annotations

from tipcheckxbrl import fetch as fetching

from .runner import Context

FETCH_SINCE = "2017-01-01"
"""A 2018 quarter is read against the same quarter a year before and the quarter six months before,
and a 2018 balance sheet against the one a year before: so the fetch starts a year ahead."""
ASKED = "results_xbrl"  # the key in `Context.shared`: why this run's fetch did not bring a file in


def fetch_missing(ctx: Context) -> tuple[str | None, str | None]:
    """Ask NSE for what is missing: the words for the screen, and NSE's refusal if it met one."""
    files = fetching.wanted(ctx.conn, ctx.data_dir, ctx.symbols(), since=FETCH_SINCE)
    if not files:
        return None, None
    if ctx.nse is None:
        return (f"{len(files)} filings are not on this computer and were not fetched: "
                f"{ctx.nse_missing or 'NSE is not asked from here'}."), None
    if ASKED in ctx.shared:
        return (f"{len(files)} filings are not on this computer: {ctx.shared[ASKED]}. "
                "What is already on this computer was read."), None
    ctx.shared[ASKED] = "this run asked NSE for them once already, and does not ask twice"
    ctx.say(f"Fetching {len(files)} results filings from NSE's archive, one every 1.5 s or more")
    done = [0]

    def log(line: str) -> None:
        done[0] += 0 if line.startswith("STOP") else 1
        ctx.say(f"Fetching results filings from NSE's archive: {done[0]} of {len(files)}")

    try:
        fetch = fetching.fetch(ctx.conn, ctx.data_dir, files, ctx.nse, cli=ctx.nse_cli,
                               now=ctx.now, clock=ctx.clock, log=log)
    except Exception as exc:  # the check that asked fails with it; a later one says so, and asks nothing
        ctx.shared[ASKED] = f"the fetch earlier in this run stopped with an error ({type(exc).__name__}: {exc})"
        raise
    if fetch.refused:
        ctx.nse_refused = fetch.refused  # kept even if the check that asked raises after this
        return (f"NSE refused a request, so the fetch stopped there, as it always does at the "
                f"first refusal ({fetch.refused}); {len(fetch.fetched)} of {len(files)} were fetched."), fetch.refused
    if fetch.stopped:
        ctx.shared[ASKED] = f"they were not fetched in this run: {fetch.stopped}"
        return (f"{len(files) - len(fetch.fetched)} filings were not fetched: {fetch.stopped}. "
                "What is already on this computer was read."), None
    words = [f"{len(fetch.fetched)} of {len(files)} filings fetched from NSE."]
    if fetch.absent:
        words.append(f"{len(fetch.absent)} are not in NSE's archive (404).")
    if fetch.failed:
        words.append(f"{len(fetch.failed)} could not be fetched this time; the next run asks again.")
    return " ".join(words), None
