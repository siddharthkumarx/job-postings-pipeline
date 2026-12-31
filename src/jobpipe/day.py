"""What the last published run could see and what it could not, in plain sentences (D-033).

``facts`` counts it in the warehouse; the daily run writes it to ``public/summary/day.json``.
``notes`` says it: the page and the README show the same sentences. A sentence is only there
when there is something to say, and none of them guesses at a number nobody counted.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from jobpipe.guards import flow_asof, previous_run
from jobpipe.plain import count, day_month, days_listed, half_up, long_day

BIG_CHANGE = 0.10  # more or fewer open roles than the run before: said at the top of the page
MANY_UNREAD = 0.01  # share of the job boards that exist; one or two do not answer on any day

BOARDS_SQL = """
with gone as (
    select company_id from history.int_board_gone
    where gone_on <= $d::date and (back_on is null or back_on > $d::date)
),
before as (
    select company_id, max(run_date) filter (where status = 'ok') as read_on
    from silver.stg_board_runs where run_date < $d::date group by 1
)
select t.provider,
    count(*) filter (where t.status = 'ok' or g.company_id is null),
    count(*) filter (where t.status = 'ok'),
    count(*) filter (where t.status <> 'ok' and g.company_id is not null),
    count(*) filter (where t.status <> 'ok' and g.company_id is null and t.answer = 'ok'),
    count(*) filter (where t.status = 'ok' and b.read_on < $prev::date),
    min(b.read_on) filter (where t.status = 'ok' and b.read_on < $prev::date)
from silver.stg_board_runs as t
left join gone as g using (company_id)
left join before as b using (company_id)
where t.run_date = $d::date
group by 1 order by 1
"""


def facts(con: Any, as_of: date | None = None) -> dict[str, Any]:
    """The newest day of the history (or ``as_of``): its job boards, and how the open roles got
    from the run before to this one. ``open_before``, ``new`` and ``closed`` are None where nobody
    can know them: a first run has no run before it, and no role can be missing twice before the
    third."""
    dates = [
        r[0]
        for r in con.execute(
            "select run_date from history.int_run_calendar order by run_date"
        ).fetchall()
        if as_of is None or r[0] <= as_of
    ]
    if not dates:
        return {}
    d = dates[-1]
    prev = previous_run(con, d)
    flow = flow_asof(con, d)
    rows = con.execute(BOARDS_SQL, {"d": str(d), "prev": str(prev or d)}).fetchall()
    first = min(dates)
    have = set(dates)
    span = (d - first).days
    return {
        "run_date": str(d),
        "run_before": str(prev) if prev else None,
        "runs": len(dates),
        "days_without_a_run": [
            str(first + timedelta(days=k))
            for k in range(span)
            if first + timedelta(days=k) not in have
        ],
        "open": flow["open_now"],
        "open_before": flow["open_previous"] if prev else None,
        "new": flow["new"] if prev else None,
        "closed": flow["closed"] if len(dates) > 2 else None,
        "reopened": flow["reopened"],
        "on_first_read_boards": flow["first_fetch"] if prev else 0,
        "on_gone_boards": flow["gone"],
        "on_returned_boards": flow["back"],
        "providers": {
            p: {"boards": int(n), "read": int(ok), "gone": int(gone), "doubted": int(odd),
                "read_again": int(again), "unread_since": str(since) if since else None}
            for p, n, ok, gone, odd, again, since in rows
        },
    }  # fmt: skip


def boards(f: dict[str, Any], key: str) -> int:
    return sum(int(p[key]) for p in f.get("providers", {}).values())


@dataclass(frozen=True)
class Note:
    text: str
    big: bool = False  # changes how the day's numbers read: it belongs next to them


def _name(provider: str) -> str:
    return provider.capitalize()


def _day(iso: str) -> date:
    return date.fromisoformat(iso)


def balance(f: dict[str, Any]) -> str:
    """How the open roles got from the run before to this one; "" when that is not known."""
    if not f or f.get("open_before") is None:
        return ""
    parts = [
        ("+", f["new"] or 0, "new"),
        ("−", f["closed"] or 0, "closed"),
        ("+", f["reopened"], "listed again after they had closed"),
        ("+", f["on_first_read_boards"], "on job boards read for the first time"),
        ("−", f["on_gone_boards"], "on job boards that no longer exist"),
        ("+", f["on_returned_boards"], "on job boards that are back"),
    ]
    total = f["open_before"] + sum(n if sign == "+" else -n for sign, n, _ in parts)
    if total != f["open"]:
        return ""
    middle = "".join(f" {sign} {n:,} {what}" for sign, n, what in parts if n or what in KEEP)
    return (
        f"{f['open_before']:,} open on {day_month(_day(f['run_before']))}{middle}"
        f" = {f['open']:,} open on {day_month(_day(f['run_date']))}"
    )


KEEP = ("new", "closed")  # shown even when they are 0


def what_became(runs: list[dict[str, Any]]) -> dict[str, str]:
    """published, held or failed for each run date of the run log, by its best attempt. A day
    that the owner released later counts as published."""
    worth = {"published": 2, "held": 1}
    out: dict[str, str] = {}
    for r in runs:
        new = str(r.get("status"))
        days = [str(r["run_date"]), *(r.get("dates_found") or [] if new == "published" else [])]
        for d in days:
            if d not in out or worth.get(new, 0) > worth.get(out[d], 0):
                out[d] = new
    return out


def _was(state: str, days: list[date]) -> str:
    runs = f"the run{'s' if len(days) > 1 else ''} of {days_listed(days)}"
    if state == "held":
        return f"{runs} {'were' if len(days) > 1 else 'was'} held back"
    if state == "failed":
        return f"{runs} did not finish"
    return f"there is no run of {days_listed(days)}"


def _by_state(days: list[date], became: dict[str, str]) -> list[tuple[str, list[date]]]:
    states = [became.get(str(d), "") for d in days]
    states = ["" if s not in ("held", "failed") else s for s in states]
    return [
        (s, [d for d, x in zip(days, states, strict=True) if x == s])
        for s in ("", "failed", "held")
        if s in states
    ]


def notes(f: dict[str, Any], runs: list[dict[str, Any]] | None = None) -> list[Note]:
    """What a reader must know about the newest run, the weightiest first. ``runs`` is the run
    log: it knows whether a day without numbers was missed, held back or failed."""
    if not f:
        return []
    d = _day(f["run_date"])
    on = day_month(d)
    log = [r for r in runs or [] if str(r.get("run_date")) <= f["run_date"]]
    this = [r for r in log if r.get("status") == "published" and r["run_date"] == f["run_date"]]
    last = this[-1] if this else {}
    became = what_became(log)
    out: list[Note] = []

    if f["run_before"] is None:
        return [
            Note(f"{long_day(d)} is the first run. There is no run before it, so new and closed "
                 "roles are not known yet.", big=True),
            *_unread(f, on),
        ]  # fmt: skip
    prev = _day(f["run_before"])
    if f["closed"] is None:
        out.append(Note("Closed roles are not known yet: a role counts as closed after two runs "
                        "without it, and this is the second run.", big=True))  # fmt: skip
    gap = (d - prev).days
    if gap > 1:
        missing = [prev + timedelta(days=k) for k in range(1, gap)]
        why = " and ".join(_was(s, days) for s, days in _by_state(missing, became))
        out.append(Note(f"{why[0].upper()}{why[1:]}, so the new and closed roles of {on} are "
                        f"those of {gap} days.", big=True))  # fmt: skip
    # Days that no reader has seen before today: their run was held or broke off after it had
    # read the boards, and this one loaded what it had stored (pipeline.load_unpublished).
    shown = max((x for x, s in became.items() if s == "published" and x < f["run_date"]),
                default="")  # fmt: skip
    without = set(f.get("days_without_a_run") or [])
    unseen = [_day(x) for x, s in sorted(became.items())
              if shown and shown < x < f["run_date"] and s != "published" and x not in without
              and x <= f["run_before"]]  # fmt: skip
    if unseen:
        why = " and ".join(_was(s, days) for s, days in _by_state(unseen, became))
        many = len(unseen) > 1
        out.append(Note(f"{why[0].upper()}{why[1:]} and {'were' if many else 'was'} never shown. "
                        f"What {'they' if many else 'it'} read is counted now: the new and "
                        f"closed roles of {on} are those since {day_month(prev)}.",
                        big=True))  # fmt: skip

    before, now = f["open_before"], f["open"]
    held = last.get("kind") == "release-hold" and bool(last.get("hold_reasons"))
    if before and abs(now - before) / before >= BIG_CHANGE:
        word = "more" if now > before else "fewer"
        share = half_up(abs(now - before) / before * 100)
        out.append(Note(f"There are {share}% {word} open roles than on {day_month(prev)}, a large "
                        "change for one run."
                        + (" It was held back first and published after a check by hand."
                           if held else ""), big=True))  # fmt: skip
    elif held:
        out.append(Note(f"The run of {on} was held back first and published after a check by "
                        "hand.", big=True))  # fmt: skip
    if not balance(f):
        out.append(Note(f"The new and closed roles of {on} do not add up to the change in open "
                        "roles; the cause is being looked for.", big=True))  # fmt: skip
    out += _unread(f, on)
    again = boards(f, "read_again")
    if again:
        since = min(_day(p["unread_since"]) for p in f["providers"].values() if p["read_again"])
        # the rule of _unread: a few boards are of no weight
        out.append(Note(f"{count(again, 'job board')} answered again after a time without an "
                        f"answer (the longest since {day_month(since)}). What opened or closed "
                        f"there in between counts on {on}.", _many(again, f)))  # fmt: skip
    if f["on_gone_boards"]:
        out.append(Note(f"{count(f['on_gone_boards'], 'role')} left the count because the job "
                        "board they were on no longer exists. They do not count as closed: nobody "
                        "saw them close."))  # fmt: skip
    return sorted(out, key=lambda n: not n.big)


def _many(n: int, f: dict[str, Any]) -> bool:
    return n >= MANY_UNREAD * max(1, boards(f, "boards"))


def _unread(f: dict[str, Any], on: str) -> list[Note]:
    out: list[Note] = []
    rest = 0
    for name, p in f["providers"].items():
        unread = p["boards"] - p["read"]
        if p["boards"] and not p["read"]:
            what = f"No {_name(name)} job board could be read on {on}."
            if p["doubted"] == unread:
                what = (f"All {_name(name)} job boards came back empty or less than half full on "
                        f"{on}, which is taken for a fault.")  # fmt: skip
            out.append(Note(f"{what} The roles of its {p['boards']:,} companies are shown as last "
                            "seen, and none of them counts as new or closed.",
                            big=True))  # fmt: skip
        elif p["doubted"]:
            out.append(Note(f"{count(p['doubted'], f'{_name(name)} job board')} listed less than "
                            f"half of their roles on {on}. So many at once are taken for a fault: "
                            "their roles are shown as last seen, and none counts as closed.",
                            big=True))  # fmt: skip
            rest += unread - p["doubted"]
        else:
            rest += unread
    if rest:
        out.append(Note(f"{count(rest, 'job board')} could not be read on {on}. The roles on "
                        f"{'it' if rest == 1 else 'them'} are shown as last seen, and none counts "
                        "as new or closed.", _many(rest, f)))  # fmt: skip
    return out


def not_published(status: dict[str, Any]) -> str:
    """For the README, which is written again on a day whose run was held or failed; "" when
    the newest run is the published one."""
    last, good = status.get("last_run"), status.get("last_published")
    if not last or not good or last <= good:
        return ""
    held = status.get("last_status") == "held"
    why = "was held back by the checks" if held else "did not finish"
    if (_day(last) - _day(good)).days == 1:
        return f"The run of {last} {why}. The numbers here are those of {good}."
    return (f"No run has been published since {good}; the last one, of {last}, {why}. "
            f"The numbers here are those of {good}.")  # fmt: skip
