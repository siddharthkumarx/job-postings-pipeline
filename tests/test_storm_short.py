"""Ten days of the storm in the normal tests: the real steps of the workflows, with every
trouble that ever put a wrong number on the page (docs/reviews/jobs-storm-1223.md)."""

from __future__ import annotations

from pathlib import Path

from tests.storm import machine
from tests.storm.judge import Judge, report


def test_ten_days_with_every_trouble_that_was_ever_published_wrong(tmp_path: Path) -> None:
    machine.short(machine.ROOT, tmp_path / "storm", quiet=True)
    j = Judge(tmp_path / "storm")
    got = report(j, tmp_path / "storm" / "last.duckdb", show=20)
    assert got["wrong_numbers"] == 0 and got["wrong_rows"] == 0 and got["history_wrong"] == 0
    assert got["compared"] > 100_000 and got["history_checked"] >= 400
    assert got["silent"] == [] and got["held_without_need"] == []
    # GitHub never started on one day and started another day's run after midnight: nobody
    # can read those days again. No other day is missing.
    assert got["days_lost"] == ["2026-12-31", "2027-01-02"]
    assert got["days_published"] == 8
