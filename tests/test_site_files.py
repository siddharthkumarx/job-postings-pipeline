"""The monthly files on the dashboard's own address (docs/decisions.md D-026)."""

from __future__ import annotations

import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any

import duckdb
import httpx
import pytest

from jobpipe import fixtures, pipeline, publish, state
from tests.test_pipeline import _paths, env  # noqa: F401 - a fixture
from tests.test_state import FakeGitHub

DAYS = fixtures.RUN_DATES[:4]  # 26 October to 2 November


def _runs(tmp_path: Path, env: tuple[FakeGitHub, Path], days: list[date]) -> pipeline.Paths:  # noqa: F811
    fake, seeds = env
    for n, day in enumerate(days):
        gh = state.GitHubReleases(
            "o/r", "t", transport=httpx.MockTransport(fake.handler), retries=0
        )
        paths = _paths(tmp_path, seeds, n)
        assert pipeline.daily(day, paths, gh).status == "published"
    return paths


def test_a_published_run_puts_the_files_and_their_index_on_the_site(
    tmp_path: Path,
    env: tuple[FakeGitHub, Path],  # noqa: F811
) -> None:
    paths = _runs(tmp_path, env, DAYS)
    data = paths.site_dir / "data"
    index = json.loads((data / "index.json").read_text())
    status = json.loads((paths.public_dir / "status.json").read_text())
    for key in ("first_run", "last_published", "jobs_tracked", "rows_today", "companies_tracked"):
        assert index[key] == status[key], key
    assert index["last_published"] == DAYS[-1].isoformat()

    months = sorted({f"{d:%Y-%m}" for d in DAYS}, reverse=True)
    assert [f["name"] for f in index["files"]] == [f"job_postings_{m}.parquet" for m in months]
    assert {p.name for p in data.iterdir()} == {"index.json", *(f["name"] for f in index["files"])}
    for f in index["files"]:
        body = (data / f["name"]).read_bytes()
        assert (len(body), hashlib.sha256(body).hexdigest()) == (f["size"], f["sha256"])
    newest = data / index["files"][0]["name"]
    # What a reader can hold the file against: the jobs of that day, exactly; and never more open
    # jobs than the index says (a job of a board that has not answered since October is still open
    # and stands in October's file).
    listed, still_open = duckdb.sql(
        f"select count(*) filter (last_seen = date '{DAYS[-1]}'), count(*) filter (is_open) "
        f"from '{newest}'"
    ).fetchall()[0]
    assert listed == status["rows_today"]
    assert listed <= still_open <= status["jobs_tracked"]


def test_every_file_is_as_of_the_last_run_and_there_are_four_at_most(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[date] = []

    def monthly(_: Path, month: date, out: Path) -> Path:
        asked.append(month)
        out.mkdir(parents=True, exist_ok=True)
        path = out / f"job_postings_{month:%Y-%m}.parquet"
        path.write_bytes(b"x")
        return path

    monkeypatch.setattr(publish, "monthly_dataset", monthly)
    (tmp_path / "public").mkdir()
    st: dict[str, Any] = {"jobs_tracked": 1, "rows_today": 1, "companies_tracked": 1}

    def months(first: str, last: str) -> list[str]:
        asked.clear()
        text = json.dumps(st | {"first_run": first, "last_published": last})
        (tmp_path / "public" / "status.json").write_text(text)
        publish.site_files(tmp_path / "w.duckdb", tmp_path / "public", tmp_path / "site")
        return [f"{m:%Y-%m}" for m in asked]

    # 1 January: December's file is written again, so a job that closed that day says so there.
    assert months("2026-11-04", "2027-01-01") == ["2027-01", "2026-12", "2026-11"]
    assert months("2026-11-04", "2027-03-31") == ["2027-03", "2027-02", "2027-01", "2026-12"]
    left = {p.name for p in (tmp_path / "site" / "data").iterdir()}
    assert "job_postings_2026-11.parquet" not in left, "a file of the run before stays behind"


def test_the_files_are_never_worth_a_lost_day(
    tmp_path: Path,
    env: tuple[FakeGitHub, Path],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(*_: Any) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(publish, "site_files", broken)
    paths = _runs(tmp_path, env, DAYS[:1])
    assert (paths.site_dir / "index.html").is_file()
    assert not (paths.site_dir / "data").exists()
