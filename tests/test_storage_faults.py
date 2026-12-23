"""What the storage on GitHub does when nobody is looking (docs/decisions.md D-024): uploads
that break off, files that are half there, two reads mixed into one day, a history too big."""

from __future__ import annotations

from datetime import date
from pathlib import Path

import httpx
import pyarrow.parquet as pq
import pytest

from jobpipe import fixtures, fx, ingest, pipeline, state, warehouse
from tests.test_state import FakeGitHub, store_day

D = date(2026, 11, 4)


def _gh(fake: FakeGitHub, repo: str = "o/r") -> state.GitHubReleases:
    return state.GitHubReleases(repo, "t", transport=httpx.MockTransport(fake.handler), retries=0)


def _asset(fake: FakeGitHub, name: str) -> dict[str, object]:
    return next(a for a in fake.assets.values() if a["name"] == name)


class BreakingGitHub(FakeGitHub):
    """The first ``breaks`` uploads break off: the name is taken, the file is not there."""

    def __init__(self, breaks: int) -> None:
        super().__init__()
        self.breaks = breaks
        self.starters: set[int] = set()

    def handler(self, req: httpx.Request) -> httpx.Response:
        if req.method == "POST" and req.url.path.endswith("/assets"):
            name = req.url.params["name"]
            if any(a["name"] == name for a in self.assets.values()):
                return httpx.Response(422, json={"errors": [{"code": "already_exists"}]})
            if self.breaks:
                self.breaks -= 1
                new = super().handler(req).json()["id"]
                self.starters.add(new)
                return httpx.Response(201, json={"id": new, "size": 3, "state": "starter"})
        resp = super().handler(req)
        if req.method == "GET" and req.url.path.endswith("/assets"):
            items = [
                {**a, "state": "starter" if a["id"] in self.starters else "uploaded"}
                for a in resp.json()
            ]
            return httpx.Response(200, json=items)
        return resp


def test_an_upload_that_breaks_off_is_cleaned_up_and_made_again(tmp_path: Path) -> None:
    fake = BreakingGitHub(breaks=1)
    f = tmp_path / "a.bin"
    f.write_bytes(b"0123456789")
    assert _gh(fake).upload("state", f).size == 10
    assert [(a["name"], a["data"]) for a in fake.assets.values()] == [("a.bin", b"0123456789")]


def test_an_upload_that_never_completes_fails_and_keeps_the_old_file(tmp_path: Path) -> None:
    fake = BreakingGitHub(breaks=0)
    f = tmp_path / "a.bin"
    f.write_bytes(b"old")
    _gh(fake).upload("state", f)
    f.write_bytes(b"0123456789")
    fake.breaks = 99
    with pytest.raises(RuntimeError, match="GitHub stored 3 of 10 bytes"):
        _gh(fake).upload("state", f)
    kept = _gh(fake).find("state", "a.bin")
    assert kept is not None
    assert _gh(fake).download(kept, tmp_path / "b.bin").read_bytes() == b"old"


def test_a_file_whose_upload_never_ended_does_not_count_as_stored(tmp_path: Path) -> None:
    fake = BreakingGitHub(breaks=0)
    store_day(_gh(fake), tmp_path, D)
    fake.starters.add(int(str(_asset(fake, f"postings_{D}.parquet")["id"])))
    assert state.bronze_dates(_gh(fake), ["2026-11"]) == []


def test_the_last_copy_survives_a_death_between_delete_and_rename(tmp_path: Path) -> None:
    fake = FakeGitHub()
    f = tmp_path / "a.bin"
    f.write_bytes(b"new")
    _gh(fake).upload("state", f)
    next(iter(fake.assets.values()))["name"] = "a.bin" + state.UPLOADING  # died right here
    found = _gh(fake).find("state", "a.bin")
    assert found is not None and found.size == 3
    # The next upload breaks off as well: the only good copy is still there.
    fake.handler, whole = (
        (  # type: ignore[method-assign]
            lambda r: httpx.Response(400) if r.method == "POST" else whole(r)
        ),
        fake.handler,
    )
    with pytest.raises(RuntimeError, match="HTTP 400"):
        _gh(fake).upload("state", f)
    assert [a["name"] for a in fake.assets.values()] == ["a.bin"]


def test_a_file_github_would_refuse_is_not_sent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = FakeGitHub()
    f = tmp_path / "a.bin"
    f.write_bytes(b"0123456789")
    monkeypatch.setattr(state, "MAX_ASSET_BYTES", 10)
    with pytest.raises(RuntimeError, match="less than 2 GiB"):
        _gh(fake).upload("state", f)
    assert not fake.assets


@pytest.mark.parametrize("table", ["postings", "board_runs"])
@pytest.mark.parametrize("how", ["half", "missing", "other_day"])
def test_a_damaged_day_is_left_out_and_reported(tmp_path: Path, table: str, how: str) -> None:
    fake = FakeGitHub()
    other = date(2026, 11, 3)
    for d in (other, D):
        store_day(_gh(fake), tmp_path / "src", d)
    asset = _asset(fake, f"{table}_{D}.parquet")
    data = asset["data"]
    assert isinstance(data, bytes)
    if how == "half":
        asset["data"] = data[: len(data) // 2]
    elif how == "missing":
        fake.assets.pop(int(str(asset["id"])))
    else:
        asset["data"] = _asset(fake, f"{table}_{other}.parquet")["data"]
    problems: list[str] = []
    dest = tmp_path / "dst"
    assert not state.pull_bronze(_gh(fake), dest, D, problems)
    assert len(problems) == 1 and f"the stored day {D} is not used: {table}_{D}" in problems[0]
    assert not list(dest.rglob(f"run_date={D}/*.parquet"))  # not even the good half stays
    assert state.pull_bronze(_gh(fake), dest, other, problems) and len(problems) == 1


def test_a_day_mixed_from_two_reads_is_left_out(tmp_path: Path) -> None:
    """The second start of a day stored its postings and died before its board log."""
    fake = FakeGitHub()
    store_day(_gh(fake), tmp_path / "a", D, postings=1)
    first_log = _asset(fake, f"board_runs_{D}.parquet")["data"]
    store_day(_gh(fake), tmp_path / "b", D, postings=0)
    _asset(fake, f"board_runs_{D}.parquet")["data"] = first_log
    problems: list[str] = []
    assert not state.pull_bronze(_gh(fake), tmp_path / "dst", D, problems)
    assert "from two different reads" in problems[0]


class BusyGitHub(FakeGitHub):
    """Has every file, but answers for some with an error, or with half of the bytes."""

    busy: tuple[str, ...] = ()
    how: str = "403"

    def handler(self, req: httpx.Request) -> httpx.Response:
        name = req.url.path.rsplit("/", 1)[-1]
        asset = self.assets.get(int(name)) if name.isdigit() else None
        if req.method == "GET" and asset and str(asset["name"]).startswith(self.busy or "-"):
            if self.how == "half":
                data = asset["data"]
                assert isinstance(data, bytes)
                return httpx.Response(200, content=data[: len(data) // 2])
            return httpx.Response(int(self.how))
        return super().handler(req)


@pytest.mark.parametrize("how", ["403", "429", "503", "half"])
def test_a_day_that_cannot_be_read_now_ends_the_run_and_is_never_left_out(
    built: Path, tmp_path: Path, how: str
) -> None:
    fake = BusyGitHub()
    days = [date(2026, 11, 2), date(2026, 11, 3), D]
    for d in days:
        store_day(_gh(fake), tmp_path / "src", d)
    fake.busy, fake.how = ("postings_2026-11-03",), how
    paths, warnings = pipeline.Paths(data_dir=tmp_path / "data"), []
    later = date(2026, 11, 5)
    # No history to fall back on: no numbers today are better than numbers without a day.
    with pytest.raises(state.UnreachableError):
        pipeline.restore(_gh(fake), paths, later, warnings, [])
    assert not state.bronze_local(paths.data_dir, "postings", days[1]).exists()
    # A history made with older rules: it stays as it is until the rebuild can read every day.
    old = {"bronze_dates": [d.isoformat() for d in days], "rules": "older"}
    state.push_warehouse(_gh(fake), built, old)
    st, rebuild = pipeline.restore(_gh(fake), paths, later, warnings, [])
    assert (st["rules"], rebuild) == ("older", False)
    assert "could not be rebuilt now" in warnings[-1]
    fake.busy = ()
    st, rebuild = pipeline.restore(_gh(fake), paths, later, warnings, [])
    assert rebuild and st["bronze_dates"] == [d.isoformat() for d in days]


def test_a_day_that_was_never_stored_is_no_problem(tmp_path: Path) -> None:
    problems: list[str] = []
    assert not state.pull_bronze(_gh(FakeGitHub()), tmp_path, D, problems)
    assert problems == []


def test_the_newest_exchange_rates_that_can_be_read_are_used(tmp_path: Path) -> None:
    fake = FakeGitHub()
    gh = _gh(fake)
    for d, usd in ((date(2026, 12, 30), 1.1), (date(2027, 1, 1), 1.2), (date(2027, 1, 2), 1.3)):
        rates = [{"rate_date": d, "currency": "USD", "per_eur": usd, "usd_per_unit": 1.0,
                  "source": "ecb"}]  # fmt: skip
        fx.write(rates, tmp_path / "src")
        state.push_fx(gh, tmp_path / "src", d)
    broken = _asset(fake, "fx_2027-01-01.parquet")
    broken["data"] = b"PAR1"
    # 2 January is after the day asked for, 1 January cannot be read, so 30 December it is.
    assert state.pull_latest_fx(_gh(fake), tmp_path, date(2027, 1, 1)) == "2026-12-30"
    assert fx.latest_date(tmp_path) == "2026-12-30"
    assert state.pull_latest_fx(_gh(fake), tmp_path, date(2026, 12, 1)) is None


def test_a_stored_file_that_changed_since_the_last_good_run_is_reported(tmp_path: Path) -> None:
    fake = FakeGitHub()
    days = [date(2026, 11, 2), date(2026, 11, 3), D]
    for d in days:
        store_day(_gh(fake), tmp_path, d)
    dates = [d.isoformat() for d in days]
    st = {"bronze_dates": dates, "stored": state.stored_sizes(_gh(fake), dates)}
    today = date(2026, 11, 5)
    assert len(st["stored"]) == 6
    assert state.damaged_days(_gh(fake), st, today) == []
    fake.assets.pop(int(str(_asset(fake, "postings_2026-11-02.parquet")["id"])))
    _asset(fake, "board_runs_2026-11-03.parquet")["data"] = b"cut"
    told = state.damaged_days(_gh(fake), st, today)
    assert [t.split(":")[0] for t in told] == [
        "the stored file board_runs_2026-11-03.parquet is damaged",
        "the stored file postings_2026-11-02.parquet is missing",
    ]


# ---- the history snapshot -------------------------------------------------------------------


@pytest.fixture(scope="module")
def built(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("built")
    fixtures.write(root / "data", root / "seeds")
    res = warehouse.run_dbt(["build"], data_dir=root / "data", duckdb_path=root / "w.duckdb",
                            seeds_dir=root / "seeds")  # fmt: skip
    assert res.success, res.failures
    return root / "w.duckdb"


STATE = {"last_good_run": "2026-11-04", "bronze_dates": [d.isoformat() for d in fixtures.RUN_DATES]}


def test_the_history_comes_back_as_it_was_stored(built: Path, tmp_path: Path) -> None:
    import duckdb

    fake = FakeGitHub()
    assert state.pull_warehouse(_gh(fake), tmp_path / "none.duckdb") is None  # nothing stored yet
    state.push_warehouse(_gh(fake), built, STATE)
    assert [a["name"] for a in fake.assets.values()] == [state.SNAPSHOT]
    out = tmp_path / "w.duckdb"
    assert state.pull_warehouse(_gh(fake), out) == {**STATE, "restored": state.SNAPSHOT}
    con = duckdb.connect(str(out))
    con.execute(f"attach '{built}' as was (read_only)")
    for schema, table in state.SNAPSHOT_TABLES:
        for a, b in ((f"{schema}.{table}", f"was.{schema}.{table}"),
                     (f"was.{schema}.{table}", f"{schema}.{table}")):  # fmt: skip
            assert con.execute(f"(from {a}) except all (from {b})").fetchall() == [], a
    con.close()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["w.duckdb"]


def test_an_incomplete_history_is_not_stored(tmp_path: Path) -> None:
    import duckdb

    db = tmp_path / "w.duckdb"
    con = duckdb.connect(str(db))
    con.execute("create schema silver; create table silver.stg_postings (run_date date)")
    con.close()
    fake = FakeGitHub()
    with pytest.raises(RuntimeError, match="incomplete warehouse"):
        state.push_warehouse(_gh(fake), db, STATE)
    assert not fake.assets


@pytest.mark.parametrize("how", ["half", "empty", "no_state", "a_day_short"])
def test_a_history_that_cannot_be_used_is_reported(built: Path, tmp_path: Path, how: str) -> None:
    fake = FakeGitHub()
    st = (
        {**STATE, "bronze_dates": [*STATE["bronze_dates"], "2026-11-05"]}
        if how == "a_day_short"
        else STATE
    )
    if how == "a_day_short":  # the state promises a day that the tables do not have
        monkey = state.validate_warehouse
        state.validate_warehouse = lambda *a, **k: []
        try:
            state.push_warehouse(_gh(fake), built, st)
        finally:
            state.validate_warehouse = monkey
    else:
        state.push_warehouse(_gh(fake), built, st)
    asset = _asset(fake, state.SNAPSHOT)
    data = asset["data"]
    assert isinstance(data, bytes)
    if how == "half":
        asset["data"] = data[: len(data) // 2]
    elif how == "empty":
        asset["data"] = b""
    elif how == "no_state":
        asset["data"] = data.replace(b"state.json", b"other.json")
    problems: list[str] = []
    db = tmp_path / "w.duckdb"
    assert state.pull_warehouse(_gh(fake), db, problems) is None
    assert len(problems) == 1 and "history.tar cannot be used" in problems[0]
    assert list(tmp_path.iterdir()) == []


def test_the_history_before_the_last_one_is_the_second_copy(built: Path, tmp_path: Path) -> None:
    fake, db = FakeGitHub(), tmp_path / "w.duckdb"

    def store(run: str, keep: bool) -> None:
        state.push_warehouse(_gh(fake), built, {**STATE, "last_good_run": run}, keep)

    def names() -> list[str]:
        return sorted(str(a["name"]) for a in fake.assets.values())

    store("2026-11-02", keep=False)
    store("2026-11-03", keep=True)
    store("2026-11-04", keep=True)
    assert names() == [state.PREVIOUS, state.SNAPSHOT]
    asset = _asset(fake, state.SNAPSHOT)
    assert isinstance(asset["data"], bytes)
    asset["data"] = asset["data"][: len(asset["data"]) // 2]
    problems: list[str] = []
    st = state.pull_warehouse(_gh(fake), db, problems)
    assert st is not None and (st["last_good_run"], st["restored"]) == (
        "2026-11-03",
        state.PREVIOUS,
    )
    assert "history.tar cannot be used" in problems[0] and "of 2026-11-03 was used" in problems[1]
    # The next run stores a new history over the damaged one, not over the good copy.
    store("2026-11-05", keep=st["restored"] == state.SNAPSHOT)
    fake.assets = {k: a for k, a in fake.assets.items() if a["name"] != state.SNAPSHOT}
    st = state.pull_warehouse(_gh(fake), db, problems)
    assert st is not None and st["last_good_run"] == "2026-11-03"


def test_the_rules_id_follows_every_file_that_shapes_the_history(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    import shutil

    copy = tmp_path / "dbt"
    shutil.copytree(warehouse.DBT_DIR, copy, ignore=shutil.ignore_patterns("target", "logs"))
    monkeypatch.setattr(warehouse, "DBT_DIR", copy)
    before = state.rules_id()
    assert before == state.rules_id()
    model = copy / "models" / "marts" / "mart_salary_bands.sql"
    model.write_text(model.read_text() + "\n-- built anew in every run\n")
    assert state.rules_id() == before
    for f in ("models/staging/stg_postings.sql", "seeds/role_taxonomy.csv"):
        assert (copy / f).exists(), f
        was = state.rules_id()
        (copy / f).write_text((copy / f).read_text() + "\n")
        assert state.rules_id() != was, f


def test_ingest_files_pass_their_own_check(tmp_path: Path) -> None:
    fixtures.write(tmp_path / "data", tmp_path / "seeds")
    for d in fixtures.RUN_DATES:
        assert state.day_problem(tmp_path / "data", d) is None, d
    table = pq.read_table(
        ingest.partition_path(tmp_path / "data", "postings", D), partitioning=None
    )
    assert table.num_rows
