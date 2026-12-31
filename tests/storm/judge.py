"""The judge: compares everything public after every run of a storm with the truth.

A separate program. It imports nothing from src/ or dbt/; it reads the storm's folder (the
truth, what the servers answered, what GitHub stored, what a visitor saw) and prints one
table: wrong numbers public, days lost, troubles nobody was told about, good days held back.

    python -m tests.storm.judge <storm folder> [--json out.json] [--show 40]
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
import statistics
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from html import unescape
from pathlib import Path
from typing import Any

from tests.storm.book import BANDS, DATA_ROLES, GONE_AFTER, Book, Role

ON_TIME_HOURS = 2


@dataclass(frozen=True)
class Wrong:
    day: int
    file: str
    name: str
    shown: Any
    true: Any
    why: str = ""


def num(text: str) -> float | None:
    t = unescape(text).replace(",", "").replace("$", "").replace("%", "").strip()
    try:
        return float(t)
    except ValueError:
        return None


# The files that hold the whole history, by the copy they belong to: the first pipeline had one
# copy in two files, the present one has two copies of one file each.
SNAPSHOTS = {"history.tar": "last", "warehouse.duckdb.gz": "last", "state.json": "last",
             "history-previous.tar": "before"}  # fmt: skip


class Judge:
    def __init__(self, folder: Path) -> None:
        self.dir = folder
        self.truth = json.loads((folder / "truth.json").read_text())
        self.start = date.fromisoformat(self.truth["start"])
        self.log = [json.loads(x) for x in (folder / "log.jsonl").read_text().splitlines()]
        self.runs = [e for e in self.log if "jobs" in e]
        played = max(e["day"] for e in self.log) + 1
        self.ndays = min(int(self.truth["days"]), played)  # a storm still under way
        served = [json.loads(x) for x in (folder / "served.jsonl").read_text().splitlines()]
        self.served = [(datetime.fromisoformat(s["at"]), s) for s in served]
        rel = json.loads((folder / "releases" / "releases.json").read_text())
        self.stores = [(datetime.fromisoformat(t), tag, n) for t, tag, n, _ in rel["log"]]
        self.wrong: list[Wrong] = []
        self.books: dict[Any, Book] = {}
        self.shots = []
        for p in sorted((folder / "public").iterdir()):
            info = json.loads((p / "snapshot.json").read_text())
            self.shots.append((p, info))
        self.compared = 0

    # ---- what the machine did ------------------------------------------------------------------

    def d(self, day: int) -> date:
        return self.start + timedelta(days=day)

    def n(self, when: str | date) -> int:
        when = date.fromisoformat(str(when)[:10])
        return (when - self.start).days

    def stored(self, until: datetime) -> set[int]:
        """The days that can still be known: both files reached the storage, and they are
        there now or a copy of the history that holds them is. A day whose only copy was destroyed
        in the night is a lost day; no number can be right about it any more."""
        events = [(t, "stored", name) for t, _, name in self.stores]
        for e in self.log:
            if "storage" in e:
                night = datetime.combine(self.d(e["day"]), datetime.min.time(), UTC)
                events.append((night, "broken", e["asset"]))
        files: dict[int, set[str]] = defaultdict(set)
        copies: dict[str, set[int]] = {}  # the days in each copy of the history

        def whole() -> set[int]:
            return {day for day, kinds in files.items() if len(kinds) == 2}.union(*copies.values())

        for t, what, name in sorted(events, key=lambda e: e[0]):
            if t > until:
                break
            m = re.fullmatch(r"(postings|board_runs)_(\d{4}-\d\d-\d\d)\.parquet", name)
            if m and what == "stored":
                files[self.n(m.group(2))].add(m.group(1))
            elif m:
                files[self.n(m.group(2))].discard(m.group(1))
            elif name in SNAPSHOTS:
                copy = SNAPSHOTS[name]
                if what != "stored":
                    copies.pop(copy, None)
                elif copy == "before":  # the file that was the last one gets another name
                    copies[copy] = copies.get("last", set())
                else:
                    copies[copy] = whole()
        return whole()

    def reads(self, days: set[int], until: datetime) -> dict[int, dict[str, str]]:
        out: dict[int, dict[str, str]] = {}
        for t, s in self.served:
            day = s.get("day")
            if day is None:
                day = (t.date() - self.start).days
            if t <= until + timedelta(minutes=30) and day in days and s["boards"]:
                out[day] = s["boards"]
        return out

    def fx_day(self, until: datetime) -> date:
        got = [
            s["fx"] for t, s in self.served if t <= until + timedelta(minutes=30) and s.get("fx")
        ]
        return date.fromisoformat(got[-1]) if got else self.start - timedelta(days=1)

    def book(self, asof: int, days: set[int], at: datetime) -> Book:
        fx = self.fx_day(at)
        key = (asof, tuple(sorted(d for d in days if d <= asof)), fx)
        if key not in self.books:
            self.books[key] = Book(self.truth, self.reads(days, at), asof, fx)
        return self.books[key]

    def pipeline_runs(self, until: datetime) -> list[dict[str, Any]]:
        return [e for e in self.runs if e["jobs"].get("pipeline") not in (None, "skipped")
                and datetime.fromisoformat(e["ended"]) <= until]  # fmt: skip

    def delivered(self, until: datetime) -> dict[int, str]:
        """Run date -> published | held | failed, by what reached the public repository."""
        out: dict[int, str] = {}
        for e in self.pipeline_runs(until):
            if e["runner_lost"]:
                continue
            status = e["outputs"].get("pipeline", {}).get("status", "failed")
            if status == "published" and e["jobs"]["pipeline"] != "success":
                status = "failed"  # it was computed, but the commit never reached main
            if out.get(e["day"]) != "published":
                out[e["day"]] = status
        return out

    # ---- comparing --------------------------------------------------------------------------------

    def check(self, day: int, file: str, name: str, shown: Any, true: Any, why: str = "",
              tol: float = 0.0) -> bool:  # fmt: skip
        self.compared += 1
        if isinstance(shown, str) and isinstance(true, int | float) and not isinstance(true, bool):
            shown = num(shown)
        if shown in ("", None) and true in ("", None):
            return True
        if isinstance(shown, int | float) and isinstance(true, int | float):
            if abs(shown - true) <= max(tol, 1e-9):
                return True
        elif shown == true:
            return True
        self.wrong.append(Wrong(day, file, name, shown, true, why))
        return False

    def table(self, day: int, file: str, shown: dict[Any, dict[str, Any]],
              true: dict[Any, dict[str, Any]], tol: dict[str, float] | None = None) -> None:  # fmt: skip
        """Compare keyed rows; a missing row counts as zeros, an extra one as wrong."""
        tol = tol or {}
        for k in sorted({*shown, *true}, key=str):
            s, t = shown.get(k, {}), true.get(k, {})
            for col in {*t, *(s if not t else ())}:
                a, b = s.get(col), t.get(col)
                if not s and b in (0, None):
                    continue
                label = f"{'/'.join(map(str, k)) if isinstance(k, tuple) else k}:{col}"
                self.check(day, file, label, a if s else 0, b if t else 0, tol=tol.get(col, 0.0))

    def judge(self) -> None:
        for p, info in self.shots:
            if (p / "public" / "status.json").exists():
                self.shot(p, info)
        self.run_log()
        self.months()

    def shot(self, p: Path, info: dict[str, Any]) -> None:
        day, at = info["day"], datetime.fromisoformat(info["at"])
        st = json.loads((p / "public" / "status.json").read_text())
        self.status(p, st, day, at)
        done = self.delivered(at)
        pub = [d for d, s in done.items() if s == "published"]
        if not st.get("last_published"):
            if pub:
                self.check(day, "status.json", "last_published", None, str(self.d(max(pub))))
            if (p / "public" / "summary").exists():
                self.wrong.append(Wrong(day, "summary", "published before any published run", 1, 0))
            return
        asof = self.n(st["last_published"])
        when = self.end_of(asof, at)
        days = self.stored(when)
        page = (p / "index.html").read_text() if (p / "index.html").exists() else ""
        known = days
        if page and (rows := html_table(page, "Table: postings listed per run")):
            on_page = {self.n(r[0]) for r in rows}
            if max(on_page) == asof:
                known = days & on_page
                for x in sorted(d for d in days - on_page if d <= asof):
                    self.check(day, "dashboard", f"history lacks {self.d(x)}", 0, 1)
        b = self.book(asof, known, when)
        self.summary(p / "public" / "summary", b, day)
        self.readme(p, b, st, day, at)
        if page:
            self.page(page, day, at)

    def end_of(self, asof: int, at: datetime) -> datetime:
        """When the run that published ``asof`` ended (its knowledge stops there)."""
        ends = [datetime.fromisoformat(e["ended"]) for e in self.pipeline_runs(at)
                if e["day"] == asof and e["outputs"].get("pipeline", {}).get("status") == "published"]  # fmt: skip
        return ends[-1] if ends else at

    # ---- status.json and the badges -------------------------------------------------------------

    def status(self, p: Path, st: dict[str, Any], day: int, at: datetime) -> None:
        done = self.delivered(at)
        runs = [e for e in self.pipeline_runs(at) if not e["runner_lost"]]
        if not runs:
            return
        f = "status.json"
        pub = [d for d, s in done.items() if s == "published"]
        first, last = min(done), runs[-1]["day"]
        span = last - first + 1
        held = sum(s == "held" for s in done.values())
        failed = sum(s == "failed" for s in done.values())
        want: dict[str, Any] = {
            "first_run": str(self.d(first)), "last_run": str(self.d(last)),
            "last_status": done[last], "last_published": str(self.d(max(pub))) if pub else None,
            "days_running": span, "runs_published": len(pub), "runs_held": held,
            "runs_failed": failed, "missed_runs": span - len(pub), "attempts": len(runs),
        }  # fmt: skip
        for k, v in want.items():
            self.check(day, f, k, st.get(k), v)
        if pub:
            when = self.end_of(max(pub), at)
            b = self.book(max(pub), self.stored(when), when)
            self.check(day, f, "jobs_tracked", st.get("jobs_tracked"), len(b.open()))
            self.check(day, f, "rows_today", st.get("rows_today"), len(b.listed()))
            self.check(day, f, "companies_tracked", st.get("companies_tracked"), b.followed())
            parts = b.open_parts()
            for k in ("companies_hiring", "boards_gone", "boards_read"):
                self.check(day, f, k, st.get(k), parts[k])
        # As of the last run that could write the file, like every count above.
        self.slots(st.get("schedule") or {}, day, datetime.fromisoformat(runs[-1]["ended"]))
        badge = {k: json.loads((p / "public" / "badges" / f"{k}.json").read_text())["message"]
                 for k in ("days-running", "missed-runs", "jobs-tracked", "rows-today", "last-run")
                 if (p / "public" / "badges" / f"{k}.json").exists()}  # fmt: skip
        self.check(day, "badges", "days-running", badge.get("days-running"), span)
        self.check(day, "badges", "missed-runs", badge.get("missed-runs"), span - len(pub))
        if pub:
            self.check(day, "badges", "jobs-tracked", badge.get("jobs-tracked"), len(b.open()))
            self.check(day, "badges", "rows-today", badge.get("rows-today"), len(b.listed()))

    def slots(self, shown: dict[str, Any], day: int, at: datetime) -> None:
        """On time, late, held or missed, slot by slot, since the owner's trigger first ran."""
        runs = self.pipeline_runs(at)
        own = [e for e in runs if e["event"] == "workflow_dispatch" and not e["runner_lost"]
               and e["outputs"].get("slot", {}).get("by") == "trigger"]  # fmt: skip
        if not own:
            self.check(day, "status.json", "schedule.slots", shown.get("slots"), 0)
            return
        count: Counter[str] = Counter()
        for d in range(own[0]["day"], (at.date() - self.start).days + 1):
            slot = datetime.combine(self.d(d), datetime.min.time(), at.tzinfo) + timedelta(
                hours=7, minutes=41
            )
            if slot > at:
                break
            state = ""
            for e in runs:
                named = e["outputs"].get("slot", {}).get("slot")
                mine = (datetime.fromisoformat(named) == slot) if named else e["day"] == d and (
                    datetime.fromisoformat(e["began"]) >= slot)  # fmt: skip
                if not mine or e["runner_lost"]:
                    continue
                s = e["outputs"].get("pipeline", {}).get("status")
                if s == "published" and e["jobs"]["pipeline"] == "success":
                    lag = (datetime.fromisoformat(e["began"]) - slot).total_seconds() / 3600
                    trig = e["outputs"]["slot"].get("by") == "trigger"
                    state = "on_time" if trig and 0 <= lag <= ON_TIME_HOURS else "late"
                    break
                if s == "held":
                    state = "held"
            over = at.date() > self.d(d)
            count[state or ("missed" if over else "pending")] += 1
        judged = sum(v for k, v in count.items() if k != "pending")
        for k in ("on_time", "late", "held", "missed"):
            self.check(day, "status.json", f"schedule.{k}", shown.get(k), count[k])
        self.check(day, "status.json", "schedule.slots", shown.get("slots"), judged)

    # ---- the summary files --------------------------------------------------------------------------

    def summary(self, s: Path, b: Book, day: int) -> None:
        now = b.open()
        parts = b.open_parts()
        shown = json.loads((s / "open_roles.json").read_text())
        for k, v in {"run_date": str(b.date(b.asof)), **parts}.items():
            self.check(day, "open_roles.json", k, shown.get(k), v)
        listed = b.listed()
        q = json.loads((s / "quality.json").read_text())
        self.check(day, "quality.json", "postings_today", q["postings_today"], len(listed))
        self.check(day, "quality.json", "salaries published", q["salaries_found"] - q["salaries_held_back"],
                   sum(b.usd(r) is not None for r in listed))  # fmt: skip
        self.check(day, "quality.json", "country_unknown", q["country_unknown"],
                   sum(r.now()["country"] is None for r in listed))  # fmt: skip
        self.check(day, "quality.json", "role_other", q["role_other"],
                   sum(r.now()["family"] == "other" for r in listed))  # fmt: skip
        self.check(day, "quality.json", "companies_with_postings", q["companies_with_postings"],
                   len({b.key(r) for r in listed}))  # fmt: skip

        by_fam: dict[str, list[Role]] = defaultdict(list)
        for r in now:
            by_fam[r.now()["family"]].append(r)
        self.table(day, "data_roles.json",
                   {r["role_family"]: {"open_roles": r["open_roles"], "median_salary_usd": r["median_salary_usd"]}
                    for r in json.loads((s / "data_roles.json").read_text())},
                   {f: {"open_roles": len(by_fam[f]), "median_salary_usd": b.median_pay(b.us(by_fam[f]))}
                    for f in DATA_ROLES}, {"median_salary_usd": 1.0})  # fmt: skip
        cur: dict[Any, list[Role]] = defaultdict(list)
        for r in now:
            if r.now()["family"] in DATA_ROLES:
                cur[r.now()["family"], b.seniority(r.now()), b.remote(r)].append(r)
        self.table(day, "data_roles_current.csv",
                   rows(s / "data_roles_current.csv", 3),
                   {k: {"open_roles": len(v), "with_salary": sum(b.mid(r) is not None for r in v),
                        "median_salary_usd": b.median_pay(v),
                        "with_salary_us": sum(b.mid(r) is not None for r in b.us(v)),
                        "median_salary_us_usd": b.median_pay(b.us(v))} for k, v in cur.items()},
                   {"median_salary_usd": 1.0, "median_salary_us_usd": 1.0})  # fmt: skip
        money = {"p25_usd": 1.0, "median_usd": 1.0, "p75_usd": 1.0, "share_with_salary": 6e-5}
        self.table(
            day, "salary_bands.csv", rows(s / "salary_bands.csv", 2), b.salary_groups(), money
        )
        shown_bands = {k: {c: v[c] for c in ("closed_postings", "share", "median_days_open")}
                       for k, v in rows(s / "days_open_bands.csv", 2).items()}  # fmt: skip
        self.table(day, "days_open_bands.csv", shown_bands, b.days_open_bands(), {"share": 6e-5})

        comp: dict[tuple[str, str], dict[str, int]] = defaultdict(
            lambda: {"open_postings": 0, "open_us_postings": 0}
        )
        prov: dict[Any, dict[str, int]] = defaultdict(
            lambda: {"companies": 0, "open_postings": 0, "open_us_postings": 0,
                     "companies_hiring": 0}
        )  # fmt: skip
        for _, p in {(r.board["company"], r.board["provider"]) for r in now}:
            prov[p]["companies_hiring"] += 1
        for key in b.boards:
            if b.tracked(key, b.asof):
                prov[key.split("|")[0]]["companies"] += 1
        for r in now:
            us = r.now()["country"] == "US"
            for t in (comp[r.board["company"], r.board["provider"]], prov[r.board["provider"]]):
                t["open_postings"] += 1
                t["open_us_postings"] += us
        top = rows(s / "top_companies_open_roles.csv", 2)
        self.table(day, "top_companies_open_roles.csv", top, {k: comp[k] for k in top})
        best = sorted((v["open_postings"] for v in comp.values()), reverse=True)[: len(top)]
        self.check(day, "top_companies_open_roles.csv", "the 100 largest",
                   sorted((int(v["open_postings"]) for v in top.values()), reverse=True), best)  # fmt: skip
        self.table(day, "providers.csv", rows(s / "providers.csv", 1), prov)
        self.table(day, "remote_mix.csv", rows(s / "remote_mix.csv", 1),
                   {k: {"open_roles": v} for k, v in Counter(b.remote(r) for r in now).items()})  # fmt: skip
        self.weeks(s, b, day)
        self.changes(s, b, day)
        for r in csv_rows(s / "sample_postings.csv"):
            self.real_row(day, "sample_postings.csv", b, r)
        ex = json.loads((s / "example_posting.json").read_text())
        if ex:
            self.real_row(day, "example_posting.json", b, ex)

    def weeks(self, s: Path, b: Book, day: int) -> None:
        last: dict[date, int] = {}
        for d in b.days:
            monday = b.date(d) - timedelta(days=b.date(d).weekday())
            last[monday] = max(last.get(monday, d), d)
        fam: dict[Any, dict[str, int]] = defaultdict(
            lambda: {"open_roles": 0, "new_roles": 0, "closed_roles": 0}
        )
        state: dict[Any, dict[str, int]] = defaultdict(lambda: {"open_roles": 0})
        at = datetime.fromisoformat(f"{self.d(b.asof)}T23:59:00+00:00")
        for monday, d in last.items():
            then = b if d == b.asof else self.book(d, set(b.days), at)
            for r in then.open():
                now = r.now()
                fam[str(monday), now["family"]]["open_roles"] += 1
                if now["country"] == "US" and now["state"]:
                    state[str(monday), now["state"]]["open_roles"] += 1
        for r in b.roles:
            f = r.now()["family"]
            d0 = b.date(r.first)
            if not r.censored:
                fam[str(d0 - timedelta(days=d0.weekday())), f]["new_roles"] += 1
            if r.closed_on is not None:
                d1 = b.date(r.closed_on)
                fam[str(d1 - timedelta(days=d1.weekday())), f]["closed_roles"] += 1
        weeks = {str(m) for m in last}
        true = {k: v for k, v in fam.items() if k[0] in weeks}
        self.table(
            day,
            "weekly_open_roles_by_family.csv",
            rows(s / "weekly_open_roles_by_family.csv", 2),
            true,
        )
        self.table(day, "data_roles_weekly.csv", rows(s / "data_roles_weekly.csv", 2),
                   {k: v for k, v in true.items() if k[1] in DATA_ROLES})  # fmt: skip
        self.table(
            day,
            "weekly_open_roles_by_state.csv",
            rows(s / "weekly_open_roles_by_state.csv", 2),
            state,
        )

    def changes(self, s: Path, b: Book, day: int) -> None:
        shown = csv_rows(s / "changes_today.csv")
        f = "changes_today.csv"
        if len(b.days) < 2:
            self.check(day, f, "first day", shown[0]["kind"] if shown else "", "first_day")
            return
        new, closed = b.new(), b.closed()
        one = {r["kind"]: r for r in shown}
        self.check(
            day, f, "compared with", one.get("new_total", {}).get("detail"), str(b.date(b.days[-2]))
        )
        self.check(day, f, "new", one.get("new_total", {}).get("count"), len(new))
        self.check(day, f, "closed", one.get("closed_total", {}).get("count"), len(closed))
        edits = [r.changed[b.asof] for r in b.roles if b.asof in r.changed]
        self.check(
            day,
            f,
            "pay changed",
            one.get("salary_changed", {}).get("count"),
            sum(e[0] for e in edits),
        )
        self.check(
            day,
            f,
            "titles changed",
            one.get("title_changed", {}).get("count"),
            sum(e[1] for e in edits),
        )
        for kind, roles, k in (("most_new", new, 3), ("most_closed", closed, 2)):
            top = Counter(r.board["company"] for r in roles)
            want = [(c, n) for c, n in sorted(top.items(), key=lambda x: (-x[1], x[0]))[:k]]
            got = [(r["company"], int(r["count"])) for r in shown if r["kind"] == kind]
            self.check(day, f, kind, got, want)

    def real_row(self, day: int, file: str, b: Book, r: dict[str, Any]) -> None:
        """A posting shown on its own must be one that is there, open, with its own facts."""
        url = r["job_url"]
        hit = [
            x
            for x in b.open()
            if x.pid == url.rsplit("/", 1)[-1] and f"/{x.board['board']}/" in url
        ]
        if not self.check(day, file, f"{url} is an open role", len(hit) > 0, True):
            return
        true = b.row(hit[0])
        for k in ("title", "role_family", "remote_type", "first_seen", "salary_min_usd_annual",
                  "salary_max_usd_annual", "country_code", "days_open", "is_open"):  # fmt: skip
            if k in r:
                t = str(true[k]) if isinstance(true[k], date) else true[k]
                self.check(day, file, f"{url} {k}", r[k], t, tol=1.0 if "usd" in k else 0)

    # ---- README and dataset card -------------------------------------------------------------------

    def readme(self, p: Path, b: Book, st: dict[str, Any], day: int, at: datetime) -> None:
        text = (p / "README.md").read_text()
        f = "README.md"
        parts = b.open_parts()
        m = re.search(
            r"Numbers of (\S+): \*\*([\d,]+) open roles\*\*, ([\d,]+) of ([\d,]+) company job boards",
            text,
        )
        if m is None:
            self.check(day, f, "first line", "missing", "present")
            return
        there = parts["boards"] - parts["boards_gone"]
        for name, got, want in zip(("run date", "open roles", "boards read", "boards"), m.groups(),
                                   (str(b.date(b.asof)), parts["open_roles"], parts["boards_read"], there),
                                   strict=True):  # fmt: skip
            self.check(day, f, name, got, want)
        m = re.search(r"[Ee]very open job at ([\d,]+) US tech companies", text)
        self.check(day, f, "companies", m.group(1) if m else None, parts["companies_hiring"])
        # a day that was not published is told, and only then
        late = st.get("last_run", "") > str(b.date(b.asof))
        told = f"The numbers here are those of {b.date(b.asof)}." in text
        self.check(day, f, "tells that the newest run is not in it", told, late)
        pub = sum(s == "published" for s in self.delivered(at).values())
        m = re.search(r"Daily runs delivered: ([\d,]+) of ([\d,]+)", text)
        self.check(day, f, "runs delivered", m.group(1) if m else None, pub)
        self.check(day, f, "runs due", m.group(2) if m else None, st.get("days_running"))
        # nobody can know a new role on the first run or a closed one before the third
        for name, pattern, want in (
            ("new roles", r"\*\*([\d,]+) new roles\*\*", len(b.new()) if len(b.days) > 1 else None),
            ("closed roles", r"\*\*([\d,]+) roles closed\*\*",
             len(b.closed()) if len(b.days) > 2 else None),
        ):  # fmt: skip
            m = re.search(pattern, text)
            self.check(day, f, name, m.group(1) if m else None, want)
        card = (p / "docs" / "dataset-card.md").read_text()
        for name, t in ((f, text), ("dataset-card.md", card)):
            self.sum_line(day, name, t, parts)
        m = re.search(r"The run of (\S+) counts ([\d,]+) open", card)
        self.check(day, "dataset-card.md", "run", m.group(1) if m else None, str(b.date(b.asof)))
        self.check(
            day, "dataset-card.md", "open roles", m.group(2) if m else None, parts["open_roles"]
        )
        if (m := re.search(r"([\d,]+) of ([\d,]+) runs started on time", text)) and st.get(
            "schedule"
        ):
            self.check(day, f, "on time", m.group(1), st["schedule"]["on_time"])
        if "every one of those days was still delivered" in text.lower():
            done = self.delivered(at)
            last = max(done)
            gaps = [
                str(self.d(x))
                for x in range(max(0, last - 13), last + 1)
                if done.get(x) != "published"
            ]
            if not st["schedule"].get("on_time_since"):
                self.check(day, f, "every day of the last 14 delivered", gaps, [])

    def sum_line(self, day: int, name: str, text: str, parts: dict[str, int]) -> None:
        m = re.search(
            r"([\d,]+) open = ([\d,]+) listed \+ ([\d,]+) missing once[^+]*\+ ([\d,]+) on ([\d,]+) board",
            text,
        )
        want = parts | {"boards_not_read": parts["boards_unread"] - parts["boards_gone"]}
        keys = ("open_roles", "listed_today", "missing_once", "on_unread_boards", "boards_not_read")
        for k, got in zip(keys, m.groups() if m else [None] * 5, strict=True):
            self.check(day, name, f"line: {k}", got, want[k])

    # ---- the dashboard ------------------------------------------------------------------------------------

    def page(self, page: str, day: int, at: datetime) -> None:
        f = "dashboard"
        m = re.search(
            r'Open roles</span> <span class="value">([\d,]+)</span> <span class="sub">on ([^<]+)<',
            page,
        )
        if m is None:
            self.check(day, f, "open roles", None, "present")
            return
        asof = self.n(datetime.strptime(m.group(2), "%d %B %Y").replace(tzinfo=UTC).date())
        when = self.end_of(asof, at)
        listed_rows = html_table(page, "Table: postings listed per run")
        known = self.stored(when) & {self.n(r[0]) for r in listed_rows}
        b = self.book(asof, known, when)
        now = b.open()
        self.check(day, f, "open roles", m.group(1), len(now))
        kpi = dict(re.findall(r'class="label">([^<]+)</span> <span class="value">([^<]+)<', page))
        data = [r for r in now if r.now()["family"] in DATA_ROLES]
        us = b.us(now)
        parts = b.open_parts()
        self.check(day, f, "companies", kpi.get("Companies hiring"), parts["companies_hiring"])
        self.check(day, f, "US share", kpi.get("Open roles in the US"), pct(len(us), len(now)))
        self.check(day, f, "data roles", kpi.get("Open data roles"), len(data))
        self.check(day, f, "US pay share", kpi.get("US roles with salary"),
                   pct(sum(b.usd(r) is not None for r in us), len(us)))  # fmt: skip
        m = re.search(r"([\d,]+) of ([\d,]+) job boards read", page)
        self.check(day, f, "boards read", m.group(1) if m else None, len(b.read_ok()))
        self.check(day, f, "boards that exist", m.group(2) if m else None,
                   parts["boards"] - parts["boards_gone"])  # fmt: skip
        self.sum_line(day, f, page, parts)
        self.balance(page, day, b, at)
        m = re.search(r"([\d.]+%) of the open roles are remote", page)
        self.check(day, f, "remote share", m.group(1) if m else None,
                   pct(sum(b.remote(r) == "remote" for r in now), len(now)))  # fmt: skip
        for run_date, shown in listed_rows:
            self.check(day, f, f"listed on {run_date}", shown, len(b.listed(self.n(run_date))))
        flows = html_table(page, "Table: new and closed roles per run")
        self.check(day, f, "days with new and closed roles", len(flows), len(listed_rows))
        for k, (run_date, new, closed) in enumerate(sorted(flows)):
            # "–" where nobody can know it: new roles on the first run, closed before the third
            self.check(day, f, f"new on {run_date}", None if new == "–" else new,
                       len(b.new(self.n(run_date))) if k > 0 else None)  # fmt: skip
            self.check(day, f, f"closed on {run_date}", None if closed == "–" else closed,
                       len(b.closed(self.n(run_date))) if k > 1 else None)  # fmt: skip
        bars = html_bars(page, "Open roles by role family")
        self.check(day, f, "families add up", sum(int(v) for v in bars.values()), len(now))
        bars = html_bars(page, "Open roles by job-board provider")
        for prov, n in Counter(r.board["provider"] for r in now).items():
            self.check(day, f, f"open on {prov}", bars.get(prov.title()), n)
        m = re.search(r"Age of the open roles in days \(median ([\d,]+), ([\d,]+) roles", page)
        ages, median = b.ages()
        self.check(day, f, "age: roles with a date", m.group(2) if m else None, sum(ages.values()))
        self.check(day, f, "age: median days", m.group(1) if m else None, median, tol=0.5)
        shown_ages = html_columns(page, "Age of the open roles")
        for x in BANDS:
            self.check(day, f, f"age {x}", shown_ages.get(x, 0), ages[x])
        m = re.search(r"roles were open \(median ([\d,]+) days, ([\d,]+) roles", page)
        ended = [r.last - r.first + 1 for r in b.closed_known()]
        self.check(day, f, "closed roles with a known start", m.group(2) if m else 0, len(ended))
        self.check(day, f, "median days open", m.group(1) if m else None,
                   statistics.median(ended) if ended else None, tol=0.5)  # fmt: skip
        by: Counter[Any] = Counter(r.board["company"] + "|" + r.board["provider"] for r in now)
        top = _cells(page[page.find('id="companies"') : page.find('id="download"')])
        self.check(day, f, "companies in the table", len(top), min(25, len(by)))
        for name, prov, o, _ in top:
            self.check(day, f, f"open at {name}", o, by[f"{name}|{prov.lower()}"])
        table = html_table(page, "Table: open data roles")
        self.check(
            day, f, "kinds of data roles", len(table), len({r.now()["family"] for r in data})
        )
        for name, o, pay, share in table:
            fam = name.lower().replace("ml engineer", "ml_engineer").replace(" ", "_")
            here = [r for r in data if r.now()["family"] == fam]
            self.check(day, f, f"open {fam}", o, len(here))
            middle = b.median_pay(b.us(here))
            self.check(day, f, f"US pay {fam}", None if pay == "–" else pay.rstrip("k"),
                       None if middle is None else middle / 1000, tol=0.5001)  # fmt: skip
            self.check(
                day,
                f,
                f"remote share {fam}",
                share,
                pct(sum(b.remote(r) == "remote" for r in here), len(here)),
            )

    def balance(self, page: str, day: int, b: Book, at: datetime) -> None:
        """How the open roles got from the run before to this one: every part of the sentence."""
        f = "dashboard"
        before = [d for d in b.days if d < b.asof]
        m = re.search(r"Since the run before: ([^<]*?)\.<", page)
        self.check(day, f, "since the run before", m is not None, len(b.days) > 2)
        if not m:
            return
        prev = self.book(max(before), set(b.days), at)
        shown = {
            what: int(n.replace(",", ""))
            for n, what in re.findall(r"([\d,]+) (open on|new|closed|listed again)", m.group(1))[
                :-1
            ]
        }
        self.check(day, f, "open on the run before", shown.get("open on"), len(prev.open()))
        self.check(day, f, "new since", shown.get("new"), len(b.new()))
        self.check(day, f, "closed since", shown.get("closed"), len(b.closed()))

    # ---- the run log, line by line -------------------------------------------------------------------------

    def run_log(self) -> None:
        p = self.shots[-1][0] / "public" / "runs.jsonl"
        lines = [json.loads(x) for x in p.read_text().splitlines()]
        for r in lines:
            if r.get("open_postings") is None or r["status"] == "failed":
                continue
            asof = self.n(r["run_date"])
            at = datetime.fromisoformat(r["finished_at"])
            days = self.stored(at)
            lost = {
                self.n(m) for x in r["notes"] for m in re.findall(r"bronze for (\S+) incomplete", x)
            }
            b = self.book(asof, (days | {asof}) - lost, at)
            before = [d for d in b.days if d < asof]
            f = "runs.jsonl"
            want: dict[str, Any] = {
                "boards": b.followed(), "boards_ok": len(b.read_ok()), "postings_listed": len(b.listed()),
                "open_postings": len(b.open()), "new_postings": len(b.new()),
                "closed_postings": len(b.closed()),
                "reopened_postings": sum(asof in x.reopened for x in b.roles),
                "first_fetch_postings": sum(x.first == asof and x.censored for x in b.roles),
            }  # fmt: skip
            if before:
                prev = self.book(max(before), set(b.days), at)
                want["open_previous"] = len(prev.open())
            listed = b.listed()
            if listed:
                for k, v in want.items():
                    self.check(asof, f, f"{r['run_date']} {k}", r.get(k), v)
                self.check(asof, f, f"{r['run_date']} us_share", r["us_share"],
                           sum(x.now()["country"] == "US" for x in listed) / len(listed), tol=6e-5)  # fmt: skip
                self.check(asof, f, f"{r['run_date']} salary_share", r["salary_share"],
                           sum(b.usd(x) is not None for x in listed) / len(listed), tol=6e-5)  # fmt: skip

    # ---- the monthly dataset, row by row -----------------------------------------------------------------------

    def months(self) -> None:
        """Every monthly file as it stood at the end of the storm and on every tenth state."""
        self.rows_wrong: dict[tuple[str, str], set[str]] = defaultdict(set)
        self.rows_seen = 0
        picks = [s for k, s in enumerate(self.shots) if k % 10 == 9 or k == len(self.shots) - 1]
        for p, info in picks:
            at = datetime.fromisoformat(info["at"])
            for file in sorted(p.glob("job_postings_*.parquet")):
                ups = [t for t, _, n in self.stores if n == file.name and t <= at]
                when = ups[-1]
                asof = (when.date() - self.start).days
                month = date.fromisoformat(file.stem[-7:] + "-01")
                end = (month.replace(day=28) + timedelta(days=4)).replace(day=1)
                days = self.stored(when)
                b = self.book(asof, days, when)
                rows_ = dataset_rows(file)
                self.compare_rows(info["day"], file.name, b, rows_, month, end)
                later = [d for d in self.stored(at) if month <= self.d(d) < end and d > asof]
                newer = [
                    d
                    for d in self.delivered(at)
                    if d > asof and self.delivered(at)[d] == "published"
                ]
                if later and newer:
                    self.check(info["day"], file.name, "days of the month in the file",
                               f"up to {self.d(asof)}", f"up to {self.d(max(later))}")  # fmt: skip

    def compare_rows(self, day: int, name: str, b: Book, shown: list[dict[str, Any]],
                     month: date, end: date) -> None:  # fmt: skip
        true: dict[Any, list[Role]] = defaultdict(list)
        for r in b.roles:
            if b.date(r.first) < end and b.date(r.last) >= month:
                true[r.board["provider"], r.board["board"], r.pid].append(r)
        got: dict[Any, list[dict[str, Any]]] = defaultdict(list)
        for x in shown:
            got[x["provider"], x["board"], x["posting_id"]].append(x)
        self.rows_seen += len(shown)
        for k in {*true, *got}:
            want, have = true.get(k, []), list(got.get(k, []))
            ident = "/".join(map(str, k))
            for r in want:
                w = b.row(r)
                same = [x for x in have if x["title"] == w["title"]] or have
                if not same:
                    self.rows_wrong[ident, r.job["note"]].add("row missing")
                    self.check(day, name, f"{ident} row", 0, 1, r.job["note"])
                    continue
                x = same[0]
                have.remove(x)
                for col, v in w.items():
                    g = x.get(col)
                    if col == "published_at":
                        v = datetime.fromisoformat(v) if v else None
                        if g == v:
                            continue
                    if not self.check(day, name, f"{ident} {col}", g, v, r.job["note"],
                                      tol=1.0 if "usd" in col else 0):  # fmt: skip
                        self.rows_wrong[ident, r.job["note"]].add(col)
            for _ in have:
                self.rows_wrong[ident, ""].add("row that is not true")
                self.check(day, name, f"{ident} row", 1, 0)

    # ---- the history of 500 postings, line by line ------------------------------------------------------------------

    def history(self, warehouse: Path, count: int = 500) -> tuple[int, int, list[str]]:
        """Compare every stored day of 500 random postings with the truth. Returns postings
        checked, postings with a wrong line, and the first differences."""
        import duckdb

        at = datetime.fromisoformat(self.shots[-1][1]["at"])
        con = duckdb.connect(str(warehouse), read_only=True)
        have = {r[0] for r in con.execute(
            "select distinct run_date from history.int_postings_daily").fetchall()}  # fmt: skip
        days = {d for d in self.stored(at) if self.d(d) in have}
        asof = max(days)
        b = self.book(asof, days, at)
        rng = random.Random(500)
        picked = rng.sample(b.roles, min(count, len(b.roles)))
        bad, diffs = 0, []
        for r in picked:
            want = []
            for d in r.listed:
                s = next(
                    x
                    for x in reversed(r.job["states"])
                    if x["since"] <= d or x is r.job["states"][0]
                )
                want.append((self.d(d), s["title"], (s["place"] or "").strip() or None, s["country"],
                             s["state"], tuple(s["pay"]) if s["pay"] else None))  # fmt: skip
            ids = sorted({str(i) for _, i in r.job["ids"]})
            rows_ = con.execute(
                "select run_date, title, location_raw, country_code, state_code, salary_min, salary_max,"
                " salary_currency, salary_period from history.int_postings_daily"
                " where provider = ? and board = ? and posting_id in (select unnest(?)) order by 1",
                [r.board["provider"], r.board["board"], ids]).fetchall()  # fmt: skip
            span = set(r.listed)
            got = [(x[0], x[1], x[2], x[3], x[4], tuple(x[5:]) if x[5] is not None else None)
                   for x in rows_ if self.n(x[0]) in span]  # fmt: skip
            if got != want:
                bad += 1
                n = next(
                    (k for k, (g, w) in enumerate(zip(got, want, strict=False)) if g != w), len(got)
                )
                diffs.append(f"{b.key(r)} [{r.job['note']}] line {n}: {got[n] if n < len(got) else 'missing'}"
                             f" / true {want[n] if n < len(want) else 'none'}")  # fmt: skip
        con.close()
        return len(picked), bad, diffs

    # ---- days, holds and silence --------------------------------------------------------------------------------------

    def told(self, a: int, b: int, words: tuple[str, ...] = ()) -> bool:
        """Did an alert issue say something (with one of ``words``) or a run turn red?"""
        issues = json.loads((self.dir / "github.json").read_text())["issues"]
        for i in issues:
            if "token-expiry" in i["labels"]:
                continue
            for at, what, body in i["log"]:
                if what != "closed" and a <= self.n(at) <= b and (
                    not words or any(w in body or w in i["title"] for w in words)):  # fmt: skip
                    return True
        return not words and any(a <= e["day"] <= b and e["result"] == "failure" for e in self.runs)

    def days(self) -> list[dict[str, Any]]:
        at = datetime.fromisoformat(self.shots[-1][1]["at"])
        stored = self.stored(at)
        out = []
        last_pub: int | None = None
        for d in range(self.ndays):
            runs = [e for e in self.pipeline_runs(at) if e["day"] == d]
            states = [e["outputs"].get("pipeline", {}).get("status", "failed") for e in runs]
            pub = self.delivered(at).get(d) == "published"
            row = {"day": str(self.d(d)), "ran": len(runs), "stored": d in stored, "published": pub,
                   "states": states, "good": None}  # fmt: skip
            if runs:
                reads = self.reads({d}, at).get(d, {})
                b = self.book(d, {x for x in stored if x < d} | {d}, at)
                ok = len(b.read_ok()) / max(1, b.followed())
                change = 0.0
                if last_pub is not None and reads:
                    prev = self.book(last_pub, {x for x in stored if x <= last_pub}, at)
                    change = len(b.listed()) / max(1, len(prev.listed())) - 1
                row["good"] = ok >= 0.9 and abs(change) <= 0.35
                row["boards_ok"] = round(ok, 3)
            if pub:
                last_pub = d
            out.append(row)
        return out

    def silent(self) -> list[str]:
        """Troubles that cost something and that nobody was told about."""
        out = []
        table = self.days()
        for d, row in enumerate(table):
            if not row["published"] and not self.told(d, d + 1):
                out.append(f"{row['day']}: no data published, no alert and no red run")
        end = datetime.combine(self.d(self.ndays), datetime.min.time(), UTC)
        said_404: dict[str, int] = {}  # board -> the first stored day on which it did not exist
        read = self.reads(self.stored(end), end)
        for d, boards in sorted(read.items()):
            for key, what in boards.items():
                if what == "404":
                    said_404.setdefault(key, d)
        for b in self.truth["boards"]:
            # Counted from the first answer that said so, and only when a run followed after
            # the seven days while the board was still on the list: nobody can know it before.
            g = b["gone_from"] and said_404.get(f"{b['provider']}|{b['board']}")
            if (
                g is None
                or b["gone_from"] < 0
                or g + GONE_AFTER + 3 >= self.ndays
                or not any(g + GONE_AFTER <= d < b["tracked"][1] for d in read)
            ):
                continue
            if not self.told(g, min(self.ndays, g + 21), (b["board"],)):
                out.append(
                    f"{self.d(g)}: board {b['provider']}/{b['board']} is gone, its roles stay"
                )
        for e in self.log:
            if "storage" not in e or self.told(e["day"], e["day"] + 1):
                continue
            if not self.told(e["day"], e["day"] + 2, (e["asset"], e["asset"].split(".")[0])):
                out.append(f"{self.d(e['day'])}: stored file {e['asset']} {e['storage'][6:]}")
        return out


# ---- reading what is public ------------------------------------------------------------------------


def csv_rows(p: Path) -> list[dict[str, str]]:
    with p.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def dataset_rows(p: Path) -> list[dict[str, Any]]:
    """The monthly file; a time no calendar holds (year 0) comes back as text."""
    import pyarrow as pa
    import pyarrow.parquet as pq

    t = pq.read_table(p)
    raw = t["published_at"].cast(pa.int64()).to_pylist()
    out = t.drop_columns(["published_at"]).to_pylist()
    zero = datetime(1970, 1, 1, tzinfo=UTC)
    for r, us in zip(out, raw, strict=True):
        try:
            r["published_at"] = None if us is None else zero + timedelta(microseconds=us)
        except OverflowError:
            r["published_at"] = f"{us} microseconds from 1970, a year outside the calendar"
    return out


def rows(p: Path, keys: int) -> dict[Any, dict[str, Any]]:
    out: dict[Any, dict[str, Any]] = {}
    for r in csv_rows(p):
        names = list(r)
        k = tuple(r[n] for n in names[:keys])
        out[k if keys > 1 else k[0]] = {n: r[n] for n in names[keys:]}
    return out


def pct(a: int, b: int) -> float | None:
    """A share as the page prints it, in whole percent."""
    return float((200 * a + b) // (2 * b)) if b else None  # a half is rounded up


def _cells(html: str) -> list[list[str]]:
    out = []
    for tr in re.findall(r"<tr>(.*?)</tr>", html, flags=re.S):
        cells = re.findall(r"<td[^>]*>(.*?)</td>", tr, flags=re.S)
        if cells:
            out.append([unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in cells])
    return out


def html_table(page: str, title: str) -> list[list[str]]:
    i = page.find(title)
    if i < 0:
        return []
    return _cells(page[i : page.find("</table>", i)])


def html_bars(page: str, title: str) -> dict[str, float]:
    i = page.find(f"<figcaption>{title}")
    part = page[i : page.find("</figure>", i)]  # with the rows that fold out
    found = re.findall(r'title="([^"]+): ([\d,]+)[^"]*"', part)
    return {unescape(k): float(v.replace(",", "")) for k, v in found}


def html_columns(page: str, title: str) -> dict[str, float]:
    i = page.find(f"<figcaption>{title}")
    part = page[i : page.find("</figure>", i)]
    out: dict[str, float] = {}
    for b in BANDS:
        m = re.search(rf"{re.escape(b)}[^\d]*?:? ?([\d,]+)\b", part)
        if m:
            out[b] = float(m.group(1).replace(",", ""))
    return out


# ---- the table ----------------------------------------------------------------------------------------


def report(j: Judge, warehouse: Path | None, show: int) -> dict[str, Any]:
    j.judge()
    table = j.days()
    cells = [w for w in j.wrong if w.file.startswith("job_postings_")]
    numbers = {
        (w.day, w.file, w.name): w for w in j.wrong if not w.file.startswith("job_postings_")
    }
    silent = j.silent()
    lost = [r["day"] for r in table if not r["stored"]]
    unpublished = [r["day"] for r in table if not r["published"]]
    needless = [r["day"] for r in table if not r["published"] and r["good"] and r["stored"]]
    out: dict[str, Any] = {
        "days": j.ndays, "compared": j.compared,
        "wrong_numbers": len(numbers), "wrong_days": len({w.day for w in numbers.values()}),
        "wrong_rows": len(j.rows_wrong), "rows": j.rows_seen,
        "days_published": j.ndays - len(unpublished), "days_unpublished": unpublished,
        "days_lost": lost, "held_without_need": needless, "silent": silent,
    }  # fmt: skip
    by_file = Counter(w.file for w in numbers.values())
    print(json.dumps({k: v for k, v in out.items() if not isinstance(v, list)}, indent=1))
    print("days without data in the history:", *lost)
    print("good days not published on the day:", *needless)
    print("not published:", *unpublished)
    gone = [x for x in silent if "is gone" in x]
    print(
        f"silent: {len(gone)} boards gone, and", *(x for x in silent if x not in gone), sep="\n  "
    )
    print("wrong numbers by file:", dict(by_file.most_common()))
    names = Counter(
        (w.file, re.sub(r"\d{4}-\d\d-\d\d|https\S+|Company \d+", "*", w.name))
        for w in numbers.values()
    )
    for (file, name), n in names.most_common(show):
        w = next(
            x
            for x in numbers.values()
            if x.file == file
            and re.sub(r"\d{4}-\d\d-\d\d|https\S+|Company \d+", "*", x.name) == name
        )
        print(
            f"  {n:4d}  {file} {name}: such as {j.d(w.day)} shown {str(w.shown)[:70]} true {str(w.true)[:70]}"
        )
    cols = Counter(c for v in j.rows_wrong.values() for c in v)
    print("wrong dataset rows by column:", dict(cols.most_common()))
    why = Counter((n or "calm") for (_, n), _ in j.rows_wrong.items())
    print("wrong dataset rows by trouble:", dict(why.most_common(show)))
    seen: set[str] = set()
    for w in cells:
        col = w.name.rsplit(" ", 1)[-1] + "|" + w.why.split("+")[0]
        if col not in seen and len(seen) < show:
            seen.add(col)
            print(f"        {w.file} {w.name} [{w.why}]: shown {w.shown!r} true {w.true!r}")
    if warehouse is not None:
        n, bad, diffs = j.history(warehouse)
        out["history_checked"], out["history_wrong"] = n, bad
        print(f"history: {bad} of {n} postings have a wrong line")
        for x in diffs[:12]:
            print("   ", x)
    return out


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("storm", type=Path)
    p.add_argument("--warehouse", type=Path, help="a warehouse to read the history from")
    p.add_argument("--json", type=Path)
    p.add_argument("--show", type=int, default=40)
    a = p.parse_args()
    built = a.storm / "last.duckdb"
    warehouse = a.warehouse or (built if built.exists() else None)
    out = report(Judge(a.storm), warehouse, a.show)
    if a.json:
        a.json.write_text(json.dumps(out, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
