"""Render README.md (and the dataset card) from templates and real run outputs.

Called by every daily run after publishing (``jobpipe readme``), so numbers that grow
(days running, rows, runs) are never hard-coded: they come from ``public/`` files or
from shields.io badges that read ``public/badges/*.json``.

The owner's wording rule: no public text uses a word in ``BANNED`` ("free sample" is
the one allowed use of "sample"). ``check_rendered`` fails the render on one, in the
templates' own words and in the rendered files; the companies' own text (names, job
titles, locations of the real rows) is theirs and is left out of that check.
"""

from __future__ import annotations

import re
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from urllib.parse import quote

import jinja2
import yaml

from jobpipe.plain import whole
from jobpipe.readme_data import ReadmeData, load

ROOT_TEMPLATES = Path("templates")
TEMPLATES = ("README.md.j2", "dataset-card.md.j2")
# In the README's own words only: a company may well write "Program Manager (start TBD)".
FORBIDDEN = ("{{", "{%", "<!--", "TODO", "TBD", "lorem", "placeholder", "XXX")
BANNED = re.compile(
    r"\b(?:exampl\w*|sampl\w*|illustrative|synthetic|invented|dumm(?:y|ies)|"
    r"placeholders?|mock\s+data|demo\s+data|fakes?|lorem)\b",
    re.IGNORECASE,
)
ALLOWED = re.compile(r"\bfree\s+samples?\b", re.IGNORECASE)

WORKTYPE = {"remote": "Remote", "hybrid": "Hybrid", "onsite": "On-site", "unknown": "Not stated"}


def _num(v: Any) -> str:
    try:
        return whole(float(v))
    except (TypeError, ValueError):
        return "0"


def _short(s: Any, n: int) -> str:
    text = " ".join(str(s).split()).replace("|", "/").replace("<", "‹")
    return text if len(text) <= n else text[: n - 1].rstrip(" ,-–") + "…"


def _salary(row: dict[str, str]) -> str:
    lo, hi = row.get("salary_min_usd_annual"), row.get("salary_max_usd_annual")
    if not lo:
        return "Not published"
    lo_f, hi_f = float(lo), float(hi or lo)
    return f"${whole(lo_f)} to ${whole(hi_f)}" if hi_f != lo_f else f"${whole(lo_f)}"


def _example(name: str, value: Any) -> str:
    if value is None or value == "":
        return {
            "closed_on": "empty while the job is open",
            "close_confirmed_on": "empty while the job is open",
        }.get(name, "empty")
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, float):
        return f"{value:.0f}" if value.is_integer() else f"{value}"
    text = str(value).replace("|", "/")
    if name == "job_url":
        return f"[link]({text})"
    if name in ("posting_key", "company_id"):
        return f"`{text[:12]}…`"
    return _short(text, 48)


PLAIN_TYPES = {
    "varchar": "text", "double": "number", "integer": "whole number", "boolean": "yes / no",
    "date": "date", "timestamp with time zone": "date and time (UTC)",
}  # fmt: skip
PLAIN_MEANINGS = {
    "posting_key": "Unique ID of the job posting in this dataset",
    "provider": "Job-board software the company uses: Greenhouse, Lever or Ashby",
    "board": "The company's board name on that job board",
    "company_id": "Unique ID of the company in this dataset",
    "company_name": "Company name",
    "posting_id": "The job board's own ID for the posting",
    "title": "Job title as the company wrote it",
    "role_family": "Role type worked out from the title (e.g. data engineer)",
    "seniority": "Level (intern to VP) from the title, or else from the years of experience the ad "
    "asks for; mid without either",
    "seniority_source": "Where the level came from: the title, the job ad text, or a default",
    "department": "Department or team as published",
    "location_raw": "Main location as the company wrote it",
    "country_code": "Country code (US, GB …); empty if unknown",
    "state_code": "US state code, for US jobs",
    "city": "City, when it can be read from the location; the first one when it names several",
    "remote_type": "Remote, hybrid, on-site, or not stated",
    "employment_type": "Full-time, part-time, contract, internship, temporary, or not stated",
    "salary_min": "Lowest salary as published, in its own currency and period",
    "salary_max": "Highest salary as published",
    "salary_currency": "Currency of the published salary",
    "salary_period": "Whether the published salary is per year, month, week, day or hour",
    "salary_min_annual": "Lowest salary as a full year's amount (an hour counts 2,080 times, "
    "for part-time jobs too)",
    "salary_max_annual": "Highest salary as a full year's amount, worked out in the same way",
    "salary_min_usd_annual": "Lowest yearly salary in US dollars",
    "salary_max_usd_annual": "Highest yearly salary in US dollars",
    "salary_source": "Where the salary came from: the job board's salary field or the ad text",
    "fx_rate_date": "Date of the official exchange rate used for the dollar conversion",
    "job_url": "Link to the original posting",
    "published_at": "When the job board says the posting was published or created",
    "first_seen": "First day the job was seen",
    "last_seen": "Last day the job was seen",
    "closed_on": "First day the job was missing (counted as closed once two runs in a row have "
    "read its board without it)",
    "close_confirmed_on": "Day the job was counted as closed: the second of those two runs",
    "is_open": "Whether the job was open in the run that wrote the file",
    "days_open": "Days the job has been open so far, or was open in total",
    "left_censored": "Yes if the job was already open on the first day it was tracked",
    "version_count": "How many times the title, location or salary changed, plus one",
    "taxonomy_version": "Version of the rules used for role type and level",
    "board_gone_on": "Day from which the company's job board no longer exists; the job then counts "
    "neither as open nor as closed",
    "salary_ranges": "How many different pay ranges the ad names (by level, by place, or a total "
    "beside the base); above 1, read the ad before you quote the salary",
}


def dictionary(real: dict[str, Any]) -> list[dict[str, str]]:
    from jobpipe.contracts import parse

    cols = parse().get("fct_job_postings", [])
    return [
        {
            "name": name,
            "type": PLAIN_TYPES.get(dtype, dtype),
            "meaning": PLAIN_MEANINGS.get(name, meaning.replace("|", "/")),
            "real_value": _example(name, real.get(name)),
        }
        for name, dtype, meaning in cols
    ]


def context(d: ReadmeData, cfg: dict[str, Any]) -> dict[str, Any]:
    ch = {r["kind"]: r for r in d.changes}
    first_day = "first_day" in ch or not d.changes
    run = d.last_run
    ing = d.last_read.get("ingest") or {}
    # the latest real spot-check result (from the newest run that ran one)
    spot: dict[str, Any] = {}
    spot_date = ""
    for r in reversed(d.runs):
        sc = (r.get("ingest") or {}).get("spot_check") or {}
        if sc.get("checked"):
            spot, spot_date = sc, r.get("run_date", "")
            break
    dbt = run.get("dbt") or {}
    raw = f"https://raw.githubusercontent.com/{cfg['public_repo']}/{cfg['branch']}/public/badges"

    def badge(name: str) -> str:
        return "https://img.shields.io/endpoint?url=" + quote(f"{raw}/{name}.json", safe="")

    sample_names = ", ".join(_cell(r["company_name"]) for r in d.sample[:3])
    return {
        "cfg": cfg,
        "badge": badge,
        "at_companies": d.at_companies,
        "not_published": d.not_published,
        "notes": d.notes,
        "open_jobs": d.open_jobs,
        "open_line": d.open_line,
        "run_date": d.run_date,
        "minutes": d.minutes,
        "real_rows": d.sample,
        "first_day": first_day,
        "prev_date": ch.get("new_total", {}).get("detail", ""),
        "new_total": ch.get("new_total", {}).get("count", 0),
        "closed_total": ch.get("closed_total", {}).get("count", 0),
        "closed_known": not d.day or d.day.get("closed") is not None,
        "read_date": d.last_read.get("run_date") or d.run_date,
        "salary_changed": ch.get("salary_changed", {}).get("count", 0),
        "title_changed": ch.get("title_changed", {}).get("count", 0),
        "most_new": [
            f"{_cell(r['company'])} ({r['count']})" for r in d.changes if r["kind"] == "most_new"
        ],
        "most_closed": [
            f"{_cell(r['company'])} ({r['count']})" for r in d.changes if r["kind"] == "most_closed"
        ],
        "spot": spot,
        "spot_date": spot_date,
        "q": d.quality,
        "invalid": ing.get("invalid_postings", 0),
        "boards_ok": d.boards_read,
        "boards": d.boards,
        "boards_there": d.boards_there,
        "boards_gone": d.boards_gone,
        "requests": ing.get("requests") or ing.get("boards", 0),
        "tests": dbt.get("pass", 0),
        "dbt_tests": dbt.get("pass", 0),
        "by_provider": d.boards_by_provider,
        "delivered": d.runs_delivered[0],
        "due": d.runs_delivered[1],
        "sched": d.schedule_note(),
        "sched_text": d.schedule_text,
        "on_time": d.on_time,
        "hf": d.hf_uploaded,
        "incidents": d.incidents,
        "dictionary": dictionary(d.example),
        "hero_alt": (
            f"Animation: open tech jobs are spread across {d.boards_there:,} company job boards; "
            f"one daily run collects them into one table (real rows: {sample_names}); result: "
            f"{d.open_jobs:,} open roles {d.at_companies} on {d.run_date}"
        ),
        "pipeline_alt": (
            "Animation of the pipeline: source (3 public job-board APIs), collect (Python), check "
            "(dbt and pytest), store (DuckDB), deliver ("
            + ("GitHub, Hugging Face" if d.hf_uploaded else "GitHub")
            + f"); {d.boards_read:,} job boards in about {whole(d.minutes)} minutes, once a day"
        ),
        "data_roles_alt": f"Bar chart of open data roles on {d.run_date}: "
        + ", ".join(
            f"{r['role_family'].replace('_', ' ')} {int(r['open_roles']):,}" for r in d.data_roles
        ),
        "dashboard_alt": (
            "The top of the live dashboard when the picture was taken: open roles, companies, "
            "US and data roles, salaries and daily runs delivered"
        ),
        "maintenance_alt": (
            "Animation: one square per run, amber for a held or failed run; a real incident "
            f"and what was changed; then the job boards read on {d.run_date}"
        ),
        "lineage_alt": (
            "dbt lineage graph: raw inputs feed cleaned staging models, then history models, "
            "then the published marts"
        ),
    }


def _cell(value: Any) -> str:
    """A company's own text in the page: "US | Remote" would open a new column of a table, a
    bracket would end the link around a title, and "<!--" would hide the rest of the page."""
    return re.sub(r"([\[\]])", r"\\\1", _short("" if value is None else value, 500))


def environment() -> jinja2.Environment:
    env = jinja2.Environment(
        loader=jinja2.FileSystemLoader(str(ROOT_TEMPLATES)),
        undefined=jinja2.StrictUndefined,
        keep_trailing_newline=True,
        autoescape=False,  # noqa: S701 - renders Markdown, not HTML
    )
    env.filters["num"] = _num
    env.filters["short"] = _short
    env.filters["salary"] = _salary
    env.filters["cell"] = _cell
    env.filters["worktype"] = lambda v: WORKTYPE.get(v, v)
    return env


def banned_words(text: str) -> list[str]:
    """Words of the owner's wording rule in ``text``, as written ("free sample" allowed)."""
    return BANNED.findall(ALLOWED.sub(" ", text))


def data_text(d: ReadmeData) -> list[str]:
    """The companies' own text shown in the README: every value of the real rows, the
    change lists and the dictionary's real posting (names, titles, locations, URLs)."""
    values: list[str] = []
    for row in [*d.sample, *d.changes, d.example]:
        values += [str(v) for v in row.values() if v not in (None, "")]
    # as they stand in the text: whole, cut to the width of a table, with "|" replaced
    cut = [_short(v, 48).rstrip("…") for v in values]
    return [*values, *cut, *(_cell(v) for v in (*values, *cut))]


def template_words(source: str) -> list[str]:
    """Banned words in a template's own text: every branch, Jinja code left out."""
    static = re.sub(r"\{\{.*?\}\}|\{%.*?%\}|\{#.*?#\}", " ", source, flags=re.S)
    return banned_words(static)


def check_rendered(text: str, data: Iterable[str] = ()) -> list[str]:
    problems = []
    if re.search(r"\]\(\s*\)", text):
        problems.append("empty link target")
    # The companies' own text (longest first, so a title is removed before its words).
    owner_text = text
    for value in sorted(set(data), key=len, reverse=True):
        if len(value) >= 3:
            owner_text = owner_text.replace(value, " ")
    problems += [f"contains {w!r}" for w in FORBIDDEN if w.lower() in owner_text.lower()]
    problems += [f"banned word {w!r}" for w in banned_words(owner_text)]
    return problems


def render(root: Path = Path("."), out: Path = Path("README.md")) -> str:
    cfg = yaml.safe_load((ROOT_TEMPLATES / "readme.yml").read_text())
    d = load(root)
    env = environment()
    ctx = context(d, cfg)
    text = env.get_template("README.md.j2").render(**ctx)
    text = re.sub(r"\n{3,}", "\n\n", text)
    card = env.get_template("dataset-card.md.j2").render(**ctx)
    card = re.sub(r"\n{3,}", "\n\n", card)
    # Both files are checked before either is written: a banned word fails the run.
    problems = [
        f"template {name}: banned word {w!r}"
        for name in TEMPLATES
        for w in template_words((ROOT_TEMPLATES / name).read_text(encoding="utf-8"))
    ]
    problems += check_rendered(text, data_text(d))
    problems += [f"dataset card: {p}" for p in check_rendered(card, data_text(d))]
    if problems:
        raise RuntimeError(f"README did not render cleanly: {problems}")
    out.write_text(text, encoding="utf-8")
    Path("docs/dataset-card.md").write_text(card, encoding="utf-8")
    return text


def main() -> int:
    from jobpipe.visuals.build import build_all

    sizes = build_all(Path("assets"))
    render()
    print({"visuals": sizes, "readme": "README.md"})
    return 0


if __name__ == "__main__":
    sys.exit(main())
