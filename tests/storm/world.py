"""The made-up world: 1,500 job boards, every posting on them, and what is true each day.

Everything comes from one fixed seed. A day is a UTC date; a board shows the same postings
the whole day, so "what was open on which day" has one answer. ``World.truth()`` writes that
answer down for the judge; ``World.answer()`` is what a board sends back on a day.
"""

from __future__ import annotations

import csv
import io
import json
import random
import re
import uuid
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from tests.storm import facts as f

SEED = 1223

# What a board can do. Three groups by how they work, one list for the pairs.
ANSWERS = (
    "empties", "http_404", "http_429", "http_500", "html_for_json", "json_cut", "slow_60s",
    "other_json",
)  # fmt: skip
LEAVES = ("moved", "deleted")
LIVES = ("ids_anew", "ids_reused", "reopened_3", "reopened_30")
EDITS = ("title_edited", "place_edited")
PAYS = {
    "pay_hour": f.PAY_HOUR, "pay_year": f.PAY_YEAR, "pay_currency": f.PAY_CURRENCY,
    "pay_dots_commas": f.PAY_DOTS, "pay_competitive": f.PAY_COMPETITIVE,
    "pay_zero": f.PAY_ZERO, "pay_swapped": f.PAY_SWAPPED,
}  # fmt: skip
PLACES = {
    "place_remote": f.PLACE_REMOTE, "place_dash": f.PLACE_DASH, "place_georgia": f.PLACE_GEORGIA,
    "place_paris_tx": f.PLACE_NAMESAKES, "place_three_countries": f.PLACE_THREE,
}  # fmt: skip
DATES = ("date_future", "date_past", "date_no_zone")
OTHER = ("ten_places", "ten_languages")
KINDS: tuple[str, ...] = (
    *LEAVES, *LIVES, *EDITS, *OTHER, *DATES, *PAYS, *PLACES, *ANSWERS,
)  # fmt: skip

PROVIDERS = ("greenhouse", "ashby", "lever")


@dataclass
class State:
    """How one posting looks from day ``since`` on."""

    since: int
    title: f.Title
    place: f.Place
    pay: f.Pay
    raw_date: Any  # what the provider sends
    published: str | None  # the opening time that may be published, None when it cannot be true
    stated: str | None = None  # remote | hybrid | onsite, as the company says outside the place
    years: int | None = None  # "N+ years" in the text


@dataclass
class Job:
    tid: int
    states: list[State]
    spans: list[list[int]]  # open on days [a, b)
    ids: list[tuple[int, str]]  # (from day, posting id)
    note: str = ""

    def open_on(self, day: int) -> bool:
        return any(a <= day < b for a, b in self.spans)

    def state(self, day: int) -> State:
        return [s for s in self.states if s.since <= day or s is self.states[0]][-1]

    def pid(self, day: int) -> str:
        return [i for d, i in self.ids if d <= day or (d, i) == self.ids[0]][-1]


@dataclass
class Board:
    provider: str
    token: str
    company: str
    jobs: list[Job] = field(default_factory=list)
    faults: dict[int, str] = field(default_factory=dict)
    gone_from: int | None = None  # the board answers 404 from this day on
    live_from: int = -(10**6)  # the board exists from this day on (a company that moved here)
    tracked: tuple[int, int] = (-(10**6), 10**6)  # in seeds/boards.csv on days [a, b)
    kinds: list[tuple[str, int]] = field(default_factory=list)  # (trouble, first day it acts)

    @property
    def key(self) -> str:
        return f"{self.provider}|{self.token}"


@dataclass(frozen=True)
class Config:
    start: date = date(2026, 12, 24)
    days: int = 60
    boards: int = 1500
    seed: int = SEED
    pairs: bool = True  # every pair of two board troubles on a board of its own
    jobs_mean: float = 7.0
    singles: tuple[tuple[str, int], ...] = ()  # extra (trouble, day) on calm boards
    swapped_pay: bool = True  # False: the same storm, but "from" and "to" in the right order


NEVER = 10**6


class World:
    def __init__(self, cfg: Config) -> None:
        self.cfg = cfg
        self.rng = random.Random(cfg.seed)
        self.boards: list[Board] = []
        self._tid = 0
        self._used: set[str] = set()
        self._make_boards()
        order = [b for b in self.boards]
        self.rng.shuffle(order)
        self._free = order
        if cfg.pairs:
            for i, a in enumerate(KINDS):
                for b in KINDS[i + 1 :]:
                    self._pair(a, b)
        for kind, day in cfg.singles:
            self.add(kind, day)
        self.boards.sort(key=lambda b: (b.provider, b.token))
        self.index = {b.key: b for b in self.boards}

    # ---- building -------------------------------------------------------------------

    def date(self, day: int) -> date:
        return self.cfg.start + timedelta(days=day)

    def day(self, d: date) -> int:
        return (d - self.cfg.start).days

    def _new_id(self, provider: str) -> str:
        while True:
            if provider == "greenhouse":
                pid = str(self.rng.randint(4_000_000, 9_999_999))
            else:
                pid = str(uuid.UUID(int=self.rng.getrandbits(128), version=4))
            if pid not in self._used:
                self._used.add(pid)
                return pid

    def _calm_date(self, provider: str, day: int) -> tuple[Any, str]:
        t = datetime.combine(self.date(day), datetime.min.time(), UTC) + timedelta(
            hours=2, minutes=self.rng.randrange(60)
        )
        return self._raw_date(provider, t), t.isoformat()

    @staticmethod
    def _raw_date(provider: str, t: datetime) -> Any:
        if provider == "lever":
            return int(t.timestamp() * 1000)
        if provider == "greenhouse":
            return (t - timedelta(hours=5)).replace(tzinfo=None).isoformat() + "-05:00"
        return t.isoformat(timespec="milliseconds")

    def _calm_pay(self, provider: str, title: f.Title) -> f.Pay:
        if self.rng.random() > 0.45:
            return f.NO_PAY
        low = (title.base + self.rng.randint(-15, 15)) * 1000
        high = low + self.rng.randint(15, 45) * 1000
        text = f"The base pay range is ${low:,} - ${high:,} per year."
        fieldv = (low, high, "USD", "year") if self.rng.random() < 0.8 else None
        return f.Pay(low, high, "USD", "year", text, fieldv)

    def _state(self, provider: str, since: int, opened: int) -> State:
        title = self.rng.choice(f.TITLES)
        place = self.rng.choices([p for _, p in f.PLACES], [w for w, _ in f.PLACES])[0]
        raw, iso = self._calm_date(provider, opened)
        stated = None
        if place.remote is None and self.rng.random() < 0.35:
            stated = self.rng.choice(("remote", "hybrid", "onsite"))
        years = None
        if title.seniority == "mid" and self.rng.random() < 0.15:
            years = self.rng.choice((1, 3, 6, 10))
        return State(since, title, place, self._calm_pay(provider, title), raw, iso, stated, years)

    def job(self, board: Board, opened: int, closed: int) -> Job:
        self._tid += 1
        j = Job(self._tid, [self._state(board.provider, opened, opened)], [[opened, closed]],
                [(opened, self._new_id(board.provider))])  # fmt: skip
        board.jobs.append(j)
        return j

    def _life(self) -> int:
        return 2 + int(self.rng.expovariate(1 / 45))

    def _make_boards(self) -> None:
        cfg, rng = self.cfg, self.rng
        n_lever = max(1, round(cfg.boards * 52 / 1500))
        n_ashby = round(cfg.boards * 669 / 1500)
        for i in range(cfg.boards):
            provider = (
                "lever" if i < n_lever else "ashby" if i < n_lever + n_ashby else "greenhouse"
            )
            b = Board(provider, f"co{i:04d}", f"Company {i:04d}")
            self.boards.append(b)
            for _ in range(max(1, int(rng.gauss(cfg.jobs_mean, 3)))):
                opened = -rng.randint(1, 150)
                self.job(b, opened, rng.randint(1, 90) if rng.random() < 0.75 else NEVER)
            for day in range(1, cfg.days):  # new roles, about 2 % of the open ones a day
                if rng.random() < 0.024 * cfg.jobs_mean:
                    self.job(b, day, day + self._life())
            for j in b.jobs:  # a few ordinary edits
                if rng.random() < 0.06:
                    day = rng.randint(2, max(2, cfg.days - 1))
                    if j.open_on(day) and j.open_on(day - 1):
                        s = j.state(day)
                        j.states.append(
                            State(
                                day,
                                s.title,
                                s.place,
                                self._calm_pay(provider, s.title),
                                s.raw_date,
                                s.published,
                                s.stated,
                                s.years,
                            )
                        )

    # ---- troubles ---------------------------------------------------------------------

    def _take(self, provider: str | None, lever_ok: bool = True) -> Board:
        for i, b in enumerate(self._free):
            if (provider is None or b.provider == provider) and (lever_ok or b.provider != "lever"):
                return self._free.pop(i)
        raise RuntimeError("no calm board left")

    def _window(self, kinds: tuple[str, ...]) -> tuple[int, int]:
        last = self.cfg.days - 1
        hi = last - 4
        if "reopened_30" in kinds:
            hi = last - 33
        elif any(k in LEAVES for k in kinds):
            hi = last - 12
        return 3, max(3, hi)

    def _pair(self, a: str, b: str) -> None:
        lo, hi = self._window((a, b))
        board = self._take(None, lever_ok="date_no_zone" not in (a, b))
        self._apply(board, (a, b), self.rng.randint(lo, hi))

    def add(self, kind: str, day: int) -> Board:
        """One more trouble on a calm board, acting on ``day``."""
        board = self._take(None, lever_ok=kind != "date_no_zone")
        self._apply(board, (kind,), day)
        return board

    def _pick(self, provider: str, options: list[Any]) -> Any:
        ok = [o for o in options
              if not (provider == "greenhouse" and getattr(o, "hint", None))]  # fmt: skip
        value = self.rng.choice(ok)
        if not self.cfg.swapped_pay and isinstance(value, f.Pay) and value.field:
            low, high, cur, per = value.field
            value = replace(value, field=(min(low, high), max(low, high), cur, per))  # type: ignore[type-var,call-overload]
        return value

    def _dated(self, provider: str, kind: str, opened: int) -> tuple[Any, str | None]:
        if kind == "date_future":
            return self.rng.choice(f.DATE_FUTURE_MS if provider == "lever" else f.DATE_FUTURE), None
        if kind == "date_past":
            return self.rng.choice(f.DATE_PAST_MS if provider == "lever" else f.DATE_PAST), None
        t = f"{self.date(opened).isoformat()}T02:30:00"
        return t, t + "+00:00"

    def _apply(self, board: Board, kinds: tuple[str, ...], day: int) -> None:
        """Let ``kinds`` happen on one board around one posting, the focal one."""
        rng, p = self.rng, board.provider
        acts = [k for k in kinds if k in (*ANSWERS, *LEAVES, *LIVES, *EDITS)]
        opened = max(1, day - 2) if acts else day
        focal = self.job(board, opened, min(NEVER, day + rng.randint(4, 24)))
        if rng.random() < 0.4:
            focal.spans[0][1] = NEVER
        focal.note = "+".join(kinds)
        first = focal.states[0]

        def edit(at: int, **changes: Any) -> None:
            s = focal.state(at)
            if s.since == at:
                for k, v in changes.items():
                    setattr(s, k, v)
            else:
                focal.states.append(State(**{**s.__dict__, **changes, "since": at}))
                focal.states.sort(key=lambda x: x.since)

        # How it is described: the first of a group from the start, a second one as an edit.
        for group in (PAYS, PLACES):
            for n, k in enumerate(x for x in kinds if x in group):
                value = self._pick(p, list(group[k]))
                name = "pay" if group is PAYS else "place"
                changes: dict[str, Any] = {name: value}
                if name == "place":
                    changes["stated"] = None
                if n == 0:
                    for kk, vv in changes.items():
                        setattr(first, kk, vv)
                else:
                    edit(day if day > opened else day + 1, **changes)
        for n, k in enumerate(x for x in kinds if x in DATES):
            raw, iso = self._dated(p, k, opened)
            if n == 0:
                first.raw_date, first.published = raw, iso
            else:
                edit(day if day > opened else day + 1, raw_date=raw, published=iso)
        if "ten_languages" in kinds:
            n = rng.randrange(10)
            first.title = f.LANGUAGE_TITLES[n]
            first.years = None
            if not any(k in PLACES for k in kinds):
                first.place, first.stated = f.LANGUAGE_PLACES[n], None
        if "ten_places" in kinds:
            if not any(k in PLACES for k in kinds) and "ten_languages" not in kinds:
                first.place = f.Place(f.TEN_PLACES[0], "US", "CA", "San Francisco",
                                      more=tuple(f.TEN_PLACES[1:]))  # fmt: skip
                first.stated = None
            else:  # keep the special place first and add the others
                first.place = f.Place(**{**first.place.__dict__, "more": tuple(f.TEN_PLACES[1:])})
            if rng.random() < 0.5:  # or the same job posted ten times, once per place
                for text in f.TEN_PLACES[1:4]:
                    twin = self.job(board, opened, focal.spans[0][1])
                    city, st = text.split(", ")
                    twin.states[0] = State(**{
                        **first.__dict__, "place": f.Place(text, "US", st, city), "stated": None,
                    })  # fmt: skip
                    twin.note = f"twin of {focal.tid}"

        # What happens to it.
        back = day
        if "reopened_3" in kinds or "reopened_30" in kinds:
            gap = 3 if "reopened_3" in kinds else 30
            back = day + gap
            focal.spans = [[opened, day], [back, NEVER]]
            if "reopened_3" in kinds and "reopened_30" in kinds:
                focal.spans = [[opened, day], [day + 3, day + 6], [day + 36, NEVER]]
        if "title_edited" in kinds:
            other = rng.choice([t for t in f.TITLES if t.family != focal.state(day).title.family])
            edit(day if back == day else back, title=other, years=None)
        if "place_edited" in kinds:
            other_p = rng.choice([x for _, x in f.PLACES if x.text != focal.state(day).place.text])
            edit(day if back == day else back, place=other_p, stated=None)
        if "ids_anew" in kinds:
            at = back
            for j in board.jobs:
                if j.open_on(at) and min(a for a, _ in j.spans) < at:
                    j.ids.append((at, self._new_id(p)))
        if "ids_reused" in kinds:
            at = day if back == day else back + 4
            end = at if rng.random() < 0.6 else at - 3 if at - 3 > max(opened, back) else at
            for s in focal.spans:
                s[1] = min(s[1], end)
            focal.spans = [s for s in focal.spans if s[0] < s[1]]
            heir = self.job(board, at, NEVER)
            heir.ids = [(at, focal.pid(at))]
            while heir.states[0].title.family == focal.state(at).title.family:
                heir.states[0].title = rng.choice(f.TITLES)
            heir.states[0].years = None
            heir.note = f"takes the id of {focal.tid}"
        fault_day = back
        for k in kinds:
            if k in ANSWERS:
                while fault_day in board.faults:
                    fault_day += 1
                board.faults[fault_day] = k
                board.kinds.append((k, fault_day))
                fault_day += 1
        leave = max(fault_day, back) if any(k in ANSWERS for k in kinds) else back
        if leave != day and "ids_reused" in kinds:
            leave += 5
        if "moved" in kinds:
            self._move(board, leave)
            if "deleted" in kinds:  # the new board is deleted later on
                new = self.boards[-1]
                new.gone_from = leave + 14
                new.kinds.append(("deleted", leave + 14))
                self._end_all(new, leave + 14)
        elif "deleted" in kinds:
            board.gone_from = leave
            self._end_all(board, leave)
        for k in kinds:
            if k in ANSWERS or (k == "deleted" and "moved" in kinds):
                continue
            board.kinds.append((k, leave if k in LEAVES else back if k in (*LIVES, *EDITS)
                                else opened))  # fmt: skip

    @staticmethod
    def _end_all(board: Board, day: int) -> None:
        for j in board.jobs:
            for s in j.spans:
                s[1] = min(s[1], day)
            j.spans = [s for s in j.spans if s[0] < s[1]] or [[day, day]]

    def _move(self, board: Board, day: int) -> None:
        """The company leaves for another provider: the old board answers 404, the same roles
        appear on a new board. Nine days later the owner changes the line in boards.csv."""
        others = [x for x in PROVIDERS if x != board.provider]
        new = Board(others[self.rng.randrange(2)], board.token + "n", board.company)
        for j in list(board.jobs):
            left = [[max(a, day), b] for a, b in j.spans if b > day]
            if not left:
                continue
            self._tid += 1
            s = State(**{**j.state(day).__dict__, "since": left[0][0]})
            if new.provider == "greenhouse" and s.place.hint:
                s.place, s.stated = f.PLACES[0][1], None
            t = datetime.fromisoformat(s.published) if s.published else None
            if t is None:
                raw, s.published = self._calm_date(new.provider, min(day, left[0][0]))
                s.raw_date = raw
            else:
                s.raw_date = self._raw_date(new.provider, t)
            new.jobs.append(Job(self._tid, [s], left, [(left[0][0], self._new_id(new.provider))],
                                f"moved from {j.tid}"))  # fmt: skip
        self._end_all(board, day)
        board.gone_from = day
        swap = day + 9
        board.tracked = (board.tracked[0], swap)
        new.live_from, new.tracked = day, (swap, NEVER)
        self.boards.append(new)

    # ---- what a board answers -----------------------------------------------------------

    def fault(self, board: Board, day: int) -> str:
        if board.gone_from is not None and day >= board.gone_from:
            return "gone"
        if day < board.live_from:
            return "gone"
        return board.faults.get(day, "ok")

    def listed(self, board: Board, day: int) -> list[Job]:
        return [j for j in board.jobs if j.open_on(day)]

    def payload(self, board: Board, day: int) -> Any:
        jobs = [] if self.fault(board, day) == "empties" else self.listed(board, day)
        items = [self.render(board, j, day) for j in jobs]
        if board.provider == "greenhouse":
            return {"jobs": items, "meta": {"total": len(items)}}
        if board.provider == "ashby":
            return {"apiVersion": "1", "jobs": items}
        return items

    def text(self, job: Job, s: State) -> str:
        """The job ad. It names no person and is never stored by the pipeline."""
        parts = [f"Role {job.tid}. We build things people use.", s.pay.text]
        if s.years:
            parts.append(f"You bring {s.years}+ years of relevant experience.")
        return " ".join(x for x in parts if x)

    def render(self, board: Board, job: Job, day: int) -> dict[str, Any]:
        s, pid, p = job.state(day), job.pid(day), board.provider
        text = self.text(job, s)
        if p == "greenhouse":
            if s.stated:
                text += {"remote": " This is a remote position.", "hybrid": " This role is hybrid.",
                         "onsite": " This role is on-site."}[s.stated]  # fmt: skip
            return {
                "absolute_url": f"https://boards.greenhouse.io/{board.token}/jobs/{pid}",
                "company_name": board.company,
                "content": "&lt;p&gt;" + text.replace("&", "&amp;amp;") + "&lt;/p&gt;",
                "departments": [{"id": 1, "name": s.title.family.replace("_", " ").title()}],
                "first_published": s.raw_date,
                "id": int(pid),
                "internal_job_id": job.tid,
                "location": {"name": s.place.text},
                "metadata": None,
                "offices": [{"id": n, "name": x, "location": x} for n, x in enumerate(s.place.more)],
                "requisition_id": f"R{job.tid}",
                "title": s.title.text,
                "updated_at": s.raw_date,
            }  # fmt: skip
        if p == "ashby":
            comp: list[dict[str, Any]] = []
            if s.pay.field:
                low, high, cur, per = s.pay.field
                comp = [{"compensationType": "Salary", "interval": f"1 {per.upper()}",
                         "currencyCode": cur, "minValue": low, "maxValue": high}]  # fmt: skip
            return {
                "id": pid,
                "title": s.title.text,
                "department": s.title.family.replace("_", " ").title(),
                "team": None,
                "employmentType": "FullTime",
                "location": s.place.text,
                "secondaryLocations": [{"location": x} for x in s.place.more],
                "address": {"postalAddress": {"addressCountry": s.place.hint}} if s.place.hint else None,
                "publishedAt": s.raw_date,
                "isListed": True,
                "isRemote": s.stated == "remote",
                "workplaceType": {"remote": "Remote", "hybrid": "Hybrid", "onsite": "OnSite"}.get(s.stated or ""),
                "jobUrl": f"https://jobs.ashbyhq.com/{board.token}/{pid}",
                "descriptionPlain": text,
                "compensation": {"summaryComponents": comp},
            }  # fmt: skip
        out: dict[str, Any] = {
            "id": pid,
            "text": s.title.text,
            "categories": {
                "commitment": "Full-time", "location": s.place.text,
                "allLocations": [x for x in (s.place.text, *s.place.more) if x],
                "department": s.title.family.replace("_", " ").title(),
            },
            "country": s.place.hint,
            "createdAt": s.raw_date,
            "descriptionPlain": text,
            "hostedUrl": f"https://jobs.lever.co/{board.token}/{pid}",
            "workplaceType": {"remote": "remote", "hybrid": "hybrid", "onsite": "on-site"}.get(s.stated or "", "unspecified"),
        }  # fmt: skip
        if s.pay.field:
            low, high, cur, per = s.pay.field
            interval = "per-hour-wage" if per == "hour" else "per-year-salary"
            out["salaryRange"] = {"min": low, "max": high, "currency": cur, "interval": interval}
        return out

    # ---- files --------------------------------------------------------------------------

    def boards_csv(self, day: int) -> str:
        """seeds/boards.csv as the owner has it on ``day``."""
        out = io.StringIO()
        w = csv.writer(out, lineterminator="\n")
        w.writerow(["provider", "board", "company", "company_name_source", "jobs_at_recon",
                    "us_jobs_at_recon", "us_share", "tech_share", "sources", "notes",
                    "recon_date"])  # fmt: skip
        for b in sorted(self.boards, key=lambda b: (b.provider, b.token)):
            if b.tracked[0] <= day < b.tracked[1]:
                w.writerow([b.provider, b.token, b.company, "api", 5, 5, 1.0, 0.8, "storm", "",
                            (self.cfg.start - timedelta(days=9)).isoformat()])  # fmt: skip
        return out.getvalue()

    def owner_days(self) -> list[int]:
        """Days on which the owner changes boards.csv."""
        return sorted({b.tracked[1] for b in self.boards if b.tracked[1] < self.cfg.days})

    def active(self, kind: str, day: int) -> bool:
        """Does a trouble act on ``day`` somewhere? (Used to prove the pairs.)"""
        for b in self.boards:
            for k, d in b.kinds:
                if k == kind and (d == day or (k in {*PAYS, *PLACES, *DATES, *OTHER} and any(
                        j.note and kind in j.note and j.open_on(day) for j in b.jobs))):  # fmt: skip
                    return True
        return False

    @staticmethod
    def knowable(provider: str, s: State) -> list[Any] | None:
        """The pay as far as a reader can know it: "$90,000" for a job in Toronto could be
        either dollar, unless the provider's own pay field (Greenhouse has none) states it."""
        p = s.pay
        bare = re.search(r"(?<![A-Z])\$", p.text) and "USD" not in p.text
        named = p.field and p.field[0] != 0 and provider != "greenhouse"
        if p.low is None or (bare and not named and s.place.country in f.DOLLAR_AT_HOME):
            return None
        return [p.low, p.high, p.currency, p.period]

    def truth(self) -> dict[str, Any]:
        boards = []
        for b in self.boards:
            boards.append({
                "provider": b.provider, "board": b.token, "company": b.company,
                "tracked": list(b.tracked), "gone_from": b.gone_from, "live_from": b.live_from,
                "faults": {str(k): v for k, v in b.faults.items()},
                "kinds": b.kinds,
                "jobs": [{
                    "tid": j.tid, "note": j.note, "open": j.spans, "ids": j.ids,
                    "states": [{
                        "since": s.since, "title": s.title.text, "family": s.title.family,
                        "seniority": s.title.seniority, "years": s.years,
                        "place": s.place.text, "country": s.place.country,
                        "state": s.place.state, "city": s.place.city,
                        "remote_in_place": s.place.remote, "stated": s.stated,
                        "pay": self.knowable(b.provider, s),
                        "pay_said": [s.pay.low, s.pay.high, s.pay.currency, s.pay.period],
                        "published": s.published,
                    } for s in j.states],
                } for j in b.jobs],
            })  # fmt: skip
        return {"start": self.cfg.start.isoformat(), "days": self.cfg.days, "boards": boards}

    def write_truth(self, path: Path) -> None:
        path.write_text(json.dumps(self.truth(), ensure_ascii=False))
