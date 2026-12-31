"""Public outputs: run ledger, status badges, summary CSVs, monthly dataset, HF upload.

Everything here reads the warehouse or ``public/runs.jsonl``; nothing is typed in
by hand, so every published number comes from a real run.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from jobpipe import day, schedule

PUBLIC_DIR = Path("public")
PUBLIC_TABLES = [
    "fct_job_postings",
    "dim_company",
    "mart_weekly_open_roles",
    "mart_days_open_bands",
    "mart_salary_bands",
    "mart_hiring_velocity",
    "mart_data_roles",
]

# Everything a run changes in the repository (committed by jobpipe.deliver).
OUTPUTS = ("public", "README.md", "assets", "docs/dataset-card.md")

# Small CSVs committed to git (each well under 1 MB). Aggregates only.
SUMMARY_QUERIES: dict[str, str] = {
    "weekly_open_roles_by_family": """
        select week_start, role_family, sum(open_roles) as open_roles,
               sum(new_roles) as new_roles, sum(closed_roles) as closed_roles
        from gold.mart_weekly_open_roles group by 1, 2 order by 1, 2""",
    "weekly_open_roles_by_state": """
        select week_start, state_code, sum(open_roles) as open_roles
        from gold.mart_weekly_open_roles where country_code = 'US' and state_code <> ''
        group by 1, 2 order by 1, 2""",
    "data_roles_weekly": """
        select w.week_start, w.role_family, sum(w.open_roles) as open_roles,
               sum(w.new_roles) as new_roles, sum(w.closed_roles) as closed_roles
        from gold.mart_weekly_open_roles w
        where w.role_family in ('data_engineer','analytics_engineer','data_analyst','ml_engineer')
        group by 1, 2 order by 1, 2""",
    "data_roles_current": """
        select role_family, seniority, remote_type, count(*) as open_roles,
               count(salary_min_usd_annual) as with_salary,
               round(median((salary_min_usd_annual + salary_max_usd_annual) / 2), 0)
                   as median_salary_usd,
               -- the same for the US alone: what the page and the README show
               count(salary_min_usd_annual) filter (where country_code = 'US')
                   as with_salary_us,
               round(median((salary_min_usd_annual + salary_max_usd_annual) / 2)
                   filter (where country_code = 'US'), 0) as median_salary_us_usd
        from gold.mart_data_roles where is_open group by 1, 2, 3 order by 1, 2, 3""",
    "salary_bands": "select * from gold.mart_salary_bands order by role_family, seniority",
    "days_open_bands": "select * from gold.mart_days_open_bands order by role_family, band_order",
    "top_companies_open_roles": """
        -- a company with two job boards of one provider is one company
        select company_name, provider, sum(open_postings) as open_postings,
               sum(open_us_postings) as open_us_postings
        from gold.dim_company group by 1, 2
        order by open_postings desc, company_name, provider limit 100""",
    # Companies are the tracked ones: each has a line in the latest run's board log.
    "providers": """
        select provider, count(*) as companies, sum(open_postings) as open_postings,
               sum(open_us_postings) as open_us_postings,
               count(distinct company_name) filter (where open_postings > 0) as companies_hiring
        from gold.dim_company where company_id in (
            select company_id from silver.stg_board_runs
            where run_date = (select max(run_date) from history.int_run_calendar))
        group by 1 order by 1""",
    "remote_mix": """
        select remote_type, count(*) as open_roles
        from gold.fct_job_postings where is_open group by 1 order by 2 desc, 1""",
}


def _connect(duckdb_path: Path) -> Any:
    import duckdb

    return duckdb.connect(str(duckdb_path))


def export_tables(duckdb_path: Path, out_dir: Path) -> dict[str, int]:
    out_dir.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    con = _connect(duckdb_path)
    try:
        for t in PUBLIC_TABLES:
            path = out_dir / f"{t}.parquet"
            con.execute(f"copy gold.{t} to '{path}' (format parquet, compression zstd)")
            row = con.execute(f"select count(*) from gold.{t}").fetchone()  # noqa: S608 - constant names
            counts[t] = int(row[0]) if row else 0
    finally:
        con.close()
    return counts


def summary_csvs(duckdb_path: Path, out_dir: Path) -> list[Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    con = _connect(duckdb_path)
    try:
        for name, sql in SUMMARY_QUERIES.items():
            path = out_dir / f"{name}.csv"
            con.execute(f"copy ({sql}) to '{path}' (header, delimiter ',')")
            paths.append(path)
    finally:
        con.close()
    return paths


def monthly_dataset(duckdb_path: Path, month_start: date, out_dir: Path) -> Path:
    """Postings seen during the month (any overlap), one Parquet file."""
    next_month = (month_start.replace(day=28) + timedelta(days=4)).replace(day=1)
    path = out_dir / f"job_postings_{month_start:%Y-%m}.parquet"
    out_dir.mkdir(parents=True, exist_ok=True)
    con = _connect(duckdb_path)
    try:
        # The rows stand as of the last run that wrote the file: a December job that closed in
        # January says so in a December file written in January.
        row = con.execute("select max(run_date) from history.int_run_calendar").fetchone()
        as_of = row[0] if row else ""
        # dates come from date objects and the path from our own data dir, not user input
        sql = (
            "copy (select * from gold.fct_job_postings "  # noqa: S608
            f"where first_seen < date '{next_month}' and last_seen >= date '{month_start}' "
            f"order by provider, board, posting_id) to '{path}' "
            f"(format parquet, compression zstd, kv_metadata {{as_of: '{as_of}'}})"
        )
        con.execute(sql)
    finally:
        con.close()
    return path


# This month's file and the three before it: every job that closed in the last 90 days.
SITE_MONTHS = 4


def site_files(duckdb_path: Path, public_dir: Path, site_dir: Path) -> dict[str, Any]:
    """The monthly files on the dashboard's own address, with an index that names them.

    Programs that keep to robots.txt cannot read the Releases page: GitHub closes its download
    addresses to them. All files are written by this run, so a job of December that closed on
    2 January says so in December's file. The index carries the day and the counts of
    ``status.json``; both are deployed in one step and always belong together (D-026).
    """
    st = json.loads((public_dir / "status.json").read_text())
    last, first = (date.fromisoformat(st[k]) for k in ("last_published", "first_run"))
    out_dir = site_dir / "data"
    shutil.rmtree(out_dir, ignore_errors=True)
    files: list[dict[str, Any]] = []
    month = last.replace(day=1)
    while len(files) < SITE_MONTHS and month >= first.replace(day=1):
        path = monthly_dataset(duckdb_path, month, out_dir)
        body = path.read_bytes()
        files.append(
            {"name": path.name, "size": len(body), "sha256": hashlib.sha256(body).hexdigest()}
        )
        month = (month - timedelta(days=1)).replace(day=1)
    keys = ("first_run", "last_published", "jobs_tracked", "rows_today", "companies_tracked")
    more = ("companies_hiring", "boards_gone", "boards_read")
    index = (
        {k: st[k] for k in keys}
        | {k: st.get(k) for k in more}
        | {"license": "CC BY-NC 4.0", "files": files}
    )
    (out_dir / "index.json").write_text(json.dumps(index, indent=2) + "\n")
    return index


def remote_places(
    duckdb_path: Path, public_dir: Path, bronze_dir: Path, site_dir: Path
) -> dict[str, Any] | None:
    """``remote_places.parquet``: for each open remote job that its board listed today, all places
    of the board and the marks of the ad (docs/decisions.md D-029). None when today's boards were
    not read by this run (a backfill): then no file is better than one of another day."""
    st = json.loads((public_dir / "status.json").read_text())
    day = date.fromisoformat(st["last_published"])
    source = bronze_dir / "remote_places" / f"run_date={day}" / "part-0.parquet"
    if not source.exists():
        return None
    out_dir = site_dir / "data"
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "remote_places.parquet"
    con = _connect(duckdb_path)
    try:
        rules = con.execute(
            "select value::varchar from parquet_kv_metadata(?) where key::varchar = 'rules'",
            [str(source)],
        ).fetchone()
        # dates come from date objects and paths from our own data dir, not user input
        jobs = (
            "select j.posting_key, p.places, p.marks from gold.fct_job_postings j "  # noqa: S608
            f"join '{source}' p using (provider, board, posting_id) "
            f"where j.is_open and j.remote_type = 'remote' and j.last_seen = date '{day}' "
            "order by j.posting_key"
        )
        con.execute(
            f"copy ({jobs}) to '{path}' "
            f"(format parquet, compression zstd, kv_metadata {{as_of: '{day}'}})"
        )
        row = con.execute(f"select count(*) from '{path}'").fetchone()  # noqa: S608
    finally:
        con.close()
    body = path.read_bytes()
    index = {
        "as_of": day.isoformat(),
        "rows": row[0] if row else 0,
        "rules": int(rules[0]) if rules else 0,
        "license": "CC BY-NC 4.0",
        "file": {
            "name": path.name,
            "size": len(body),
            "sha256": hashlib.sha256(body).hexdigest(),
        },
    }
    (out_dir / "remote_places.json").write_text(json.dumps(index, indent=2) + "\n")
    return index


def hf_upload(files: list[Path], repo_id: str | None = None) -> str:
    token = os.environ.get("HF_TOKEN", "").strip()
    if not token:
        return "skipped: HF_TOKEN not set"
    from huggingface_hub import HfApi

    repo_id = repo_id or os.environ.get("HF_DATASET_REPO", "siddharthkumarx/us-tech-job-postings")
    api = HfApi(token=token)
    api.create_repo(repo_id, repo_type="dataset", exist_ok=True)
    card = Path("docs/dataset-card.md")
    if card.exists():
        api.upload_file(
            path_or_fileobj=str(card),
            path_in_repo="README.md",
            repo_id=repo_id,
            repo_type="dataset",
            commit_message="docs: update dataset card",
        )
    for f in files:
        api.upload_file(
            path_or_fileobj=str(f),
            path_in_repo=f"data/{f.name}",
            repo_id=repo_id,
            repo_type="dataset",
            commit_message=f"data: update {f.name}",
        )
    return f"uploaded {len(files)} file(s) to {repo_id}"


# ---- run ledger and badges ---------------------------------------------------------------


def read_runs(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def append_run(path: Path, entry: dict[str, Any]) -> None:
    """Append one attempt to the ledger. Every attempt is kept (failed and held ones too);
    status() counts the best attempt of each run date."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, sort_keys=True) + "\n")


_WORTH = {"published": 2, "held": 1}


def last_per_date(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What became of each run date, ordered by date: the last published attempt if there is
    one, else the last held one, else the last failed one. A second start that fails after
    the day was published takes nothing back: the published data is still there."""
    final: dict[str, dict[str, Any]] = {}
    for r in runs:
        before = final.get(r["run_date"])
        worth = _WORTH.get(str(r.get("status")), 0)
        if before is None or worth >= _WORTH.get(str(before.get("status")), 0):
            final[r["run_date"]] = r
    return [final[d] for d in sorted(final)]


def status(
    runs: list[dict[str, Any]], today: date | None = None, now: datetime | None = None
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    # Without a day of its own (release-hold, backfill, rebuild) a run closes no day: today's
    # run can still come, so today counts from its first line in the log on or from midnight on.
    today = today or now.date() - timedelta(days=1)
    # Per-slot on-time counts from the first trigger-dispatched run on (D-022); the
    # run-date counts below are not changed by them.
    on_time = schedule.accounting(runs, now)
    attempts = len(runs)
    failed_attempts = sum(r.get("status") == "failed" for r in runs)
    held_attempts = sum(r.get("status") == "held" for r in runs)
    runs = last_per_date(runs)
    if not runs:
        return {"runs": 0}
    dates = sorted(date.fromisoformat(r["run_date"]) for r in runs)
    published = sorted(
        date.fromisoformat(r["run_date"]) for r in runs if r.get("status") == "published"
    )
    first = dates[0]
    last = runs[-1]
    span_days = (max(today, dates[-1]) - first).days + 1
    published_set = set(published)
    missed = sum(1 for k in range(span_days) if (first + timedelta(days=k)) not in published_set)
    last_pub = next((r for r in reversed(runs) if r.get("status") == "published"), None)
    return {
        "first_run": first.isoformat(),
        "last_run": last["run_date"],
        "last_status": last.get("status"),
        "last_published": last_pub["run_date"] if last_pub else None,
        "days_running": span_days,
        "runs_published": len(published),
        "runs_held": sum(r.get("status") == "held" for r in runs),
        "runs_failed": sum(r.get("status") == "failed" for r in runs),
        "missed_runs": missed,
        "attempts": attempts,
        "failed_attempts": failed_attempts,
        "held_attempts": held_attempts,
        "jobs_tracked": (last_pub or {}).get("open_postings"),
        "rows_today": (last_pub or {}).get("postings_listed"),
        "companies_tracked": (last_pub or {}).get("companies"),
        # D-032: the companies with an open role, and the job boards that are left to read.
        "companies_hiring": (last_pub or {}).get("companies_hiring"),
        "boards_gone": (last_pub or {}).get("boards_gone"),
        "boards_read": (last_pub or {}).get("boards_ok"),
        "schedule": on_time,
        "updated_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def _badge(label: str, message: str, color: str) -> dict[str, Any]:
    return {"schemaVersion": 1, "label": label, "message": message, "color": color}


def write_status(
    public_dir: Path, today: date | None = None, now: datetime | None = None
) -> dict[str, Any]:
    st = status(read_runs(public_dir / "runs.jsonl"), today, now)
    public_dir.mkdir(parents=True, exist_ok=True)
    (public_dir / "status.json").write_text(json.dumps(st, indent=2) + "\n")
    badges = public_dir / "badges"
    badges.mkdir(exist_ok=True)
    if st.get("runs", 1) == 0:
        return st
    ok = st.get("last_status") == "published"
    jobs = st.get("jobs_tracked")
    rows = st.get("rows_today")
    items = {
        "days-running": _badge("days running", str(st["days_running"]), "0E8A7D"),
        "last-run": _badge(
            "last run", f"{st['last_run']} {st['last_status']}", "0E8A7D" if ok else "D98E14"
        ),
        "missed-runs": _badge(
            "missed runs", str(st["missed_runs"]), "0E8A7D" if st["missed_runs"] == 0 else "D98E14"
        ),
        # File names stay (public URLs); labels name what the number is (D-020).
        "jobs-tracked": _badge("open roles", f"{jobs:,}" if jobs else "n/a", "0E8A7D"),
        "rows-today": _badge("listed in the last run", f"{rows:,}" if rows else "n/a", "0E8A7D"),
    }
    sched = st.get("schedule") or {}
    if sched.get("on_time_since") and sched.get("slots"):
        # Shown only from the first trigger-dispatched slot on, labelled with its date.
        all_on_time = sched["on_time"] == sched["slots"]
        items["on-time"] = _badge(
            f"on time since {sched['on_time_since'][:10]}",
            f"{sched['on_time']} of {sched['slots']}",
            "0E8A7D" if all_on_time else "D98E14",
        )
    for name, payload in items.items():
        (badges / f"{name}.json").write_text(json.dumps(payload) + "\n")
    return st


# ---- open roles: one definition, and how it splits (D-020) --------------------------------

# "Open roles" always means gold.fct_job_postings.is_open on the latest run. It splits into
# three parts that add up exactly:
#   listed today       listed in the latest run (history.int_postings_daily)
#   missing once       not listed, its board was read OK in that run: the first miss, closed
#                      only after a second (D-011)
#   on unread boards   not listed, its board was not read OK in that run: a failed read is never
#                      a miss, so the posting keeps its open state
# Boards that no longer exist are not read either, but none of these roles is on one (D-023):
# ``boards_gone`` says how many of ``boards_unread`` they are.
OPEN_ROLES_SQL = """
with latest as (select max(run_date) as d from history.int_run_calendar),
listed as (
    select distinct p.posting_key from history.int_role_days as p, latest
    where p.run_date = latest.d
),
tracked as (
    select distinct b.company_id from silver.stg_board_runs as b, latest
    where b.run_date = latest.d
),
read_ok as (
    select distinct b.company_id from silver.stg_board_runs as b, latest
    where b.run_date = latest.d and b.status = 'ok'
),
gone as (
    select distinct b.company_id from silver.stg_board_runs as b, latest
    where b.run_date = latest.d and b.status <> 'ok' and exists (
        select 1 from history.int_board_gone as g
        where g.company_id = b.company_id and g.gone_on <= latest.d
            and (g.back_on is null or g.back_on > latest.d))
),
f as (
    select l.posting_key is not null as is_listed, r.company_id is not null as board_read,
        p.company_name
    from gold.fct_job_postings as p
    left join listed as l using (posting_key)
    left join read_ok as r using (company_id)
    where p.is_open
)
select
    (select d from latest),
    count(*),
    count(*) filter (where is_listed),
    count(*) filter (where not is_listed and board_read),
    count(*) filter (where not is_listed and not board_read),
    (select count(*) from tracked),
    (select count(*) from read_ok),
    (select count(*) from gone),
    count(distinct company_name)
from f
"""
OPEN_ROLES_KEYS = (
    "run_date", "open_roles", "listed_today", "missing_once", "on_unread_boards", "boards",
    "boards_read", "boards_gone", "companies_hiring",
)  # fmt: skip


def open_roles(con: Any) -> dict[str, Any]:
    """Open roles on the latest run and the parts they add up to (see OPEN_ROLES_SQL)."""
    row = con.execute(OPEN_ROLES_SQL).fetchone()
    assert row is not None
    out: dict[str, Any] = dict(zip(OPEN_ROLES_KEYS, row, strict=True))
    out["run_date"] = str(out["run_date"]) if out["run_date"] else ""
    for k in OPEN_ROLES_KEYS[1:]:
        out[k] = int(out[k] or 0)
    out["boards_unread"] = out["boards"] - out["boards_read"]
    return out


# ---- extracts for the README and the visuals (all from the warehouse) --------------------

SAMPLE_SQL = """
with ranked as (
    select
        f.company_name, f.title, f.role_family,
        coalesce(f.city || ', ' || f.state_code, f.state_code, f.location_raw) as location,
        f.remote_type, f.salary_min_usd_annual, f.salary_max_usd_annual, f.first_seen,
        f.job_url, d.open_postings,
        row_number() over (partition by f.company_name order by f.salary_max_usd_annual desc,
                           f.posting_key) as rn
    from gold.fct_job_postings f
    join gold.dim_company d using (company_id)
    where f.is_open and f.country_code = 'US' and f.salary_min_usd_annual is not null
      and f.role_family in ('data_engineer', 'analytics_engineer', 'data_analyst', 'ml_engineer')
      and f.seniority in ('mid', 'senior')
)
select company_name, title, role_family, location, remote_type, salary_min_usd_annual,
       salary_max_usd_annual, first_seen, job_url
from ranked where rn = 1
order by open_postings desc, company_name
limit 5
"""

EXAMPLE_SQL = """
select * from gold.fct_job_postings
where is_open and salary_min is not null and department is not null and city is not null
  and remote_type <> 'unknown' and seniority_source = 'title'
order by
    case provider when 'greenhouse' then 0 else 1 end,
    (select open_postings from gold.dim_company d where d.company_id = fct_job_postings.company_id)
        desc,
    posting_key
limit 1
"""


def changes_today(con: Any) -> list[dict[str, Any]]:
    """Top changes between the latest run date and the one before it (whatever the reader's
    today is: the file keeps its name because others may read it)."""
    dates = [
        r[0]
        for r in con.execute(
            "select run_date from history.int_run_calendar order by run_date desc limit 2"
        ).fetchall()
    ]
    if not dates:
        return []
    latest = dates[0]
    if len(dates) == 1:
        return [{"kind": "first_day", "company": "", "count": 0, "detail": str(latest)}]
    prev = dates[1]
    out: list[dict[str, Any]] = []
    totals = con.execute(
        """select
             count(*) filter (where first_seen = ? and not left_censored),
             count(*) filter (where close_confirmed_on = ?)
           from gold.fct_job_postings""",
        [latest, latest],
    ).fetchone()
    out.append({"kind": "new_total", "company": "", "count": int(totals[0]), "detail": str(prev)})
    out.append(
        {"kind": "closed_total", "company": "", "count": int(totals[1]), "detail": str(prev)}
    )
    for company, n in con.execute(
        """select company_name, count(*) from gold.fct_job_postings
           where first_seen = ? and not left_censored group by 1 order by 2 desc, 1 limit 3""",
        [latest],
    ).fetchall():
        out.append({"kind": "most_new", "company": company, "count": int(n), "detail": ""})
    for company, n in con.execute(
        """select company_name, count(*) from gold.fct_job_postings
           where close_confirmed_on = ? group by 1 order by 2 desc, 1 limit 2""",
        [latest],
    ).fetchall():
        out.append({"kind": "most_closed", "company": company, "count": int(n), "detail": ""})
    changed = con.execute(
        """with v as (
             select posting_key, valid_from, salary_min, salary_max, title,
                    lag(salary_min) over w as prev_min, lag(salary_max) over w as prev_max,
                    lag(title) over w as prev_title
             from history.int_posting_versions
             window w as (partition by posting_key order by valid_from)),
           texts as (
             select posting_key,
                    arg_max(description_sha256, run_date) filter (where run_date = $d) as now_text,
                    arg_max(description_sha256, run_date) filter (where run_date < $d) as old_text,
                    arg_max(salary_source, run_date) filter (where run_date = $d) as source
             from history.int_role_days
             where posting_key in (select posting_key from v where valid_from = $d)
             group by 1)
           select
             -- a range read from a text that did not change was read by another rule of ours
             count(*) filter (where (prev_min is distinct from salary_min
                                 or prev_max is distinct from salary_max)
                                and (source = 'api' or now_text is distinct from old_text)),
             count(*) filter (where prev_title is distinct from title)
           from v left join texts using (posting_key)
           where valid_from = $d and prev_title is not null""",
        {"d": latest},
    ).fetchone()
    out.append({"kind": "salary_changed", "company": "", "count": int(changed[0]), "detail": ""})
    out.append({"kind": "title_changed", "company": "", "count": int(changed[1]), "detail": ""})
    return out


def readme_extracts(duckdb_path: Path, public_dir: Path) -> dict[str, Any]:
    """Small files the README and visuals are rendered from (regenerated every publish)."""
    import csv

    summary = public_dir / "summary"
    summary.mkdir(parents=True, exist_ok=True)
    con = _connect(duckdb_path)
    try:
        cur = con.execute(SAMPLE_SQL)
        cols = [c[0] for c in cur.description]
        sample = [dict(zip(cols, r, strict=True)) for r in cur.fetchall()]
        cur = con.execute(EXAMPLE_SQL)
        cols = [c[0] for c in cur.description]
        row = cur.fetchone()
        example = dict(zip(cols, row, strict=True)) if row else {}
        changes = changes_today(con)
        open_now = open_roles(con)
        facts = day.facts(con)
        q = con.execute(
            """with today as (
                 select d.*, f.salary_min_usd_annual as pub_salary
                 from history.int_role_days d
                 left join gold.fct_job_postings f using (posting_key)
                 where d.run_date = (select max(run_date) from history.int_run_calendar))
               select count(*),
                      count(*) filter (where salary_min is not null),
                      count(*) filter (where salary_min is not null and pub_salary is null),
                      count(*) filter (where country_code is null),
                      count(*) filter (where role_family = 'other'),
                      count(distinct company_id)
               from today"""
        ).fetchone()
        quality = {
            "postings_today": int(q[0]),
            "salaries_found": int(q[1]),
            "salaries_held_back": int(q[2]),
            "country_unknown": int(q[3]),
            "role_other": int(q[4]),
            "companies_with_postings": int(q[5]),
        }
        data_roles = [
            {"role_family": r[0], "open_roles": int(r[1]), "median_salary_usd": r[2]}
            for r in con.execute(
                """select role_family, count(*),
                     round(median((salary_min_usd_annual + salary_max_usd_annual) / 2)
                           filter (where country_code = 'US'), 0)
                   from gold.mart_data_roles where is_open group by 1 order by 2 desc, 1"""
            ).fetchall()
        ]
    finally:
        con.close()
    with (summary / "sample_postings.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(sample[0]) if sample else ["company_name"])
        w.writeheader()
        w.writerows(sample)
    with (summary / "changes_today.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["kind", "company", "count", "detail"])
        w.writeheader()
        w.writerows(changes)
    (summary / "example_posting.json").write_text(json.dumps(example, indent=2, default=str) + "\n")
    (summary / "data_roles.json").write_text(json.dumps(data_roles, indent=2) + "\n")
    (summary / "quality.json").write_text(json.dumps(quality, indent=2) + "\n")
    (summary / "open_roles.json").write_text(json.dumps(open_now, indent=2) + "\n")
    (summary / "day.json").write_text(json.dumps(facts, indent=2) + "\n")
    return {"sample": len(sample), "changes": len(changes), "example": bool(example)}
