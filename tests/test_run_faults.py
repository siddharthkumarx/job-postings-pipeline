"""Runs in which something around the data fails: no exchange rates, a history that cannot be
stored, a death while the outputs are made. The day is kept, what is public is whole, and the
owner is told (docs/decisions.md D-024)."""

from __future__ import annotations

import json
import subprocess
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import httpx
import pytest

from jobpipe import cli, deliver, fixtures, fx, guards, pipeline, publish, state
from tests.test_guards import GOOD
from tests.test_pipeline import _paths, env  # noqa: F401 - a fixture
from tests.test_state import FakeGitHub

DAYS = fixtures.RUN_DATES


def _public(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)): p.read_bytes() for p in sorted(root.rglob("*")) if p.is_file()
    }


def _no_ecb(data_dir: Path) -> dict[str, object]:
    raise RuntimeError("ECB: HTTP 503")


def test_a_bad_week(
    tmp_path: Path,
    env: tuple[FakeGitHub, Path],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake, seeds = env
    public = tmp_path / "public"
    ecb = fx.fetch

    def run(n: int, d: date) -> pipeline.Outcome:
        gh = state.GitHubReleases(
            "o/r", "t", transport=httpx.MockTransport(fake.handler), retries=0
        )
        return pipeline.daily(d, _paths(tmp_path, seeds, n), gh)

    # Day 1: the ECB does not answer and no rate was ever stored. The run fails, but the boards
    # were read and stored first: they cannot show this day again.
    monkeypatch.setattr(fx, "fetch", _no_ecb)
    first = run(0, DAYS[0])
    assert first.status == "failed" and "no exchange rates" in first.entry["error"]
    assert _public(public).keys() == {"runs.jsonl", "status.json"} | {
        k for k in _public(public) if k.startswith("badges/")
    }

    # Day 2: published, with day 1 in its history.
    monkeypatch.setattr(fx, "fetch", ecb)
    second = run(1, DAYS[1])
    assert second.status == "published", second.entry
    assert "history rebuilt from 1 stored days: no usable snapshot" in second.entry["notes"]

    # Day 3: the ECB is away again, and GitHub refuses the history file. Published all the
    # same: with the stored rates, and the next run loads the day again.
    monkeypatch.setattr(fx, "fetch", _no_ecb)
    push = state.push_warehouse

    def refused(*a: Any) -> None:
        raise RuntimeError("upload history.tar: HTTP 422")

    monkeypatch.setattr(state, "push_warehouse", refused)
    third = run(2, DAYS[2])
    assert third.status == "published", third.entry
    assert any(
        n.startswith("fx fetch failed (ECB: HTTP 503); using the rates")
        for n in third.entry["notes"]
    )
    assert "- the history history.tar could not be stored since 2026-10-27" in pipeline.owner_notes(
        third
    )
    monkeypatch.setattr(state, "push_warehouse", push)
    monkeypatch.setattr(fx, "fetch", ecb)

    # Day 4: the run dies while it uploads. Nothing public has changed but the run log.
    before = _public(public)
    upload = state.GitHubReleases.upload

    def dies(self: state.GitHubReleases, tag: str, path: Path, *a: Any, **k: Any) -> state.Asset:
        if path.name.startswith("job_postings_"):
            raise RuntimeError("connection reset")
        return upload(self, tag, path, *a, **k)

    monkeypatch.setattr(state.GitHubReleases, "upload", dies)
    fourth = run(3, DAYS[3])
    assert (
        fourth.status == "failed" and "loaded unpublished days 2026-10-28" in fourth.entry["notes"]
    )
    monkeypatch.setattr(state.GitHubReleases, "upload", upload)
    after = _public(public)
    changed = {k for k in before | after if before.get(k) != after.get(k)}
    assert "runs.jsonl" in changed
    assert all(k in ("runs.jsonl", "status.json") or k.startswith("badges/") for k in changed)

    # The same day once more: published, and every number is that of a week without trouble.
    assert run(4, DAYS[3]).status == "published"
    st = json.loads((public / "status.json").read_text())
    assert st["last_run"] == DAYS[3].isoformat() and st["last_status"] == "published"
    clean = tmp_path / "clean"
    (clean / "unused").mkdir(parents=True)
    fixtures.write(clean / "data", clean / "seeds", dates=DAYS[:4])
    paths = pipeline.Paths(
        data_dir=clean / "data", public_dir=clean / "public", site_dir=clean / "site",
        seeds_dir=seeds, duckdb=clean / "w.duckdb",
    )  # fmt: skip
    entry = pipeline._entry(DAYS[3], "daily")
    status, staged = pipeline.build_and_gate(
        paths, DAYS[3], {"bronze_dates": []}, True, (DAYS[0], DAYS[3]), entry, None
    )
    assert status == "published" and staged is not None
    for f in sorted((staged.paths.public_dir / "summary").glob("*.csv")):
        assert (public / "summary" / f.name).read_text() == f.read_text(), f.name


def test_a_day_whose_file_went_bad_outlives_the_history_file(
    tmp_path: Path,
    env: tuple[FakeGitHub, Path],  # noqa: F811
) -> None:
    """Two faults, days apart: a daily file is cut in half, later the history file as well."""
    fake, seeds = env

    def halve(name: str) -> None:
        asset = next(a for a in fake.assets.values() if a["name"] == name)
        assert isinstance(asset["data"], bytes)
        asset["data"] = asset["data"][: len(asset["data"]) // 2]

    def run(n: int) -> pipeline.Outcome:
        gh = state.GitHubReleases(
            "o/r", "t", transport=httpx.MockTransport(fake.handler), retries=0
        )
        return pipeline.daily(DAYS[n], _paths(tmp_path, seeds, n), gh)

    assert [run(n).status for n in (0, 1)] == ["published"] * 2
    halve(f"postings_{DAYS[0]}.parquet")
    third = run(2)
    assert third.status == "published" and f"postings_{DAYS[0]}" in pipeline.owner_notes(third)
    halve(state.SNAPSHOT)
    fourth = run(3)
    assert fourth.status == "published", fourth.entry
    assert f"the history of {DAYS[1]} was used" in pipeline.owner_notes(fourth)
    assert f"loaded unpublished days {DAYS[2]}" in fourth.entry["notes"]
    con = duckdb.connect(str(_paths(tmp_path, seeds, 3).duckdb))
    days = [
        r[0] for r in con.execute("select distinct run_date from silver.stg_postings").fetchall()
    ]
    con.close()
    assert sorted(days) == DAYS[:4]


def test_a_later_failure_takes_no_published_day_back(tmp_path: Path) -> None:
    def line(d: str, status: str) -> dict[str, Any]:
        return {"run_date": d, "status": status, "started_at": f"{d}T08:00:00+00:00"}

    log = [
        line("2026-12-30", "published"),
        line("2026-12-31", "held"),
        line("2026-12-31", "failed"),
        line("2027-01-01", "published"),
        line("2027-01-01", "failed"),
    ]
    assert [r["status"] for r in publish.last_per_date(log)] == ["published", "held", "published"]
    # A second published run of a day replaces the first: its numbers are the public ones.
    log.append({**line("2027-01-01", "published"), "open_postings": 7})
    assert publish.last_per_date(log)[-1]["open_postings"] == 7


def test_a_day_published_after_new_year_reaches_the_file_of_december(tmp_path: Path) -> None:
    paths = pipeline.Paths(public_dir=tmp_path)
    publish.append_run(tmp_path / "runs.jsonl", {"run_date": "2026-12-30", "status": "published"})
    publish.append_run(tmp_path / "runs.jsonl", {"run_date": "2026-12-31", "status": "held"})
    jan, dec, nov = date(2027, 1, 1), date(2026, 12, 1), date(2026, 11, 1)
    st = {"bronze_dates": ["2026-11-30", "2026-12-30", "2026-12-31"]}
    assert pipeline._months_to_write(paths, st, jan, [], False) == [dec, jan]
    assert pipeline._months_to_write(paths, st, jan, [], True) == [nov, dec, jan]
    st = {"bronze_dates": ["2026-12-30"]}
    assert pipeline._months_to_write(paths, st, date(2027, 1, 2), [], False) == [jan]
    assert pipeline._months_to_write(paths, st, jan, [date(2026, 11, 5)], False) == [nov, jan]


def test_the_gate_knows_yesterday_without_a_snapshot(tmp_path: Path) -> None:
    """A history built again from bronze has no numbers of the last run: the run log has them,
    or a day with half of the boards would pass right after a lost snapshot."""
    paths = pipeline.Paths(public_dir=tmp_path)
    for d, boards, status in (("2026-12-29", 1500, "published"), ("2026-12-30", 700, "held")):
        publish.append_run(
            tmp_path / "runs.jsonl",
            {"run_date": d, "status": status, "boards": boards, "postings_listed": 60000},
        )
    before = pipeline.previous_stats(paths, {}, date(2026, 12, 31))
    assert before == {
        "boards_total": 1500, "postings_listed": 60000, "run_date": "2026-12-29",
    }  # fmt: skip
    today = guards.RunStats(**{**GOOD, "postings_listed": 30000})
    assert any("60000 → 30000" in r for r in guards.evaluate(today, before))


def test_a_day_without_any_run_is_told_by_the_next_one(tmp_path: Path) -> None:
    paths = pipeline.Paths(public_dir=tmp_path)
    assert pipeline.missed_days(paths, date(2027, 1, 4), []) == []  # the very first run
    for d in ("2026-12-30", "2026-12-31"):
        publish.append_run(tmp_path / "runs.jsonl", {"run_date": d, "status": "failed"})
    assert pipeline.missed_days(paths, date(2027, 1, 1), []) == []
    assert pipeline.missed_days(paths, date(2027, 1, 4), ["2026-12-31"]) == [
        "no run was logged on 2027-01-01, 2027-01-02, 2027-01-03: not in the history"
    ]
    # A run that vanished with its machine had stored its boards first.
    assert pipeline.missed_days(paths, date(2027, 1, 4), ["2027-01-02"]) == [
        "no run was logged on 2027-01-01, 2027-01-03: not in the history",
        "the run of 2027-01-02 ended without a trace, but its data is in here",
    ]


def test_a_run_reads_today_and_no_other_day(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["run", "--date", "2026-11-05"]) == 1
    assert "a run cannot read 2026-11-05" in capsys.readouterr().err


# ---- the commit of the public files ----------------------------------------------------------


def _git(*args: str, cwd: Path) -> str:
    return subprocess.run(
        ["git", *args], cwd=cwd, check=True, capture_output=True, text=True
    ).stdout


@pytest.fixture
def clone(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    """A remote with a run log, a README made from its template, and the run's checkout."""
    for k in ("AUTHOR", "COMMITTER"):
        monkeypatch.setenv(f"GIT_{k}_NAME", "t")
        monkeypatch.setenv(f"GIT_{k}_EMAIL", "t@example.invalid")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", "/dev/null")
    remote, one = tmp_path / "remote.git", tmp_path / "run"
    _git("init", "-q", "--bare", "-b", "main", str(remote), cwd=tmp_path)
    _git("clone", "-q", str(remote), str(one), cwd=tmp_path)
    for name, text in {
        "public/runs.jsonl": '{"run_date": "2026-12-30", "status": "published"}\n',
        "public/status.json": '{"last_run": "2026-12-30"}\n', "public/summary/a.csv": "n\n1\n",
        "public/summary/gone.csv": "n\n1\n", "README.md": "Old words: 1\n",
        "template": "Old words", "assets/a.svg": "1", "docs/dataset-card.md": "1",
    }.items():  # fmt: skip
        (one / name).parent.mkdir(parents=True, exist_ok=True)
        (one / name).write_text(text)
    _git("add", "-A", cwd=one)
    _git("commit", "-q", "-m", "start", cwd=one)
    _git("push", "-q", "origin", "HEAD:main", cwd=one)
    monkeypatch.chdir(one)

    def render() -> None:
        number = Path("public/summary/a.csv").read_text().split()[1]
        Path("README.md").write_text(f"{Path('template').read_text()}: {number}\n")

    monkeypatch.setattr(deliver.readme, "main", render)
    return remote, one


def _finish_run(one: Path) -> None:
    with (one / "public/runs.jsonl").open("a") as fh:
        fh.write('{"run_date": "2026-12-31", "status": "published"}\n')
    (one / "public/status.json").write_text('{"last_run": "2026-12-31"}\n')
    (one / "public/summary/a.csv").write_text("n\n2\n")
    (one / "public/summary/gone.csv").unlink()
    (one / "README.md").write_text("Old words: 2\n")


def _rival(tmp_path: Path, remote: Path, files: dict[str, str]) -> None:
    other = tmp_path / "rival"
    _git("clone", "-q", str(remote), str(other), cwd=tmp_path)
    for name, text in files.items():
        (other / name).write_text(text)
    _git("add", "-A", cwd=other)
    _git("commit", "-q", "-m", "somebody else", cwd=other)
    _git("push", "-q", "origin", "HEAD:main", cwd=other)


def _at_remote(remote: Path, name: str) -> str:
    return _git("show", f"main:{name}", cwd=remote)


def test_the_commit_goes_on_top_of_a_change_elsewhere(
    clone: tuple[Path, Path], tmp_path: Path
) -> None:
    remote, one = clone
    _finish_run(one)
    _rival(tmp_path, remote, {"template": "Same words"})
    assert deliver.deliver("published", "main", pause=0) == 0
    assert _git("log", "--format=%s", "main", cwd=remote).splitlines() == [
        "data: run 2026-12-31 (published)", "somebody else", "start",
    ]  # fmt: skip
    assert _at_remote(remote, "public/summary/a.csv") == "n\n2\n"
    assert deliver.deliver("published", "main", pause=0) == 0  # nothing left to commit


def test_a_conflict_costs_neither_the_day_nor_the_other_change(
    clone: tuple[Path, Path], tmp_path: Path
) -> None:
    remote, one = clone
    _finish_run(one)
    theirs = (
        '{"run_date": "2026-12-30", "status": "published"}\n'
        '{"run_date": "2026-12-31", "status": "failed"}\n'
    )
    _rival(tmp_path, remote, {"template": "New words", "README.md": "New words: 1\n",
                              "public/runs.jsonl": theirs})  # fmt: skip
    assert deliver.deliver("published", "main", pause=0) == 0
    assert _at_remote(remote, "README.md") == "New words: 2\n"  # their words, this run's number
    assert _at_remote(remote, "public/summary/a.csv") == "n\n2\n"
    log = _at_remote(remote, "public/runs.jsonl").splitlines()
    assert [json.loads(x)["status"] for x in log] == ["published", "failed", "published"]
    assert json.loads(_at_remote(remote, "public/status.json"))["runs_published"] == 2
    assert "gone.csv" not in _git("ls-tree", "-r", "--name-only", "main", cwd=remote)


def test_a_run_that_was_killed_is_logged_and_publishes_nothing_else(
    clone: tuple[Path, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    remote, one = clone
    monkeypatch.setenv("GITHUB_RUN_ID", "77")
    entry = pipeline._entry(date(2026, 12, 31), "daily")
    pipeline._mark_start(pipeline.Paths(), entry)
    (one / "public/summary/a.csv").write_text("half")  # killed right here
    assert cli.main(["log-cut-off"]) == 0
    assert (one / "public/summary/a.csv").read_text() == "n\n1\n"
    last = publish.read_runs(one / "public/runs.jsonl")[-1]
    assert (last["run_date"], last["status"], last["actions_run_id"]) == (
        "2026-12-31",
        "failed",
        "77",
    )
    assert last["started_at"] == entry["started_at"] and "cut off" in last["error"]
    before = (one / "public/runs.jsonl").read_text()
    assert cli.main(["log-cut-off"]) == 0  # a run that did log itself is not logged twice
    assert (one / "public/runs.jsonl").read_text() == before
    assert deliver.deliver("failed", "main", pause=0) == 0
    assert json.loads(_at_remote(remote, "public/status.json"))["runs_failed"] == 1


def test_a_push_that_never_works_turns_the_step_red(
    clone: tuple[Path, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    remote, one = clone
    _finish_run(one)
    _git("remote", "set-url", "origin", str(remote) + ".gone", cwd=one)
    assert deliver.deliver("published", "main", pause=0) == 1
    assert "::error::the public files of 2026-12-31 could not be pushed" in capsys.readouterr().out
