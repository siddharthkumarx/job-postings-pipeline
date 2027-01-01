"""An ad that names several pay ranges says so in the row (D-034). The pay itself is read as
before: this only counts."""

from __future__ import annotations

import time
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import duckdb
import pyarrow.parquet as pq
import pytest

from jobpipe import fixtures, ingest, warehouse
from jobpipe.extract import analyse
from jobpipe.providers import get_provider
from jobpipe.providers.base import RunContext, to_postings

CTX = RunContext("acme", date(2027, 1, 2), datetime(2027, 1, 2, 8, tzinfo=UTC))

SEVERAL = [
    # by place, by level, by both, in two currencies, the total beside the base
    ("The base salary range is $255,000 to $290,000 in San Francisco. Chicago, IL: The base salary"
     " range is $230,000 to $261,000.", 2),
    ("Base Salary Range Mid-Level : $125,000 - $155,000 Senior : $155,000 - $180,000", 2),
    ("Region A: $211,200 — $264,000 USD Region B: $190,000 — $237,500 USD Region C: $179,600 —"
     " $224,500 USD", 3),
    ("Toronto: $170,000 - $231,840 CAD Salt Lake City: $142,500 - $192,200", 2),
    ("Level 1: $31-$51/hour Level 2: $37-$60/hour Level 3: $42-$71/hour", 3),
    ("Pay range: $72,000 to $80,000 base salary, with on-target earnings (OTE) of $100,000 to"
     " $115,000 including commission.", 2),
    ("In New York you will earn between $120,000 and $150,000. Elsewhere the salary is between"
     " $100,000 and $130,000.", 2),
    ("In Denver the salary is $80,000 - $110,000. Austin: $90,000 - $120,000 Bonus: 10%", 2),
]  # fmt: skip
ONE = [
    "The base salary range is $150,000 - $180,000.",
    # the same pay twice, in other words, in two units
    "Salary $150,000 - $180,000. Pay transparency: $150,000 — $180,000 USD",
    "Salary $150K - $180K. The range is $150,000 - $180,000 a year.",
    "$60.00 - $75.00 per hour ($124,800 - $156,000 annually)",
    # money that is not the pay
    "Base salary $150,000 - $180,000, plus equity worth $50,000 - $100,000 over four years",
    "Base salary $150,000 - $180,000 and $50,000 - $90,000 in equity",
    "Base salary $150,000 - $180,000 and a $10,000 - $20,000 sign-on bonus",
    "Base salary $150,000 - $180,000. You close deals of $50,000 - $250,000.",
    "Salary $150,000 - $180,000. We raised $20 - $30 million.",
    "The pay is $25 per hour.",
]


@pytest.mark.parametrize(("text", "n"), SEVERAL)
def test_different_ranges_are_counted(text: str, n: int) -> None:
    assert analyse(text).salary_ranges == n


@pytest.mark.parametrize("text", ONE)
def test_one_pay_is_one_range(text: str) -> None:
    assert analyse(text).salary_ranges == 1


def test_a_table_of_amounts_is_not_counted_to_its_end() -> None:
    """One strange ad may not hold the run (dbt takes up to 1,000) nor take its time."""
    ad = " ".join(f"Level {n}: ${100_000 + n:,} - ${150_000 + n:,}" for n in range(20_000))
    began = time.process_time()
    assert analyse(ad).salary_ranges == 50
    assert time.process_time() - began < 15


def test_without_a_pay_there_is_nothing_to_count() -> None:
    assert analyse("Competitive pay and $50,000 - $90,000 in equity").salary_ranges in (None, 1)
    assert analyse("Competitive pay").salary_ranges is None
    assert analyse(None).salary_ranges is None


def _tier(lo: Any, hi: Any, cur: str = "USD", interval: str = "1 YEAR") -> dict[str, Any]:
    part = {"compensationType": "Salary", "minValue": lo, "maxValue": hi, "currencyCode": cur,
            "interval": interval}  # fmt: skip
    return {"title": "x", "components": [{"compensationType": "EquityPercentage"}, part]}


@pytest.mark.parametrize(
    ("tiers", "n"),
    [
        ([_tier(182000, 228000), _tier(172900, 216600), _tier(163800, 205200)], 3),
        ([_tier(163800, 228000)], 1),
        ([_tier(163800, 228000), _tier(163800, 228000)], 1),
        ([_tier(320000, 345000), _tier(240000, 260000, "GBP")], 2),
        ([], 1),
        (None, 1),
        (7, 1),
        ({"components": 7}, 1),
        ([{"components": 7}], 1),
        ([_tier(100000 + n, 150000 + n) for n in range(400)], 50),
        ([None, "x", {"components": None}, {"components": ["x", None]}, _tier(None, None)], 1),
        ([_tier(163800, 228000), _tier(100, 200, "USD", "1 FORTNIGHT")], 1),
    ],
)
def test_the_boards_own_field_counts_its_tiers(tiers: Any, n: int) -> None:
    total = {"compensationType": "Salary", "minValue": 163800, "maxValue": 228000,
             "currencyCode": "USD", "interval": "1 YEAR"}  # fmt: skip
    job = {"id": "1", "title": "Engineer", "location": "New York, NY",
           "jobUrl": "https://jobs.ashbyhq.com/acme/1", "isListed": True,
           "compensation": {"summaryComponents": [total], "compensationTiers": tiers}}  # fmt: skip
    (p,), errors = to_postings(get_provider("ashby"), {"jobs": [job]}, CTX)
    assert not errors
    assert (p.api_salary_min, p.api_salary_max, p.api_salary_ranges) == (163800, 228000, n)
    assert p.desc_salary_ranges is None


def test_a_dollar_of_another_country_has_no_count() -> None:
    job = {"id": 1, "title": "Engineer", "location": {"name": "Toronto, Canada"},
           "absolute_url": "https://boards.greenhouse.io/acme/jobs/1",
           "content": "Toronto $120,000 - $150,000 Montreal $100,000 - $130,000"}  # fmt: skip
    (p,), _ = to_postings(get_provider("greenhouse"), {"jobs": [job]}, CTX)
    assert (p.desc_salary_min, p.desc_salary_ranges) == (None, None)


def _day(data: Path, d: date, n: int | None) -> None:
    """One day of the made-up boards; None: written by the code of before, without the columns."""
    path = ingest.partition_path(data, "postings", d)
    jobs = [
        p.model_copy(update={"desc_salary_ranges": n, "api_salary_ranges": None if n is None else 1}
                     if p.desc_salary_min or p.api_salary_min else {})
        for p in fixtures.postings_for(d)
    ]  # fmt: skip
    table = ingest.postings_table(jobs)
    if n is None:
        table = table.drop_columns(["api_salary_ranges", "desc_salary_ranges"])
    pq.write_table(table, path)


def test_a_history_from_before_goes_on(tmp_path: Path) -> None:
    data, seeds, db = tmp_path / "data", tmp_path / "seeds", tmp_path / "w.duckdb"
    first, second = fixtures.RUN_DATES[:2]
    fixtures.write(data, seeds, dates=[first])
    _day(data, first, None)
    res = warehouse.run_dbt(["build"], data_dir=data, duckdb_path=db, seeds_dir=seeds)
    assert res.success, res.failures
    with duckdb.connect(str(db)) as con:
        assert con.execute(
            "select count(*), count(salary_min), count(salary_ranges) from gold.fct_job_postings"
        ).fetchone()[1:] != (0, 0)  # type: ignore[index]
        # the stored tables of the code of before do not know the column
        for table in ("silver.stg_postings", "history.int_postings_daily"):
            con.execute(f"alter table {table} drop column salary_ranges")
    fixtures.write(data, seeds, dates=[second])
    _day(data, second, 2)
    res = warehouse.run_dbt(["build"], data_dir=data, duckdb_path=db, seeds_dir=seeds)
    assert res.success, res.failures
    with duckdb.connect(str(db)) as con:
        rows = con.execute(
            "select last_seen, salary_source, salary_ranges from gold.fct_job_postings"
            " where salary_min is not null"
        ).fetchall()
        types = con.execute(
            "select distinct data_type from information_schema.columns"
            " where column_name = 'salary_ranges'"
        ).fetchall()
    assert types == [("INTEGER",)]
    now = {(source, n) for last, source, n in rows if last == second}
    assert now and now <= {("description", 2), ("api", 1)}
    assert all(n is None for last, _, n in rows if last == first)
