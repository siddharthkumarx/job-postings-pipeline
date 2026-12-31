"""Bad days on the page and in the README (D-033): each is told in one plain sentence, and no
"new" or "closed" number is shown that nobody could count."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
from datetime import UTC, date, datetime, timedelta
from html import unescape
from pathlib import Path
from typing import Any

import duckdb
import pytest
import yaml

from jobpipe import fixtures, guards, publish, readme, warehouse
from jobpipe.readme_data import load
from jobpipe.site import build
from tests.test_site import _data

STATUS = {"companies_tracked": 1500, "days_running": 58, "runs_published": 55, "missed_runs": 3,
          "first_run": "2026-11-04", "last_run": "2026-12-31", "last_published": "2026-12-31",
          "last_status": "published"}  # fmt: skip


def board(**kw: Any) -> dict[str, Any]:
    return {"boards": 50, "read": 50, "gone": 0, "doubted": 0, "read_again": 0,
            "unread_since": None} | kw  # fmt: skip


def a_day(**kw: Any) -> dict[str, Any]:
    """A day on which all went well, changed by ``kw``."""
    providers = {"ashby": board(boards=650, read=650), "greenhouse": board(boards=760, read=760),
                 "lever": board()}  # fmt: skip
    return {
        "run_date": "2026-12-31", "run_before": "2026-12-30", "runs": 55,
        "days_without_a_run": [], "open": 60000, "open_before": 60100, "new": 300, "closed": 430,
        "reopened": 30, "on_first_read_boards": 0, "on_gone_boards": 0, "on_returned_boards": 0,
        "providers": providers | kw.pop("providers", {}),
    } | kw  # fmt: skip


def visible(html: str) -> str:
    """What a reader without scripts sees: the text, without the lines that stay hidden."""
    body = html[html.index("<body>") :]
    body = re.sub(r"<script.*?</script>|<p[^>]* hidden[^>]*>.*?</p>", " ", body, flags=re.S)
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", body)).split())


def page(facts: dict[str, Any], runs: list[dict[str, Any]] | None = None) -> str:
    return build.render(_data() | {"day": facts, "latest": date(2026, 12, 31)}, STATUS, runs)


BAD_DAYS = {
    "a day was missed": (
        a_day(run_before="2026-12-29", days_without_a_run=["2026-12-30"]),
        "There is no run of 30 December 2026, so the new and closed roles of 31 December are "
        "those of 2 days.",
    ),
    "three days were missed": (
        a_day(run_before="2026-12-27"),
        "There is no run of 28, 29 and 30 December 2026, so the new and closed roles of "
        "31 December are those of 4 days.",
    ),
    "one provider did not answer": (
        a_day(providers={"lever": board(read=0)}),
        "No Lever job board could be read on 31 December. The roles of its 50 companies are "
        "shown as last seen, and none of them counts as new or closed.",
    ),
    "all lists of a provider came empty": (
        a_day(providers={"lever": board(read=0, doubted=50)}),
        "All Lever job boards came back empty or less than half full on 31 December, which is "
        "taken for a fault. The roles of its 50 companies are shown as last seen, and none of "
        "them counts as new or closed.",
    ),
    "many lists came back half empty": (
        a_day(providers={"ashby": board(boards=650, read=570, doubted=80)}),
        "80 Ashby job boards listed less than half of their roles on 31 December. So many at "
        "once are taken for a fault: their roles are shown as last seen, and none counts as "
        "closed.",
    ),
    "many companies are missing": (
        a_day(providers={"greenhouse": board(boards=760, read=660)}),
        "100 job boards could not be read on 31 December. The roles on them are shown as last "
        "seen, and none counts as new or closed.",
    ),
    "many companies are back": (
        a_day(providers={"lever": board(read_again=50, unread_since="2026-12-27")}),
        "50 job boards answered again after a time without an answer (the longest since "
        "27 December). What opened or closed there in between counts on 31 December.",
    ),
    "a large fall": (
        a_day(open=48000, open_before=60000, new=100, closed=12130),
        "There are 20% fewer open roles than on 30 December, a large change for one run.",
    ),
    "a large rise": (
        a_day(open=75000, open_before=60000, new=15100, closed=130),
        "There are 25% more open roles than on 30 December, a large change for one run.",
    ),
    "the first run": (
        a_day(run_before=None, runs=1, open_before=None, new=None, closed=None),
        "31 December 2026 is the first run. There is no run before it, so new and closed roles "
        "are not known yet.",
    ),
    "the second run": (
        a_day(runs=2, closed=None, open_before=59670),
        "Closed roles are not known yet: a role counts as closed after two runs without it, and "
        "this is the second run.",
    ),
    "the numbers do not add up": (
        a_day(new=301),
        "The new and closed roles of 31 December do not add up to the change in open roles; the "
        "cause is being looked for.",
    ),
}  # fmt: skip


@pytest.mark.parametrize("name", BAD_DAYS)
def test_a_bad_day_is_told_in_one_sentence_at_the_top(name: str) -> None:
    facts, sentence = BAD_DAYS[name]
    html = page(facts)
    text = visible(html)
    assert text.count(sentence) == 1, text[:900]
    assert text.index(sentence) < text.index("Overview Hiring trends"), "above the numbers"
    assert '<span class="dot look"' in html


@pytest.mark.parametrize("name", BAD_DAYS)
def test_the_readme_tells_the_same_bad_day(name: str, tmp_path: Path) -> None:
    facts, sentence = BAD_DAYS[name]
    text = rendered(tmp_path, facts)
    if name == "the first run":
        assert "is the first one, so there is nothing to compare yet" in text
        assert "**0 new roles**" not in text and "roles closed" not in text
        return
    assert text.count(sentence) == 1
    if facts["closed"] is None:
        assert "roles closed**" not in text


def rendered(tmp_path: Path, facts: dict[str, Any], **status: Any) -> str:
    """The README as the daily run would write it from a public/ folder of that day."""
    root = tmp_path / "repo"
    (root / "public" / "summary").mkdir(parents=True)
    st = STATUS | {"jobs_tracked": facts["open"], "rows_today": facts["open"],
                   "companies_hiring": 1446} | status  # fmt: skip
    run = {"run_date": facts["run_date"], "status": "published", "kind": "daily", "boards": 1460,
           "boards_ok": sum(p["read"] for p in facts["providers"].values()),
           "boards_gone": 0}  # fmt: skip
    changes = [("first_day", 0, facts["run_date"])] if facts["run_before"] is None else [
        ("new_total", facts["new"], facts["run_before"]),
        ("closed_total", facts["closed"] or 0, facts["run_before"]),
        ("salary_changed", 1, ""), ("title_changed", 2, "")]  # fmt: skip
    (root / "seeds").mkdir()
    (root / "seeds" / "boards.csv").write_text("provider,board\ngreenhouse,a\nashby,b\nlever,c\n")
    (root / "public" / "status.json").write_text(json.dumps(st))
    (root / "public" / "runs.jsonl").write_text(json.dumps(run) + "\n")
    (root / "public" / "summary" / "day.json").write_text(json.dumps(facts))
    (root / "public" / "summary" / "quality.json").write_text('{"salaries_held_back": 0}')
    (root / "public" / "summary" / "changes_today.csv").write_text(
        "kind,company,count,detail\n" + "".join(f"{k},,{n},{d}\n" for k, n, d in changes)
    )
    cfg = yaml.safe_load((readme.ROOT_TEMPLATES / "readme.yml").read_text())
    return readme.environment().get_template("README.md.j2").render(
        **readme.context(load(root), cfg)
    )  # fmt: skip


def test_a_good_day_has_no_warning_and_adds_up() -> None:
    html = page(a_day(providers={"ashby": board(boards=650, read=647, gone=17)}))
    text = visible(html)
    assert 'class="note look">' not in html and '<span class="dot good"' in html
    assert (
        "Since the run before: 60,100 open on 30 December + 300 new − 430 closed + 30 listed "
        "again after they had closed = 60,000 open on 31 December."
    ) in text
    # three boards are no bad day, but nobody has to guess either
    assert "3 job boards could not be read on 31 December." in text


def line(day: str, status: str, **kw: Any) -> dict[str, Any]:
    return {"run_date": day, "status": status, "kind": "daily"} | kw


@pytest.mark.parametrize(
    ("log", "facts", "said"),
    [
        (  # held for a jump: it stays out of the history, but there was a run
            [line("2026-12-29", "published"), line("2026-12-30", "held")],
            a_day(run_before="2026-12-29", days_without_a_run=["2026-12-30"]),
            "The run of 30 December 2026 was held back, so the new and closed roles of "
            "31 December are those of 2 days.",
        ),
        (  # broke off before it had stored anything
            [line("2026-12-29", "published"), line("2026-12-30", "failed")],
            a_day(run_before="2026-12-29", days_without_a_run=["2026-12-30"]),
            "The run of 30 December 2026 did not finish, so the new and closed roles of "
            "31 December are those of 2 days.",
        ),
        (  # one day without any run, one held
            [line("2026-12-28", "published"), line("2026-12-30", "held")],
            a_day(run_before="2026-12-28", days_without_a_run=["2026-12-29", "2026-12-30"]),
            "There is no run of 29 December 2026 and the run of 30 December 2026 was held back, "
            "so the new and closed roles of 31 December are those of 3 days.",
        ),
        (  # held for another reason: the next run loads it, and nobody has seen it before
            [line("2026-12-29", "published"), line("2026-12-30", "failed"),
             line("2026-12-30", "held")],
            a_day(),
            "The run of 30 December 2026 was held back and was never shown. What it read is "
            "counted now: the new and closed roles of 31 December are those since 30 December.",
        ),
        (  # held first, released by the owner later: it was shown
            [line("2026-12-29", "published"), line("2026-12-30", "held"),
             line("2026-12-30", "published", kind="release-hold", dates_found=["2026-12-30"])],
            a_day(),
            "",
        ),
    ],
)  # fmt: skip
def test_a_held_day_before_this_one_is_named_for_what_it_was(
    log: list[dict[str, Any]], facts: dict[str, Any], said: str
) -> None:
    text = visible(page(facts, [*log, line("2026-12-31", "published")]))
    if not said:
        assert "held back and" not in text and "There is no run of" not in text
        return
    assert text.count(said) == 1, text[:900]
    assert text.index(said) < text.index("Overview Hiring trends")
    if "held back," in said and "29" not in said:
        assert "There is no run of 30 December" not in text


def test_a_run_published_by_hand_after_a_hold_says_so() -> None:
    run = {"run_date": "2026-12-31", "status": "published", "kind": "release-hold",
           "hold_reasons": ["postings listed on lever changed -98.8%"]}  # fmt: skip
    facts = a_day(open=30000, open_before=60000, new=100, closed=30130)
    said = "It was held back first and published after a check by hand."
    assert said in visible(page(facts, [run]))
    assert said not in visible(page(facts, [run | {"kind": "daily", "hold_reasons": []}]))
    small = visible(page(a_day(), [run]))
    assert "The run of 31 December was held back first" in small


# ---- held, failed, late: the page of the last good run stays up -------------------------------


def test_the_page_says_which_day_its_numbers_are_and_what_an_old_one_means() -> None:
    text = visible(page(a_day()))
    assert (
        "Numbers of 31 December 2026. The next run is due on 1 January at 07:41 UTC; if it is "
        "late or held back, these numbers stay."
    ) in text
    assert text.index("Numbers of 31 December 2026") < text.index("Overview Hiring trends")


@pytest.mark.parametrize(
    ("clock", "said"),
    [
        ("2026-12-31T23:00:00Z", ""),
        ("2027-01-01T09:40:59Z", ""),  # the trigger has two hours, as in the run log
        ("2027-01-01T09:41:00Z", "The run of 1 January is not in yet: it is late or was held "
                                 "back. These are still the numbers of 31 December."),
        # past midnight, but the run of 2 January is not due yet: still one run
        ("2027-01-02T00:10:00Z", "The run of 1 January is not in yet: it is late or was held "
                                 "back. These are still the numbers of 31 December."),
        ("2027-01-04T06:00:00Z", "The last 3 runs are not in: each is late, failed or was held "
                                 "back. These are still the numbers of 31 December."),
    ],
)  # fmt: skip
def test_the_readers_clock_tells_a_late_or_held_run(clock: str, said: str) -> None:
    node = shutil.which("node")
    if node is None:
        pytest.skip("node is not installed")
    html = page(a_day())
    (script,) = re.findall(r"<script>(.*?)</script>", html, flags=re.S)
    (tag,) = re.findall(r'<p class="note look" id="late"[^>]*>', html)
    assert " hidden " in tag, "nothing is claimed before the clock was read"
    data = {k: unescape(v) for k, v in re.findall(r'data-(\w+)="([^"]*)"', tag)}
    js = (
        f"const p = {{dataset: {json.dumps(data)}, hidden: true, textContent: ''}};"
        "globalThis.document = {getElementById: () => p};"
        f"Date.now = () => Date.parse({json.dumps(clock)});"
        f"{script}; console.log(JSON.stringify([p.hidden, p.textContent]));"
    )
    out = subprocess.run([node, "-e", js], capture_output=True, text=True, check=True).stdout
    assert json.loads(out) == [said == "", said]


@pytest.mark.parametrize(
    ("last_run", "how", "said"),
    [
        ("2027-01-01", "held", "The run of 2027-01-01 was held back by the checks. The numbers "
                               "here are those of 2026-12-31."),
        ("2027-01-01", "failed", "The run of 2027-01-01 did not finish. The numbers here are "
                                 "those of 2026-12-31."),
        ("2027-01-03", "held", "No run has been published since 2026-12-31; the last one, of "
                               "2027-01-03, was held back by the checks. The numbers here are "
                               "those of 2026-12-31."),
        ("2026-12-31", "published", ""),
    ],
)  # fmt: skip
def test_the_readme_of_a_held_day_names_it(
    last_run: str, how: str, said: str, tmp_path: Path
) -> None:
    text = rendered(tmp_path, a_day(), last_run=last_run, last_status=how)
    assert ("The numbers here are those of" in text) == bool(said)
    assert said in text
    assert "Numbers of 2026-12-31: **60,000 open roles**" in text
    # nothing else may call the published day the latest run: on a held day it is not
    assert "atest run" not in text


def test_a_damaged_day_file_does_not_stop_the_readme(tmp_path: Path) -> None:
    good = rendered(tmp_path, a_day(run_before="2026-12-29"))
    assert "There is no run of 30 December 2026" in good
    root = tmp_path / "repo"
    for broken in ('{"run_date": "2026-12-3', "", "[]"):
        (root / "public" / "summary" / "day.json").write_text(broken)
        assert load(root).day == {} and load(root).notes == []


def test_a_day_is_not_lost_before_it_is_over() -> None:
    log = [line("2026-12-30", "published"), line("2026-12-31", "published")]
    at_night = datetime(2027, 1, 1, 2, 0, tzinfo=UTC)
    st = publish.status(log, now=at_night)  # as release-hold and backfill call it
    assert (st["days_running"], st["runs_published"], st["missed_runs"]) == (2, 2, 0)
    st = publish.status([*log, line("2027-01-01", "held")], now=at_night)
    assert (st["days_running"], st["missed_runs"]) == (3, 1)
    st = publish.status(log, now=at_night + timedelta(days=1))  # the 1st is over, nothing came
    assert (st["days_running"], st["missed_runs"]) == (3, 1)


# ---- the first runs, from the boards to the page ----------------------------------------------


@pytest.fixture(scope="module")
def first_days(tmp_path_factory: pytest.TempPathFactory) -> dict[int, dict[str, Any]]:
    """The page, the README's lists and the warehouse after the 1st, the 2nd and the 4th day."""
    root = tmp_path_factory.mktemp("first-days")
    data, db = root / "data", root / "data" / "warehouse.duckdb"
    out: dict[int, dict[str, Any]] = {}
    for n in (1, 2, 4):
        days = fixtures.RUN_DATES[:n]
        fixtures.write(data, root / "seeds", dates=days)
        res = warehouse.run_dbt(["build", "--full-refresh"], data_dir=data, duckdb_path=db,
                                seeds_dir=root / "seeds")  # fmt: skip
        assert res.success, res.failures
        public = root / f"public{n}"
        publish.readme_extracts(db, public)
        stats = guards.collect(db, days[-1])
        publish.append_run(public / "runs.jsonl", {
            "run_date": str(days[-1]), "status": "published", "boards": stats.boards_total,
            "boards_ok": stats.boards_ok, "open_postings": stats.open_postings,
            "postings_listed": stats.postings_listed, "companies": stats.boards_total,
        })  # fmt: skip
        publish.write_status(public, today=days[-1])
        html = build.build(db, public, root / f"site{n}").read_text(encoding="utf-8")
        shutil.copy(db, root / f"w{n}.duckdb")
        out[n] = {"html": html, "db": root / f"w{n}.duckdb", "public": public}
    return out


def flow_table(html: str) -> list[tuple[str, ...]]:
    table = html.split("Table: new and closed roles per run")[1].split("</table>")[0]
    return [tuple(re.findall(r"<td[^>]*>([^<]*)</td>", r)) for r in table.split("<tr>")[2:]]


def test_a_first_run_shows_no_new_and_no_closed_number(first_days: dict[int, Any]) -> None:
    html = first_days[1]["html"]
    assert flow_table(html) == [("2026-10-26", "–", "–")]
    text = visible(html)
    assert "New roles are counted from the second run on, closed roles from the third." in text
    assert "26 October 2026 is the first run." in text
    assert not re.search(r"(New|Closed) roles 0", text) and "Since the run before" not in text


def test_a_second_run_knows_new_roles_but_no_closed_ones(first_days: dict[int, Any]) -> None:
    html = first_days[2]["html"]
    assert flow_table(html)[-1] == ("2026-10-27", "0", "–")
    assert "Closed roles are not known yet" in visible(html)


def test_a_gap_in_the_runs_is_named_and_drawn_as_a_gap(first_days: dict[int, Any]) -> None:
    html = first_days[4]["html"]
    text = visible(html)
    assert (
        "There is no run of 29, 30, 31 October and 1 November 2026, so the new and closed roles "
        "of 2 November are those of 5 days."
    ) in text
    assert "There are no numbers of 29, 30, 31 October and 1 November 2026: the new and" in text
    # by the calendar: 26, 27, 28 October and 2 November stand at 0, 1/7, 2/7 and 1
    svg = html.split("Postings listed per run</figcaption>")[1].split("</svg>")[0]
    xs = [float(x) for x in re.findall(r'<circle[^>]*cx="([\d.]+)"', svg)]
    assert [round((x - xs[0]) / (xs[-1] - xs[0]), 2) for x in xs] == [0, 0.14, 0.29, 1]


def test_the_history_gives_the_facts(first_days: dict[int, Any]) -> None:
    f = json.loads((first_days[4]["public"] / "summary" / "day.json").read_text())
    assert (f["run_date"], f["run_before"], f["runs"]) == ("2026-11-02", "2026-10-28", 4)
    assert f["days_without_a_run"] == ["2026-10-29", "2026-10-30", "2026-10-31", "2026-11-01"]
    assert (f["new"], f["open_before"] + f["new"] + f["reopened"] - f["closed"]) == (1, f["open"])


def test_a_board_that_dates_an_old_role_anew_does_not_make_it_young(
    first_days: dict[int, Any], tmp_path: Path
) -> None:
    db = tmp_path / "w.duckdb"
    shutil.copy(first_days[4]["db"], db)
    con = duckdb.connect(str(db))
    con.execute("update gold.fct_job_postings set published_at = timestamptz '2026-11-05 09:00Z'")
    con.close()
    d = build.gather(db)
    # seen since 26 October (a week on 2 November) or since that day, whatever the board says
    assert sum(n for _, n in d["age_bands"]) == d["open"]["open_roles"]
    assert d["age_median"] == 7
