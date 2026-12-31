"""What should be public: worked out from the truth alone, by the published definitions.

Written without looking at how the pipeline does it, and without importing any of it. The
definitions are the ones a reader finds in docs/data-contracts.md, docs/method.md and the
README. Where the storm knows more than a reader could (a board that is gone, a posting that
only got a new number), the book holds what is true.
"""

from __future__ import annotations

import statistics
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any

from tests.storm.servers import closed_day, rates

HOURS, WEEKS, MONTHS, DAYS = 2080, 52, 12, 260
YEARLY = {"year": 1, "month": MONTHS, "week": WEEKS, "day": DAYS, "hour": HOURS}
GONE_AFTER = 7  # days of "no such board" after which its roles are no longer counted as open
DATA_ROLES = ("data_engineer", "analytics_engineer", "data_analyst", "ml_engineer")


@dataclass
class Role:
    """One posting as a careful reader would keep it: the same job under the same roof."""

    job: dict[str, Any]
    board: dict[str, Any]
    first: int
    last: int
    pid: str
    censored: bool
    listed: list[int] = field(default_factory=list)
    misses: list[int] = field(default_factory=list)
    reopened: list[int] = field(default_factory=list)
    closings: list[int] = field(default_factory=list)  # every day a closing was confirmed
    versions: int = 1
    look: tuple[Any, ...] = ()
    said: tuple[Any, ...] = ()  # the pay in the ad, known in which money or not
    changed: dict[int, tuple[bool, bool]] = field(default_factory=dict)  # day -> pay, title

    @property
    def confirmed(self) -> int | None:
        return self.misses[1] if len(self.misses) >= 2 else None

    @property
    def closed_on(self) -> int | None:
        return self.misses[0] if len(self.misses) >= 2 else None

    def now(self) -> dict[str, Any]:
        return at(self.job["states"], self.last)


def at(states: list[dict[str, Any]], day: int) -> dict[str, Any]:
    found = states[0]
    for s in states:
        if s["since"] <= day:
            found = s
    return found


def pid(job: dict[str, Any], day: int) -> str:
    found = job["ids"][0][1]
    for since, value in job["ids"]:
        if since <= day:
            found = value
    return str(found)


def open_on(job: dict[str, Any], day: int) -> bool:
    return any(a <= day < b for a, b in job["open"])


class Book:
    """The truth as of run day ``asof``, given which days were read and how each board answered.

    ``reads[day]`` maps "provider|board" to what the board sent that day ("ok", "empty",
    "404", ...); a board missing from it was not asked. ``fx_day`` is the newest day in the
    exchange-rate file the run had."""

    def __init__(
        self, truth: dict[str, Any], reads: dict[int, dict[str, str]], asof: int, fx_day: date
    ) -> None:
        self.start = date.fromisoformat(truth["start"])
        self.asof = asof
        self.fx_day = fx_day
        self.days = sorted(d for d in reads if d <= asof)
        self.reads = reads
        self.roles: list[Role] = []
        self.gone: set[str] = set()  # boards that no longer exist or are no longer followed
        self.first_ok: dict[str, int] = {}
        self.boards = {f"{b['provider']}|{b['board']}": b for b in truth["boards"]}
        for key, b in self.boards.items():
            self._board(key, b)

    def date(self, day: int) -> date:
        return self.start + timedelta(days=day)

    def tracked(self, key: str, day: int) -> bool:
        a, b = self.boards[key]["tracked"]
        return bool(a <= day < b)

    def _board(self, key: str, b: dict[str, Any]) -> None:
        good, missing_since = [], None
        for d in self.days:
            what = self.reads[d].get(key)
            if what in ("ok", "empty"):
                good.append((d, what))
                missing_since = None
            elif what == "404" and missing_since is None:
                missing_since = d
        if good:
            self.first_ok[key] = good[0][0]
        if not self.tracked(key, self.asof) or (
            missing_since is not None and self.asof - missing_since >= GONE_AFTER
        ):
            self.gone.add(key)
        for job in b["jobs"]:
            role: Role | None = None
            left: Role | None = None  # ended by a new number and a new text at the same time
            for d, what in good:
                if left is not None:
                    self._miss(left, d)
                if what == "ok" and open_on(job, d):
                    number = pid(job, d)
                    s = at(job["states"], d)
                    look = (s["title"], (s["place"] or "").strip(), tuple(s["pay"] or ()))
                    said = tuple(s["pay_said"])
                    if role is not None and role.confirmed is not None and number != role.pid:
                        role = None  # it had closed; a new number later is a new posting
                    if role is not None and number != role.pid and look != role.look:
                        # Number and content changed between two readings: from outside there
                        # is nothing left that says it is the same job.
                        self._miss(role, d)
                        role, left = None, role
                    if role is None:
                        role = Role(job, b, d, d, number, d <= good[0][0], look=look)
                        self.roles.append(role)
                    elif role.confirmed is not None:
                        role.reopened.append(d)
                    if look != role.look:
                        role.versions += 1
                        # A job that moves to Toronto with the same "$90,000" has no edited pay,
                        # only one that nobody can read any more.
                        paid = look[2] != role.look[2] and said != role.said
                        role.changed[d] = (paid, look[0] != role.look[0])
                    role.look, role.said, role.pid, role.last = look, said, number, d
                    role.misses = []
                    role.listed.append(d)
                elif role is not None:
                    self._miss(role, d)

    @staticmethod
    def _miss(role: Role, d: int) -> None:
        if len(role.misses) < 2:
            role.misses.append(d)
            if len(role.misses) == 2:
                role.closings.append(d)

    # ---- one role ---------------------------------------------------------------------------

    def key(self, r: Role) -> str:
        return f"{r.board['provider']}|{r.board['board']}"

    def is_open(self, r: Role) -> bool:
        return r.closed_on is None and self.key(r) not in self.gone

    def rate_day(self, first: int) -> date:
        d = min(self.date(first), self.fx_day)
        while closed_day(d):
            d -= timedelta(days=1)
        return d

    def usd(self, r: Role) -> tuple[float, float] | None:
        """Yearly pay in USD at the rate of the day the role was first seen; None when no pay
        may be claimed or when it is far outside any normal yearly pay (10k to 2M)."""
        pay = r.now()["pay"]
        if not pay:
            return None
        low, high, currency, period = pay
        fx = rates(self.rate_day(r.first))
        per_eur = 1.0 if currency == "EUR" else fx[currency]
        one = YEARLY[period] * fx["USD"] / per_eur
        if not (10_000 <= low * one <= 2_000_000 and 10_000 <= high * one <= 2_000_000):
            return None
        return round(low * one), round(high * one)

    def mid(self, r: Role) -> float | None:
        u = self.usd(r)
        return (u[0] + u[1]) / 2 if u else None

    @staticmethod
    def seniority(s: dict[str, Any]) -> str:
        if s["seniority"] != "mid" or not s["years"]:
            return str(s["seniority"])
        y = s["years"]
        return (
            "junior" if y <= 1 else "mid" if y <= 4 else "senior" if y <= 7 else "staff_principal"
        )

    def remote(self, r: Role, s: dict[str, Any] | None = None) -> str:
        s = s or r.now()
        said = s["stated"]
        if r.board["provider"] == "greenhouse":  # there the place comes first, then the text
            said = s["remote_in_place"] or said
        return str(said or s["remote_in_place"] or ("onsite" if s["city"] else "unknown"))

    def row(self, r: Role) -> dict[str, Any]:
        """The posting's line in the monthly dataset."""
        s, usd, closed = r.now(), self.usd(r), r.closed_on
        until = r.last if (closed is not None or not self.is_open(r)) else self.asof
        pay = s["pay"] if usd else None
        return {
            "provider": r.board["provider"],
            "board": r.board["board"],
            "company_name": r.board["company"],
            "posting_id": r.pid,
            "title": s["title"],
            "role_family": s["family"],
            "seniority": self.seniority(s),
            "location_raw": (s["place"] or "").strip() or None,
            "country_code": s["country"],
            "state_code": s["state"],
            "city": s["city"],
            "remote_type": self.remote(r),
            "salary_min": pay[0] if pay else None,
            "salary_max": pay[1] if pay else None,
            "salary_currency": pay[2] if pay else None,
            "salary_period": pay[3] if pay else None,
            "salary_min_usd_annual": usd[0] if usd else None,
            "salary_max_usd_annual": usd[1] if usd else None,
            "published_at": s["published"],
            "first_seen": self.date(r.first),
            "last_seen": self.date(r.last),
            "closed_on": self.date(closed) if closed is not None else None,
            "close_confirmed_on": self.date(r.confirmed) if r.confirmed is not None else None,
            "is_open": self.is_open(r),
            "days_open": until - r.first + 1,
            "left_censored": r.censored,
            "version_count": r.versions,
        }

    # ---- the numbers --------------------------------------------------------------------------

    def listed(self, day: int | None = None) -> list[Role]:
        day = self.asof if day is None else day
        return [r for r in self.roles if day in r.listed]

    def open(self) -> list[Role]:
        return [r for r in self.roles if self.is_open(r)]

    def read_ok(self, day: int | None = None) -> set[str]:
        day = self.asof if day is None else day
        return {k for k, w in self.reads.get(day, {}).items() if w in ("ok", "empty")}

    def followed(self, day: int | None = None) -> int:
        day = self.asof if day is None else day
        return sum(self.tracked(k, day) for k in self.boards)

    def open_parts(self) -> dict[str, int]:
        ok, now = self.read_ok(), self.open()
        listed = [r for r in now if self.asof in r.listed]
        rest = [r for r in now if self.asof not in r.listed]
        once = [r for r in rest if self.key(r) in ok]
        return {
            "open_roles": len(now), "listed_today": len(listed), "missing_once": len(once),
            "on_unread_boards": len(rest) - len(once), "boards": self.followed(),
            "boards_read": len(ok), "boards_unread": self.followed() - len(ok),
            "boards_gone": sum(self.tracked(k, self.asof) for k in self.gone),
            "companies_hiring": len({r.board["company"] for r in now}),
        }  # fmt: skip

    def new(self, day: int | None = None) -> list[Role]:
        day = self.asof if day is None else day
        return [r for r in self.roles if r.first == day and not r.censored]

    def closed(self, day: int | None = None) -> list[Role]:
        day = self.asof if day is None else day
        return [r for r in self.roles if day in r.closings]

    def us(self, roles: list[Role]) -> list[Role]:
        return [r for r in roles if r.now()["country"] == "US"]

    def median_pay(self, roles: list[Role]) -> float | None:
        mids = [m for r in roles if (m := self.mid(r)) is not None]
        return statistics.median(mids) if mids else None

    def salary_groups(self) -> dict[tuple[str, str], dict[str, Any]]:
        groups: dict[tuple[str, str], list[Role]] = defaultdict(list)
        for r in self.us(self.roles):
            s = r.now()
            fam, sen = s["family"], self.seniority(s)
            for k in ((fam, sen), (fam, "all"), ("all", sen), ("all", "all")):
                groups[k].append(r)
        out = {}
        for k, roles in groups.items():
            mids = sorted(m for r in roles if (m := self.mid(r)) is not None)
            out[k] = {
                "postings_with_salary": len(mids),
                "p25_usd": quantile(mids, 0.25), "median_usd": quantile(mids, 0.5),
                "p75_usd": quantile(mids, 0.75), "share_with_salary": len(mids) / len(roles),
            }  # fmt: skip
        return out

    def closed_known(self) -> list[Role]:
        return [r for r in self.roles if r.closed_on is not None and not r.censored]

    def days_open_bands(self) -> dict[tuple[str, str], dict[str, Any]]:
        by: dict[str, list[int]] = defaultdict(list)
        for r in self.closed_known():
            n = r.last - r.first + 1
            by[r.now()["family"]].append(n)
            by["all"].append(n)
        out = {}
        for fam, days in by.items():
            count = Counter(band(n) for n in days)
            for b in BANDS:
                out[fam, b] = {"closed_postings": count[b], "share": count[b] / len(days),
                               "median_days_open": statistics.median(days)}  # fmt: skip
        return out

    def ages(self) -> tuple[Counter[str], float | None]:
        """Days since the publish date of the open roles that have one, or since the day they
        were first seen when that is earlier: a board may date an old role anew (D-032)."""
        out = []
        for r in self.open():
            p = r.now()["published"]
            if p:
                since = min(date.fromisoformat(p[:10]), self.date(r.first))
                out.append((self.date(self.asof) - since).days)
        return Counter(band(n) for n in out), statistics.median(out) if out else None


BANDS = ("0-7", "8-14", "15-30", "31-60", "61-90", "91+")


def band(n: int) -> str:
    for top, name in zip((7, 14, 30, 60, 90), BANDS, strict=False):
        if n <= top:
            return name
    return "91+"


def quantile(values: list[float], q: float) -> float | None:
    """Between the two nearest values, as spreadsheets do."""
    if not values:
        return None
    pos = (len(values) - 1) * q
    lo = int(pos)
    hi = min(lo + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (pos - lo)
