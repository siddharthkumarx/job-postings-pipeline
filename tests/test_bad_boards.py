"""What a job board says that cannot be true is not published (the storm of 60 days,
docs/reviews/jobs-storm-1223.md): answers that are no job board, impossible dates, pay
fields that are no pay, places read as the wrong country."""

from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx
import pyarrow.parquet as pq
import pytest

from jobpipe import ingest
from jobpipe.extract import find_salary
from jobpipe.geo import parse_location
from jobpipe.http import HostPolicy, PoliteClient
from jobpipe.providers.base import api_salary, parse_ts, possible_date

RUN = date(2026, 12, 30)


def read(tmp_path: Path, provider: str, payload: Any) -> tuple[dict[str, Any], list[Any]]:
    """One board of ``provider`` that answers ``payload`` with HTTP 200."""
    boards = tmp_path / "boards.csv"
    boards.write_text(f"provider,board,company\n{provider},acme,Acme\n")

    async def nosleep(_: float) -> None:
        return None

    client = PoliteClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=payload)),
        default_policy=HostPolicy(concurrency=2, min_interval_s=0),
        sleep=nosleep,
    )
    m = ingest.run(RUN, boards_csv=boards, data_dir=tmp_path, client=client)
    return m, pq.read_table(ingest.partition_path(tmp_path, "postings", RUN)).to_pylist()


@pytest.mark.parametrize("provider", ["greenhouse", "lever", "ashby"])
@pytest.mark.parametrize("payload", [{"error": "try later"}, "maintenance", None, {"jobs": None}])
def test_an_answer_that_is_no_board_is_a_failed_read(
    tmp_path: Path, provider: str, payload: Any
) -> None:
    m, _ = read(tmp_path, provider, payload)
    assert m["board_status"] == {f"{provider}:error": 1}, "read as empty it closes every role"


@pytest.mark.parametrize(
    ("provider", "payload"), [("greenhouse", {"jobs": []}), ("lever", []), ("ashby", {"jobs": []})]
)
def test_an_empty_board_is_still_read_ok(tmp_path: Path, provider: str, payload: Any) -> None:
    m, _ = read(tmp_path, provider, payload)
    assert m["board_status"] == {f"{provider}:ok": 1}


def lever_job(**kw: Any) -> dict[str, Any]:
    return {
        "id": "a1", "text": "Data Engineer", "hostedUrl": "https://jobs.lever.co/acme/a1",
        "categories": {"location": "Austin, TX"}, "createdAt": 1764547200000, **kw,
    }  # fmt: skip


def test_swapped_pay_is_put_right_and_no_pay_stays_empty(tmp_path: Path) -> None:
    def pay(low: Any, high: Any, cur: str = "USD") -> dict[str, Any]:
        return {"min": low, "max": high, "currency": cur, "interval": "per-year-salary"}

    jobs = [
        lever_job(id="swapped", salaryRange=pay(190000, 150000)),
        lever_job(id="zero", salaryRange=pay(0, 0)),
        lever_job(id="zero-text", salaryRange=pay(0, 0),
                  descriptionPlain="Pay: $120,000 - $140,000 a year"),
        lever_job(id="no-currency", salaryRange=pay(1, 2, "dollars")),
        lever_job(id="negative", salaryRange=pay(-5, 10)),
    ]  # fmt: skip
    m, rows = read(tmp_path, "lever", jobs)
    assert m["invalid_postings"] == 0, "bad pay never costs the posting"
    got = {r["posting_id"]: (r["api_salary_min"], r["api_salary_max"]) for r in rows}
    assert got.pop("swapped") == (150000, 190000)
    assert set(got.values()) == {(None, None)}
    text = next(r for r in rows if r["posting_id"] == "zero-text")
    assert (text["desc_salary_min"], text["desc_salary_max"]) == (120000, 140000)


def test_api_salary_needs_a_unit() -> None:
    assert api_salary(10, 20, "USD", None)["api_salary_min"] is None
    assert api_salary("90000", None, "eur", "year")["api_salary_max"] == 90000


@pytest.mark.parametrize(
    "value",
    ["0001-01-01T00:00:00+01:00", "0001-01-01T00:00:00Z", "1970-01-01T00:00:00Z", 0,
     "2031-06-01T00:00:00Z", "2027-01-02", "9999-12-31T23:59:59-05:00", 10**18, "soon", None],
)  # fmt: skip
def test_impossible_dates_are_left_out(value: Any) -> None:
    assert possible_date(parse_ts(value), RUN) is None


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("2026-12-31T09:00:00+13:00", datetime(2026, 12, 30, 20, tzinfo=UTC)),
        ("2026-12-01T10:00:00", datetime(2026, 12, 1, 10, tzinfo=UTC)),
        ("2009-12-05T00:00:00Z", datetime(2009, 12, 5, tzinfo=UTC)),
    ],
)
def test_possible_dates_stay(value: str, expected: datetime) -> None:
    assert possible_date(parse_ts(value), RUN) == expected


def test_a_future_date_does_not_reach_the_stored_day(tmp_path: Path) -> None:
    _, rows = read(tmp_path, "lever", [lever_job(createdAt=1938470400000)])
    assert [r["published_at"] for r in rows] == [None]


@pytest.mark.parametrize(
    "text",
    ["We process $10 - $20 billion in payments an hour", "a $5M - $10M company",
     "$1.5bn - $2bn under management per year", "raised $30 to $45 million this year"],
)  # fmt: skip
def test_company_money_is_not_pay(text: str) -> None:
    assert find_salary(text) is None


@pytest.mark.parametrize(
    ("place", "hint", "country", "state"),
    [
        ("Paris, TX", None, "US", "TX"),
        ("Vancouver, WA", None, "US", "WA"),
        ("Dublin, OH", None, "US", "OH"),
        ("Berlin, DE", None, "DE", None),
        ("Amsterdam, NH", None, "NL", None),
        ("Georgia", None, None, None),
        ("Remote - Georgia", None, None, None),
        ("Georgia", "US", "US", "GA"),
        ("Georgia", "Georgia", "GE", None),
        ("Tbilisi, Georgia", None, "GE", None),
        ("Savannah, Georgia", None, "US", "GA"),
        ("Germany, France, Spain", None, "DE", None),
        ("Spain / Portugal / Italy", None, "ES", None),
        ("Latin America", None, "XX", None),
        ("Remote, North America", None, "XX", None),
        ("Remote", "UK", "GB", None),
        ("Remote", "U.S.A.", "US", None),
        ("Remote", "QQ", None, None),
        ("-", None, None, None),
        # Read wrong on real boards until 2026-12-22 (docs/incidents.md)
        ("San Jose, Costa Rica", None, "CR", None),
        ("Singapore, Australia; Remote", None, "SG", None),
        ("San Jose, CA", None, "US", "CA"),
        ("Nova Lima, BRA", None, "BR", None),
        ("Jakarta, IND", None, "ID", None),
        ("Remote, KSA", None, "SA", None),
        ("Darmstadt, DE", "Germany", "DE", None),
        ("Brisbane, CA", "United States", "US", "CA"),
        ("Melbourne, FL", None, "US", "FL"),
        ("London, NYC", None, "GB", None),
        ("Los Angeles, Toronto, Singapore", None, "US", "CA"),
    ],
)
def test_places(place: str, hint: str | None, country: str | None, state: str | None) -> None:
    got = parse_location(place, hint)
    assert (got.country_code, got.state_code) == (country, state)
