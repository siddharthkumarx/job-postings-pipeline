"""Work out numbers that were already published once more, from the stored files alone.

It imports nothing from ``src/`` or ``dbt/`` and uses no database: the stored daily files are
read into plain Python, and the rules are those of the documents (docs/data-contracts.md,
docs/decisions.md). The one thing it shares with the pipeline is the published table of role
names (``dbt/seeds/role_taxonomy.csv``): that table is the definition of a role, not code.

    python scripts/recheck_published.py --assets DIR --actions runs.json 2026-11-25 2026-12-22

``DIR`` holds the assets of the ``bronze-*`` releases; ``runs.json`` is the list of runs of
daily.yml as GitHub's API gives it. The published side is read from the repository's history:
the last commit that a run made on that day.
"""

from __future__ import annotations

import argparse
import csv
import io
import json
import re
import statistics
import subprocess
from bisect import bisect_right
from collections import Counter, defaultdict
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from typing import Any

import pyarrow.parquet as pq

FIRST_DAY = date(2026, 11, 4)
SLOT = time(7, 41)
TRIGGER = date(2026, 12, 11)  # the day the on-time trigger was built (D-022)
YEARLY = {"year": 1, "month": 12, "week": 52, "day": 260, "hour": 2080}  # data-contracts.md
PAY = (10_000, 2_000_000)  # a yearly dollar figure outside of this is left out
DATA_ROLES = ("data_engineer", "analytics_engineer", "data_analyst", "ml_engineer")

STATES = {
    "Alabama": "AL", "Alaska": "AK", "Arizona": "AZ", "Arkansas": "AR", "California": "CA",
    "Colorado": "CO", "Connecticut": "CT", "Delaware": "DE", "Florida": "FL", "Hawaii": "HI",
    "Idaho": "ID", "Illinois": "IL", "Indiana": "IN", "Iowa": "IA", "Kansas": "KS",
    "Kentucky": "KY", "Louisiana": "LA", "Maine": "ME", "Maryland": "MD", "Massachusetts": "MA",
    "Michigan": "MI", "Minnesota": "MN", "Mississippi": "MS", "Missouri": "MO", "Montana": "MT",
    "Nebraska": "NE", "Nevada": "NV", "New Hampshire": "NH", "New Jersey": "NJ",
    "New Mexico": "NM", "New York": "NY", "North Carolina": "NC", "North Dakota": "ND",
    "Ohio": "OH", "Oklahoma": "OK", "Oregon": "OR", "Pennsylvania": "PA", "Rhode Island": "RI",
    "South Carolina": "SC", "South Dakota": "SD", "Tennessee": "TN", "Texas": "TX", "Utah": "UT",
    "Vermont": "VT", "Virginia": "VA", "Washington": "WA", "West Virginia": "WV",
    "Wisconsin": "WI", "Wyoming": "WY", "District of Columbia": "DC",
    "Puerto Rico": "PR", "Georgia": "GA",
}  # fmt: skip
US = re.compile(r"\b(united states|usa|u\.s\.a?\.?)(?![a-z])|\bUS\b", re.I)
US_CODE = re.compile(r"(?:^|[,\s(-])(" + "|".join(STATES.values()) + r")(?=$|[\s,;)/|0-9-])")
US_NAME = re.compile(r"\b(" + "|".join(s for s in STATES if s != "Georgia") + r")\b", re.I)
ABROAD = re.compile(
    r"\b((?<!new )mexico|canada|united kingdom|uk|england|scotland|ireland|france|germany"
    r"|deutschland|spain"
    r"|portugal|italy|netherlands|belgium|switzerland|austria|poland|sweden|norway|denmark|finland"
    r"|czech\w*|romania|bulgaria|hungary|greece|turkey|türkiye|ukraine|serbia|croatia|estonia"
    r"|latvia|lithuania|luxembourg|iceland|cyprus|israel|india|china|japan|south korea|korea"
    r"|singapore|taiwan|hong kong|thailand|vietnam|indonesia|malaysia|philippines|australia"
    r"|new zealand|brazil|brasil|argentina|chile|colombia|peru|costa rica|uruguay|panama"
    r"|guatemala|united arab emirates|uae|saudi arabia|qatar|egypt|nigeria|kenya|ghana"
    r"|south africa|morocco|pakistan|bangladesh|sri lanka|nepal|kazakhstan|armenia|slovakia"
    r"|slovenia|malta|jordan|kuwait|bahrain|lebanon|emea|apac|latam|latin america|europe"
    r"|ontario|quebec|british columbia|alberta|manitoba|nova scotia|saskatchewan)\b",
    re.I,
)
FAR = re.compile(r"\bremote|\banywhere\b")
WORK = re.compile(r"(?:remote|hybrid|on-?site|anywhere|in office|global|worldwide)?", re.I)
SPLIT = re.compile(r"\s*(?:;|\||•|\n| / |\bor\b)\s*")


class Places:
    """Is a job in the US? From the board's own country field, else from the first place in the
    text that says so; a bare city counts as the country it is written with elsewhere."""

    def __init__(self) -> None:
        self.cities: dict[str, Counter[bool]] = defaultdict(Counter)
        self.known: dict[tuple[str, str], bool | None] = {}

    @staticmethod
    def stated(part: str) -> bool | None:
        if ABROAD.search(part) and not US.search(part):
            return False
        if US.search(part) or US_CODE.search(part) or US_NAME.search(part):
            return True
        return None

    def learn(self, text: str) -> None:
        for part in SPLIT.split(text):
            says = self.stated(part)
            if says is not None and "," in part:
                self.cities[part.split(",")[0].strip().lower()][says] += 1

    def in_us(self, text: str, hint: str) -> bool | None:
        key = (text, hint)
        if key not in self.known:
            self.known[key] = self._in_us(text, hint)
        return self.known[key]

    def _in_us(self, text: str, hint: str) -> bool | None:
        if hint:
            return bool(US.search(hint)) or hint.strip().upper() == "US"
        for part in SPLIT.split(text):
            says = self.stated(part)
            if says is not None:
                return says
            for piece in re.split(r"[,(-]", part):
                if WORK.fullmatch(piece.strip()):
                    continue
                seen = self.cities.get(piece.strip().lower())
                if seen and sum(seen.values()) >= 3:
                    return seen[True] > seen[False]
        return None


class Roles:
    """Role family of a title: the first rule of the published table that fits."""

    def __init__(self, table: Path) -> None:
        with table.open(encoding="utf-8") as fh:
            rows = sorted(csv.DictReader(fh), key=lambda r: int(r["priority"]))
        self.rules = [
            (r["role_family"], re.compile(r["pattern"]),
             re.compile(r["exclude_pattern"]) if r["exclude_pattern"] else None)
            for r in rows
        ]  # fmt: skip
        self.known: dict[str, str] = {}

    def of(self, title: str) -> str:
        title = " ".join(title.split())
        if title not in self.known:
            self.known[title] = next(
                (f for f, yes, no in self.rules
                 if yes.search(title) and not (no and no.search(title))), "other"
            )  # fmt: skip
        return self.known[title]


class Job:
    __slots__ = ("board", "closed", "first", "first_fetch", "last", "missed", "row", "sha")

    def __init__(self, board: int, first: date, first_fetch: bool) -> None:
        self.board, self.first, self.first_fetch = board, first, first_fetch
        self.last = first
        self.missed: date | None = None  # first successful read of its board without it
        self.closed: date | None = None  # the second one confirms the closing
        self.row: tuple[Any, ...] = ()
        self.sha = ""


COLUMNS = ("provider", "board", "posting_id", "title", "location_raw", "country_hint",
           "workplace_type_raw", "desc_remote_hint", "description_sha256",
           "api_salary_min", "api_salary_max", "api_salary_currency", "api_salary_period",
           "desc_salary_min", "desc_salary_max", "desc_salary_currency",
           "desc_salary_period")  # fmt: skip


class History:
    """Every posting, day by day, in plain Python."""

    def __init__(self, assets: Path) -> None:
        self.assets = assets
        self.jobs: dict[tuple[str, str, str], Job] = {}
        self.boards: dict[tuple[str, str], int] = {}
        self.read_before: set[int] = set()
        self.on_board: dict[int, set[tuple[str, str, str]]] = defaultdict(set)
        self.gone_since: dict[int, date] = {}  # first "no such board" since the last good read
        self.places = Places()

    def day(self, d: date) -> dict[str, Any]:
        """Read one day and return what happened on it."""
        log = pq.read_table(
            self.assets / f"board_runs_{d}.parquet",
            columns=["provider", "board", "status", "postings"],
        ).to_pylist()
        table = pq.read_table(self.assets / f"postings_{d}.parquet", columns=list(COLUMNS))
        listed: dict[int, dict[tuple[str, str, str], tuple[Any, ...]]] = defaultdict(dict)
        for row in zip(*(table[c].to_pylist() for c in COLUMNS), strict=True):
            b = self.boards.setdefault((row[0], row[1]), len(self.boards))
            listed[b][(row[0], row[1], row[2])] = row
        out: Counter[str] = Counter()
        out["boards"] = len(log)
        renamed = 0
        for r in log:
            b = self.boards.setdefault((r["provider"], r["board"]), len(self.boards))
            if r["status"] == "not_found":
                self.gone_since.setdefault(b, d)
            if r["status"] != "ok":
                continue
            self.gone_since.pop(b, None)
            out["boards_ok"] += 1
            here = listed.get(b, {})
            fresh: dict[tuple[str, str, str], list[str]] = defaultdict(list)
            for key, row in here.items():
                out["listed"] += 1
                job = self.jobs.get(key)
                if job is None:
                    job = self.jobs[key] = Job(b, d, b not in self.read_before)
                    self.on_board[b].add(key)
                    out["first_fetch" if job.first_fetch else "new"] += 1
                    fresh[(row[3], row[4] or "", row[8] or "")].append(key[2])
                elif job.closed:
                    out["reopened"] += 1
                job.last, job.missed, job.closed, job.row = d, None, None, row
            for key in self.on_board[b] - here.keys():
                job = self.jobs[key]
                if job.closed:
                    continue
                if job.missed is None:
                    job.missed = d
                    same = fresh.get((job.row[3], job.row[4] or "", job.row[8] or ""))
                    if same and job.row[8]:  # the same title, place and text under a new id
                        same.pop()
                        renamed += 1
                else:
                    job.closed = d
                    out["closed"] += 1
            self.read_before.add(b)
        out["open"] = sum(j.closed is None for j in self.jobs.values())
        out["renamed"] = renamed
        dead = {b for b, since in self.gone_since.items() if (d - since).days >= 7}
        out["dead_boards"] = len(dead)
        out["open_on_dead_boards"] = sum(
            j.closed is None and j.board in dead for j in self.jobs.values()
        )
        return dict(out)

    def remote(self) -> Counter[str]:
        """Remote, hybrid or neither: the board's own field, else the place, else the text."""
        out: Counter[str] = Counter()
        for j in self.jobs.values():
            if j.closed:
                continue
            for text in (j.row[6], j.row[4], j.row[7]):
                t = (text or "").lower()
                kind = "hybrid" if "hybrid" in t else "remote" if FAR.search(t) else ""
                if kind or (text is j.row[6] and re.search(r"on-?site|office|in[- ]person", t)):
                    break
            out[kind or "neither"] += 1
        return out

    def pay(self, roles: Roles, fx: Fx) -> dict[str, tuple[int, float]]:
        """Role -> (US postings with a salary, median of the middle of their range in USD)."""
        for j in self.jobs.values():
            self.places.learn(j.row[4] or "")
        self.places.known.clear()
        mids: dict[str, list[float]] = defaultdict(list)
        for j in self.jobs.values():
            row = j.row
            lo, hi, cur, period = row[9:13] if row[9] is not None and row[12] else row[13:17]
            if lo is None or period not in YEARLY:
                continue
            hi = lo if hi is None else hi
            rate = fx.usd(cur, j.first)
            if rate is None:
                continue
            a, b = lo * YEARLY[period] * rate, hi * YEARLY[period] * rate
            if not (PAY[0] <= a <= PAY[1] and PAY[0] <= b <= PAY[1]):
                continue
            if self.places.in_us(row[4] or "", row[5] or ""):
                mids[roles.of(row[3])].append((round(a) + round(b)) / 2)
                mids["all"].append((round(a) + round(b)) / 2)
        return {k: (len(v), round(statistics.median(v))) for k, v in mids.items()}


class Fx:
    def __init__(self, path: Path) -> None:
        t = pq.read_table(path).to_pylist()
        per: dict[str, dict[date, float]] = defaultdict(dict)
        for r in t:
            per[r["currency"]][r["rate_date"]] = r["per_eur"]
        self.days = {c: sorted(v) for c, v in per.items()}
        self.per = per

    def usd(self, currency: str | None, d: date) -> float | None:
        if currency == "USD":
            return 1.0
        days = self.days.get(currency or "", [])
        k = bisect_right(days, d)
        if not k:
            return None
        day = days[k - 1]
        eur = 1.0 if currency == "EUR" else self.per[currency or ""][day]
        return self.per["USD"][day] / eur


# ---- what was published ------------------------------------------------------------------


def _git(*args: str) -> str:
    return subprocess.run(["git", *args], capture_output=True, text=True, check=True).stdout


def commits(ref: str) -> dict[date, str]:
    """Run date -> the last commit its runs made."""
    out: dict[date, str] = {}
    for line in _git("log", "--format=%h %s", ref).splitlines():
        if m := re.match(r"(\w+) data: run (\d{4}-\d\d-\d\d) \(published\)", line):
            out.setdefault(date.fromisoformat(m.group(2)), m.group(1))
    return out


def published(commit: str) -> dict[str, Any]:
    def table(name: str) -> list[dict[str, str]]:
        return list(csv.DictReader(io.StringIO(_git("show", f"{commit}:public/summary/{name}"))))

    st = json.loads(_git("show", f"{commit}:public/status.json"))
    run = json.loads(_git("show", f"{commit}:public/runs.jsonl").splitlines()[-1])
    mix = {r["remote_type"]: int(r["open_roles"]) for r in table("remote_mix.csv")}
    pay = {
        r["role_family"]: (int(r["postings_with_salary"]), float(r["median_usd"] or 0))
        for r in table("salary_bands.csv")
        if r["seniority"] == "all"
    }
    return {"status": st, "run": run, "mix": mix, "pay": pay}


# ---- the runs themselves -----------------------------------------------------------------


def ledger(actions: list[dict[str, Any]], until: datetime, day: date) -> dict[str, int]:
    """Days due, delivered and missed, from GitHub's own list of runs. A run delivers the day
    it started on. On time is a start by the owner's trigger within two hours after 07:41 UTC
    (D-022); ``near_slot`` counts a start by anybody, so also by GitHub or by hand."""
    done: dict[date, tuple[datetime, str]] = {}
    attempts = 0
    for r in actions:
        began = datetime.fromisoformat(r["run_started_at"].replace("Z", "+00:00"))
        if began > until:
            continue
        attempts += 1
        if r["conclusion"] == "success":
            done.setdefault(began.date(), (began, r["event"]))
    due = (day - FIRST_DAY).days + 1

    def near(t: datetime) -> bool:
        return timedelta(0) <= t - datetime.combine(t.date(), SLOT, UTC) <= timedelta(hours=2)

    return {
        "due": due, "delivered": len(done), "missed": due - len(done), "attempts": attempts,
        "on_time": sum(
            near(t) and by == "workflow_dispatch" and t.date() >= TRIGGER for t, by in done.values()
        ),
        "near_slot": sum(near(t) for t, _ in done.values()),
    }  # fmt: skip


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--assets", type=Path, required=True)
    p.add_argument("--actions", type=Path, required=True)
    p.add_argument("--ref", default="origin/main")
    p.add_argument("--json", type=Path)
    p.add_argument("days", nargs="+", type=date.fromisoformat)
    a = p.parse_args()
    actions = sorted(json.loads(a.actions.read_text()), key=lambda r: str(r["run_started_at"]))
    made = commits(a.ref)
    history = History(a.assets)
    roles = Roles(Path("dbt/seeds/role_taxonomy.csv"))
    out = []
    stored = sorted(
        date.fromisoformat(f.stem.split("_")[-1]) for f in a.assets.glob("board_runs_*.parquet")
    )
    for d in stored:
        if d > max(a.days):
            break
        mine = history.day(d)
        if d not in a.days:
            continue
        theirs = published(made[d])
        ended = datetime.fromisoformat(theirs["run"]["finished_at"])
        mine["ledger"] = ledger(actions, ended, d)
        mine["mix"] = dict(history.remote())
        mine["pay"] = history.pay(roles, Fx(a.assets / f"fx_{d}.parquet"))
        out.append({"day": d.isoformat(), "commit": made[d], "mine": mine, "published": theirs})
        run, st = theirs["run"], theirs["status"]
        print(d, made[d])
        for name, x, y in (
            ("runs due", st["days_running"], mine["ledger"]["due"]),
            ("runs delivered", st["runs_published"], mine["ledger"]["delivered"]),
            ("runs missed", st["missed_runs"], mine["ledger"]["missed"]),
            ("attempts", st["attempts"], mine["ledger"]["attempts"]),
            ("on time", (st.get("schedule") or {}).get("on_time") or 0, mine["ledger"]["on_time"]),
            ("boards read", run["boards_ok"], mine["boards_ok"]),
            ("listed", run["postings_listed"], mine["listed"]),
            ("open roles", run["open_postings"], mine["open"]),
            ("new", run["new_postings"], mine.get("new", 0)),
            ("closed", run["closed_postings"], mine.get("closed", 0)),
            ("remote", theirs["mix"]["remote"], mine["mix"]["remote"]),
            ("hybrid", theirs["mix"]["hybrid"], mine["mix"]["hybrid"]),
        ):
            print(f"   {name:15s} {x!s:>8} {y!s:>8} {'' if x == y else '<<<'}")
        print("   on boards that no longer exist:", mine["dead_boards"], "boards,",
              mine["open_on_dead_boards"], "open roles; a known job under a new id:",
              mine["renamed"])  # fmt: skip
        for role in ("all", *DATA_ROLES):
            print(f"   pay {role:20s} {theirs['pay'][role]} {mine['pay'][role]}")
    if a.json:
        a.json.write_text(json.dumps(out, indent=1, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
