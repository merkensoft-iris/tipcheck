"""The command's exit codes and words."""

from __future__ import annotations

import pytest

from bhavtest import MON, TUE, ALPHA, FakeNse, bhav, row, zipped
from nsebhavcopy import Reply
from nsebhavcopy.__main__ import main


@pytest.fixture
def args(store, tmp_path):
    db = str(tmp_path / "tipcheck.sqlite")
    return ["--data", str(tmp_path), "--db", db, "--from", str(MON), "--to", str(TUE)]


def test_loaded_and_absent_days_are_a_success(args, capsys):
    nse = FakeNse({MON: zipped(bhav(row(MON, ALPHA, "ALPHA")))})
    assert main(args, nse.client()) == 0
    said = capsys.readouterr().out
    assert "2026-09-07  content    1 bars from 1 rows" in said
    assert "1 absent, 1 content" in said


def test_a_refusal_exits_non_zero_with_the_reason(args, capsys):
    nse = FakeNse({MON: Reply(403, "text/html", b"<h1>Access Denied</h1>")})
    assert main(args, nse.client()) == 1
    said = capsys.readouterr().err
    assert "HTTP 403" in said and "Access Denied" in said and "stopped at 2026-09-07" in said
    assert len(nse.asked) == 1


def test_a_missing_store_or_an_old_date_is_a_usage_error(args, tmp_path, capsys):
    nse = FakeNse({})
    assert main([*args, "--db", str(tmp_path / "none.sqlite")], nse.client()) == 2
    assert not (tmp_path / "none.sqlite").exists()
    assert main([*args, "--from", "2024-01-02"], nse.client()) == 2
    assert "older bhavcopy layout" in capsys.readouterr().err
    assert nse.asked == []
