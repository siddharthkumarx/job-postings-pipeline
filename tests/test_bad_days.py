"""The bad days that a fresh reviewer invented to get a wrong number public
(docs/reviews/jobs-storm-1223.md): what the boards do wrong all at once, what a repair by hand
can break, and what nobody was told."""

from __future__ import annotations

import json
import re
import shutil
import sys
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import httpx
import pyarrow.parquet as pq
import pytest

from jobpipe import fixtures, guards, ingest, pipeline, publish, readme, state, warehouse
from jobpipe.http import HostPolicy, PoliteClient
from jobpipe.models import BoardRun, Posting
from tests.test_bad_boards import lever_job
from tests.test_guards import GOOD
from tests.test_pipeline import _paths, env  # noqa: F401 - a fixture
from tests.test_state import FakeGitHub, store_day

RUN = date(2026, 12, 30)


# ---- one board answers badly: it fails, and nothing else --------------------------------------


def read(tmp_path: Path, answer: Any, boards: str = "lever,bad,Bad\nlever,good,Good\n") -> Any:
    """Read ``boards``; ``answer`` gives the response of a request for the board "bad"."""
    path = tmp_path / "boards.csv"
    path.write_text("provider,board,company\n" + boards)

    async def handler(req: httpx.Request) -> httpx.Response:
        if "bad" in req.url.path:
            got = answer(req)
            return got if isinstance(got, httpx.Response) else await got
        return httpx.Response(200, json=[lever_job()])

    async def nosleep(_: float) -> None:
        return None

    client = PoliteClient(
        transport=httpx.MockTransport(handler), sleep=nosleep, answer_timeout_s=0.3,
        default_policy=HostPolicy(concurrency=2, min_interval_s=0), max_retries=1,
    )  # fmt: skip
    m = ingest.run(RUN, boards_csv=path, data_dir=tmp_path, client=client)
    rows = pq.read_table(ingest.partition_path(tmp_path, "postings", RUN)).to_pylist()
    return m, rows


def redirect_loop(req: httpx.Request) -> httpx.Response:
    return httpx.Response(302, headers={"location": str(req.url)})


def broken_gzip(_: httpx.Request) -> httpx.Response:
    return httpx.Response(
        200, headers={"content-encoding": "gzip"}, stream=httpx.ByteStream(b"not gzip")
    )


def endless_json(_: httpx.Request) -> httpx.Response:
    depth = sys.getrecursionlimit() * 100
    return httpx.Response(200, content=b"[" * depth + b"]" * depth)


async def never_ends(_: httpx.Request) -> httpx.Response:
    import asyncio

    await asyncio.sleep(30)
    raise AssertionError("the client waited for an answer that drips for ever")


def another_company(req: httpx.Request) -> httpx.Response:
    return httpx.Response(302, headers={"location": str(req.url).replace("bad", "good")})


def half_of_its_list(_: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json={"jobs": [], "meta": {"total": 40}})


def renamed_fields(_: httpx.Request) -> httpx.Response:
    jobs = [lever_job(id=str(n)) for n in range(5)]
    return httpx.Response(200, json=[{**j, "text": None, "name": j["text"]} for j in jobs])


@pytest.mark.parametrize(
    "answer",
    [redirect_loop, broken_gzip, endless_json, never_ends, another_company, renamed_fields],
)
def test_a_bad_answer_fails_its_board_and_never_the_run(tmp_path: Path, answer: Any) -> None:
    m, rows = read(tmp_path, answer)
    assert m["board_status"] == {"lever:error": 1, "lever:ok": 1}
    assert [r["board"] for r in rows] == ["good"], "a list that is not whole closes roles"


def test_a_list_shorter_than_its_own_total_is_no_whole_list(tmp_path: Path) -> None:
    m, _ = read(tmp_path, half_of_its_list, "greenhouse,bad,Bad\nlever,good,Good\n")
    assert m["board_status"] == {"greenhouse:error": 1, "lever:ok": 1}


def test_a_company_that_stands_twice_in_the_list_is_read_once(tmp_path: Path) -> None:
    m, rows = read(tmp_path, renamed_fields, "lever,good,Good\nLever, good ,Good\nweb,x,X\n")
    assert m["board_status"] == {"lever:ok": 1} and len(rows) == 1


def test_a_spot_check_that_fails_costs_no_day(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def broken(*_: Any, **__: Any) -> dict[str, Any]:
        raise RuntimeError("the second source changed")

    monkeypatch.setattr(ingest, "spot_check", broken)
    m, rows = read(tmp_path, redirect_loop)
    assert len(rows) == 1 and m["spot_check"]["checked"] == 0
    assert "the second source changed" in m["spot_check"]["error"]


def test_an_ad_that_outgrows_a_field_is_cut_not_closed(tmp_path: Path) -> None:
    places = "; ".join(f"City {n}, TX" for n in range(200))

    def long(_: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200, json=[lever_job(text="Data Engineer " * 60, categories={"location": places})]
        )

    m, rows = read(tmp_path, long, "lever,bad,Bad\n")
    assert m["board_status"] == {"lever:ok": 1} and m["invalid_postings"] == 0
    assert len(rows[0]["title"]) <= 300 and rows[0]["title"].startswith("Data Engineer")
    assert len(rows[0]["location_raw"]) <= 500


# ---- a provider at fault: the history itself (D-025) ------------------------------------------

DAYS = [date(2026, 12, 26) + timedelta(days=n) for n in range(10)]
FAULT, REAL = [f"g{n:02d}" for n in range(8)], [f"g{n:02d}" for n in range(10, 14)]
TEXT = {k: k * 64 for k in "ab"}


def listed(board: str, n: int) -> int:
    """How many of its four jobs a board lists on day ``n``."""
    if board in FAULT and 2 <= n < 5:
        return 1  # eight of 60 boards at once: the provider
    if board == "g07" and n >= 5:
        return 2  # back, and really smaller
    return 1 if board in REAL and n >= 6 else 4  # four companies on one day: they may


def write(root: Path) -> None:
    fixtures.write(root / "data", root / "seeds", dates=[fixtures.RUN_DATES[0]])
    for t in ("postings", "board_runs"):  # only the exchange rates of the fixtures are used
        ingest.partition_path(root / "data", t, fixtures.RUN_DATES[0]).unlink()
    head = (root / "seeds" / "boards.csv").read_text().splitlines()[0].split(",")
    tracked = [("greenhouse", f"g{n:02d}") for n in range(60)] + [("lever", "dark")]
    tracked += [("lever", "asked"), ("lever", "calm")]
    lines = [",".join({"provider": p, "board": b, "company": f"{b} Inc"}.get(c, "") for c in head)
             for p, b in tracked]  # fmt: skip
    (root / "seeds" / "boards.csv").write_text("\n".join([",".join(head), *lines]) + "\n")
    # "asked" wrote a mail; the owner added one line (upper case, as people do)
    (root / "seeds" / "removed.csv").write_text(
        "provider,board,removed_on\nLever,Asked,2027-01-04\n"
    )
    for n, d in enumerate(DAYS):
        at = datetime.combine(d, datetime.min.time(), UTC) + timedelta(hours=8)
        posts, runs = [], []
        for p, b in tracked:
            ok = b != "dark" or n < 1
            many = listed(b, n) if ok else 0
            runs.append(BoardRun(run_date=d, provider=p, board=b, status="ok" if ok else "error",
                                 http_status=200 if ok else 401, postings=many, attempts=1,
                                 fetched_at=at, company=f"{b} Inc"))  # fmt: skip
            for k in range(many):
                pay, text = 120_000, "a"
                if (b, k) in {("g20", 0), ("g21", 0)} and n == 9:
                    pay = 200_000  # read with another rule from the same text, or really edited
                    text = "b" if b == "g21" else "a"
                posts.append(Posting(
                    run_date=d, fetched_at=at, provider=p, board=b, posting_id=f"{b}-{k}",
                    title=f"Engineer {k}", location_raw="Austin, TX", description_chars=9,
                    job_url="https://boards.greenhouse.io/x/jobs/1", description_sha256=TEXT[text],
                    published_at=datetime(2026, 12, 1, tzinfo=UTC), desc_salary_min=100_000,
                    desc_salary_max=pay, desc_salary_currency="USD", desc_salary_period="year",
                ))  # fmt: skip
        for table, data in {"postings": ingest.postings_table(posts),
                            "board_runs": ingest.board_runs_table(runs)}.items():  # fmt: skip
            ingest._atomic_write_table(data, ingest.partition_path(root / "data", table, d))


@pytest.fixture(scope="module")
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    r = tmp_path_factory.mktemp("bad_days")
    write(r)
    res = warehouse.run_dbt(["build"], data_dir=r / "data", duckdb_path=r / "w.duckdb",
                            seeds_dir=r / "seeds")  # fmt: skip
    assert res.success, res.failures
    return r


@pytest.fixture
def con(root: Path) -> Iterator[Any]:
    c = duckdb.connect(str(root / "w.duckdb"))
    yield c
    c.close()


STATUS = "select company_id, run_date, status, answer from silver.stg_board_runs order by 1, 2"


def test_lists_cut_short_all_at_once_close_nothing(con: Any) -> None:
    doubted = con.execute(
        "select board, min(run_date), max(run_date) from silver.stg_board_runs "
        "where answer = 'ok' and status <> 'ok' group by 1 order by 1"
    ).fetchall()
    assert doubted == [(b, DAYS[2], DAYS[4]) for b in FAULT]
    closed = con.execute(
        "select board, closed_on, count(*) from gold.fct_job_postings "
        "where closed_on is not null group by all order by 1"
    ).fetchall()
    # the companies that really shrank: believed on the day they did
    assert closed == [("g07", DAYS[5], 2)] + [(b, DAYS[6], 3) for b in REAL]
    assert con.execute(
        "select sum(reopened_count) from history.int_posting_lifecycle"
    ).fetchone() == (0,)  # fmt: skip


def test_day_by_day_decides_like_all_days_at_once(root: Path, tmp_path: Path, con: Any) -> None:
    db = tmp_path / "w.duckdb"
    for a, b in ((0, 1), (2, 2), (3, 3), (4, 6), (7, 9)):
        res = warehouse.run_dbt(
            ["run", "--select", "stg_board_runs"], data_dir=root / "data", duckdb_path=db,
            seeds_dir=root / "seeds",
            vars_={"run_from": str(DAYS[a]), "run_to": str(DAYS[b])},
        )  # fmt: skip
        assert res.success, res.failures
    other = duckdb.connect(str(db))
    try:
        assert other.execute(STATUS).fetchall() == con.execute(STATUS).fetchall()
    finally:
        other.close()


def test_the_owner_hears_of_doubted_and_of_dark_boards(root: Path) -> None:
    db = root / "w.duckdb"
    (told,) = guards.unread_boards(db, DAYS[3])
    assert told.startswith("8 greenhouse boards list less than half of their jobs")
    assert guards.unread_boards(db, DAYS[6]) == []
    (told,) = guards.unread_boards(db, DAYS[7])
    assert told == (
        f"board lever/dark not read since {DAYS[0]}: the roles shown for it are that old"
    )


def test_a_company_that_asked_to_leave_is_in_no_table(root: Path, con: Any) -> None:
    for table in ("silver.stg_postings", "silver.stg_board_runs", "gold.fct_job_postings",
                  "gold.dim_company"):  # fmt: skip
        n = con.execute(f"select count(*) from {table} where board = 'asked'").fetchone()
        assert n == (0,), table
    assert con.execute(
        "select count(*) from gold.fct_job_postings where board = 'calm'"
    ).fetchone() == (4,)  # fmt: skip
    names = [b.board for b in ingest.load_boards(root / "seeds" / "boards.csv")]
    assert "calm" in names and "asked" not in names, "its board is not read any more"
    # one more line in the file and the next run reads the whole history again
    assert state.rules_id(root / "seeds") != state.rules_id(Path("seeds"))


def test_a_range_that_we_read_differently_is_no_edit_by_the_company(con: Any) -> None:
    rows = {r["kind"]: r["count"] for r in publish.changes_today(con)}
    assert rows["salary_changed"] == 1, "g21 edited its ad; g20's text is the same"


def test_a_monthly_file_says_as_of_when(root: Path, tmp_path: Path) -> None:
    path = publish.monthly_dataset(root / "w.duckdb", date(2026, 12, 1), tmp_path)
    assert pq.read_metadata(path).metadata[b"as_of"] == str(DAYS[9]).encode()


# ---- one provider jumps: held, and never loaded by the back door ----------------------------


def test_one_provider_cannot_jump_behind_the_total(root: Path) -> None:
    stats = guards.collect(root / "w.duckdb", DAYS[6], str(DAYS[5]))
    assert stats.provider_listed == {"greenhouse": (238, 226), "lever": (4, 4)}

    def reasons(lever: tuple[int, int]) -> list[str]:
        today = {**GOOD, "provider_listed": {"greenhouse": (40000, 40100), "lever": lever}}
        before = {"boards_total": GOOD["boards_total"], "postings_listed": GOOD["postings_listed"]}
        return guards.evaluate(guards.RunStats(**today), before)

    assert reasons((8000, 7000)) == [] and reasons((150, 0)) == []
    (why,) = reasons((8000, 100))
    assert why.startswith(guards.JUMPED + " lever changed -98.8%")


def test_a_day_held_for_a_jump_stays_out_until_it_is_released(
    tmp_path: Path,
    env: tuple[FakeGitHub, Path],  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake, seeds = env
    d = fixtures.RUN_DATES
    evaluate = guards.evaluate

    def gate(stats: guards.RunStats, previous: dict[str, Any] | None) -> list[str]:
        jump = [f"{guards.JUMPED} lever changed -98.8%"] if stats.run_date == str(d[1]) else []
        return evaluate(stats, previous) + jump

    monkeypatch.setattr(guards, "evaluate", gate)
    gh = state.GitHubReleases("o/r", "t", transport=httpx.MockTransport(fake.handler), retries=0)
    runs = [pipeline.daily(day, _paths(tmp_path, seeds, n), gh) for n, day in enumerate(d[:3])]
    assert [r.status for r in runs] == ["published", "held", "published"]

    def days() -> list[str]:
        st = state.pull_warehouse(gh, tmp_path / "check" / "warehouse.duckdb")
        assert st is not None
        return list(st["bronze_dates"])

    assert days() == [str(d[0]), str(d[2])]
    assert any(f"the day {d[1]} stays out" in w for w in runs[2].entry["warnings"])
    # the same when the history has to be built again
    assert pipeline.rebuild(_paths(tmp_path, seeds, 7), gh).status == "published"
    assert days() == [str(d[0]), str(d[2])]
    out = pipeline.backfill(d[1], d[1], _paths(tmp_path, seeds, 8), gh, force=True)
    assert out.status == "published" and out.entry["run_date"] == str(d[2])
    assert days() == [str(x) for x in d[:3]]
    assert pipeline.held_for_a_jump(_paths(tmp_path, seeds, 9)) == set()


# ---- a repair by hand ------------------------------------------------------------------------


@pytest.fixture
def three_days(
    tmp_path: Path,
    env: tuple[FakeGitHub, Path],  # noqa: F811
) -> tuple[FakeGitHub, Path, state.GitHubReleases]:
    fake, seeds = env
    gh = state.GitHubReleases("o/r", "t", transport=httpx.MockTransport(fake.handler), retries=0)
    for n, day in enumerate(fixtures.RUN_DATES[:3]):
        assert pipeline.daily(day, _paths(tmp_path, seeds, n), gh).status == "published"
    return fake, seeds, gh


def test_a_backfill_without_a_history_does_not_turn_the_page_back(
    tmp_path: Path, three_days: tuple[FakeGitHub, Path, state.GitHubReleases]
) -> None:
    fake, seeds, gh = three_days
    d = fixtures.RUN_DATES
    rid = fake.releases["state"]["id"]
    fake.assets = {k: a for k, a in fake.assets.items() if a["rid"] != rid}
    out = pipeline.backfill(d[0], d[0], _paths(tmp_path, seeds, 7), gh)
    assert out.status == "published" and out.entry["run_date"] == str(d[2])
    st = json.loads((tmp_path / "public" / "status.json").read_text())
    assert st["last_published"] == str(d[2])


def test_a_rebuild_never_drops_a_day_that_only_the_history_has(
    tmp_path: Path, three_days: tuple[FakeGitHub, Path, state.GitHubReleases]
) -> None:
    fake, seeds, gh = three_days
    lost = fixtures.RUN_DATES[1]
    fake.assets = {k: a for k, a in fake.assets.items() if a["name"] != f"postings_{lost}.parquet"}
    out = pipeline.rebuild(_paths(tmp_path, seeds, 7), gh)
    assert out.status == "failed" and str(lost) in out.entry["error"]
    st = state.pull_warehouse(gh, tmp_path / "check" / "warehouse.duckdb")
    assert st is not None and str(lost) in st["bronze_dates"]


def test_the_better_read_of_a_day_is_kept(tmp_path: Path) -> None:
    gh = state.GitHubReleases(
        "o/r", "t", transport=httpx.MockTransport(FakeGitHub().handler), retries=0
    )
    first, second = tmp_path / "first", tmp_path / "second"
    store_day(gh, first, RUN, postings=2)
    store_day(gh, tmp_path / "elsewhere", RUN + timedelta(days=1))
    # the second start of the day: every host refuses it by now
    shutil.copytree(first, second)
    log = state.bronze_local(second, "board_runs", RUN)
    refused = [{**r, "status": "blocked", "postings": 0} for r in pq.read_table(log).to_pylist()]
    ingest._atomic_write_table(ingest.board_runs_table([BoardRun(**r) for r in refused]), log)
    none = state.bronze_local(second, "postings", RUN)
    ingest._atomic_write_table(ingest.postings_table([]), none)
    assert state.keep_better_read(gh, second, RUN) == (1, 0)
    assert state.boards_read(second, RUN) == 1
    assert pq.read_metadata(state.bronze_local(second, "postings", RUN)).num_rows == 2
    # the same number of boards or more: the newer read counts
    assert state.keep_better_read(gh, second, RUN) is None
    assert state.keep_better_read(gh, second, RUN + timedelta(days=2)) is None


# ---- the page --------------------------------------------------------------------------------


@pytest.fixture
def page(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    for name in ("templates", "public", "docs", "seeds"):
        shutil.copytree(name, tmp_path / name, ignore=shutil.ignore_patterns("*.png"))
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_a_rebuild_leaves_the_facts_about_the_last_read(page: Path) -> None:
    before = readme.render()
    runs = publish.read_runs(page / "public" / "runs.jsonl")
    last = next(r for r in reversed(runs) if r["status"] == "published" and r.get("ingest"))
    again = {k: v for k, v in last.items() if k != "ingest"} | {"kind": "rebuild", "duration_s": 9}
    publish.append_run(page / "public" / "runs.jsonl", again)
    lines = zip(before.splitlines(), readme.render().splitlines(), strict=True)
    assert [(a, b) for a, b in lines if a != b] == []


def test_a_companys_own_words_cannot_break_the_page(page: Path) -> None:
    path = page / "public" / "summary" / "sample_postings.csv"
    from jobpipe.csvio import read_csv, write_csv

    rows = read_csv(path)
    place = next(k for k in rows[0] if k.startswith("location"))
    rows[0] |= {"title": "Nurse [Nights] <!-- TBD --> {{ x }}", place: "US | Remote\nor Boston"}
    write_csv(path, rows, list(rows[0]))
    text = readme.render()
    table = [x for x in text.splitlines() if x.startswith("| ") and "](http" in x]
    assert "Nurse \\[Nights\\]" in table[0] and "<!--" not in text
    assert len({len(re.findall(r"(?<!\\)\|", x)) for x in table[: len(rows)]}) == 1
