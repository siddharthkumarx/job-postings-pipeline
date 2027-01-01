"""Boards that are gone, ids given anew or used again, and what was open on a past day
(D-023): sixteen days over the turn of the year, built once with the real dbt project."""

import json
import shutil
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import duckdb
import pytest

from jobpipe import fixtures, guards, ingest, publish, warehouse
from jobpipe.models import BoardRun, Posting
from tests.storm import gates

DAYS = [date(2026, 12, 24) + timedelta(days=n) for n in range(16)]
TEXT = {c: c * 64 for c in "0123456789abcdef"}

GONE, BACK, DOWN, LEFT, IDS, CALM = "gone", "back", "down", "left", "ids", "calm"
GREENHOUSE = [GONE, BACK, LEFT, IDS, CALM, "calm2", "calm3"]
ASHBY = ["out1", "out2", "out3"]  # a provider that answers "not found" for everything


def boards(n: int) -> dict[tuple[str, str], str]:
    out = {("greenhouse", b): "ok" for b in GREENHOUSE} | {("ashby", b): "ok" for b in ASHBY}
    out["lever", DOWN] = "ok" if n < 3 else "error"
    if n >= 5:
        out["greenhouse", GONE] = "not_found"
        out["greenhouse", BACK] = "not_found" if n < 14 else "ok"
        out.update({("ashby", b): "not_found" for b in ASHBY})
    if n >= 9:
        del out["greenhouse", LEFT]
    return out


def jobs(n: int) -> list[dict[str, Any]]:
    """Every posting a board lists on day ``n`` while it answers."""

    def job(board: str, pid: str, title: str = "Data Engineer", text: str = "1", **kw: Any) -> Any:
        provider = "ashby" if board in ASHBY else "lever" if board == DOWN else "greenhouse"
        kw.setdefault("published_at", datetime(2026, 12, 1, tzinfo=UTC))
        kw.setdefault("location_raw", "Austin, TX")
        return {"provider": provider, "board": board, "posting_id": pid, "title": title,
                "description_sha256": TEXT[text], **kw}  # fmt: skip

    out = [job(b, f"{b}-1") for b in [GONE, BACK, DOWN, LEFT, CALM, "calm2", "calm3", *ASHBY]]
    # the same job under three ids in a row, once with a run between the first two
    out += [job(IDS, "chain-a", "Analyst")] if n < 4 else []
    out += [job(IDS, "chain-b", "Analyst")] if 5 <= n < 9 else []
    out += [job(IDS, "chain-c", "Analyst")] if n >= 9 else []
    # two postings that look alike, both given new ids
    out += [job(IDS, f"twin-{'old' if n < 6 else 'new'}-{k}", "Nurse", "2") for k in "xy"]
    # same title, another text: another job; the old one closes
    out += [job(IDS, "text-old", "Buyer", "3") if n < 6 else job(IDS, "text-new", "Buyer", "4")]
    # the same job again after three missed runs: closed, then new
    out += [job(IDS, "gap-old", "Welder", "5")] if n < 4 else []
    out += [job(IDS, "gap-new", "Welder", "5")] if n >= 7 else []
    # an id used again for another job, and an id whose title was edited
    late = datetime(2026, 12, 30, tzinfo=UTC)
    out += [job(IDS, "reused", "Account Executive", "6") if n < 7 else
            job(IDS, "reused", "Security Engineer", "7", published_at=late)]  # fmt: skip
    out += [job(IDS, "edited", "Software Engineer", "8") if n < 7 else
            job(IDS, "edited", "Software Engineer, Data", "9", published_at=late)]  # fmt: skip
    # the same, but the first job's publish date could not be true and was left out
    out += [job(IDS, "undated", "Account Executive", "6", published_at=None) if n < 7 else
            job(IDS, "undated", "Security Engineer", "7", published_at=late)]  # fmt: skip
    # an ad without any publish date, and only its title and text edited: one job
    out += [job(IDS, "no-date", *(("Recruiter", "8") if n < 7 else ("Data Analyst", "9")),
                published_at=None)]  # fmt: skip
    # one that opened and closed within these days, and one that states its pay and workplace
    out += [job(CALM, "short", "Welder", "c")] if 6 <= n < 12 else []
    pay = {"min": 100_000, "max": 120_000, "currency": "USD", "period": "year", "ranges": 1}
    stated = {f"api_salary_{k}": v for k, v in pay.items()} | {"workplace_type_raw": "Remote"}
    out += [job(CALM, "paid", text="b", **stated)]
    # listed, closed, listed again
    out += [job(CALM, "comes-back", "Data Analyst", "a")] if n < 4 or n >= 10 else []
    return out


def write(root: Path, days: list[date] = DAYS) -> None:
    fixtures.write(root / "data", root / "seeds", dates=[fixtures.RUN_DATES[0]])
    for t in ("postings", "board_runs"):  # only the exchange rates of the fixtures are used
        ingest.partition_path(root / "data", t, fixtures.RUN_DATES[0]).unlink()
    tracked = boards(len(DAYS) - 1)
    head = (root / "seeds" / "boards.csv").read_text().splitlines()[0]
    lines = [
        ",".join({"provider": p, "board": b, "company": f"{b.title()} Inc"}.get(c, "") for c in
                 head.split(","))
        for p, b in tracked
    ]  # fmt: skip
    (root / "seeds" / "boards.csv").write_text("\n".join([head, *lines]) + "\n")
    for d in days:
        n, at = DAYS.index(d), datetime.combine(d, datetime.min.time(), UTC) + timedelta(hours=8)
        status = boards(n)
        rows = [
            Posting(run_date=d, fetched_at=at, description_chars=9,
                    job_url="https://boards.greenhouse.io/x/jobs/1", **j)
            for j in jobs(n) if status.get((j["provider"], j["board"])) == "ok"
        ]  # fmt: skip
        runs = [
            BoardRun(run_date=d, provider=p, board=b, status=s, attempts=1, fetched_at=at,
                     company=f"{b.title()} Inc")
            for (p, b), s in status.items()
        ]  # fmt: skip
        ingest._atomic_write_table(
            ingest.postings_table(rows), ingest.partition_path(root / "data", "postings", d)
        )
        ingest._atomic_write_table(
            ingest.board_runs_table(runs), ingest.partition_path(root / "data", "board_runs", d)
        )


@pytest.fixture(scope="module")
def db(tmp_path_factory: pytest.TempPathFactory) -> Path:
    root = tmp_path_factory.mktemp("lifecycle")
    write(root)
    res = warehouse.run_dbt(["build"], data_dir=root / "data", duckdb_path=root / "w.duckdb",
                            seeds_dir=root / "seeds")  # fmt: skip
    assert res.success, res.failures
    return root / "w.duckdb"


@pytest.fixture
def con(db: Path) -> Iterator[Any]:
    c = duckdb.connect(str(db))
    yield c
    c.close()


def posting(con: Any, pid: str) -> dict[str, Any]:
    cur = con.execute("select * from gold.fct_job_postings where posting_id = ?", [pid])
    names = [c[0] for c in cur.description]
    rows = [dict(zip(names, r, strict=True)) for r in cur.fetchall()]
    assert len(rows) == 1, (pid, len(rows))
    return rows[0]


def test_a_board_that_is_gone_takes_its_roles_with_it(con: Any) -> None:
    r = posting(con, "gone-1")
    # 404 from day 5: gone on the first run seven days later, not closed, nobody saw it close
    assert (r["is_open"], r["board_gone_on"], r["closed_on"]) == (False, DAYS[12], None)
    assert r["days_open"] == 5
    f = guards.flow_asof(con, DAYS[12])
    assert (f["gone"], f["closed"]) == (2, 0), "gone and back: both boards were gone that day"


def test_a_board_that_comes_back_brings_its_roles_back(con: Any) -> None:
    r = posting(con, "back-1")
    assert (r["is_open"], r["board_gone_on"], r["first_seen"]) == (True, None, DAYS[0])
    assert guards.flow_asof(con, DAYS[14])["back"] == 1
    assert guards.flow_asof(con, DAYS[14])["new"] == 0


def test_errors_and_a_provider_outage_never_make_a_board_gone(con: Any) -> None:
    for pid in ("down-1", "out1-1", "out2-1", "out3-1"):
        r = posting(con, pid)
        assert r["is_open"] and r["board_gone_on"] is None, pid


def test_a_board_that_left_the_list_is_gone_at_once_and_keeps_its_name(con: Any) -> None:
    r = posting(con, "left-1")
    assert (r["is_open"], r["board_gone_on"]) == (False, DAYS[9])
    assert r["company_name"] == "Left Inc"
    opened = publish.open_roles(con)
    assert opened["boards"] == len(boards(15)), "a company that left the list is not counted"


def test_a_job_with_a_new_id_goes_on(con: Any) -> None:
    r = posting(con, "chain-c")
    assert (r["first_seen"], r["is_open"], r["days_open"]) == (DAYS[0], True, 16)
    twins = con.execute(
        "select posting_id, first_seen, is_open from gold.fct_job_postings where title = 'Nurse'"
    ).fetchall()
    assert sorted(twins) == [("twin-new-x", DAYS[0], True), ("twin-new-y", DAYS[0], True)]


def test_another_text_or_a_longer_gap_is_another_job(con: Any) -> None:
    assert posting(con, "text-old")["closed_on"] == DAYS[6]
    assert posting(con, "text-new")["first_seen"] == DAYS[6]
    assert posting(con, "gap-old")["closed_on"] == DAYS[4]
    assert posting(con, "gap-new")["first_seen"] == DAYS[7]


def test_an_id_used_again_is_two_jobs_and_an_edited_title_is_one(con: Any) -> None:
    rows = con.execute(
        "select title, first_seen, last_seen, closed_on from gold.fct_job_postings "
        "where posting_id = 'reused' order by first_seen"
    ).fetchall()
    assert rows == [
        ("Account Executive", DAYS[0], DAYS[6], DAYS[7]),
        ("Security Engineer", DAYS[7], DAYS[15], None),
    ]
    undated = con.execute(
        "select title, first_seen, closed_on from gold.fct_job_postings "
        "where posting_id = 'undated' order by first_seen"
    ).fetchall()
    assert undated == [
        ("Account Executive", DAYS[0], DAYS[7]),
        ("Security Engineer", DAYS[7], None),
    ]
    assert posting(con, "no-date")["first_seen"] == DAYS[0]
    r = posting(con, "edited")
    assert (r["title"], r["first_seen"]) == ("Software Engineer, Data", DAYS[0])
    assert r["version_count"] == 2


def test_every_day_adds_up_and_past_days_keep_their_numbers(con: Any) -> None:
    for d in DAYS[1:]:
        f = guards.flow_asof(con, d)
        came = f["new"] + f["first_fetch"] + f["reopened"] + f["back"]
        assert f["open_now"] == f["open_previous"] + came - f["closed"] - f["gone"], (d, f)
    # "comes-back" was closed on day 5 and is open again now: day 5 still counts the closing
    closed = con.execute(
        "select count(*) from history.int_posting_spans where close_confirmed_on = ?", [DAYS[5]]
    ).fetchone()
    assert closed[0] == guards.flow_asof(con, DAYS[5])["closed"] == 2  # and "gap-old"


def test_weekly_open_roles_are_open_roles_not_listed_ones(con: Any) -> None:
    weekly = dict(
        con.execute(
            "select week_start, sum(open_roles) from gold.mart_weekly_open_roles group by 1"
        ).fetchall()
    )
    for week, last in {date(2026, 12, 21): DAYS[3], date(2026, 12, 28): DAYS[10],
                       date(2027, 1, 4): DAYS[15]}.items():  # fmt: skip
        assert weekly[week] == guards.flow_asof(con, last)["open_now"], week


def test_every_dbt_test_sees_the_fault_it_was_made_for(db: Path, tmp_path: Path) -> None:
    """The faults of tests/storm/gates.py in a finished history: every dbt test must fail.
    A new test without a fault of its own is an error in ``gates``. Two faults can undo each
    other in the same row, so the tests that are left get a fresh history and another round."""
    manifest = json.loads((warehouse.DBT_DIR / "target" / "manifest.json").read_text())
    with duckdb.connect(str(db)) as con:
        every = gates.gates(manifest, gates.columns_of(con))
    left = {g.name.removeprefix("dbt: "): g for g in every if g.name.startswith("dbt: ")}
    assert len(left) == sum(n["resource_type"] == "test" for n in manifest["nodes"].values())
    for turn in range(3):
        root = tmp_path / str(turn)
        for name in ("data", "seeds"):
            shutil.copytree(db.parent / name, root / name)
        shutil.copy(db, root / db.name)
        last = max((root / "data" / "bronze" / "postings").rglob("*.parquet"))
        with duckdb.connect(str(root / db.name)) as con:
            for n, g in enumerate(sorted(left.values(), key=lambda g: "not_null" not in g.name)):
                for _, sql in g.sql:
                    con.execute(sql.replace("_real", f"_real{n}"))  # a view may get several
                if g.file:
                    con.execute(f"copy (select * replace ({g.file}) from '{last}') "
                                f"to '{last}.new' (format parquet)")  # fmt: skip
                    Path(f"{last}.new").replace(last)
        res = warehouse.run_dbt(["test", "--select", *left], data_dir=root / "data",
                                duckdb_path=root / db.name, seeds_dir=root / "seeds")  # fmt: skip
        for f in res.failures:
            left.pop(f.split(": ")[0].split(".")[2], None)
        if not left:
            break
    assert sorted(left) == []
