"""Everything the README and the visuals show, loaded from real run outputs.

Sources: ``public/status.json``, ``public/runs.jsonl``, ``public/summary/*`` (written by
the daily run), ``docs/incidents.md`` and ``seeds/boards.csv``. Nothing here is typed in
by hand; if a file is missing the README simply leaves that line out.
"""

from __future__ import annotations

import csv
import json
import logging
import re
import statistics
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from jobpipe import day, schedule
from jobpipe.plain import count, half_up

log = logging.getLogger(__name__)

ROLE_LABELS = {
    "data_engineer": "Data engineer", "analytics_engineer": "Analytics engineer",
    "data_analyst": "Data analyst", "ml_engineer": "ML engineer",
    "software_engineer": "Software engineer", "data_scientist": "Data scientist",
}  # fmt: skip


@dataclass
class Incident:
    date: str
    title: str
    run: str
    plain: str
    fix_plain: str
    fields: dict[str, str] = field(default_factory=dict)


@dataclass
class ReadmeData:
    status: dict[str, Any]
    last_run: dict[str, Any]
    last_read: dict[str, Any]  # the last published run that read the boards (no rebuild)
    runs: list[dict[str, Any]]
    sample: list[dict[str, str]]
    changes: list[dict[str, str]]
    quality: dict[str, Any]
    example: dict[str, Any]
    data_roles: list[dict[str, Any]]
    providers: list[dict[str, str]]
    incidents: list[Incident]
    boards_by_provider: dict[str, int]
    open_breakdown: dict[str, Any] = field(default_factory=dict)
    day: dict[str, Any] = field(default_factory=dict)

    @property
    def boards(self) -> int:
        """The job boards on the list, the ones that no longer exist included."""
        return int(self.last_run.get("boards") or sum(self.boards_by_provider.values()))

    @property
    def boards_gone(self) -> int:
        return int(self.last_run.get("boards_gone") or 0)

    @property
    def boards_there(self) -> int:
        """The job boards a run can read: the list without the ones that no longer exist."""
        return self.boards - self.boards_gone

    @property
    def boards_read(self) -> int:
        ing = self.last_read.get("ingest") or {}
        # As the history counts them: an answer can come and still not be believed (D-025).
        return int(self.last_run.get("boards_ok", ing.get("boards_ok", 0)) or 0)

    @property
    def at_companies(self) -> str:
        return at_companies(self.status, self.boards_there)

    @property
    def notes(self) -> list[str]:
        """What the numbers' run could not see, only when the file belongs to that run."""
        if self.day.get("run_date") != self.run_date:
            return []
        return [n.text for n in day.notes(self.day, self.runs)]

    @property
    def not_published(self) -> str:
        return day.not_published(self.status)

    @property
    def open_jobs(self) -> int:
        return int(self.status.get("jobs_tracked") or 0)

    @property
    def open_line(self) -> str:
        """Reconciliation line, only when it belongs to the same run as ``open_jobs``."""
        b = self.open_breakdown
        if not b or int(b.get("open_roles", -1)) != self.open_jobs:
            return ""
        return open_roles_line({"boards_gone": self.boards_gone, **b})

    @property
    def run_date(self) -> str:
        return str(self.status.get("last_published") or self.status.get("last_run") or "")

    @property
    def minutes(self) -> float:
        return float(half_up(float(self.last_read.get("duration_s") or 0) / 60, 1))

    @property
    def runs_delivered(self) -> tuple[int, int]:
        """(days with published data, days since the first run), from status.json."""
        return int(self.status.get("runs_published") or 0), int(
            self.status.get("days_running") or 0
        )

    @property
    def hf_uploaded(self) -> bool:
        """True only when the latest published run really uploaded to Hugging Face."""
        notes = self.last_run.get("notes") or []
        return any(n.startswith("hf ") and "skipped" not in n for n in notes)

    def start_delays(self, last: int = 14) -> list[float]:
        return start_delays(self.runs, last)

    def schedule_note(self, last: int = 14) -> dict[str, Any]:
        return schedule_note(self.runs, last)

    @property
    def schedule_text(self) -> str:
        return schedule_text(self.runs, self.status)

    @property
    def on_time(self) -> bool:
        """True once the on-time badge exists (the first trigger-dispatched slot)."""
        sched = self.status.get("schedule") or {}
        return bool(sched.get("on_time_since") and sched.get("slots"))


def _day(value: str) -> str:
    d = datetime.fromisoformat(value[:10])
    return f"{d.day} {d:%b %Y}"


def start_delays(runs: list[dict[str, Any]], last: int = 14) -> list[float]:
    """Hours between 07:41 UTC and the start of each day's first published daily run,
    over the last ``last`` days before the on-time trigger (``schedule_note``)."""
    return list(schedule_note(runs, last).get("hours", []))


def schedule_note(runs: list[dict[str, Any]], last: int = 14) -> dict[str, Any]:
    """GitHub's start delay over the last ``last`` days before the on-time trigger.

    Read from the run log as recorded (run dates and ``started_at``), never re-assigned
    to slots: a day is delivered when a daily run published data for its run date, and
    its delay is that of its first published run that started at or after 07:41 UTC on
    that date. A run that started before 07:41 delivered its day but is not a delay of
    that day's schedule, so it is left out of the hours. So is a day whose first run was
    started by hand (``event``; the lines before 17 December 2026 do not name one): the
    scheduler has no part in it. ``before`` is the day the on-time trigger took over (D-022),
    empty until then.
    """
    since = schedule.trigger_since(runs)
    cut = since.date().isoformat() if since else "9999-12-31"
    daily = [
        r
        for r in runs
        if r.get("kind", "daily") == "daily"
        and r.get("run_date")
        and r.get("started_at")
        and r["run_date"] < cut
    ]
    if not daily:
        return {}
    last_day = datetime.fromisoformat(max(r["run_date"] for r in daily)).date()
    days = [(last_day - timedelta(days=k)).isoformat() for k in range(last - 1, -1, -1)]
    first_day = min(r["run_date"] for r in daily)
    days = [d for d in days if d >= first_day]
    hh, mm = (int(x) for x in schedule.CRONS[0].split()[1::-1])
    delivered = by_hand = 0
    hours: list[float] = []
    arrived: list[float] = []  # hour of the day at which the first data of each day was there
    for ran in days:
        pub = sorted(
            (r for r in daily if r["run_date"] == ran and r.get("status") == "published"),
            key=lambda r: str(r["started_at"]),
        )
        if not pub:
            continue
        delivered += 1
        due = datetime.fromisoformat(ran).replace(hour=hh, minute=mm, tzinfo=UTC)
        done = datetime.fromisoformat(pub[0].get("finished_at") or pub[0]["started_at"])
        arrived.append((done.astimezone(UTC) - due).total_seconds() / 3600 + hh + mm / 60)
        if pub[0].get("event", "schedule") != "schedule":
            by_hand += 1
            continue
        after = [
            datetime.fromisoformat(r["started_at"]).astimezone(UTC)
            for r in pub
            if datetime.fromisoformat(r["started_at"]).astimezone(UTC) >= due
        ]
        if after and after[0].date().isoformat() == ran:
            hours.append((after[0] - due).total_seconds() / 3600)
    if not hours:
        return {}
    return {
        "days": len(days),
        "delivered": delivered,
        "runs": len(hours),
        "by_hand": by_hand,
        "afternoon": statistics.median(arrived) >= 12,
        "hours": hours,
        "late": sum(x > 0.25 for x in hours),
        "min_h": round(min(hours), 1),
        "median_h": round(statistics.median(hours), 1),
        "max_h": round(max(hours), 1),
        "before": _day(since.isoformat()) if since else "",
    }


def schedule_text(runs: list[dict[str, Any]], status: dict[str, Any]) -> str:
    """The README's and the dashboard's sentences on when the run starts (D-018, D-022)."""
    sched = schedule_note(runs)
    on_time = status.get("schedule") or {}
    since = on_time.get("on_time_since") or ""
    slot = on_time.get("slot_utc") or "07:41"
    parts: list[str] = []
    if since:
        line = f"Since {_day(since)}, an external trigger starts the run at {slot} UTC"
        if on_time.get("slots"):
            line += (
                f": {on_time['on_time']} of {on_time['slots']} runs started on time (within "
                f"{on_time.get('on_time_window_h', 2)} hours, by that trigger), "
                f"{on_time.get('late', 0)} late and {on_time.get('missed', 0)} missed"
            )
            if on_time.get("held"):
                line += f", {on_time['held']} held"
        parts.append(line + ".")
    if sched and sched.get("late"):
        kept = (
            "every one of those days was still delivered"
            if sched["delivered"] == sched["days"]
            else f"{sched['delivered']} of those {sched['days']} days were delivered"
        )
        n = sched["runs"]
        span = f"{sched['min_h']} to {sched['max_h']} hours late (median {sched['median_h']} hours)"
        if sched["by_hand"]:
            span = f"{count(n, 'run')} {span}, and {sched['by_hand']} were started by hand"
        else:
            span = f"it {span}"
        if since:
            parts.append(
                f"Before that, over the last {sched['days']} days, GitHub's own scheduler "
                f"started {span}; {kept}."
            )
        else:
            parts.append(
                f"The run is scheduled for {slot} UTC, but GitHub's scheduler starts it late. Over "
                f"the last {sched['days']} days it started {span}"
                f". {kept[0].upper()}{kept[1:]}."
                + (" New data usually arrives in the afternoon UTC." if sched["afternoon"] else "")
            )
    return " ".join(parts)


def at_companies(status: dict[str, Any], boards_there: int) -> str:
    """Where the open roles are: at so many companies that have one (D-032). A run log from
    before 1 January 2027 does not say how many; then the job boards that can be read."""
    n = status.get("companies_hiring")
    return f"at {n:,} US tech companies" if n else f"on {boards_there:,} US tech job boards"


def open_roles_line(b: dict[str, Any]) -> str:
    """The reconciliation line shown next to every "open roles" headline (D-020). It names no
    day of its own: the page and the README stay as they are until the next good run.

    ``b`` is ``publish.open_roles()`` (or ``public/summary/open_roles.json``); an empty dict
    gives an empty string, so a missing file leaves the line out.
    """
    if not b or "open_roles" not in b:
        return ""
    # the roles of a board that no longer exists have left the count (D-023)
    n = int(b["boards_unread"]) - int(b.get("boards_gone") or 0)
    return (
        f"{int(b['open_roles']):,} open = {int(b['listed_today']):,} listed"
        f" + {int(b['missing_once']):,} missing once (closed after a 2nd miss)"
        f" + {int(b['on_unread_boards']):,} on {count(n, 'board')} not read"
    )


def _csv(path: Path) -> list[dict[str, str]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _json(path: Path, default: Any) -> Any:
    return json.loads(path.read_text()) if path.exists() else default


def _optional(path: Path) -> dict[str, Any]:
    """A file that only adds sentences: one that is cut off or damaged counts as missing, it does
    not stop the README."""
    try:
        got = _json(path, {})
    except ValueError:
        log.warning("%s cannot be read: its sentences are left out", path)
        return {}
    return got if isinstance(got, dict) else {}


def parse_incidents(path: Path) -> list[Incident]:
    if not path.exists():
        return []
    out: list[Incident] = []
    for block in re.split(r"^### ", path.read_text(encoding="utf-8"), flags=re.M)[1:]:
        head, _, body = block.partition("\n")
        date, _, title = head.partition(" · ")
        fields = {
            m.group(1): m.group(2).strip()
            for m in re.finditer(r"^- \*\*(.+?):\*\* (.+)$", body, flags=re.M)
        }
        out.append(
            Incident(
                date=date.strip(),
                title=title.strip(),
                run=fields.get("Run / check", ""),
                plain=fields.get("In plain words", ""),
                fix_plain=fields.get("Fix in plain words", ""),
                fields=fields,
            )
        )
    return out


def load(root: Path = Path(".")) -> ReadmeData:
    public = root / "public"
    runs = [
        json.loads(line)
        for line in (public / "runs.jsonl").read_text().splitlines()
        if line.strip()
    ] if (public / "runs.jsonl").exists() else []  # fmt: skip
    published = [r for r in runs if r.get("status") == "published"]
    boards = _csv(root / "seeds" / "boards.csv")
    by_provider: dict[str, int] = {}
    for b in boards:
        by_provider[b["provider"]] = by_provider.get(b["provider"], 0) + 1
    return ReadmeData(
        status=_json(public / "status.json", {}),
        last_run=published[-1] if published else {},
        last_read=next((r for r in reversed(published) if r.get("ingest")), {}),
        runs=runs,
        sample=_csv(public / "summary" / "sample_postings.csv"),
        changes=_csv(public / "summary" / "changes_today.csv"),
        quality=_json(public / "summary" / "quality.json", {}),
        example=_json(public / "summary" / "example_posting.json", {}),
        data_roles=_json(public / "summary" / "data_roles.json", []),
        providers=_csv(public / "summary" / "providers.csv"),
        incidents=parse_incidents(root / "docs" / "incidents.md"),
        boards_by_provider=by_provider,
        open_breakdown=_json(public / "summary" / "open_roles.json", {}),
        day=_optional(public / "summary" / "day.json"),
    )


def short_title(row: dict[str, str], limit: int = 26) -> str:
    """A short role label for visuals: the role family when known, else a trimmed title."""
    if row.get("role_family") in ROLE_LABELS:
        return ROLE_LABELS[row["role_family"]]
    t = re.split(r"[,(–—-]| - ", row.get("title", ""))[0].strip()
    t = re.sub(r"^(Sr\.?|Senior)\s+", "Senior ", t)
    return t if len(t) <= limit else t[: limit - 1].rstrip() + "…"
