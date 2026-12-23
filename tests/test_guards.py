"""The gate on the board share became narrower for boards that are gone (D-023), and only
for them: the days it was made for are still held."""

from typing import Any

import pytest

from jobpipe import guards

GOOD: dict[str, Any] = {
    "run_date": "2027-01-10", "boards_total": 1500, "boards_ok": 1490, "postings_listed": 60000,
    "open_postings": 61000, "new_postings": 700, "closed_postings": 650, "reopened_postings": 5,
    "first_fetch_postings": 0, "open_previous": 60945, "gone_postings": 0, "back_postings": 0,
    "boards_gone": 0, "title_null": 0.0, "job_url_null": 0.0, "company_null": 0.0,
    "location_null": 0.01, "role_other": 0.2, "country_unknown": 0.03, "us_share": 0.85,
    "salary_share": 0.5,
}  # fmt: skip
YESTERDAY = {"postings_listed": 60000, "boards_total": 1500}


def reasons(previous: dict[str, Any] | None = None, **change: Any) -> list[str]:
    stats = guards.RunStats(**{**GOOD, **change})
    return guards.evaluate(stats, YESTERDAY if previous is None else previous)


def test_a_good_day_passes() -> None:
    assert reasons() == []
    assert guards.RunStats(**GOOD).flow_gap == 0


def test_a_day_without_a_tenth_of_the_boards_is_still_held() -> None:
    assert reasons(boards_ok=1349) == ["boards fetched OK 1349/1500 < 90%"]
    # gone boards do not hide an outage: 200 are gone and 131 more were not read
    assert reasons(boards_ok=1169, boards_gone=200) == ["boards fetched OK 1169/1300 < 90%"]


def test_boards_that_are_gone_for_good_do_not_hold_every_day() -> None:
    assert reasons(boards_ok=1300, boards_gone=190) == []
    assert reasons(boards_ok=0, boards_gone=1500, postings_listed=0) != []


def test_a_board_list_cut_short_is_held() -> None:
    assert reasons(boards_total=1340, boards_ok=1340)[0].startswith("tracked boards fell from 1500")
    assert reasons(boards_total=1360, boards_ok=1360) == []


@pytest.mark.parametrize("listed", [38000, 82000])
def test_a_jump_in_the_number_of_postings_is_held(listed: int) -> None:
    assert "postings listed changed" in reasons(postings_listed=listed)[0]


@pytest.mark.parametrize("share", ["location_null", "role_other", "country_unknown", "title_null"])
def test_a_column_that_fell_apart_is_held(share: str) -> None:
    assert reasons(**{share: 0.5})[0].startswith(share)
