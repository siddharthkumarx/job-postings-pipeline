"""The daily workflow's schedule, its gate and its on-time accounting (D-022).

``CRONS`` must equal the ``schedule`` of .github/workflows/daily.yml and
``WATCHDOG_CRONS`` that of .github/workflows/watchdog.yml (tests/test_schedule.py).
Only the cron subset used there is supported: fixed minutes and hours, day-of-month
and month lists or ranges.

GitHub's scheduler starts the 07:41 UTC run hours late, so an external trigger owned
by the maintainer dispatches each slot on time with ``slot: auto``. The gate lets at
most one pipeline run fill a slot: GitHub's late schedule event, the watchdog and any
later dispatch then find the slot filled and skip with a one-line reason.

Standard library only (the token check reads YAML lazily), so the workflows run it with
the runner's python3 before installing the project::

    PYTHONPATH=src python3 -m jobpipe.schedule gate --event schedule --runs public/runs.jsonl
    PYTHONPATH=src python3 -m jobpipe.schedule gate --event workflow_dispatch --slot auto \\
        --runs public/runs.jsonl
    PYTHONPATH=src python3 -m jobpipe.schedule check --runs public/runs.jsonl
    python -m jobpipe.schedule token --config config/trigger.yml

Each prints ``key=value`` lines for ``$GITHUB_OUTPUT``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

# One daily slot at a quiet minute (off the hour and the half hour, where GitHub's
# scheduler queues most jobs).
CRONS: tuple[str, ...] = ("41 7 * * *",)

# Two looks after the slot. They are not run slots: the watchdog only checks that the
# open slot was filled and dispatches it (counted as late) if not.
WATCHDOG_CRONS: tuple[str, ...] = ("11 10 * * *", "11 15 * * *")

# A run is on time when the external trigger dispatched it and it started within
# ON_TIME after its slot. Every other run that fills a slot is late.
ON_TIME = timedelta(hours=2)
# A dispatch that names its slot may arrive this much before it (a caller's clock
# skew); the gate then waits until the slot, so the run starts at or after it.
EARLY = timedelta(minutes=10)
# ``slot: auto`` (the trigger's fixed request body) names the slot within AUTO_WINDOW
# of now, before or after.
AUTO_WINDOW = timedelta(minutes=10)
AUTO_SLOT = "auto"
# A dispatch that only proves the trigger and its token work: never runs the pipeline.
CHECK_SLOT = "check"

# Who filled a slot (``slot.by`` in the run log). Only BY_TRIGGER can be on time.
BY_TRIGGER = "trigger"
BY_WATCHDOG = "watchdog"
BY_MANUAL = "manual"
BY_SCHEDULE = "schedule"

# A slot counts as filled once a daily run with one of these statuses belongs to it.
# "held" counts: the pipeline ran, and running it again would accept the hold before
# anyone looked at it. "failed" does not, so a later event retries the slot.
COVERING = frozenset({"published", "held"})

# The daily run opens a token-expiry issue from this many days before the date.
TOKEN_WARN_DAYS = 14

STAMP = "%Y-%m-%dT%H:%M:%SZ"


def _field(spec: str, lo: int, hi: int) -> set[int]:
    if spec == "*":
        return set(range(lo, hi + 1))
    out: set[int] = set()
    for part in spec.split(","):
        if "-" in part:
            a, b = part.split("-")
            out.update(range(int(a), int(b) + 1))
        else:
            out.add(int(part))
    return out


def slots(start: datetime, end: datetime, crons: tuple[str, ...] = CRONS) -> Iterator[datetime]:
    """Slot times in ``[start, end)``, UTC, sorted, without duplicates."""
    times: set[datetime] = set()
    for expr in crons:
        minute, hour, dom, month, dow = expr.split()
        if dow != "*":
            raise ValueError(f"day-of-week is not supported: {expr}")
        minutes, hours = _field(minute, 0, 59), _field(hour, 0, 23)
        days, months = _field(dom, 1, 31), _field(month, 1, 12)
        day = start.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        while day < end:
            if day.day in days and day.month in months:
                for h in hours:
                    for m in minutes:
                        t = day.replace(hour=h, minute=m)
                        if start <= t < end:
                            times.add(t)
            day += timedelta(days=1)
    yield from sorted(times)


def fmt(t: datetime | None) -> str:
    return t.strftime(STAMP) if t else ""


def parse(value: str) -> datetime:
    t = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    if t.tzinfo is None:
        t = t.replace(tzinfo=UTC)
    return t.astimezone(UTC)


def latest_slot(now: datetime, crons: tuple[str, ...] = CRONS) -> datetime | None:
    """The most recent slot at or before ``now`` (looking back two days)."""
    found = list(slots(now - timedelta(days=2), now + timedelta(seconds=1), crons))
    return found[-1] if found else None


def window_end(slot: datetime, crons: tuple[str, ...] = CRONS) -> datetime:
    """A slot can be filled until the next slot or the end of its UTC day, whichever is
    first: a run on a later day belongs to that day's run date, not to this slot."""
    day_end = slot.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    nxt = next(slots(slot + timedelta(minutes=1), day_end, crons), None)
    return nxt or day_end


def open_slot(now: datetime, crons: tuple[str, ...] = CRONS) -> datetime | None:
    """The slot that ``now`` can still fill, if any (none before the day's first slot)."""
    slot = latest_slot(now, crons)
    return slot if slot is not None and now < window_end(slot, crons) else None


def is_slot(t: datetime, crons: tuple[str, ...] = CRONS) -> bool:
    return t in set(slots(t, t + timedelta(minutes=1), crons))


def auto_slot(now: datetime, crons: tuple[str, ...] = CRONS) -> datetime | None:
    """The slot within ``AUTO_WINDOW`` of ``now``, before or after; the nearest wins."""
    near = slots(
        (now - AUTO_WINDOW).replace(second=0, microsecond=0),
        now + AUTO_WINDOW + timedelta(seconds=1),
        crons,
    )
    found = [t for t in near if abs(t - now) <= AUTO_WINDOW]
    return min(found, key=lambda t: abs(t - now)) if found else None


# ---- run log facts -------------------------------------------------------------------


def normalize_by(event: str, by: str) -> str:
    """Who dispatched a slot. Only an empty value or "trigger" on a dispatch is the
    external trigger; any unknown value counts as a manual dispatch, never on time."""
    if event == "schedule":
        return BY_SCHEDULE
    by = (by or "").strip().lower()
    if by in ("", BY_TRIGGER):
        return BY_TRIGGER
    return by if by in (BY_WATCHDOG, BY_MANUAL) else BY_MANUAL


def timing(slot_at: str, started_at: str, by: str) -> str:
    """``on_time`` or ``late`` for a run that fills ``slot_at``."""
    lag = parse(started_at) - parse(slot_at)
    return "on_time" if by == BY_TRIGGER and timedelta(0) <= lag <= ON_TIME else "late"


def run_meta(started_at: str, env: Mapping[str, str] | None = None) -> dict[str, Any]:
    """What the daily run records about how it was started (``public/runs.jsonl``).

    ``DISPATCH_SLOT`` is the slot the gate resolved (so ``auto`` is recorded as the slot
    it filled) and ``DISPATCH_BY`` who dispatched it. A manual run without a slot
    records only the event.
    """
    env = os.environ if env is None else env
    event = env.get("GITHUB_EVENT_NAME") or "local"
    meta: dict[str, Any] = {"event": event}
    raw = (env.get("DISPATCH_SLOT") or "").strip()
    if not raw or raw in (AUTO_SLOT, CHECK_SLOT):
        return meta
    try:
        at = fmt(parse(raw).replace(second=0, microsecond=0))
    except ValueError:
        return meta
    by = normalize_by(event, env.get("DISPATCH_BY", ""))
    meta["slot"] = {"at": at, "by": by, "timing": timing(at, started_at, by)}
    return meta


def _daily(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [r for r in runs if r.get("kind", "daily") == "daily" and r.get("started_at")]


def run_slot(run: dict[str, Any], crons: tuple[str, ...] = CRONS) -> datetime | None:
    """The slot a daily run filled: the one the gate named, else (a manual run, or a run
    logged before the gate existed) the slot whose window holds its start."""
    named = run.get("slot")
    if isinstance(named, dict) and named.get("at"):
        return parse(str(named["at"]))
    started = parse(str(run["started_at"]))
    slot = latest_slot(started, crons)
    return slot if slot is not None and started < window_end(slot, crons) else None


def _run_id(run: dict[str, Any]) -> str:
    return str(run.get("actions_run_id") or run.get("started_at") or "?")


# ---- the gate and the watchdog check ---------------------------------------------------


def check_slot(
    runs: list[dict[str, Any]],
    now: datetime,
    slot: datetime | None = None,
    crons: tuple[str, ...] = CRONS,
) -> dict[str, str]:
    """Has the latest slot (or ``slot``) been filled, and can it still be?"""
    slot = slot or latest_slot(now, crons)
    filled = [
        r
        for r in _daily(runs)
        if slot is not None and r.get("status") in COVERING and run_slot(r, crons) == slot
    ]
    return {
        "slot": fmt(slot),
        "open": "true" if slot is not None and slot <= now < window_end(slot, crons) else "false",
        "covered": "true" if filled else "false",
        "run_id": _run_id(filled[0]) if filled else "",
    }


def _next_slot_after_a_missed_one(
    runs: list[dict[str, Any]], now: datetime, crons: tuple[str, ...]
) -> datetime | None:
    """GitHub started yesterday's event after midnight and nothing else filled that slot: the
    event runs as today's, or a schedule that is always this late would never run at all."""
    if check_slot(runs, now, None, crons)["covered"] == "true":
        return None
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    return next(slots(now, midnight, crons), None)


def gate(
    event: str,
    runs: list[dict[str, Any]],
    now: datetime,
    *,
    slot: str = "",
    by: str = "",
    mode: str = "run",
    crons: tuple[str, ...] = CRONS,
) -> dict[str, str]:
    """Should this start of the daily workflow run the pipeline?

    - A ``schedule`` event runs only for the open slot, and only if no run filled it. One
      that arrives after midnight runs for the new day's slot if the old one was missed.
    - A dispatch without a slot is a manual run and always runs (any ``mode``).
    - ``slot: check`` never runs: it proves that the trigger and its token work.
    - ``slot: auto`` names the slot within 10 minutes of now and then follows the
      explicit rule; with no such slot it skips.
    - An explicit slot runs only while it is open and not filled. It may arrive up to
      ``EARLY`` before the slot and then waits for it.
    """
    who = normalize_by(event, by)

    def out(run: bool, reason: str, at: str = "", wait: int = 0) -> dict[str, str]:
        return {
            "run": "true" if run else "false",
            "slot": at,
            "by": who if at else "",
            "wait_s": str(wait),
            "reason": reason,
        }

    stamp = now.strftime("%Y-%m-%dT%H:%MZ")
    if event == "schedule":
        current = open_slot(now, crons) or _next_slot_after_a_missed_one(runs, now, crons)
        if current is None:
            return out(False, f"schedule event at {stamp}: no open slot: skipped")
        c = check_slot(runs, now, current, crons)
        if c["covered"] == "true":
            at = c["slot"]
            return out(False, f"slot {at} already filled by run {c['run_id']}: skipped", at)
        return out(True, f"schedule event: slot {c['slot']} not filled yet: runs", c["slot"])
    slot = (slot or "").strip()
    if event != "workflow_dispatch" or not slot:
        return out(True, f"{event} without a slot: manual run, runs")
    if slot == CHECK_SLOT:
        return out(False, "check dispatch: the trigger and its token work, nothing to run")
    if mode != "run":
        return out(False, f"a slot dispatch needs mode run, not {mode[:20]}: skipped")
    if slot == AUTO_SLOT:
        found = auto_slot(now, crons)
        if found is None:
            mins = int(AUTO_WINDOW.total_seconds() // 60)
            return out(False, f"auto: no slot within {mins} minutes of {stamp}: skipped")
        got = gate(event, runs, now, slot=fmt(found), by=by, mode=mode, crons=crons)
        return {**got, "reason": f"auto: {got['reason']}"}
    try:
        want = parse(slot).replace(second=0, microsecond=0)
    except ValueError:
        return out(False, f"slot {slot[:40]!r} is not an ISO time: skipped")
    at = fmt(want)
    if not is_slot(want, crons):
        return out(False, f"{at} is not a daily slot: skipped")
    if now < want - EARLY:
        mins = int(EARLY.total_seconds() // 60)
        return out(False, f"{at} is more than {mins} minutes away: skipped")
    wait = max(0, int((want - now).total_seconds()))
    effective = max(now, want)
    if open_slot(effective, crons) != want:
        return out(False, f"slot {at} is no longer open: skipped")
    c = check_slot(runs, effective, want, crons)
    if c["covered"] == "true":
        return out(False, f"slot {at} already filled by run {c['run_id']}: skipped", at)
    return out(True, f"dispatch for slot {at}: runs", at, wait)


# ---- honest accounting ------------------------------------------------------------------


@dataclass(frozen=True)
class SlotState:
    slot: datetime
    state: str  # on_time | late | held | missed | pending
    run_id: str = ""
    by: str = ""


def trigger_since(runs: list[dict[str, Any]]) -> datetime | None:
    """The first slot the external trigger dispatched; None until it has started a run.
    Watchdog, manual and schedule runs never start the on-time count."""
    seen = [
        parse(str(r["slot"]["at"]))
        for r in _daily(runs)
        if isinstance(r.get("slot"), dict) and r["slot"].get("by") == BY_TRIGGER
    ]
    return min(seen) if seen else None


def slot_states(
    runs: list[dict[str, Any]], now: datetime, since: datetime, crons: tuple[str, ...] = CRONS
) -> list[SlotState]:
    """Every slot from ``since`` up to ``now``, judged from the run log.

    The first published run of a slot decides it: on time if the external trigger
    dispatched it and it started within ``ON_TIME``, late otherwise (GitHub's schedule
    event, the watchdog, a manual run). A slot with only held runs is held; an empty
    slot is pending until its window ends, then missed.
    """
    daily = sorted(_daily(runs), key=lambda r: parse(str(r["started_at"])))
    by_slot: dict[datetime, list[dict[str, Any]]] = {}
    for r in daily:
        if r.get("status") in COVERING:
            s = run_slot(r, crons)
            if s is not None:
                by_slot.setdefault(s, []).append(r)
    out: list[SlotState] = []
    for s in slots(since, now + timedelta(seconds=1), crons):
        here = by_slot.get(s, [])
        published = [r for r in here if r.get("status") == "published"]
        if published:
            r = published[0]
            named = r.get("slot")
            by = str(named.get("by", BY_MANUAL)) if isinstance(named, dict) else BY_MANUAL
            state = timing(fmt(s), str(r["started_at"]), by)
            out.append(SlotState(s, state, _run_id(r), by))
        elif here:
            out.append(SlotState(s, "held", _run_id(here[0])))
        elif now < window_end(s, crons):
            out.append(SlotState(s, "pending"))
        else:
            out.append(SlotState(s, "missed"))
    return out


def accounting(
    runs: list[dict[str, Any]], now: datetime, crons: tuple[str, ...] = CRONS
) -> dict[str, Any]:
    """The on-time block of ``status.json`` (D-022).

    It counts slots only from the first slot the external trigger dispatched
    (``on_time_since``); earlier runs keep what they recorded, and the run-date counts
    (days running, missed runs) stay as they are. Before that slot every count is zero
    and ``on_time_pct`` is None.
    """
    since = trigger_since(runs)
    states = slot_states(runs, now, since, crons) if since else []
    judged = [s for s in states if s.state != "pending"]

    def count(kind: str) -> int:
        return sum(1 for s in judged if s.state == kind)

    def recent(kind: str) -> list[str]:
        return [fmt(s.slot) for s in judged if s.state == kind][-10:]

    on_time = count("on_time")
    first = crons[0].split()
    return {
        "slot_utc": f"{int(first[1]):02d}:{int(first[0]):02d}",
        "on_time_since": fmt(since) or None,
        "on_time_window_h": int(ON_TIME.total_seconds() // 3600),
        "slots": len(judged),
        "on_time": on_time,
        "late": count("late"),
        "held": count("held"),
        "missed": count("missed"),
        "pending": sum(1 for s in states if s.state == "pending"),
        "on_time_pct": round(100 * on_time / len(judged), 1) if judged else None,
        "late_slots": recent("late"),
        "missed_slots": recent("missed"),
    }


# ---- trigger token expiry ------------------------------------------------------------------


def token_expires(config: Path) -> date | None:
    """``token_expires`` from config/trigger.yml; None when the file or the date is missing."""
    import yaml

    try:
        data = yaml.safe_load(config.read_text(encoding="utf-8")) or {}
    except FileNotFoundError:
        return None
    value = data.get("token_expires") if isinstance(data, dict) else None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value.strip():
        return date.fromisoformat(value.strip())
    return None


def token_check(expires: date | None, today: date) -> dict[str, str]:
    """Is a token-expiry issue due? From ``TOKEN_WARN_DAYS`` before the date on."""
    if expires is None:
        return {
            "due": "true",
            "expires": "",
            "days_left": "",
            "reason": "token_expires is not set in config/trigger.yml",
        }
    left = (expires - today).days
    if left < 0:
        reason = f"the trigger token expired on {expires.isoformat()}"
    else:
        reason = f"the trigger token expires on {expires.isoformat()}, in {left} days"
    return {
        "due": "true" if left <= TOKEN_WARN_DAYS else "false",
        "expires": expires.isoformat(),
        "days_left": str(left),
        "reason": reason,
    }


# ---- command line --------------------------------------------------------------------------


def read_runs(path: str | Path) -> list[dict[str, Any]]:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    return [json.loads(line) for line in text.splitlines() if line.strip()]


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m jobpipe.schedule", description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gate", help="should this start of the daily workflow run?")
    g.add_argument("--event", required=True)
    g.add_argument("--slot", default="")
    g.add_argument("--by", default="")
    g.add_argument("--mode", default="run")
    g.add_argument("--runs", default="public/runs.jsonl")
    g.add_argument("--now", help="ISO time, default now (UTC)")
    c = sub.add_parser("check", help="was the latest slot filled? (the watchdog)")
    c.add_argument("--runs", default="public/runs.jsonl")
    c.add_argument("--now", help="ISO time, default now (UTC)")
    t = sub.add_parser("token", help="is a token-expiry issue due?")
    t.add_argument("--config", default="config/trigger.yml")
    t.add_argument("--today", type=date.fromisoformat, help="UTC date, default today")
    a = p.parse_args(argv)
    if a.cmd == "token":
        result = token_check(token_expires(Path(a.config)), a.today or datetime.now(UTC).date())
    else:
        now = parse(a.now) if a.now else datetime.now(UTC).replace(microsecond=0)
        runs = read_runs(a.runs)
        if a.cmd == "gate":
            result = gate(a.event, runs, now, slot=a.slot, by=a.by, mode=a.mode or "run")
        else:
            result = check_slot(runs, now)
    for key, value in result.items():
        print(f"{key}={value}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
