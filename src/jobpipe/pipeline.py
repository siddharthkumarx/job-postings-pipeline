"""Daily run, backfill, rebuild and release-hold (docs/architecture.md).

Exit codes: 0 = published, 2 = held (quality gate), 1 = failed.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import time
import traceback
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

from jobpipe import fx, guards, ingest, publish, schedule, state, warehouse
from jobpipe.models import SCHEMA_VERSION

log = logging.getLogger("jobpipe")

PIPELINE_START = date(2026, 11, 1)  # first month that can hold bronze releases
FX_STALE = timedelta(days=7)  # the ECB's longest break, Easter or Christmas, is 5 days


@dataclass
class Paths:
    data_dir: Path = Path("data")
    public_dir: Path = Path("public")
    site_dir: Path = Path("site")
    seeds_dir: Path = Path("seeds")
    duckdb: Path = field(default_factory=lambda: Path("data/warehouse.duckdb"))

    @property
    def boards_csv(self) -> Path:
        return self.seeds_dir / "boards.csv"


@dataclass
class Outcome:
    status: str  # published | held | failed
    entry: dict[str, Any]

    @property
    def exit_code(self) -> int:
        return {"published": 0, "held": 2}.get(self.status, 1)


def _months(start: date, end: date) -> list[str]:
    out, cur = [], start.replace(day=1)
    while cur <= end:
        out.append(f"{cur:%Y-%m}")
        cur = (cur.replace(day=28) + timedelta(days=4)).replace(day=1)
    return out


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _vars(d_from: date | None, d_to: date | None) -> dict[str, Any]:
    return {
        "run_from": d_from.isoformat() if d_from else "",
        "run_to": d_to.isoformat() if d_to else "",
    }


def pull_history(
    gh: state.GitHubReleases, paths: Paths, before: date, warnings: list[str],
    after: date = date.min,
) -> list[date]:  # fmt: skip
    """Download every complete stored day before ``before``, for a rebuild from bronze. A day
    that was held for a jump and never released stays out, as in ``load_unpublished``."""
    months = _months(max(PIPELINE_START, after), before)
    dates = [d for d in state.bronze_dates(gh, months) if after < d < before]
    jumped = held_for_a_jump(paths)
    if skipped := [d.isoformat() for d in dates if d.isoformat() in jumped]:
        warnings.append(f"held for a jump and not released, so not in the history: "
                        f"{', '.join(skipped)}")  # fmt: skip
        dates = [d for d in dates if d.isoformat() not in jumped]
    return [d for d in dates if state.pull_bronze(gh, paths.data_dir, d, warnings)]


def restore(
    gh: state.GitHubReleases, paths: Paths, before: date, warnings: list[str], notes: list[str]
) -> tuple[dict[str, Any], bool]:
    """Restore the history of the last good run, or download all earlier bronze to rebuild it:
    when there is none that can be used, or when the rules it was made with have changed.

    Returns (state, full_refresh_needed).
    """
    st = state.pull_warehouse(gh, paths.duckdb, warnings)
    rules = state.rules_id(paths.seeds_dir)
    if st is not None:
        warnings += state.damaged_days(gh, st, before)
        if st.get("rules") == rules:
            return st, False
    try:
        dates = [d.isoformat() for d in pull_history(gh, paths, before, warnings)]
    except state.UnreachableError as exc:
        if st is None:
            raise  # better no numbers today than numbers without some of the days
        warnings.append(f"the rules changed, but the history could not be rebuilt now ({exc})")
        return st, False
    if st is not None:
        lost = sorted(set(st.get("bronze_dates", [])) - set(dates))
        if lost:  # the history knows days that bronze no longer has: keep it as it is
            warnings.append(
                f"the rules changed, but the history cannot be rebuilt: {len(lost)} of its days "
                f"({lost[0]} to {lost[-1]}) are no longer stored; older days keep the old rules"
            )
            return st, False
        paths.duckdb.unlink(missing_ok=True)
    if dates and st is None and not warnings:
        warnings.append(f"the stored history {state.SNAPSHOT} is missing: it was built again")
    notes.append(
        f"history rebuilt from {len(dates)} stored days: "
        + ("the rules changed" if st is not None else "no usable snapshot")
    )
    return {"bronze_dates": dates, "rules": rules}, True


def unpublished_dates(gh: state.GitHubReleases, st: dict[str, Any], before: date) -> list[date]:
    """Stored bronze days after the last published snapshot, before ``before``, oldest first.

    These are the held runs (and runs that failed after storing bronze): their bronze is in
    the releases, but the snapshot never loaded them because only published runs upload one.
    """
    loaded = set(st.get("bronze_dates", []))
    last = st.get("last_good_run") or max(loaded, default=None)
    since = date.fromisoformat(last) if last else PIPELINE_START - timedelta(days=1)
    return [
        d
        for d in state.bronze_dates(gh, _months(since, before))
        if since < d < before and d.isoformat() not in loaded
    ]


def held_for_a_jump(paths: Paths) -> set[str]:
    """Run dates whose last word is a hold because the boards of a provider that were read list
    far more or less than before, less the ones the owner has published since (``release-hold``
    or ``backfill``). Boards that were not read are no jump: they never close a posting."""
    runs = publish.read_runs(paths.public_dir / "runs.jsonl")
    held = {
        r["run_date"]
        for r in publish.last_per_date(runs)
        if r.get("status") == "held"
        and any(str(x).startswith(guards.JUMPED) for x in r.get("hold_reasons") or [])
    }
    released = {
        d for r in runs if r.get("status") == "published" for d in r.get("dates_found") or []
    }
    return held - released


def load_unpublished(
    gh: state.GitHubReleases,
    paths: Paths,
    st: dict[str, Any],
    before: date,
    notes: list[str],
    warnings: list[str],
) -> list[date]:
    """Download every unpublished day since the snapshot, once each, in date order.

    The days join this build's window and ``st["bronze_dates"]``, so the next snapshot lists
    them and they are never loaded twice. An incomplete day stays out: absences would count
    without the board log. Returns the days loaded.

    A day held because its lists jumped was a fault in reading, or something nobody has looked
    at yet: its false closings would be published one good day later. It stays out until the
    owner releases it (``release-hold``), and the owner hears about it every day.
    """
    jumped = held_for_a_jump(paths)
    loaded = []
    for d in unpublished_dates(gh, st, before):
        if d.isoformat() in jumped:
            warnings.append(
                f"the day {d} stays out of the history: it was held because its lists jumped; "
                "release it with mode release-hold if the numbers were true"
            )
        elif state.pull_bronze(gh, paths.data_dir, d, warnings):
            loaded.append(d)
    if loaded:
        notes.append("loaded unpublished days " + ", ".join(d.isoformat() for d in loaded))
        st["bronze_dates"] = sorted({*st.get("bronze_dates", []), *(d.isoformat() for d in loaded)})
    return loaded


def _fx(
    gh: state.GitHubReleases, paths: Paths, run_date: date, notes: list[str], warnings: list[str]
) -> None:
    """Today's exchange rates, or the newest stored ones when the ECB cannot be read."""
    try:
        latest = str(fx.fetch(paths.data_dir)["latest_rate_date"])
        state.push_fx(gh, paths.data_dir, run_date)
        notes.append(f"fx latest {latest}")
    except Exception as exc:
        day = state.pull_latest_fx(gh, paths.data_dir, run_date)
        if day is None:
            raise RuntimeError(f"no exchange rates: {exc}, and none are stored") from exc
        latest = fx.latest_date(paths.data_dir)
        notes.append(f"fx fetch failed ({exc}); using the rates of {latest}")
    if run_date - date.fromisoformat(latest) > FX_STALE:
        warnings.append(f"the ECB's exchange rates have not changed since {latest}")


@dataclass
class Staged:
    """A run's public files, built aside and put in place in one step at the very end."""

    paths: Paths
    months: list[Path]


def stage_outputs(paths: Paths, months: list[date], notes: list[str]) -> Staged:
    """Build every public output next to the published ones; nothing public changes here."""
    root = paths.data_dir / "next"
    shutil.rmtree(root, ignore_errors=True)
    new = replace(paths, public_dir=root / "public", site_dir=root / "site")
    if paths.public_dir.exists():
        shutil.copytree(paths.public_dir, new.public_dir)
    publish.summary_csvs(paths.duckdb, new.public_dir / "summary")
    publish.readme_extracts(paths.duckdb, new.public_dir)
    tables = publish.export_tables(paths.duckdb, paths.data_dir / "public")
    notes.append("tables " + ", ".join(f"{k}={v}" for k, v in tables.items()))
    files = [
        publish.monthly_dataset(paths.duckdb, m, paths.data_dir / "dataset") for m in sorted(months)
    ]
    _build_site(new)
    docs = warehouse.run_dbt(
        ["docs", "generate", "--static"],
        data_dir=paths.data_dir,
        duckdb_path=paths.duckdb,
        seeds_dir=paths.seeds_dir,
    )
    static = warehouse.DBT_DIR / "target" / "static_index.html"
    if docs.success and static.exists():
        (new.site_dir / "dbt-docs").mkdir(parents=True, exist_ok=True)
        shutil.copy(static, new.site_dir / "dbt-docs" / "index.html")
    else:
        notes.append("dbt docs generation failed")
    return Staged(new, files)


def _build_site(paths: Paths) -> None:
    from jobpipe.site import build as site_build

    site_build.build(paths.duckdb, paths.public_dir, paths.site_dir)


def upload_outputs(
    gh: state.GitHubReleases, paths: Paths, run_date: date, staged: Staged, notes: list[str],
    warnings: list[str],
) -> None:  # fmt: skip
    """The dataset files on the Releases page (and Hugging Face, when it is switched on)."""
    for f in staged.months:
        gh.upload(f"dataset-{f.stem[-7:]}", f)
    gh.upload(
        state.dataset_tag(run_date),
        paths.data_dir / "public" / "dim_company.parquet",
        f"dim_company_{run_date:%Y-%m}.parquet",
    )
    gh.mark_latest(state.dataset_tag(run_date))
    try:
        notes.append("hf " + publish.hf_upload(staged.months))
    except Exception as exc:  # a copy of the dataset: never worth a lost day
        notes.append(f"hf upload failed: {type(exc).__name__}: {exc}"[:300])
        warnings.append("the copy of the dataset on Hugging Face could not be updated")


def _put_in_place(new: Path, old: Path) -> None:
    """Swap a finished folder in with two renames, so no run can leave half of each."""
    if not new.exists():
        return
    aside = new.with_name(new.name + ".before")
    if old.exists():
        shutil.move(old, aside)
    shutil.move(new, old)
    shutil.rmtree(aside, ignore_errors=True)


def _finish(
    paths: Paths,
    entry: dict[str, Any],
    status: str,
    t0: float,
    today: date | None = None,
    staged: Staged | None = None,
) -> Outcome:
    entry["status"] = status
    entry["finished_at"] = _now()
    entry["duration_s"] = round(time.monotonic() - t0, 1)
    where = staged.paths if staged is not None and status == "published" else paths
    publish.append_run(where.public_dir / "runs.jsonl", entry)
    publish.write_status(where.public_dir, today)
    if where is not paths:
        try:
            publish.site_files(paths.duckdb, where.public_dir, where.site_dir)
        except Exception as exc:  # a copy of the dataset: never worth a lost day
            log.warning("files for the dashboard's address: %s: %s", type(exc).__name__, exc)
            shutil.rmtree(where.site_dir / "data", ignore_errors=True)
        try:
            publish.remote_places(
                paths.duckdb, where.public_dir, paths.data_dir / "bronze", where.site_dir
            )
        except Exception as exc:  # an extra file: its readers stop when it is not there
            log.warning("remote places: %s: %s", type(exc).__name__, exc)
            for name in ("remote_places.parquet", "remote_places.json"):
                (where.site_dir / "data" / name).unlink(missing_ok=True)
        # The dashboard was first built before this run was logged; build it again so its
        # status line and run count include this run, and it links the files that are there.
        # A failure keeps the first build.
        try:
            _build_site(where)
        except Exception as exc:
            log.warning("dashboard re-render skipped: %s: %s", type(exc).__name__, exc)
        _put_in_place(where.site_dir, paths.site_dir)
        _put_in_place(where.public_dir, paths.public_dir)
    return Outcome(status, entry)


def previous_stats(paths: Paths, st: dict[str, Any], run_date: date) -> dict[str, Any] | None:
    """What the last published run before ``run_date`` counted, for the gates: from the run
    log, which is there even when the snapshot had to be rebuilt; else from the snapshot."""
    published = [
        r
        for r in publish.last_per_date(publish.read_runs(paths.public_dir / "runs.jsonl"))
        if r.get("status") == "published" and r["run_date"] < run_date.isoformat()
    ]
    if not published:
        stats: dict[str, Any] | None = st.get("last_good_stats")
        return stats
    last = published[-1]
    return {"boards_total": last.get("boards"), "postings_listed": last.get("postings_listed"),
            "run_date": last["run_date"]}  # fmt: skip


def _months_to_write(
    paths: Paths, st: dict[str, Any], run_date: date, reread: list[date], everything: bool
) -> list[date]:
    """The monthly files this run writes: its own month, earlier months that got a day only
    now (31 December read on time but published by the run of 1 January), and all of them
    when the whole history was read again."""
    days = [date.fromisoformat(d) for d in st.get("bronze_dates", [])]
    published = [
        r["run_date"]
        for r in publish.read_runs(paths.public_dir / "runs.jsonl")
        if r.get("status") == "published"
    ]
    last = date.fromisoformat(max(published)) if published else date.min
    late = days if everything else [d for d in days if d > last]
    return sorted({d.replace(day=1) for d in [*late, *reread, run_date]})


def build_and_gate(
    paths: Paths,
    run_date: date,
    st: dict[str, Any],
    full_refresh: bool,
    window: tuple[date, date],
    entry: dict[str, Any],
    gh: state.GitHubReleases | None,
    *,
    reread: list[date] | None = None,
    force: bool = False,
) -> tuple[str, Staged | None]:
    notes, warnings = entry["notes"], entry["warnings"]
    args = ["build", "--full-refresh"] if full_refresh else ["build"]
    res = warehouse.run_dbt(
        args,
        data_dir=paths.data_dir,
        duckdb_path=paths.duckdb,
        seeds_dir=paths.seeds_dir,
        vars_={} if full_refresh else _vars(*window),
    )
    entry["dbt"] = res.counts
    reasons: list[str] = [f"dbt: {f}" for f in res.failures[:10]]
    stats: guards.RunStats | None = None
    if res.success:
        previous = previous_stats(paths, st, run_date)
        stats = guards.collect(paths.duckdb, run_date, (previous or {}).get("run_date"))
        entry.update(
            {
                "boards": stats.boards_total,
                "boards_ok": stats.boards_ok,
                "boards_gone": stats.boards_gone,
                "postings_listed": stats.postings_listed,
                "open_postings": stats.open_postings,
                "new_postings": stats.new_postings,
                "closed_postings": stats.closed_postings,
                "reopened_postings": stats.reopened_postings,
                "first_fetch_postings": stats.first_fetch_postings,
                "gone_postings": stats.gone_postings,
                "back_postings": stats.back_postings,
                "open_previous": stats.open_previous,
                "us_share": round(stats.us_share, 4),
                "salary_share": round(stats.salary_share, 4),
                "companies": stats.boards_total,
                "companies_hiring": stats.companies_hiring,
            }
        )
        reasons += guards.evaluate(stats, previous)
        note = stats.flow_note()  # a note, not a hold: the run itself is still sound
        if note:
            notes.append(note)
            warnings.append("the day's open, new and closed roles do not add up (flow check)")
        warnings += guards.gone_boards(paths.duckdb)
        warnings += guards.unread_boards(paths.duckdb, run_date)
    entry["hold_reasons"] = reasons
    if stats is None or (reasons and not force):
        return "held", None
    months = _months_to_write(paths, st, run_date, reread or [], full_refresh)
    staged = stage_outputs(paths, months, notes)
    if gh is None:
        return "published", staged
    upload_outputs(gh, paths, run_date, staged, notes, warnings)
    # A day without postings (every board failed) leaves no rows in silver.stg_postings, so the
    # snapshot must not list it: validate_warehouse would refuse every later upload.
    loaded = [
        d
        for d in sorted({*st.get("bronze_dates", []), run_date.isoformat()})
        if state.bronze_postings_rows(paths.data_dir, date.fromisoformat(d)) != 0
    ]
    new_state = {
        "last_good_run": run_date.isoformat(),
        "last_good_stats": stats.as_dict(),
        "bronze_dates": loaded,
        "rules": st.get("rules", ""),
        "stored": state.stored_sizes(gh, loaded),
        "schema_version": SCHEMA_VERSION,
        "updated_at": _now(),
    }
    try:
        state.push_warehouse(
            gh, paths.duckdb, new_state, keep_previous=st.get("restored") == state.SNAPSHOT
        )
    except Exception as exc:
        # The snapshot only saves work: every day in it is stored as bronze as well, and the
        # next run loads what is missing. The finished day is still worth publishing.
        notes.append(f"snapshot not stored: {type(exc).__name__}: {exc}"[:300])
        warnings.append(
            f"the history {state.SNAPSHOT} could not be stored since "
            f"{st.get('last_good_run', 'the first run')}: each run loads more days again"
        )
    return "published", staged


def _entry(run_date: date, kind: str, **more: Any) -> dict[str, Any]:
    return {
        "run_date": run_date.isoformat(),
        "kind": kind,
        "started_at": _now(),
        "git_sha": os.environ.get("GITHUB_SHA", "")[:12],
        "actions_run_id": os.environ.get("GITHUB_RUN_ID", ""),
        **more,
        "notes": [],
        # What the owner should look at although the run went on (the workflow opens an issue).
        "warnings": [],
    }


def missed_days(paths: Paths, run_date: date, loaded: list[str]) -> list[str]:
    """The days right before this one on which no run was logged at all: nobody else says so
    when neither the schedule nor the watchdog started, or when a run vanished with its
    machine. ``loaded`` are the days in the history: a run that vanished may have stored one."""
    seen = {r["run_date"] for r in publish.read_runs(paths.public_dir / "runs.jsonl")}
    days = []
    d = run_date - timedelta(days=1)
    while seen and d.isoformat() not in seen and d.isoformat() > min(seen):
        days.append(d.isoformat())
        d -= timedelta(days=1)
    lost, kept = sorted(set(days) - set(loaded)), sorted(set(days) & set(loaded))
    out = [f"no run was logged on {', '.join(lost)}: not in the history"] if lost else []
    if kept:
        out.append(f"the run of {', '.join(kept)} ended without a trace, but its data is in here")
    return out


def owner_notes(outcome: Outcome) -> str:
    """The run's warnings as the text of the issue the workflow keeps open for them."""
    lines = dict.fromkeys(outcome.entry.get("warnings", []))
    return "".join(f"- {line}\n" for line in lines)


def _failed(entry: dict[str, Any], exc: Exception) -> str:
    entry["error"] = f"{type(exc).__name__}: {exc}"[:500]
    entry["traceback"] = traceback.format_exc()[-2000:]
    return "failed"


def _started(paths: Paths) -> Path:
    return paths.data_dir / "started.json"


def _mark_start(paths: Paths, entry: dict[str, Any]) -> None:
    paths.data_dir.mkdir(parents=True, exist_ok=True)
    _started(paths).write_text(json.dumps(entry))


def log_cut_off(paths: Paths | None = None) -> bool:
    """Log a run that ended without its own line in the run log: killed, out of memory or out
    of time. What it may have left half done in the checkout goes back to the last commit, so
    all it publishes is that it failed. False when the run did log itself."""
    paths = paths or Paths()
    mark = _started(paths)
    if mark.exists():
        entry: dict[str, Any] = json.loads(mark.read_text())
    else:  # it did not even begin
        entry = _entry(datetime.now(UTC).date(), "daily")
        entry.update(schedule.run_meta(entry["started_at"]))
    lines = publish.read_runs(paths.public_dir / "runs.jsonl")
    if any(r.get("started_at") == entry["started_at"] for r in lines):
        return False
    subprocess.run(["git", "checkout", "HEAD", "--", *publish.OUTPUTS], check=True)
    entry["error"] = "the run was cut off before it could log itself"
    _finish(paths, entry, "failed", time.monotonic(), date.fromisoformat(entry["run_date"]))
    return True


def daily(
    run_date: date, paths: Paths | None = None, gh: state.GitHubReleases | None = None
) -> Outcome:
    paths = paths or Paths()
    t0 = time.monotonic()
    entry = _entry(run_date, "daily")
    # How the run was started and which slot it fills (D-022).
    entry.update(schedule.run_meta(entry["started_at"]))
    _mark_start(paths, entry)
    notes, warnings = entry["notes"], entry["warnings"]
    staged = None
    try:
        gh = gh or state.GitHubReleases()
        # The boards first, and stored at once: they cannot show the past, so nothing that can
        # go wrong with the history, the exchange rates or a table may cost today's data.
        manifest = ingest.run(run_date, boards_csv=paths.boards_csv, data_dir=paths.data_dir)
        entry["ingest"] = {
            k: manifest[k]
            for k in ("boards", "boards_ok", "postings", "invalid_postings", "duration_s")
        }
        entry["ingest"]["spot_check"] = manifest.get("spot_check", {})
        entry["ingest"]["requests"] = sum(h.get("requests", 0) for h in manifest["http"].values())
        entry["ingest"]["blocked_hosts"] = [
            h for h, s in manifest["http"].items() if s.get("blocked")
        ]
        better = None
        try:
            better = state.keep_better_read(gh, paths.data_dir, run_date)
        except Exception as exc:  # cannot be compared now: today's read must not wait for that
            warnings.append(f"an earlier read of today could not be compared: {exc}")
        if better:
            notes.append(f"an earlier start read {better[0]} boards, this one {better[1]}: "
                         "the earlier read is used")  # fmt: skip
        else:
            state.push_bronze(gh, paths.data_dir, run_date)
        for host, h in manifest["http"].items():
            if h.get("blocked"):
                warnings.append(f"{host} stopped answering during the run ({h['block_reason']}): "
                                "the boards after that were not read")  # fmt: skip
        _fx(gh, paths, run_date, notes, warnings)
        st, full_refresh = restore(gh, paths, run_date, warnings, notes)
        # A rebuild has read every stored day already.
        late_days = (
            [] if full_refresh else load_unpublished(gh, paths, st, run_date, notes, warnings)
        )
        warnings += missed_days(paths, run_date, st.get("bronze_dates", []))
        status, staged = build_and_gate(
            paths, run_date, st, full_refresh, (min([*late_days, run_date]), run_date), entry, gh
        )
    except Exception as exc:
        status = _failed(entry, exc)
    return _finish(paths, entry, status, t0, run_date, staged)


def backfill(
    d_from: date,
    d_to: date,
    paths: Paths | None = None,
    gh: state.GitHubReleases | None = None,
    force: bool = False,
) -> Outcome:
    """Re-process stored bronze snapshots for a date range (the APIs cannot show the past)."""
    paths = paths or Paths()
    t0 = time.monotonic()
    entry = _entry(d_to, "release-hold" if force else "backfill",
                   range=[d_from.isoformat(), d_to.isoformat()])  # fmt: skip
    _mark_start(paths, entry)
    notes, warnings = entry["notes"], entry["warnings"]
    staged = None
    try:
        gh = gh or state.GitHubReleases()
        st, full_refresh = restore(gh, paths, d_from, warnings, notes)
        late_days = [] if full_refresh else load_unpublished(gh, paths, st, d_from, notes, warnings)
        found: list[date] = []
        missing: list[date] = []
        d = d_from
        while d <= d_to:
            (found if state.pull_bronze(gh, paths.data_dir, d, warnings) else missing).append(d)
            d += timedelta(days=1)
        if full_refresh:  # there is no history: the days after the range are needed as well
            later = pull_history(
                gh, paths, datetime.now(UTC).date() + timedelta(days=1), warnings, after=d_to
            )
            st["bronze_dates"] += [d.isoformat() for d in later]
        entry["dates_found"] = [d.isoformat() for d in found]
        entry["dates_missing"] = [d.isoformat() for d in missing]
        if not found:
            raise RuntimeError("no bronze snapshots in range")
        if state.pull_latest_fx(gh, paths.data_dir, datetime.now(UTC).date()) is None:
            raise RuntimeError("no exchange rates are stored")
        # What is published is always the newest day of the history: re-reading a day in the
        # past must not turn the public numbers back to it.
        last = max([*found, *(date.fromisoformat(x) for x in st.get("bronze_dates", []))])
        entry["run_date"] = last.isoformat()
        st["bronze_dates"] = sorted({*st.get("bronze_dates", []), *entry["dates_found"]})
        status, staged = build_and_gate(
            paths, last, st, full_refresh, (min([*late_days, d_from]), d_to), entry, gh,
            reread=found, force=force,
        )  # fmt: skip
    except Exception as exc:
        status = _failed(entry, exc)
    return _finish(paths, entry, status, t0, staged=staged)


def rebuild(paths: Paths | None = None, gh: state.GitHubReleases | None = None) -> Outcome:
    """Drop the warehouse and replay every bronze snapshot (full refresh)."""
    paths = paths or Paths()
    gh = gh or state.GitHubReleases()
    tomorrow = datetime.now(UTC).date() + timedelta(days=1)
    t0 = time.monotonic()
    entry = _entry(tomorrow - timedelta(days=1), "rebuild")
    _mark_start(paths, entry)
    staged = None
    known = (state.pull_warehouse(gh, paths.duckdb, entry["warnings"]) or {}).get("bronze_dates")
    paths.duckdb.unlink(missing_ok=True)
    dates = pull_history(gh, paths, tomorrow, entry["warnings"])
    if not dates:
        raise RuntimeError("no bronze snapshots to rebuild from")
    entry["run_date"] = dates[-1].isoformat()
    try:
        lost = sorted(set(known or []) - {d.isoformat() for d in dates})
        if lost:  # the stored history is the last place that has them
            raise RuntimeError(f"a rebuild would lose days that are no longer stored: {lost}")
        if state.pull_latest_fx(gh, paths.data_dir, tomorrow) is None:
            raise RuntimeError("no exchange rates are stored")
        st = {
            "bronze_dates": [d.isoformat() for d in dates],
            "rules": state.rules_id(paths.seeds_dir),
        }
        status, staged = build_and_gate(
            paths, dates[-1], st, True, (dates[0], dates[-1]), entry, gh
        )
    except Exception as exc:
        status = _failed(entry, exc)
    return _finish(paths, entry, status, t0, staged=staged)


def last_good(gh: state.GitHubReleases, work: Path) -> dict[str, Any] | None:
    """The warehouse of the last published run with all its tables, for checks that read it:
    the stored history, its newest day and the tables built from them. No board is read."""
    paths = Paths(data_dir=work, duckdb=work / "warehouse.duckdb")
    st = state.pull_warehouse(gh, paths.duckdb)
    if st is None:
        return None
    day = date.fromisoformat(st["last_good_run"])
    if not state.pull_bronze(gh, work, day) or state.pull_latest_fx(gh, work, day) is None:
        return None
    res = warehouse.run_dbt(["build"], data_dir=work, duckdb_path=paths.duckdb,
                            seeds_dir=paths.seeds_dir, vars_=_vars(day, day))  # fmt: skip
    return st if res.success else None


def offline_build(paths: Paths) -> warehouse.DbtResult:
    """dbt build on synthetic fixtures (CI): no network, no GitHub."""
    from jobpipe import fixtures

    fixtures.write(paths.data_dir, paths.seeds_dir)
    return warehouse.run_dbt(
        ["build"], data_dir=paths.data_dir, duckdb_path=paths.duckdb, seeds_dir=paths.seeds_dir
    )


def dump(outcome: Outcome) -> str:
    keep = {k: v for k, v in outcome.entry.items() if k != "traceback"}
    return json.dumps(keep, indent=2, default=str)
