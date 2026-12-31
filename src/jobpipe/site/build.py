"""Build the static dashboard (site/index.html + assets) from the warehouse.

Every number on the page is queried from the DuckDB warehouse or read from
public/status.json, both produced by real runs. The page is made once by each published run and
stays as it is until the next one: it names the day of its numbers and never says "today"
(D-032). What the run could not see, and what an old page means, it says itself (D-033).
"""

from __future__ import annotations

import json
import shutil
from datetime import date, timedelta
from html import escape
from pathlib import Path
from typing import Any

from jobpipe import day, schedule
from jobpipe.plain import count, day_month, days_listed, long_day
from jobpipe.publish import open_roles
from jobpipe.readme_data import at_companies, open_roles_line, schedule_text
from jobpipe.site import charts as c

ASSETS = Path(__file__).parent / "assets"
REPO_URL = "https://github.com/siddharthkumarx/job-postings-pipeline"
STEADYDATA = "https://steadydata.co"
STEADYDATA_CONTACT = "https://steadydata.co/contact/"
CONTACT_EMAIL = "hello@steadydata.co"
PAGE_URL = "https://jobs.steadydata.co/"
# The SteadyData mark, the same icon set as steadydata.co (the icon files in assets/ are
# copied from that site's repo, not edited here).
MARK = (
    '<svg viewBox="10 7 44 50" width="24" height="28" aria-hidden="true" focusable="false">'
    '<defs><linearGradient id="sdm" x1="49" x2="15" y1="12" y2="52" gradientUnits="userSpaceOnUse">'
    '<stop offset="0" stop-color="#1A9486"/><stop offset="1" stop-color="#5FE8D6"/></linearGradient>'
    '</defs><path fill="none" stroke="url(#sdm)" stroke-linejoin="round" stroke-width="8" '
    'd="M41 14H22l-6.5 6.5v5L22 32h20l6.5 6.5v5L42 50H23"/><path fill="#D98E14" '
    'fill-rule="evenodd" d="M40.4 14a6.6 6.6 0 1 0 13.2 0 6.6 6.6 0 1 0-13.2 0m4.1 0a2.5 2.5 0 1 1 '
    '5 0 2.5 2.5 0 1 1-5 0"/><path fill="#5FE8D6" fill-rule="evenodd" d="M10.4 50a6.6 6.6 0 1 0 '
    '13.2 0 6.6 6.6 0 1 0-13.2 0m4.1 0a2.5 2.5 0 1 1 5 0 2.5 2.5 0 1 1-5 0"/></svg>'
)
LEVEL_NOTE = (
    "The level comes from the title, or else from the years of experience that the ad asks for."
    " Without either it counts as Mid."
)
DATA_ROLES = ["data_engineer", "analytics_engineer", "data_analyst", "ml_engineer"]
LABELS = {
    "software_engineer": "Software engineer",
    "data_engineer": "Data engineer",
    "analytics_engineer": "Analytics engineer",
    "data_analyst": "Data analyst",
    "data_scientist": "Data scientist",
    "ml_engineer": "ML engineer",
    "devops_sre": "DevOps / SRE",
    "security": "Security",
    "product_manager": "Product manager",
    "design": "Design",
    "qa_test": "QA / test",
    "it_support": "IT support",
    "hardware_engineer": "Hardware engineer",
    "solutions_engineer": "Solutions engineer",
    "engineering_manager": "Engineering manager",
    "other_engineer": "Other engineering",
    "sales": "Sales",
    "marketing": "Marketing",
    "customer_success": "Customer success",
    "operations": "Operations",
    "finance": "Finance",
    "people_hr": "People / HR",
    "legal": "Legal",
    "other": "Other",
    "all": "All roles",
    "intern": "Intern",
    "junior": "Junior",
    "mid": "Mid",
    "senior": "Senior",
    "staff_principal": "Staff / principal",
    "manager": "Manager",
    "director": "Director",
    "vp_exec": "VP / exec",
    "remote": "Remote",
    "hybrid": "Hybrid",
    "onsite": "On-site",
    "unknown": "Unknown",
    "greenhouse": "Greenhouse",
    "lever": "Lever",
    "ashby": "Ashby",
}


def label(key: str | None) -> str:
    return LABELS.get(key or "", key or "–")


def q(con: Any, sql: str, params: list[Any] | None = None) -> list[tuple[Any, ...]]:
    rows: list[tuple[Any, ...]] = con.execute(sql, params or []).fetchall()
    return rows


def gather(duckdb_path: Path) -> dict[str, Any]:
    import duckdb

    con = duckdb.connect(str(duckdb_path))
    try:
        latest = q(con, "select max(run_date) from history.int_run_calendar")[0][0]
        d: dict[str, Any] = {"latest": latest}
        # "Open roles" is fct_job_postings.is_open everywhere on the page (D-020); this is the
        # same count split into its parts, shown under the headline figures.
        d["open"] = open_roles(con)
        d["day"] = day.facts(con)
        d["kpi"] = (d["open"]["boards_read"],) + q(
            con,
            """select
                count(*) filter (where is_open),
                avg(case when country_code = 'US' then 1.0 else 0 end) filter (where is_open),
                count(*) filter (where is_open and role_family in ('data_engineer',
                    'analytics_engineer','data_analyst','ml_engineer')),
                avg(case when salary_min_usd_annual is not null then 1.0 else 0 end)
                    filter (where is_open and country_code = 'US'),
                avg(case when remote_type = 'remote' then 1.0 else 0 end) filter (where is_open)
            from gold.fct_job_postings""",
        )[0]
        d["tracked"] = q(
            con, "select count(*) from silver.stg_board_runs where run_date = ?", [latest]
        )[0][0]
        d["daily"] = q(
            con,
            """select run_date, count(*) from history.int_postings_daily
               group by 1 order by 1""",
        )
        # Nothing can be new on the first run, and nothing closed before the third (a role closes
        # after two runs without it): those are unknown, not 0.
        d["flows"] = q(
            con,
            """with c as (
                 select run_date, row_number() over (order by run_date) as n
                 from history.int_run_calendar)
               select c.run_date,
                 case when c.n > 1 then (select count(*) from gold.fct_job_postings f
                   where f.first_seen = c.run_date and not f.left_censored) end,
                 case when c.n > 2 then (select count(*) from history.int_posting_spans s
                   where s.close_confirmed_on = c.run_date) end
               from c order by 1""",
        )
        d["repeated"] = q(
            con,
            """select coalesce(sum(n - 1), 0) from (
                 select count(*) as n from gold.fct_job_postings where is_open
                 group by company_name, title, location_raw)""",
        )[0][0]
        d["families"] = q(
            con,
            # largest first, the two collecting groups last: they are not a kind of role
            """select role_family, count(*) from gold.fct_job_postings where is_open
               group by 1 order by case role_family when 'other' then 2
                   when 'other_engineer' then 1 else 0 end, 2 desc, 1""",
        )
        d["taxonomy"] = q(con, "select mode(taxonomy_version) from history.int_title_labels")[0][0]
        d["providers"] = q(
            con,
            # every tracked board, so the bars add up to the open-roles figure
            """select provider, count(distinct company_name) filter (where open_postings > 0),
                 sum(open_postings) from gold.dim_company
               where company_id in (
                   select company_id from silver.stg_board_runs where run_date = ?)
               group by 1 order by 1""",
            [latest],
        )
        d["data_by_family"] = q(
            con,
            """select role_family, count(*),
                 median((salary_min_usd_annual + salary_max_usd_annual) / 2)
                     filter (where country_code = 'US'),
                 avg(case when remote_type = 'remote' then 1.0 else 0 end)
               from gold.mart_data_roles where is_open group by 1""",
        )
        d["data_daily"] = q(
            con,
            """select run_date, role_family, count(*) from history.int_postings_daily
               where role_family in ('data_engineer','analytics_engineer','data_analyst',
                   'ml_engineer') group by 1, 2 order by 1, 2""",
        )
        d["data_seniority"] = q(
            con,
            """select seniority, count(*) from gold.mart_data_roles where is_open
               group by 1 order by 2 desc, 1""",
        )
        d["data_states"] = q(
            con,
            """select state_code, count(*) from gold.mart_data_roles
               where is_open and country_code = 'US' and state_code is not null
               group by 1 order by 2 desc, 1 limit 10""",
        )
        d["salary"] = q(
            con,
            """select role_family, p25_usd, median_usd, p75_usd, postings_with_salary
               from gold.mart_salary_bands
               where seniority = 'all' and role_family <> 'all' and postings_with_salary >= 20
               order by median_usd desc, role_family""",
        )
        d["salary_seniority"] = q(
            con,
            """select seniority, p25_usd, median_usd, p75_usd, postings_with_salary
               from gold.mart_salary_bands
               where role_family = 'all' and seniority <> 'all' and postings_with_salary >= 20
               order by median_usd, seniority""",
        )
        d["days_bands"] = q(
            con,
            """select band, closed_postings, share, median_days_open
               from gold.mart_days_open_bands where role_family = 'all' order by band_order""",
        )
        # A board can give an old job a new date: a role is at least as old as the first run that
        # saw it.
        d["age_bands"] = q(
            con,
            """with o as (
                 select datediff('day', least(cast(published_at as date), first_seen), ?) as age
                 from gold.fct_job_postings where is_open and published_at is not null)
               select band, n from (
                 select case when age <= 7 then '0-7' when age <= 14 then '8-14'
                   when age <= 30 then '15-30' when age <= 60 then '31-60'
                   when age <= 90 then '61-90' else '91+' end as band, count(*) as n,
                   min(age) as k
                 from o group by 1) order by k""",
            [latest],
        )
        d["age_median"] = q(
            con,
            """select median(datediff('day', least(cast(published_at as date), first_seen), ?))
               from gold.fct_job_postings where is_open and published_at is not null""",
            [latest],
        )[0][0]
        d["companies"] = q(
            con,
            # two job boards of one company are one line
            """select company_name, provider, sum(open_postings), sum(open_us_postings)
               from gold.dim_company group by 1, 2 order by 3 desc, 1, 2 limit 25""",
        )
    finally:
        con.close()
    return d


def _kpi(label_: str, value: str, sub: str = "") -> str:
    sub_html = f' <span class="sub">{escape(sub)}</span>' if sub else ""
    return (
        f'<li class="kpi"><span class="label">{escape(label_)}</span> '
        f'<span class="value">{escape(value)}</span>{sub_html}</li>'
    )


def _files(out_dir: Path) -> dict[str, Any]:
    """What is really there to link to: the monthly files (D-026) and the model documentation."""
    index = out_dir / "data" / "index.json"
    files = json.loads(index.read_text())["files"] if index.exists() else []
    return {
        "months": [f for f in files if (out_dir / "data" / f["name"]).exists()],
        "docs": (out_dir / "dbt-docs" / "index.html").exists(),
    }


def _downloads(months: list[dict[str, Any]]) -> str:
    items = [
        f'<li><a href="data/{escape(f["name"])}" download>Jobs seen in '
        f"{date.fromisoformat(f['name'][-15:-8] + '-01'):%B %Y}</a> "
        f"(Parquet, {f['size'] / 1_000_000:.1f} MB)</li>"
        for f in months
    ]
    items += [
        f'<li><a href="{REPO_URL}/releases">All months and past files</a> (Parquet, GitHub)</li>',
        f'<li><a href="{REPO_URL}/tree/main/public/summary">Summary tables</a> (CSV, GitHub): open '
        "roles by week, state, role and company, pay by role and level</li>",
    ]
    return f"<ul>{''.join(items)}</ul>"


def next_run(d: date) -> date:
    return d + timedelta(days=1)


def slot() -> str:
    minute, hour = schedule.CRONS[0].split()[:2]
    return f"{int(hour):02d}:{int(minute):02d}"


# The page cannot be made again on a day whose run was held, late or lost: what is on the site is
# the last good page (D-033). So the reader's own clock says it, with the two sentences written
# here; without scripts the sentence about the next run says what an old date means.
LATE_JS = """(function () {
  var p = document.getElementById("late");
  var due = 1 + Math.floor((Date.now() - Date.parse(p.dataset.due)) / 864e5);
  if (!(due >= 1)) return;
  p.textContent = due < 2 ? p.dataset.late : p.dataset.old.replace("{n}", due);
  p.hidden = false;
})();"""


def late_note(d: date) -> str:
    """The hidden line that the script shows from two hours after the next run was due."""
    after = next_run(d)
    hours, minutes = (int(x) for x in slot().split(":"))
    due = f"{after}T{hours + int(schedule.ON_TIME.total_seconds() // 3600):02d}:{minutes:02d}:00Z"
    late = (
        f"The run of {day_month(after)} is not in yet: it is late or was held back. "
        f"These are still the numbers of {day_month(d)}."
    )
    old = (
        "The last {n} runs are not in: each is late, failed or was held back. These are still "
        f"the numbers of {day_month(d)}."
    )
    return (
        f'<p class="note look" id="late" role="status" hidden data-due="{due}" '
        f'data-late="{escape(late)}" data-old="{escape(old)}"></p>\n<script>{LATE_JS}</script>'
    )


def render(
    d: dict[str, Any],
    st: dict[str, Any],
    runs: list[dict[str, Any]] | None = None,
    files: dict[str, Any] | None = None,
) -> str:
    latest: date = d["latest"]
    on_long = long_day(latest)
    boards_read, open_now, us_share, data_open, salary_share, remote_share = d["kpi"]
    breakdown = d.get("open") or {}
    recon = open_roles_line(breakdown) if breakdown.get("open_roles") == open_now else ""
    facts = d.get("day") or {}
    gone = int(breakdown.get("boards_gone") or st.get("boards_gone") or 0)
    boards = int(d.get("tracked") or st.get("companies_tracked") or boards_read)
    boards_there = boards - gone
    hiring = int(breakdown.get("companies_hiring") or 0)
    where = at_companies({"companies_hiring": hiring}, boards_there)
    notes = day.notes(facts, runs)
    big = "".join(f'<p class="note look">{escape(n.text)}</p>' for n in notes if n.big)
    small = "".join(f"<li>{escape(n.text)}</li>" for n in notes if not n.big)
    files = files or {}

    days = [(str(r[0]), float(r[1])) for r in d["daily"]]
    flows_new = [(str(r[0]), float(r[1])) for r in d["flows"] if r[1] is not None]
    flows_closed = [(str(r[0]), float(r[2])) for r in d["flows"] if r[2] is not None]
    first = min([r[0] for r in d["flows"]], default=latest)
    without = [date.fromisoformat(x) for x in facts.get("days_without_a_run", [])]
    lost = int(st.get("missed_runs") or 0)

    kpis = "".join(
        [
            _kpi("Open roles", c.fmt_int(open_now), f"on {on_long}"),
            _kpi(
                "Companies hiring" if hiring else "Job boards",
                c.fmt_int(hiring or boards_there),
                f"{c.fmt_int(boards_read)} of {c.fmt_int(boards_there)} job boards read",
            ),
            _kpi("Open roles in the US", c.fmt_pct(us_share), "of all open roles"),
            _kpi("US roles with salary", c.fmt_pct(salary_share), "of the open US roles"),
            _kpi(
                "Open data roles",
                c.fmt_int(data_open),
                "data, analytics and ML engineers, data analysts",
            ),
            _kpi(
                "Daily runs delivered",
                f"{c.fmt_int(st.get('runs_published'))} of {c.fmt_int(st.get('days_running'))}",
                f"{count(lost, 'day')} without new data" if st else "",
            ),
        ]
    )

    balance = day.balance(facts)
    lines = [
        f"The {c.fmt_int(open_now)} open roles: {recon}." if recon else "",
        f"Since the run before: {balance}." if balance else "",
        f"{c.fmt_pct(remote_share)} of the open roles are remote.",
        f"Each ad counts as one role. {c.fmt_int(d['repeated'])} open ads repeat the company, title "
        "and place of another one, and an ad that only collects applications for later counts too."
        if d.get("repeated") is not None
        else "",
        f"{gone} of the {boards:,} job boards on the list no longer exist." if gone else "",
    ]
    how = "".join(f"<li>{escape(x)}</li>" for x in lines if x) + small

    gap_note = (
        f" There are no numbers of {days_listed(without)}: the new and closed roles of the run "
        "after cover the days in between too."
        if without
        else ""
    )
    trends = (
        '<div class="grid">'
        '<div class="panel">'
        + c.line([("Listed", days, "good")], caption="Postings listed per run")
        + c.table(
            ["Run date", "Postings listed"],
            [(x, c.fmt_int(y)) for x, y in days],
            caption="Table: postings listed per run",
            numeric={1},
        )
        + "</div>"
        '<div class="panel">'
        + (
            c.line(
                [("New roles", flows_new, "good"), ("Closed roles", flows_closed, "look")],
                caption="New and closed roles per run",
            )
            if flows_new
            else '<p class="empty">New roles are counted from the second run on, closed roles '
            "from the third.</p>"
        )
        + c.table(
            ["Run date", "New", "Closed"],
            [(str(r[0]), c.fmt_int(r[1]), c.fmt_int(r[2])) for r in d["flows"]],
            caption="Table: new and closed roles per run",
            numeric={1, 2},
        )
        + '<p class="section-note">New: seen for the first time in this run. Closed: missing from'
        " two runs in a row that read its board, counted on the day of the second. Roles already"
        " open on a board's first run do not count as new."
        f"{escape(gap_note)}</p>"
        "</div></div>"
    )

    fam_rows = [(label(f), float(n), c.fmt_int(n)) for f, n in d["families"]]
    families = (
        '<div class="grid"><div class="panel">'
        + c.hbars(
            fam_rows,
            caption="Open roles by role family",
            highlight={label(f) for f in DATA_ROLES},
            highlight_label="data role",
            first=10,
            what="role families",
        )
        + "</div>"
        '<div class="panel">'
        + c.hbars(
            [
                (
                    label(p),
                    float(o or 0),
                    f"{c.fmt_int(o)} · {count(int(n), 'company', 'companies')}",
                )
                for p, n, o in d["providers"]
            ],
            caption="Open roles by job-board provider",
        )
        + '<p class="section-note">Companies: those with an open role there.</p>'
        + "</div></div>"
    )

    by_fam = {r[0]: r for r in d["data_by_family"]}
    data_rows = [
        (
            label(f),
            float(by_fam[f][1]) if f in by_fam else 0.0,
            c.fmt_int(by_fam[f][1]) if f in by_fam else "0",
        )
        for f in DATA_ROLES
    ]
    data_daily: dict[str, dict[str, float]] = {}
    for run_date, fam, n in d["data_daily"]:
        data_daily.setdefault(fam, {})[str(run_date)] = float(n)
    multiples = "".join(
        '<div class="panel">'
        + c.line(
            [("Listed", [(x, data_daily.get(f, {}).get(x, 0.0)) for x, _ in days], "good")],
            caption=f"{label(f)}: postings listed per run",
            height=140,
        )
        + "</div>"
        for f in DATA_ROLES
    )
    data_section = (
        '<div class="grid three"><div class="panel">'
        + c.hbars(data_rows, caption=f"Open data roles on {on_long}, all countries")
        + c.table(
            ["Role", "Open", "Median US salary", "Remote"],
            [
                (
                    label(f),
                    c.fmt_int(by_fam[f][1]),
                    c.fmt_usd(by_fam[f][2]),
                    c.fmt_pct(by_fam[f][3]),
                )
                for f in DATA_ROLES
                if f in by_fam
            ],
            caption="Table: open data roles, pay and remote share",
            numeric={1, 2, 3},
        )
        + '<p class="section-note">Median US salary: the open US roles that state a salary, middle'
        " of the yearly range.</p></div>"
        '<div class="panel">'
        + c.hbars(
            [(label(s), float(n), c.fmt_int(n)) for s, n in d["data_seniority"]],
            caption="Open data roles by level",
        )
        + f'<p class="section-note">{LEVEL_NOTE}</p></div>'
        '<div class="panel">'
        + c.hbars(
            [(s, float(n), c.fmt_int(n)) for s, n in d["data_states"]],
            caption="Open US data roles: the ten states with the most"
            + (
                " (DC is the city of Washington)"
                if any(s == "DC" for s, _ in d["data_states"])
                else ""
            )
            if len(d["data_states"]) == 10
            else "Open US data roles by state",
        )
        + "</div></div>"
        f'<div class="grid">{multiples}</div>'
        + c.table(
            ["Run date", *(label(f) for f in DATA_ROLES)],
            [
                (x, *(c.fmt_int(data_daily.get(f, {}).get(x, 0)) for f in DATA_ROLES))
                for x, _ in days
            ],
            caption="Table: data postings listed per run",
            numeric={1, 2, 3, 4},
        )
    )

    sal = d["salary"]
    sal_sen = d["salary_seniority"]
    allv = [v for r in sal + sal_sen for v in (r[1], r[3]) if v is not None]
    lo = (min(allv) // 20000) * 20000 if allv else 0
    hi = (max(allv) // 20000 + 1) * 20000 if allv else 1
    headers = ["Lower quarter", "Median", "Upper quarter", "Roles"]

    def pay_rows(rows: list[tuple[Any, ...]]) -> list[tuple[str, ...]]:
        return [
            (label(r[0]), c.fmt_usd(r[1]), c.fmt_usd(r[2]), c.fmt_usd(r[3]), c.fmt_int(r[4]))
            for r in rows
        ]

    salary_section = (
        '<p class="section-note">US roles that state a salary, in US dollars per year: all roles'
        f" seen since {long_day(first)}, open or not. The bar is the middle half of the salaries;"
        " the dark mark and the amount are the median.</p>"
        '<div class="grid"><div class="panel">'
        + c.ranges(
            [(label(r[0]), r[1], r[2], r[3], int(r[4])) for r in sal],
            caption="US salaries by role, all roles seen",
            lo=lo,
            hi=hi,
            first=10,
            what="roles",
        )
        + c.table(
            ["Role", *headers],
            pay_rows(sal),
            caption="Table: US salaries by role",
            numeric={1, 2, 3, 4},
        )
        + '</div><div class="panel">'
        + c.ranges(
            [(label(r[0]), r[1], r[2], r[3], int(r[4])) for r in sal_sen],
            caption="US salaries by level, all roles seen",
            lo=lo,
            hi=hi,
        )
        + c.table(
            ["Level", *headers],
            pay_rows(sal_sen),
            caption="Table: US salaries by level",
            numeric={1, 2, 3, 4},
        )
        + '<p class="section-note">Each salary is the middle of the range in the ad. An hourly rate'
        " counts 2,080 times, for part-time jobs too, so their pay is that of a full year. Other"
        " currencies are converted at the ECB rate of the day the role was first seen. A quarter"
        " of the salaries is below the lower quarter, a quarter above the upper one. Roles that are"
        " no longer open count here, so a median can differ from the one under Data roles. Groups"
        " with fewer than"
        f" 20 salaries are left out. {LEVEL_NOTE}</p></div></div>"
    )

    bands = d["days_bands"]
    closed_total = sum(int(b[1]) for b in bands)
    history = (latest - first).days
    if closed_total:
        while len(bands) > 1 and not bands[-1][1]:  # longer than the history can show yet
            bands = bands[:-1]
        days_open = (
            c.columns(
                [(b[0], float(b[1]), c.fmt_pct(b[2])) for b in bands],
                caption=f"Days that closed roles were open (median {c.fmt_int(bands[0][3])} days, "
                f"{closed_total:,} roles)",
            )
            + '<p class="section-note">Only roles that opened after the first run'
            f" ({long_day(first)}) and have closed since. The history is {history} days long, so"
            " roles that stay open for longer are missing here and the median is too low.</p>"
        )
    else:
        days_open = (
            '<p class="empty">No closed roles with a known opening date yet: roles already'
            " open on the first run are left out, so this fills in with time.</p>"
        )
    aged = sum(int(n) for _, n in d["age_bands"])
    age = c.columns(
        [(b, float(n), c.fmt_int(n)) for b, n in d["age_bands"]],
        caption=f"Age of the open roles in days (median {c.fmt_int(d['age_median'])}, "
        f"{aged:,} roles with a date)",
    )
    days_section = (
        f'<div class="grid"><div class="panel">{days_open}</div>'
        f'<div class="panel">{age}<p class="section-note">Days since the job board says the role'
        " was published or created, or since the first run that saw it when that is"
        " earlier.</p></div></div>"
    )

    def company_rows(rows: list[tuple[Any, ...]]) -> str:
        return (
            '<div class="table-wrap"><table>'
            '<thead><tr><th scope="col">Company</th><th scope="col">Job board</th>'
            '<th scope="col" class="num">Open roles</th><th scope="col" class="num">In the US</th>'
            "</tr></thead><tbody>"
            + "".join(
                f"<tr><td>{escape(n)}</td><td>{escape(label(p))}</td>"
                f'<td class="num">{c.fmt_int(o)}</td><td class="num">{c.fmt_int(u)}</td></tr>'
                for n, p, o, u in rows
            )
            + "</tbody></table></div>"
        )

    top = d["companies"]
    company_table = f'<div class="data-table">{company_rows(top[:10])}' + (
        f'<details class="more"><summary>Show {len(top) - 10} more companies</summary>'
        f"{company_rows(top[10:])}</details></div>"
        if len(top) > 12
        else f"{company_rows(top[10:])}</div>"
        if len(top) > 10
        else "</div>"
    )

    nav = "".join(
        f'<li><a href="#{a}">{t}</a></li>'
        for a, t in [
            ("overview", "Overview"),
            ("trends", "Hiring trends"),
            ("families", "Role families"),
            ("data-roles", "Data roles"),
            ("salary", "Salaries"),
            ("days-open", "Days open"),
            ("companies", "Companies"),
            ("download", "Download"),
            ("about", "About the data"),
        ]
    )
    sched_text = schedule_text(runs or [], st)
    late_note_text = f"<p>{escape(sched_text)}</p>" if sched_text else ""
    list_text = (
        f"<p>Companies: the list has {boards:,} job boards. They were picked by a rule before the"
        " first run: at least half of the jobs with a known country in the US, and at least 40%"
        " technical titles. The rule also let in some that are hardly tech companies, such as a"
        ' therapy provider and a security service. <a href="'
        f'{REPO_URL}/blob/main/docs/sources.md">The whole list</a>.</p>\n'
    )
    docs = (
        ' How the tables are built: <a href="dbt-docs/index.html">dbt docs</a>.'
        if files.get("docs")
        else ""
    )
    description = (
        f"Every open job {where}, read once a day from their public Greenhouse, Lever and Ashby "
        "job boards: hiring trends, data roles, salaries and days open."
        if hiring
        else f"Every open job {where}, read once a day: hiring trends, data roles, salaries and "
        "days open."
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>US tech hiring data, checked every day</title>
<meta name="description" content="{escape(description)}">
<link rel="canonical" href="{PAGE_URL}">
<meta name="theme-color" content="#FFFFFF">
<link rel="preload" href="assets/fonts/plus-jakarta-sans-latin-400-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="preload" href="assets/fonts/plus-jakarta-sans-latin-700-normal.woff2" as="font" type="font/woff2" crossorigin>
<link rel="stylesheet" href="assets/site.css">
<link rel="icon" href="assets/favicon.ico" sizes="32x32">
<link rel="icon" href="assets/icon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="assets/apple-touch-icon.png">
<link rel="manifest" href="assets/site.webmanifest">
<meta property="og:type" content="website">
<meta property="og:site_name" content="SteadyData">
<meta property="og:url" content="{PAGE_URL}">
<meta property="og:title" content="US tech hiring data, checked every day">
<meta property="og:description" content="{escape(description)}">
<meta property="og:image" content="{PAGE_URL}assets/og.png">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="US tech hiring data, checked every day. Built by SteadyData">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="US tech hiring data, checked every day">
<meta name="twitter:description" content="{escape(description)}">
<meta name="twitter:image" content="{PAGE_URL}assets/og.png">
</head>
<body>
<a class="skip" href="#main">Skip to content</a>
<div class="wrap">
<div class="topbar">
<a class="brand" href="https://steadydata.co">{MARK}<span>US tech hiring data</span></a>
<span class="by">Built by SteadyData</span>
</div>
<header class="hero">
<h1>US tech hiring data, checked every day</h1>
<p class="lede">Every open job {where} in one table: title, place, pay and dates. Read once a day from public job boards and free to download for non-commercial use.</p>
<p class="actions"><a class="button" href="#download">Download the data</a> <a class="button second" href="{STEADYDATA_CONTACT}">Free sample for your own sites</a></p>
<p class="status"><span class="dot {"look" if big else "good"}" aria-hidden="true"></span><span>Numbers of {on_long}. The next run is due on {day_month(next_run(latest))} at {slot()} UTC; if it is late or held back, these numbers stay.</span></p>
{big}{late_note(latest)}
</header>
</div>
<nav class="sections" aria-label="Sections"><div class="wrap"><ul>{nav}</ul></div></nav>
<main id="main">
<section id="overview" class="wrap" aria-labelledby="h-overview"><h2 id="h-overview" class="skip">Overview</h2><ul class="kpis" role="list">{kpis}</ul>
<details class="how"><summary>How these numbers are counted</summary><ul>{how}</ul></details></section>
<div class="band"><section id="trends" class="wrap" aria-labelledby="h-trends"><h2 id="h-trends">Hiring trends</h2><p class="section-note">Every point is one daily run. Postings listed are the ones a run saw on the boards it read; open roles also keep postings missing once and postings on boards not read in that run.</p>{trends}</section></div>
<section id="families" class="wrap" aria-labelledby="h-families"><h2 id="h-families">Role families</h2><p class="section-note">Open roles on {on_long}, sorted into families by the words of the title (rules of {escape(str(d["taxonomy"]))}). Other engineering holds the engineering jobs of another kind (civil, process, structures) or of no stated kind. Other holds the titles that fit no family.</p>{families}</section>
<div class="band"><section id="data-roles" class="wrap" aria-labelledby="h-data"><h2 id="h-data">Data roles</h2><p class="section-note">Data engineers, analytics engineers, data analysts and ML engineers.</p>{data_section}</section></div>
<section id="salary" class="wrap" aria-labelledby="h-salary"><h2 id="h-salary">Salaries</h2>{salary_section}</section>
<div class="band"><section id="days-open" class="wrap" aria-labelledby="h-days"><h2 id="h-days">Days open</h2>{days_section}</section></div>
<section id="companies" class="wrap" aria-labelledby="h-companies"><h2 id="h-companies">Companies</h2><p class="section-note">The {len(top)} companies with the most open roles on {on_long}.</p>{company_table}</section>
<div class="band"><section id="download" class="wrap" aria-labelledby="h-download"><h2 id="h-download">Download</h2>
<div class="panel"><p>One row per job, the closed ones too: company, title, role family, level, place, remote or not, pay, first and last day seen, and a link to the ad.</p>
{_downloads(files.get("months", []))}
<p>A job seen in two months is in both files. To put files together, keep the newer row of each <code>posting_key</code>.</p>
<p>Free for non-commercial use under <a href="{REPO_URL}/blob/main/LICENSE-DATA.md">CC BY-NC 4.0</a>, with attribution to SteadyData. Every column is explained in the <a href="{REPO_URL}#data-dictionary">data dictionary</a>.{docs}</p></div></section></div>
<section id="about" class="wrap" aria-labelledby="h-about"><h2 id="h-about">About the data</h2>
<div class="panel"><p>Source: the official public job-board APIs of Greenhouse, Lever and Ashby, one request per board per day plus a spot check and a few second tries. Kept are title, company, department, place, remote or not, pay, dates and the link to the ad. The text of an ad is read in memory only, to find pay, remote work and years of experience, and is never stored. Personal data is never stored.</p>
{list_text}<p>Checks: every run reads some jobs, drawn by lot, a second time from another official address and compares title and place. A run that looks wrong is held back, and the last good data stays up.</p>
{late_note_text}
<p>Opt-out: email <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a> and a company's postings are removed within 24 hours.</p></div></section>
<section class="wrap" aria-labelledby="cta-h">
<div class="card cta">
<div><h2 id="cta-h">Want this for your own sites?</h2>
<p>SteadyData builds custom data feeds like this one for your own target sites: a free sample of up to 1,000 rows within 48 hours, then a fixed quote. No sales calls needed. Everything by email.</p></div>
<a class="button" href="{STEADYDATA_CONTACT}">Get a free sample</a>
</div>
</section>
</main>
<footer><div class="wrap">
<p>Numbers come from daily runs. Every run that was started, a held or failed one too, is in the <a href="{REPO_URL}/blob/main/public/runs.jsonl">run log</a>; the <a href="{REPO_URL}/blob/main/public/status.json">status file</a> counts the days without new data. Code and method: <a href="{REPO_URL}">GitHub</a>.</p>
<p>License: code under the <a href="{REPO_URL}/blob/main/LICENSE">PolyForm Noncommercial License 1.0.0</a>; data under <a href="{REPO_URL}/blob/main/LICENSE-DATA.md">CC BY-NC 4.0</a>, with attribution to SteadyData. For commercial use, email <a href="mailto:{CONTACT_EMAIL}">{CONTACT_EMAIL}</a>.</p>
<p class="author">Built and maintained by Siddharth Kumar, Founder of SteadyData · <a href="{STEADYDATA}">steadydata.co</a></p>
</div></footer>
</body>
</html>
"""


def build(duckdb_path: Path, public_dir: Path, out_dir: Path) -> Path:
    data = gather(duckdb_path)
    status_path = public_dir / "status.json"
    st = json.loads(status_path.read_text()) if status_path.exists() else {}
    runs_path = public_dir / "runs.jsonl"
    runs = (
        [json.loads(x) for x in runs_path.read_text().splitlines() if x.strip()]
        if runs_path.exists()
        else []
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    assets = out_dir / "assets"
    if assets.exists():
        shutil.rmtree(assets)
    shutil.copytree(ASSETS, assets)
    index = out_dir / "index.html"
    index.write_text(render(data, st, runs, _files(out_dir)), encoding="utf-8")
    (out_dir / ".nojekyll").write_text("")
    return index
