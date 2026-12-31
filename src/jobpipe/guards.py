"""Run-level quality guards (docs/decisions.md D-012).

``collect`` measures the run from the warehouse; ``evaluate`` compares it with
the last published run and returns the reasons to hold (empty = publish).

A closing is counted in the run that confirms it (``close_confirmed_on``: the
second successful board fetch that misses the posting), never on ``closed_on``
(the first missed day, which is always one run earlier). ``flow_asof`` rebuilds
what any run saw from history alone; ``RunStats.flow_gap`` checks
open(today) = open(previous run) + new + first fetch + reopened + back - closed - gone, where
"first fetch" are the left-censored postings of a board's first successful fetch, and "gone"
and "back" the postings of boards that stopped existing or exist again (D-023).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

MAX_OPEN_CHANGE = 0.35
JUMPED = "postings listed on"  # how the reason begins that the same boards list far more or less
MIN_PROVIDER_ADS = 200  # a provider with fewer can change by chance
MIN_BOARDS_OK_SHARE = 0.90
MAX_BOARDS_DROPPED = 0.10  # share of the tracked boards that may leave the list at once
UNREAD_DAYS = 7  # after so many days without an answer the owner hears about a board
MAX_READ_HOURS = 36  # a day's answers were read on that day, or in the night right after it
NULL_LIMITS = {
    "title_null": 0.0,
    "job_url_null": 0.0,
    "company_null": 0.0,
    "location_null": 0.10,
    "role_other": 0.40,
    "country_unknown": 0.25,
}


@dataclass(frozen=True, slots=True)
class RunStats:
    run_date: str
    boards_total: int
    boards_ok: int
    postings_listed: int
    open_postings: int
    new_postings: int
    closed_postings: int
    reopened_postings: int
    first_fetch_postings: int
    open_previous: int
    gone_postings: int
    back_postings: int
    boards_gone: int
    title_null: float
    job_url_null: float
    company_null: float
    location_null: float
    role_other: float
    country_unknown: float
    us_share: float
    salary_share: float
    reads_off_day: int = 0  # boards whose answer was read on another day
    companies_hiring: int = 0  # companies with an open role; two boards of one are one company
    # Per provider: ads on the last published run and now, on the boards read both times.
    provider_listed: dict[str, tuple[int, int]] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)

    @property
    def flow_gap(self) -> int:
        """open(today) minus what the flows predict; 0 when the books balance."""
        return self.open_postings - (
            self.open_previous
            + self.new_postings
            + self.first_fetch_postings
            + self.reopened_postings
            + self.back_postings
            - self.closed_postings
            - self.gone_postings
        )

    def flow_note(self) -> str | None:
        if self.flow_gap == 0:
            return None
        return (
            f"flow check: open {self.open_postings} != previous open {self.open_previous}"
            f" + new {self.new_postings} + first fetch {self.first_fetch_postings}"
            f" + reopened {self.reopened_postings} + back {self.back_postings}"
            f" - closed {self.closed_postings} - on gone boards {self.gone_postings}"
            f" (gap {self.flow_gap:+d})"
        )


# State of every posting as of two run dates ($d and $prev), from history alone: a posting
# is closed as of a date once 2 successful fetches of its board after its last listing (up to
# that date) missed it, and it is on a gone board while int_board_gone says so. Same rules as
# int_posting_spans and int_posting_lifecycle, worked out a second way.
FLOW_SQL = """
with ok as (
    select company_id, run_date from silver.stg_board_runs where status = 'ok'
),
first_ok as (
    select company_id, min(run_date) as first_ok_run from ok group by 1
),
listed as (
    select l.posting_key, x.as_of, any_value(l.company_id) as company_id,
           min(l.run_date) as first_seen, max(l.run_date) as last_listed
    from history.int_role_days as l
    inner join (select $d::date as as_of union all select $prev::date) as x
        on l.run_date <= x.as_of
    group by 1, 2
),
st as (
    select s.posting_key, s.as_of, s.company_id, s.first_seen, s.last_listed,
           count(o.run_date) >= 2 as closed,
           exists (
               select 1 from history.int_board_gone as g
               where g.company_id = s.company_id and g.gone_on <= s.as_of
                 and (g.back_on is null or g.back_on > s.as_of)
           ) as gone
    from listed as s
    left join ok as o
        on o.company_id = s.company_id and o.run_date > s.last_listed and o.run_date <= s.as_of
    group by 1, 2, 3, 4, 5, 7
),
today as (select * from st where as_of = $d::date),
before as (select * from st where as_of = $prev::date),
both_days as (
    select t.closed, t.gone, b.closed as was_closed, b.gone as was_gone
    from today as t inner join before as b using (posting_key)
)
select
    (select count(*) from before where not closed and not gone),
    (select count(*) from today where not closed and not gone),
    (select count(*) from today as t inner join first_ok as f using (company_id)
      where t.first_seen = $d::date and t.first_seen > f.first_ok_run),
    (select count(*) from today as t inner join first_ok as f using (company_id)
      where t.first_seen = $d::date and t.first_seen <= f.first_ok_run),
    (select count(*) from both_days where was_closed and not closed),
    (select count(*) from both_days where closed and not was_closed),
    (select count(*) from both_days where gone and not closed and not was_gone and not was_closed),
    (select count(*) from both_days where was_gone and not gone and not was_closed)
"""
FLOW_KEYS = (
    "open_previous", "open_now", "new", "first_fetch", "reopened", "closed", "gone", "back",
)  # fmt: skip


def previous_run(con: Any, run_date: date | str) -> date | None:
    row = con.execute(
        "select max(run_date) from history.int_run_calendar where run_date < ?::date",
        [str(run_date)],
    ).fetchone()
    return row[0] if row else None


def flow_asof(con: Any, run_date: date | str) -> dict[str, int]:
    """Open / new / first-fetch / reopened / closed as the run on ``run_date`` saw them."""
    prev = previous_run(con, run_date) or date(1970, 1, 1)
    row = con.execute(FLOW_SQL, {"d": str(run_date), "prev": str(prev)}).fetchone()
    assert row is not None
    return {k: int(v) for k, v in zip(FLOW_KEYS, row, strict=True)}


# What every provider listed on the boards that were read today and on or before $prev.
PROVIDER_SQL = """
with before as (
    select company_id, arg_max(postings, run_date) as listed
    from silver.stg_board_runs where status = 'ok' and run_date <= $prev::date group by 1
)
select t.provider, sum(b.listed), sum(t.postings)
from silver.stg_board_runs as t inner join before as b using (company_id)
where t.run_date = $d::date and t.status = 'ok'
group by 1
"""


def collect(duckdb_path: Path, run_date: date, last_published: str | None = None) -> RunStats:
    import duckdb

    d = run_date.isoformat()
    con = duckdb.connect(str(duckdb_path))
    try:
        b = con.execute(
            "select count(*), count(*) filter (where status = 'ok'), count(*) filter ("
            "where fetched_at < run_date or fetched_at >= run_date + to_hours(?)) "
            "from silver.stg_board_runs where run_date = ?",
            [MAX_READ_HOURS, d],
        ).fetchone()
        q = con.execute(
            """
            select
                count(*) as n,
                avg(case when d.title is null or d.title = '' then 1 else 0 end),
                avg(case when d.job_url is null then 1 else 0 end),
                avg(case when f.company_name is null then 1 else 0 end),
                avg(case when d.location_raw is null then 1 else 0 end),
                avg(case when d.role_family = 'other' then 1 else 0 end),
                avg(case when d.country_code is null then 1 else 0 end),
                avg(case when d.country_code = 'US' then 1 else 0 end),
                avg(case when f.salary_min_usd_annual is not null then 1 else 0 end)
            from history.int_role_days d
            left join gold.fct_job_postings f using (posting_key)
            where d.run_date = ?
            """,
            [d],
        ).fetchone()
        o = con.execute(
            "select count(*) filter (where is_open), "
            "count(*) filter (where first_seen = ? and not left_censored), "
            "count(*) filter (where close_confirmed_on = ?), "
            "count(distinct company_name) filter (where is_open) from gold.fct_job_postings",
            [d, d],
        ).fetchone()
        flow = flow_asof(con, run_date)
        before = last_published or str(previous_run(con, run_date) or date(1970, 1, 1))
        listed = con.execute(PROVIDER_SQL, {"d": d, "prev": before}).fetchall()
        # Boards that answer "not found" for good; the ones off the list were not asked.
        g = con.execute(
            "select count(distinct g.company_id) from history.int_board_gone as g "
            "inner join silver.stg_board_runs as r on r.company_id = g.company_id "
            "where r.run_date = ? and r.status <> 'ok' and g.gone_on <= ? and g.back_on is null",
            [d, d],
        ).fetchone()
    finally:
        con.close()
    assert b is not None and q is not None and o is not None and g is not None
    return RunStats(
        run_date=d,
        boards_total=int(b[0]),
        boards_ok=int(b[1]),
        postings_listed=int(q[0]),
        open_postings=int(o[0]),
        new_postings=int(o[1]),
        closed_postings=int(o[2]),
        reopened_postings=flow["reopened"],
        first_fetch_postings=flow["first_fetch"],
        open_previous=flow["open_previous"],
        gone_postings=flow["gone"],
        back_postings=flow["back"],
        boards_gone=int(g[0]),
        title_null=float(q[1] or 0),
        job_url_null=float(q[2] or 0),
        company_null=float(q[3] or 0),
        location_null=float(q[4] or 0),
        role_other=float(q[5] or 0),
        country_unknown=float(q[6] or 0),
        us_share=float(q[7] or 0),
        salary_share=float(q[8] or 0),
        reads_off_day=int(b[2]),
        companies_hiring=int(o[3]),
        provider_listed={p: (int(was), int(now)) for p, was, now in listed},
    )


def unread_boards(duckdb_path: Path, run_date: date) -> list[str]:
    """What the owner should know about boards that count as not read. Their roles stay open as
    they were, so the counts are no lie, but nobody else would say that they grow old."""
    import duckdb

    con = duckdb.connect(str(duckdb_path))
    try:
        doubted = con.execute(
            "select provider, count(*), sum(postings) from silver.stg_board_runs "
            "where run_date = ? and answer = 'ok' and status <> 'ok' group by 1 order by 1",
            [str(run_date)],
        ).fetchall()
        rows = con.execute(
            """
            with last as (
                select company_id, max(run_date) filter (where status = 'ok') as ok_on,
                       min(run_date) as listed_on
                from silver.stg_board_runs where run_date <= $d::date group by 1
            )
            select t.provider, string_agg(t.board, ', ' order by t.board), count(*),
                   min(coalesce(l.ok_on, l.listed_on))
            from silver.stg_board_runs as t inner join last as l using (company_id)
            where t.run_date = $d::date and t.status <> 'ok' and t.answer <> 'ok'
              and coalesce(l.ok_on, l.listed_on) <= $d::date - $n::int
              and not exists (select 1 from history.int_board_gone as g
                              where g.company_id = t.company_id and g.back_on is null)
            group by t.provider, t.answer order by 1
            """,
            {"d": str(run_date), "n": UNREAD_DAYS},
        ).fetchall()
    finally:
        con.close()
    out = [
        f"{n} {p} boards list less than half of their jobs since the same day ({ads} left): "
        "taken for a fault of the provider, their roles stay as they were"
        for p, n, ads in doubted
    ]
    for p, names, n, since in rows:
        which = f"board {p}/{names}" if n == 1 else f"{n} {p} boards ({names[:200]})"
        out.append(f"{which} not read since {since}: the roles shown for it are that old")
    return out


def gone_boards(duckdb_path: Path) -> list[str]:
    """One line for the owner per board that answers "not found" for good (D-023)."""
    import duckdb

    con = duckdb.connect(str(duckdb_path))
    try:
        rows = con.execute(
            "select c.provider, c.board, c.company_name, g.gone_on, "
            "(select count(*) from gold.fct_job_postings as f where f.company_id = c.company_id "
            " and f.board_gone_on is not null and f.closed_on is null) "
            "from history.int_board_gone as g inner join gold.dim_company as c using (company_id) "
            "where g.back_on is null and g.reason = 'not_found' order by g.gone_on, 1, 2"
        ).fetchall()
    finally:
        con.close()
    return [
        f"board {p}/{b} ({name}) no longer exists: its {n} roles left the counts on {day}"
        for p, b, name, day, n in rows
    ]


def evaluate(current: RunStats, previous: dict[str, Any] | None) -> list[str]:
    reasons: list[str] = []
    if current.postings_listed == 0:
        reasons.append("no postings listed in this run")
    if current.boards_total == 0:
        reasons.append("no boards fetched")
    else:
        # Boards that are gone for good cannot be read by any run: they are reported on their
        # own and leave this share, or it would sink below the limit without any fault.
        alive = max(1, current.boards_total - current.boards_gone)
        if current.boards_ok / alive < MIN_BOARDS_OK_SHARE:
            reasons.append(
                f"boards fetched OK {current.boards_ok}/{alive} < {MIN_BOARDS_OK_SHARE:.0%}"
            )
    if current.reads_off_day:
        reasons.append(
            f"{current.reads_off_day} boards were not read on {current.run_date}: "
            f"their answers belong to another day"
        )
    for key, limit in NULL_LIMITS.items():
        value = getattr(current, key)
        if value > limit:
            reasons.append(f"{key} {value:.1%} > {limit:.0%}")
    if previous and previous.get("boards_total"):
        had = int(previous["boards_total"])
        if (had - current.boards_total) / had > MAX_BOARDS_DROPPED:
            reasons.append(
                f"tracked boards fell from {had} to {current.boards_total}, "
                f"limit -{MAX_BOARDS_DROPPED:.0%}"
            )
    if previous and previous.get("postings_listed"):
        prev = int(previous["postings_listed"])
        change = (current.postings_listed - prev) / prev
        if abs(change) > MAX_OPEN_CHANGE:
            reasons.append(
                f"postings listed changed {change:+.1%} vs last published run "
                f"({prev} → {current.postings_listed}), limit ±{MAX_OPEN_CHANGE:.0%}"
            )
    # One provider alone hardly moves the total: without Ashby it falls by 27 %.
    for provider, (was, now) in sorted(current.provider_listed.items()):
        if was >= MIN_PROVIDER_ADS and abs(now - was) / was > MAX_OPEN_CHANGE:
            reasons.append(
                f"{JUMPED} {provider} changed {(now - was) / was:+.1%} vs last "
                f"published run ({was} → {now}), limit ±{MAX_OPEN_CHANGE:.0%}"
            )
    return reasons
