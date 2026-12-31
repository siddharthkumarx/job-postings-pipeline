"""The daily gate, the watchdog check and the on-time accounting (D-022)."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
import yaml

from jobpipe import publish, readme_data
from jobpipe.schedule import (
    CRONS,
    WATCHDOG_CRONS,
    accounting,
    check_slot,
    gate,
    main,
    run_meta,
    token_check,
    token_expires,
)

ROOT = Path(__file__).resolve().parents[1]
WF = ROOT / ".github" / "workflows"


def at(day: int, hour: int, minute: int = 0, month: int = 12) -> datetime:
    return datetime(2026, month, day, hour, minute, tzinfo=UTC)


def run(
    started: str,
    status: str = "published",
    run_id: str = "",
    slot: str = "",
    by: str = "",
    kind: str = "daily",
) -> dict[str, Any]:
    """A run-log line as ``pipeline.daily`` writes it (``slot`` only when gated)."""
    r: dict[str, Any] = {
        "run_date": started[:10],
        "kind": kind,
        "started_at": started,
        "status": status,
        "actions_run_id": run_id or started,
    }
    if slot:
        env = {"GITHUB_EVENT_NAME": "schedule" if by == "schedule" else "workflow_dispatch"}
        env |= {"DISPATCH_SLOT": slot, "DISPATCH_BY": "" if by == "trigger" else by}
        r |= run_meta(started, env)
    return r


def _on(path: Path) -> dict[str, Any]:
    wf: dict[Any, Any] = yaml.safe_load(path.read_text())
    on: dict[str, Any] = wf["on" if "on" in wf else True]  # PyYAML reads `on` as True
    return on


# ---- one source of truth for the cron lines ------------------------------------------------


def test_crons_match_the_workflows() -> None:
    assert tuple(s["cron"] for s in _on(WF / "daily.yml")["schedule"]) == CRONS
    assert tuple(s["cron"] for s in _on(WF / "watchdog.yml")["schedule"]) == WATCHDOG_CRONS
    inputs = _on(WF / "daily.yml")["workflow_dispatch"]["inputs"]
    assert {"mode", "date", "from", "to", "slot", "by"} <= set(inputs)
    assert inputs["mode"]["default"] == "run"
    assert "auto" in inputs["slot"]["description"]
    assert "check" in inputs["slot"]["description"]


def test_one_quiet_daily_slot_and_two_later_looks() -> None:
    assert CRONS == ("41 7 * * *",)
    assert len(WATCHDOG_CRONS) == 2
    for expr in WATCHDOG_CRONS:
        minute, hour = (int(x) for x in expr.split()[:2])
        assert minute not in (0, 30)
        assert (hour, minute) > (7, 41)  # after the slot, the same UTC day


# ---- the gate -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("hour", "minute", "wait"), [(7, 31, "600"), (7, 39, "120"), (7, 41, "0"), (7, 51, "0")]
)
def test_auto_fills_the_slot_within_ten_minutes(hour: int, minute: int, wait: str) -> None:
    got = gate("workflow_dispatch", [], at(11, hour, minute), slot="auto")
    assert (got["run"], got["slot"], got["by"], got["wait_s"]) == (
        "true",
        "2026-12-11T07:41:00Z",
        "trigger",
        wait,
    )
    assert got["reason"].startswith("auto: dispatch for slot")


@pytest.mark.parametrize(("hour", "minute"), [(7, 30), (7, 52), (9, 0), (0, 41), (19, 41)])
def test_auto_away_from_the_slot_skips_with_one_line(hour: int, minute: int) -> None:
    got = gate("workflow_dispatch", [], at(11, hour, minute), slot="auto")
    assert (got["run"], got["slot"]) == ("false", "")
    assert "no slot within 10 minutes" in got["reason"]
    assert "\n" not in got["reason"]


def test_explicit_slot_early_waits_and_too_early_or_stale_skips() -> None:
    early = gate("workflow_dispatch", [], at(11, 7, 35), slot="2026-12-11T07:41Z")
    assert (early["run"], early["wait_s"]) == ("true", "360")
    late = gate("workflow_dispatch", [], at(11, 20, 5), slot="2026-12-11T07:41Z", by="manual")
    assert (late["run"], late["by"]) == ("true", "manual")
    too_early = gate("workflow_dispatch", [], at(11, 7, 20), slot="2026-12-11T07:41Z")
    assert (too_early["run"], "more than 10 minutes away" in too_early["reason"]) == ("false", True)
    stale = gate("workflow_dispatch", [], at(12, 1, 0), slot="2026-12-11T07:41Z")
    assert (stale["run"], "no longer open" in stale["reason"]) == ("false", True)
    assert gate("workflow_dispatch", [], at(11, 8), slot="2026-12-11T08:00Z")["run"] == "false"
    junk = gate("workflow_dispatch", [], at(11, 8), slot="tomorrow\nrun=true")
    assert (junk["run"], "\n" not in junk["reason"]) == ("false", True)


def test_check_runs_nothing_and_empty_is_todays_manual_run() -> None:
    filled = [run("2026-12-11T07:42:10Z", slot="2026-12-11T07:41Z", by="trigger")]
    check = gate("workflow_dispatch", filled, at(11, 7, 41), slot="check")
    assert (check["run"], check["slot"]) == ("false", "")
    assert "trigger and its token work" in check["reason"]
    for mode in ("run", "backfill", "rebuild", "release-hold"):
        manual = gate("workflow_dispatch", filled, at(11, 9), slot="", mode=mode)
        assert (manual["run"], manual["slot"], manual["by"]) == ("true", "", "")
    # A slot belongs to a daily run only.
    assert gate("workflow_dispatch", [], at(11, 7, 41), slot="auto", mode="rebuild")["run"] == (
        "false"
    )


def test_one_pipeline_run_per_slot() -> None:
    first = gate("workflow_dispatch", [], at(11, 7, 41), slot="auto")
    assert first["run"] == "true"
    runs = [run("2026-12-11T07:42:10Z", run_id="111", slot=first["slot"], by="trigger")]
    # GitHub's schedule event, hours late, the watchdog, a second auto and a manual
    # dispatch of the same slot all find it filled.
    for got in (
        gate("schedule", runs, at(11, 17, 20)),
        gate("workflow_dispatch", runs, at(11, 10, 12), slot=first["slot"], by="watchdog"),
        gate("workflow_dispatch", runs, at(11, 7, 45), slot="auto"),
        gate("workflow_dispatch", runs, at(11, 12), slot="2026-12-11T07:41Z", by="manual"),
    ):
        assert got["run"] == "false"
        assert got["reason"].endswith("already filled by run 111: skipped")
    assert gate("schedule", [], at(11, 17, 20))["run"] == "true"  # nothing filled it


def test_a_failed_run_leaves_the_slot_open_and_a_held_run_fills_it() -> None:
    failed = [run("2026-12-11T07:42:10Z", "failed", slot="2026-12-11T07:41Z", by="trigger")]
    retry = gate("schedule", failed, at(11, 17))
    assert (retry["run"], retry["by"]) == ("true", "schedule")
    held = [run("2026-12-11T07:42:10Z", "held", slot="2026-12-11T07:41Z", by="trigger")]
    assert gate("schedule", held, at(11, 17))["run"] == "false"


def test_the_late_schedule_event_after_its_day_ends() -> None:
    # The 1 Dec event that arrived on 2 Dec at 04:56: the run of 1 Dec was made, so it skips.
    made = [run("2026-12-01T07:41:20Z", slot="2026-12-01T07:41Z", by="trigger")]
    got = gate("schedule", made, at(2, 4, 56))
    assert (got["run"], got["slot"]) == ("false", "")
    assert "no open slot" in got["reason"]
    # Nothing filled the slot of 1 Dec: the event reads the boards for 2 Dec instead of being
    # thrown away, or a schedule that always comes after midnight would never read a day.
    got = gate("schedule", [], at(2, 4, 56))
    assert (got["run"], got["slot"]) == ("true", "2026-12-02T07:41:00Z")
    # It is that day's run: the second event of the day finds the slot filled.
    done = [run("2026-12-02T04:57:00Z", slot="2026-12-02T07:41Z", by="schedule")]
    assert done[0]["slot"]["timing"] == "late"
    for hour, minute in ((5, 10), (9, 30)):
        assert gate("schedule", done, at(2, hour, minute))["run"] == "false"


def test_gate_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    log = tmp_path / "runs.jsonl"
    log.write_text(json.dumps(run("2026-12-11T07:42:10Z", run_id="9", slot="2026-12-11T07:41Z")))
    args = ["gate", "--runs", str(log), "--event", "schedule", "--now", "2026-12-11T17:00:00Z"]
    assert main(args) == 0
    assert capsys.readouterr().out.splitlines() == [
        "run=false",
        "slot=2026-12-11T07:41:00Z",
        "by=schedule",
        "wait_s=0",
        "reason=slot 2026-12-11T07:41:00Z already filled by run 9: skipped",
    ]


# ---- the watchdog --------------------------------------------------------------------------


def test_watchdog_check_dispatches_only_an_open_unfilled_slot(
    capsys: pytest.CaptureFixture[str], tmp_path: Path
) -> None:
    filled = [run("2026-12-11T07:42:10Z", run_id="5", slot="2026-12-11T07:41Z", by="trigger")]
    assert check_slot(filled, at(11, 10, 11)) == {
        "slot": "2026-12-11T07:41:00Z",
        "open": "true",
        "covered": "true",
        "run_id": "5",
    }
    empty = check_slot([], at(11, 15, 11))
    assert (empty["open"], empty["covered"]) == ("true", "false")  # dispatch it
    crashed = [run("2026-12-11T07:42:10Z", "failed", slot="2026-12-11T07:41Z", by="trigger")]
    assert check_slot(crashed, at(11, 10, 11))["covered"] == "false"
    # GitHub started the watchdog itself after midnight: the slot's day is over.
    assert check_slot([], at(12, 1, 30))["open"] == "false"
    # A manual run without a slot, started after the slot, fills it too.
    assert check_slot([run("2026-12-11T09:00:00Z")], at(11, 10, 11))["covered"] == "true"
    assert check_slot([run("2026-12-11T06:00:00Z")], at(11, 10, 11))["covered"] == "false"
    main(["check", "--runs", str(tmp_path / "none.jsonl"), "--now", "2026-12-11T10:11:00Z"])
    assert capsys.readouterr().out.splitlines()[:3] == [
        "slot=2026-12-11T07:41:00Z",
        "open=true",
        "covered=false",
    ]


def test_only_the_job_that_commits_may_write() -> None:
    daily = yaml.safe_load((WF / "daily.yml").read_text())
    assert daily["permissions"] == {"contents": "read"}
    jobs = daily["jobs"]
    assert jobs["pipeline"]["permissions"] == {"contents": "write", "issues": "write"}
    assert jobs["pages"]["permissions"] == {"pages": "write", "id-token": "write"}
    assert "permissions" not in jobs["slot"]


def test_watchdog_dispatches_by_watchdog_and_those_runs_are_late() -> None:
    wd = yaml.safe_load((WF / "watchdog.yml").read_text())
    steps = {s.get("id"): s for s in wd["jobs"]["check"]["steps"] if s.get("id")}
    assert '-f slot="$SLOT" -f by=watchdog' in steps["rescue"]["run"]
    for cond in ("open == 'true'", "covered == 'false'", "busy == 'false'"):
        assert cond in steps["rescue"]["if"]
    assert wd["permissions"] == {"contents": "read", "actions": "write", "issues": "write"}
    meta = run_meta(
        "2026-12-11T10:12:30+00:00",
        {
            "GITHUB_EVENT_NAME": "workflow_dispatch",
            "DISPATCH_SLOT": "2026-12-11T07:41:00Z",
            "DISPATCH_BY": "watchdog",
        },
    )
    assert meta["slot"] == {"at": "2026-12-11T07:41:00Z", "by": "watchdog", "timing": "late"}
    # Even a watchdog run inside the on-time window is late: only the trigger is on time.
    early = run("2026-12-11T07:50:00Z", slot="2026-12-11T07:41Z", by="watchdog")
    assert early["slot"]["timing"] == "late"


# ---- what each run records -----------------------------------------------------------------


def test_run_meta_records_the_resolved_slot_and_who_dispatched_it() -> None:
    def meta(**env: str) -> dict[str, Any]:
        return run_meta("2026-12-11T07:42:10+00:00", env)

    trig = meta(GITHUB_EVENT_NAME="workflow_dispatch", DISPATCH_SLOT="2026-12-11T07:41:00Z")
    assert trig == {
        "event": "workflow_dispatch",
        "slot": {"at": "2026-12-11T07:41:00Z", "by": "trigger", "timing": "on_time"},
    }
    sched = meta(GITHUB_EVENT_NAME="schedule", DISPATCH_SLOT="2026-12-11T07:41Z")
    assert sched["slot"]["by"] == "schedule"
    assert sched["slot"]["timing"] == "late"
    odd = meta(
        GITHUB_EVENT_NAME="workflow_dispatch", DISPATCH_SLOT="2026-12-11T07:41Z", DISPATCH_BY="me"
    )
    assert odd["slot"]["by"] == "manual"
    for raw in ("", "auto", "check", "junk"):
        assert meta(GITHUB_EVENT_NAME="workflow_dispatch", DISPATCH_SLOT=raw) == {
            "event": "workflow_dispatch"
        }
    assert meta() == {"event": "local"}


def test_daily_workflow_passes_the_gate_to_the_run_record() -> None:
    daily = yaml.safe_load((WF / "daily.yml").read_text())
    jobs = daily["jobs"]
    decide = next(s for s in jobs["slot"]["steps"] if s.get("id") == "decide")
    assert decide["env"]["SLOT"] == "${{ inputs.slot }}"
    assert decide["env"]["BY"] == "${{ inputs.by }}"
    assert "${{" not in decide["run"]  # inputs reach the shell only through env
    assert "jobpipe.schedule gate" in decide["run"]
    assert jobs["slot"]["outputs"]["by"] == "${{ steps.decide.outputs.by }}"
    pipe = jobs["pipeline"]
    assert pipe["needs"] == "slot"
    assert "needs.slot.outputs.run == 'true'" in pipe["if"]
    step = next(s for s in pipe["steps"] if s.get("id") == "run")
    assert step["env"]["DISPATCH_SLOT"] == "${{ needs.slot.outputs.slot }}"
    assert step["env"]["DISPATCH_BY"] == "${{ needs.slot.outputs.by }}"
    for job in ("slot", "pipeline"):
        checkout = jobs[job]["steps"][0]
        assert checkout["with"]["ref"] == "${{ github.ref_name }}"
    assert daily["concurrency"] == {"group": "daily-pipeline", "cancel-in-progress": False}
    names = [s.get("name") for s in pipe["steps"]]
    assert names.index("Trigger token expiry") < names.index("Fail the job when not published")


# ---- honest accounting ----------------------------------------------------------------------


def test_no_on_time_count_before_the_first_trigger_run() -> None:
    runs = [
        run("2026-12-09T22:43:56Z"),  # GitHub's late schedule event, logged before the gate
        run("2026-12-10T10:12:00Z", slot="2026-12-10T07:41Z", by="watchdog"),
        run("2026-12-10T17:00:00Z", slot="2026-12-10T07:41Z", by="schedule", status="failed"),
    ]
    acc = accounting(runs, at(10, 23))
    assert acc["on_time_since"] is None
    assert (acc["slots"], acc["on_time"], acc["late"], acc["missed"]) == (0, 0, 0, 0)
    assert acc["on_time_pct"] is None


def test_slots_from_the_first_trigger_run_on_time_late_held_missed_pending() -> None:
    runs = [
        run("2026-12-09T22:43:56Z"),  # before the trigger: never re-judged
        run("2026-12-11T07:42:10Z", slot="2026-12-11T07:41Z", by="trigger"),  # on time
        run("2026-12-12T07:42:00Z", "failed", slot="2026-12-12T07:41Z", by="trigger"),
        run("2026-12-12T10:12:30Z", slot="2026-12-12T07:41Z", by="watchdog"),  # late
        run("2026-12-13T16:55:00Z", slot="2026-12-13T07:41Z", by="schedule"),  # late
        run("2026-12-14T07:42:00Z", "held", slot="2026-12-14T07:41Z", by="trigger"),  # held
        # 15 Dec: nothing ran (missed); a manual run on 16 Dec after the slot is late.
        run("2026-12-16T12:00:00Z"),
        run("2026-12-17T10:00:00Z", slot="2026-12-17T07:41Z", by="trigger"),  # > 2 h: late
        run("2026-12-17T03:00:00Z", kind="backfill"),  # not a daily run
    ]
    acc = accounting(runs, at(18, 7, 45))  # 18 Dec: slot open, nothing yet
    assert acc["on_time_since"] == "2026-12-11T07:41:00Z"
    assert (acc["slots"], acc["on_time"], acc["late"], acc["held"], acc["missed"]) == (
        7,
        1,
        4,
        1,
        1,
    )
    assert acc["pending"] == 1
    assert acc["on_time_pct"] == round(100 / 7, 1)
    assert acc["missed_slots"] == ["2026-12-15T07:41:00Z"]
    assert "2026-12-12T07:41:00Z" in acc["late_slots"]
    assert accounting(runs, at(19, 1))["missed_slots"][-1] == "2026-12-18T07:41:00Z"


def test_status_keeps_run_date_counts_and_adds_the_on_time_block(tmp_path: Path) -> None:
    before = [
        run("2026-11-30T20:29:36Z"),
        run("2026-12-02T04:56:52Z"),  # 1 Dec had no run of its own
        run("2026-12-09T22:43:56Z"),
    ]
    after = [
        *before,
        run("2026-12-11T07:42:10Z", slot="2026-12-11T07:41Z", by="trigger"),
        run("2026-12-12T16:00:00Z", slot="2026-12-12T07:41Z", by="schedule"),
    ]
    st0 = publish.status(before, date(2026, 12, 9), at(9, 23))
    st1 = publish.status(after, date(2026, 12, 12), at(12, 23))
    for key in ("first_run", "days_running", "missed_runs", "runs_published"):
        assert key in st1
    assert (st0["days_running"], st0["missed_runs"]) == (10, 7)
    assert (st1["days_running"], st1["missed_runs"]) == (13, 8)  # 10 Dec added, nothing else
    assert st0["schedule"]["on_time_since"] is None
    assert st1["schedule"]["on_time_since"] == "2026-12-11T07:41:00Z"
    assert (st1["schedule"]["on_time"], st1["schedule"]["late"]) == (1, 1)
    # The run log itself is never rewritten.
    log = tmp_path / "public" / "runs.jsonl"
    for r in after:
        publish.append_run(log, r)
    text = log.read_text()
    publish.write_status(tmp_path / "public", date(2026, 12, 12), at(12, 23))
    assert log.read_text() == text
    assert "slot" not in json.loads(text.splitlines()[0])
    badge = json.loads((tmp_path / "public" / "badges" / "on-time.json").read_text())
    assert badge["label"] == "on time since 2026-12-11"
    assert (badge["message"], badge["color"]) == ("1 of 2", "D98E14")


def test_no_on_time_badge_before_the_trigger(tmp_path: Path) -> None:
    for r in (run("2026-12-09T22:43:56Z"),):
        publish.append_run(tmp_path / "runs.jsonl", r)
    publish.write_status(tmp_path, date(2026, 12, 9), at(9, 23))
    assert not (tmp_path / "badges" / "on-time.json").exists()


def test_committed_status_matches_the_committed_run_log() -> None:
    runs = publish.read_runs(ROOT / "public" / "runs.jsonl")
    committed = json.loads((ROOT / "public" / "status.json").read_text())
    st = publish.status(runs, date.fromisoformat(committed["last_run"]))
    for key in ("first_run", "days_running", "runs_published", "missed_runs", "attempts"):
        assert st[key] == committed[key], key


def test_readme_sentence_before_and_after_the_trigger() -> None:
    log = [run(f"2026-12-{d:02d}T16:41:00Z") for d in range(1, 11) if d != 4]
    text = readme_data.schedule_text(log, {})
    assert "scheduled for 07:41 UTC" in text
    assert "9.0 to 9.0 hours late" in text
    assert text.endswith(
        "9 of those 10 days were delivered. New data usually arrives in the afternoon UTC."
    )
    log += [
        run("2026-12-11T07:42:10Z", slot="2026-12-11T07:41Z", by="trigger"),
        run("2026-12-12T16:00:00Z", slot="2026-12-12T07:41Z", by="schedule"),
    ]
    st = publish.status(log, date(2026, 12, 12), at(12, 23))
    text = readme_data.schedule_text(log, st)
    assert text.startswith(
        "Since 11 Dec 2026, an external trigger starts the run at 07:41 UTC: 1 of 2 runs "
        "started on time (within 2 hours, by that trigger), 1 late and 0 missed."
    )
    assert "Before that, over the last 10 days" in text
    assert "afternoon" not in text


def test_a_run_started_by_hand_is_no_delay_of_the_scheduler() -> None:
    log = [run(f"2026-12-{d:02d}T16:41:00Z") | {"event": "schedule"} for d in (1, 2)]
    log += [run(f"2026-12-{d:02d}T09:11:00Z") | {"event": "workflow_dispatch"} for d in (3, 4, 5)]
    note = readme_data.schedule_note(log)
    assert (note["runs"], note["by_hand"], note["min_h"], note["max_h"]) == (2, 3, 9.0, 9.0)
    assert readme_data.schedule_text(log, {}) == (
        "The run is scheduled for 07:41 UTC, but GitHub's scheduler starts it late. Over the last "
        "5 days it started 2 runs 9.0 to 9.0 hours late (median 9.0 hours), and 3 were started by "
        "hand. Every one of those days was still delivered."
    )


def test_a_run_before_the_slot_delivers_its_day_but_is_no_delay() -> None:
    log = [run("2026-12-02T04:56:52Z"), run("2026-12-03T09:23:44Z")]
    note = readme_data.schedule_note(log)
    assert (note["days"], note["delivered"], note["runs"], note["min_h"]) == (2, 2, 1, 1.7)


# ---- trigger token expiry -------------------------------------------------------------------


@pytest.mark.parametrize(
    ("expires", "due"),
    [
        ("2027-01-10", "false"),
        ("2026-12-25", "false"),
        ("2026-12-24", "true"),
        ("2026-12-01", "true"),
    ],
)
def test_token_issue_from_14_days_before_expiry(expires: str, due: str) -> None:
    got = token_check(date.fromisoformat(expires), date(2026, 12, 10))
    assert got["due"] == due
    assert "\n" not in got["reason"]


def test_token_config(tmp_path: Path) -> None:
    cfg = tmp_path / "trigger.yml"
    cfg.write_text("token_expires: 2027-03-10\n")
    assert token_expires(cfg) == date(2027, 3, 10)
    cfg.write_text("token_expires: null\n")
    assert token_expires(cfg) is None
    assert token_check(None, date(2026, 12, 10))["due"] == "true"
    assert token_expires(tmp_path / "missing.yml") is None
    assert "token_expires" in yaml.safe_load((ROOT / "config" / "trigger.yml").read_text())
