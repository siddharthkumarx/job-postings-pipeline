"""Which day the machine misbehaves how, so that every pair of two troubles meets at least once.

Two machine troubles meet when they fall on the same day or on two days in a row (the second
then hits a pipeline that has not yet recovered from the first). A board trouble meets a
machine trouble when it acts on that day; two board troubles meet on a board of their own
(``world.World`` makes one board per pair). The turn of the year meets every machine trouble
in a short storm of its own (``side_plans``).
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field
from itertools import combinations

MACHINE = (
    "late",  # GitHub starts the run hours late, the owner's trigger is silent
    "late_next_day",  # every start of the day arrives after midnight
    "twice",  # two scheduled starts and one by hand
    "not_at_all",  # no start and no watchdog
    "dies_bronze_dbt",  # the run dies after the boards are stored
    "dies_dbt_publish",  # the run dies after dbt
    "dies_mid_publish",  # the run dies between two uploads
    "asset_missing",  # a stored file is gone
    "asset_half",  # a stored file is cut in half, or an upload breaks off
    "push_race",  # someone pushes first
    "push_conflict",  # someone pushes a change to the same lines
    "no_fx",  # the exchange-rate file cannot be reached
    "too_big",  # GitHub refuses the snapshot: the history has grown over the limit
    "provider_blocks",  # one provider answers 429 all day
)
LAST_STORMY = 54

# Troubles that leave no working run on their day: they meet another one the day before or after.
_ALONE = {"not_at_all", "late_next_day"}
_DEATHS = {"dies_bronze_dbt", "dies_dbt_publish", "dies_mid_publish"}
_PUSHES = {"push_race", "push_conflict"}


def can_share(a: str, b: str) -> bool:
    if a == b:
        return False
    pair = {a, b}
    if pair & {"asset_missing", "asset_half"}:
        return True
    if pair & _ALONE or len(pair & _DEATHS) == 2 or len(pair & _PUSHES) == 2:
        return False
    if pair & _DEATHS and pair & (_PUSHES | {"too_big"}):
        return False
    return pair != {"late", "twice"}


@dataclass(frozen=True)
class Trouble:
    kind: str
    how: str = ""


HOW: dict[str, tuple[str, ...]] = {
    "late": ("watchdog", "evening", "watchdog"),
    "dies_bronze_dbt": ("process", "runner", "process-alone", "runner-alone"),
    "dies_dbt_publish": ("runner-alone", "process", "process-alone", "runner"),
    "dies_mid_publish": ("process-alone", "runner", "process", "runner-alone"),
    "asset_missing": ("warehouse.duckdb.gz", "board_runs", "state.json", "postings"),
    "asset_half": ("warehouse.duckdb.gz", "postings", "upload", "state.json", "board_runs"),
    "provider_blocks": ("lever", "greenhouse", "ashby"),
}


@dataclass
class Plan:
    days: dict[int, list[Trouble]] = field(default_factory=dict)
    trigger_from: int = 12  # the owner's on-time trigger works from this day on

    def on(self, day: int) -> list[Trouble]:
        return self.days.get(day, [])

    def kinds(self, day: int) -> set[str]:
        return {t.kind for t in self.on(day)}

    def pairs(self) -> set[frozenset[str]]:
        met: set[frozenset[str]] = set()
        for d in self.days:
            here = self.kinds(d)
            met |= {frozenset(p) for p in combinations(sorted(here), 2)}
            met |= {frozenset((a, b)) for a in here for b in self.kinds(d + 1) if a != b}
        return met


def all_pairs() -> set[frozenset[str]]:
    return {frozenset(p) for p in combinations(MACHINE, 2)}


def main_plan(seed: int = 1223) -> Plan:
    """Two troubles on most days, a calm day now and then, chosen so that every pair meets."""
    rng = random.Random(seed)
    plan, met, used = Plan(), set(), dict.fromkeys(MACHINE, 0)
    calm = {0, 1, 2, 9, 16, 23, 30, 37, 44, 51}
    singles = [(m,) for m in MACHINE]
    doubles = [p for p in combinations(MACHINE, 2) if can_share(*p)]
    for day in range(3, LAST_STORMY + 1):
        if day in calm:
            continue
        before = plan.kinds(day - 1)

        def gain(
            s: tuple[str, ...], before: set[str] = before, met: set[frozenset[str]] = met
        ) -> tuple[float, float]:
            new = {frozenset(p) for p in combinations(s, 2)}
            new |= {frozenset((a, b)) for a in before for b in s if a != b}
            return len(new - met) - 0.01 * sum(used[m] for m in s), rng.random()

        best = max(singles + doubles, key=gain)
        if gain(best)[0] <= 0:  # nothing new to meet today: start on a pair still open
            still = sorted(tuple(sorted(p)) for p in all_pairs() - met)
            if not still and day % 2:  # and none open: a calm day
                continue
            best = (still[0][0],) if still else best
        out = []
        for m in best:
            ways = HOW.get(m, ("",))
            out.append(Trouble(m, ways[used[m] % len(ways)]))
            used[m] += 1
        plan.days[day] = out
        met = plan.pairs()
    return plan


def side_plans() -> dict[str, Plan]:
    """The turn of the year with every machine trouble: 30 December to 3 January each,
    the trouble on 31 December in one half and on 1 January in the other."""
    out: dict[str, Plan] = {}
    for n, kind in enumerate(MACHINE):
        day = 1 + n % 2  # day 0 is 30 December
        out[kind] = Plan({day: [Trouble(kind, HOW.get(kind, ("",))[0])]}, trigger_from=NEVER)
    return out


def short_plan() -> Plan:
    """The ten days of the normal tests: what ever put a wrong number on the page, kept a day
    out of the history or stayed silent, over the turn of the year."""
    t = Trouble
    return Plan({
        1: [t("dies_mid_publish", "process-alone")],  # the page mixed the numbers of two days
        2: [t("no_fx")],  # the day was lost
        3: [t("not_at_all")],  # nobody heard about it
        4: [t("asset_half", "postings")],  # held for good
        5: [t("late_next_day")],  # the day was lost
        6: [t("asset_half", "state.json"), t("push_conflict")],  # no run for a month
        7: [t("dies_bronze_dbt", "process-alone")],  # published a day late
        8: [t("provider_blocks", "lever"), t("too_big")],  # a finished day was thrown away
    }, trigger_from=2)  # fmt: skip


NEVER = 10**6
