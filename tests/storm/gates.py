"""Every gate has its day: each guard of guards.py and each dbt test, switched off in turn.

A storm of troubles from outside never makes most of these gates fire: they are there for the
day on which the pipeline's own SQL, or a provider, does something nobody thought of. So each
gate gets a day with exactly the fault it was made for. The short storm is played to its last,
calm day; from there every gate plays that day twice, through the real workflow:

* the gate is on: the day must be held, and the gate must be among the reasons;
* the gate is off (in the run's copy only): does another gate hold the day, or does it go out,
  and how many numbers does the judge then find wrong?

    python -m tests.storm.gates --out <folder> [--parallel 3] [--only <text>]
"""

from __future__ import annotations

import argparse
import json
import queue
import shutil
import sys
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from tests.storm.judge import Judge
from tests.storm.machine import ROOT, SHORT, Storm, warm_process
from tests.storm.plan import Plan, Trouble, short_plan

LAST = SHORT.days - 1
HOOK = """{% macro storm_fault() %}{% if execute %}
{% for row in run_query("select sql from main.storm_fault where model = '" ~ this.identifier
                        ~ "' order by n") %}{% do run_query(row[0]) %}{% endfor %}
{% endif %}{% endmacro %}
"""

# What breaks each rule that dbt checks as an expression: the change, and the rows it can hit.
BROKEN = {
    "back_on is null or back_on > gone_on": ("back_on = gone_on", "true"),
    "valid_to >= valid_from": ("valid_to = valid_from - 1", "true"),
    "valid_to is null or valid_to > valid_from": ("valid_to = valid_from", "valid_to is not null"),
    "closed_on is null or (closed_on > last_listed and close_confirmed_on > closed_on)": (
        "closed_on = last_listed", "closed_on is not null"),
    "(closed_on is null) = (close_confirmed_on is null)": (
        "close_confirmed_on = null", "closed_on is not null"),
    "close_confirmed_on is null or close_confirmed_on > closed_on": (
        "close_confirmed_on = closed_on", "closed_on is not null"),
    "salary_min is null or salary_min <= salary_max": (
        "salary_min = salary_max + 1", "salary_min is not null"),
    "last_seen >= first_seen": ("last_seen = first_seen - 1", "true"),
    "closed_on is null or closed_on > last_seen": ("closed_on = last_seen", "closed_on is not null"),
    "is_open = (closed_on is null and board_gone_on is null)": ("is_open = not is_open", "true"),
}  # fmt: skip

_TODAY = "run_date = (select max(run_date) from {t})"


def _share(percent: int, key: str = "posting_id") -> str:
    return f"{_TODAY} and hash({key}) % 100 < {percent}"


# guards.py: the text of the reason -> what the day looks like.
GUARDS: dict[str, list[tuple[str, str]]] = {
    "no postings listed": [("stg_postings", f"delete from {{t}} where {_TODAY}")],
    "no boards fetched": [("stg_board_runs", f"delete from {{t}} where {_TODAY}")],
    "boards fetched OK": [
        ("stg_board_runs", f"update {{t}} set status = 'error' where {_share(20, 'board')}"),
        ("stg_postings", f"delete from {{t}} where {_share(20, 'board')}"),
    ],
    "were not read on": [
        ("stg_board_runs", "update {t} set fetched_at = fetched_at - interval 1 day "
                           f"where {_share(10, 'board')}"),
    ],
    "title_null": [("stg_postings", f"update {{t}} set title = '' where {_share(2)}")],
    "job_url_null": [("stg_postings", f"update {{t}} set job_url = null where {_share(2)}")],
    "company_null": [("fct_job_postings",
                      "update {t} set company_name = null where hash(posting_id) % 100 < 2")],
    "location_null": [("stg_postings", f"update {{t}} set location_raw = null where {_share(30)}")],
    "role_other": [
        ("int_postings_daily", f"update {{t}} set role_family = 'other' where {_share(60)}")],
    "country_unknown": [
        ("int_postings_daily", f"update {{t}} set country_code = null where {_share(50)}")],
    "tracked boards fell": [
        ("stg_board_runs", f"delete from {{t}} where {_share(20, 'board')}"),
        ("stg_postings", f"delete from {{t}} where {_share(20, 'board')}"),
    ],
    "postings listed changed": [("stg_postings", f"delete from {{t}} where {_share(50)}")],
    # one provider lists far less on every board, which moves the total by 28 % only
    "postings listed on": [
        ("stg_postings", f"delete from {{t}} where {_share(60)} and provider = 'ashby'"),
        ("stg_board_runs",
         f"update {{t}} set postings = postings * 2 // 5 where {_TODAY} and provider = 'ashby'"),
    ],
}  # fmt: skip


@dataclass
class Gate:
    name: str
    off: str  # how the run switches it off
    sql: list[tuple[str, str]]
    file: str = ""  # a change in the day's stored file instead

    def faults(self, off: bool) -> dict[str, str]:
        out = {"gate_sql": json.dumps(self.sql)}
        if self.file:
            out["gate_file"] = self.file
        return out | ({"gate_off": self.off} if off else {})


def _change(kind: str, args: dict[str, Any], view: bool, columns: set[str]) -> list[str]:
    """The statements that break a tenth of the rows, and the newest one, the way the test
    looks for: enough to be seen in the numbers if nothing holds the day."""
    newest = next((c for c in ("run_date", "last_seen", "last_listed", "rate_date", "week_start",
                               "valid_from", "gone_on") if c in columns), None)  # fmt: skip
    order = f"order by {newest} desc nulls last" if newest else ""
    col, where, value = args.get("column_name", ""), "true", ""
    if kind in ("unique", "unique_combination"):
        rows = f"where {col} is not null" if col else ""  # an empty value is no duplicate
        twice = f"(select * from {{r}} {rows} qualify row_number() over ({order}) % 10 = 1)"
        if not view:
            return ["insert into {t} " + twice.replace("{r}", "{t}")]
        return [
            "alter view {t} rename to {n}_real",
            "create view {t} as select * from {t}_real union all "
            + twice.replace("{r}", "{t}_real"),
        ]
    if kind == "not_null":
        where, value = f"{col} is not null", "null"
    elif kind in ("accepted_values", "relationships"):
        where, value = f"{col} is not null", "'storm'"
    elif kind == "column_between":
        where, value = f"{col} is not null", str(args["max_value"] + 1)
    elif kind == "expression_is_true":
        change, where = BROKEN[args["expression"]]
    else:
        raise KeyError(f"no day for a dbt test of the kind {kind}")
    if view:
        one = f"case when row_number() over ({order}) % 10 = 1 then {value} else {col} end as {col}"
        return ["alter view {t} rename to {n}_real",
                f"create view {{t}} as select * replace ({one}) from {{t}}_real"]  # fmt: skip
    if kind != "expression_is_true":
        change = f"{col} = {value}"
    return [f"update {{t}} set {change} where rowid in (select rowid from {{t}} where {where} "
            f"qualify row_number() over ({order}) % 10 = 1)"]  # fmt: skip


def gates(manifest: dict[str, Any], columns: dict[str, set[str]]) -> list[Gate]:
    """One per guard and per dbt test of the project; a test without a day is an error."""
    nodes = manifest["nodes"]
    table = {n["name"]: f"{n['schema']}.{n['alias']}" for n in nodes.values()
             if n["resource_type"] in ("model", "seed")}  # fmt: skip

    def full(model: str, sql: str) -> tuple[str, str]:
        return model, sql.replace("{t}", table[model]).replace("{n}", model)

    out = [Gate(f"guard: {k}", f"guard:{k}", [full(*x) for x in v]) for k, v in GUARDS.items()]
    for n in sorted(nodes.values(), key=lambda n: str(n["name"])):
        if n["resource_type"] != "test":
            continue
        kind, args = n["test_metadata"]["name"], n["test_metadata"]["kwargs"]
        if not n.get("attached_node"):  # a test of the stored files
            col = args["column_name"]
            one = f"case when row_number() over () % 10 = 1 then null else {col} end as {col}"
            out.append(Gate(f"dbt: {n['name']}", f"dbt:{n['name']}", [], one))
            continue
        model = nodes[n["attached_node"]]
        view = model["config"]["materialized"] == "view"
        sql = _change(kind, args, view, columns.get(model["name"], set()))
        out.append(Gate(f"dbt: {n['name']}", f"dbt:{n['name']}",
                        [full(model["name"], x) for x in sql]))  # fmt: skip
    return out


def columns_of(con: Any) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for t, c in con.execute("select table_name, column_name from information_schema.columns "
                            "where table_schema <> 'main'").fetchall():  # fmt: skip
        out.setdefault(t, set()).add(c)
    return out


def with_hook(code: Path, dest: Path) -> Path:
    """A copy of the code whose tables run the day's fault right after they are built."""
    skip = {".git", ".venv", "data", "site", "dbt/target", "dbt/logs", "checks/results"}
    shutil.copytree(code, dest, ignore=lambda d, names: [
        n for n in names if str((Path(d) / n).relative_to(code)) in skip])  # fmt: skip
    (dest / "dbt" / "macros" / "storm_fault.sql").write_text(HOOK)
    p = dest / "dbt" / "dbt_project.yml"
    text = p.read_text()
    for part in ("seeds:\n  jobs_warehouse:\n", "models:\n  jobs_warehouse:\n"):
        assert part in text
        text = text.replace(part, part + '    +post-hook: "{{ storm_fault() }}"\n')
    p.write_text(text)
    return dest


def one_day(base: Path, code: Path, folder: Path, gate: Gate, off: bool) -> dict[str, Any]:
    """The last day of the storm with the gate's fault, and what the judge says about it."""
    for p in folder.iterdir():
        if not p.name.startswith("warm.sock"):
            shutil.rmtree(p) if p.is_dir() else p.unlink()
    for p in base.iterdir():
        if p.name.startswith(("warm.sock", "work", "last.duckdb", "steps.log")):
            continue
        shutil.copytree(p, folder / p.name) if p.is_dir() else shutil.copy(p, folder / p.name)
    plan = Plan({LAST: [Trouble("gate", "alone")]}, trigger_from=0)
    s = Storm(code, folder, SHORT, plan, quiet=True, warm=True, gate=gate.faults(off))
    s.world = json_world(folder)
    s.run_no = 1000
    s.play(range(LAST, LAST + 1))
    line = json.loads((folder / "log.jsonl").read_text().splitlines()[-1])
    status = line["outputs"].get("pipeline", {}).get("status", "failed")
    runs = s.git("show", "main:public/runs.jsonl").splitlines()
    entry = json.loads(runs[-1])
    out = {
        "status": status,
        "reasons": entry.get("hold_reasons") or [],
        "error": entry.get("error"),
    }
    if status == "published":
        j = Judge(folder)
        j.judge()
        out["wrong"] = [
            f"{w.file} {w.name}: {w.shown} for {w.true}" for w in j.wrong if w.day == LAST
        ]
    return out


def json_world(folder: Path) -> Any:
    import pickle

    with (folder / "world.pkl").open("rb") as fh:
        return pickle.load(fh)  # written by the storm itself


def play(code: Path, out: Path, parallel: int = 3, only: str = "") -> list[dict[str, Any]]:
    import duckdb

    shutil.rmtree(out, ignore_errors=True)
    out.mkdir(parents=True)
    out = out.resolve()
    copy = with_hook(code.resolve(), out / "code")
    base = out / "base"
    base.mkdir()
    with warm_process(base, copy) as ready:
        s = Storm(copy, base, SHORT, short_plan(), quiet=True, warm=True)
        s.setup()
        ready()
        s.play(range(LAST))
    con = duckdb.connect(str(base / "last.duckdb"), read_only=True)
    columns = columns_of(con)
    con.close()
    todo: queue.Queue[Gate] = queue.Queue()
    for g in gates(json.loads((base / "manifest.json").read_text()), columns):
        if any(x in g.name for x in only.split(",")):
            todo.put(g)
    done: list[dict[str, Any]] = []

    def worker(n: int) -> None:
        folder = out / f"w{n}"
        folder.mkdir()
        with warm_process(folder, copy) as ready:
            ready()
            while True:
                try:
                    g = todo.get_nowait()
                except queue.Empty:
                    return
                try:
                    got = {"gate": g.name, "on": one_day(base, copy, folder, g, off=False),
                           "off": one_day(base, copy, folder, g, off=True)}  # fmt: skip
                    got["verdict"] = verdict(g, got["on"], got["off"])
                except Exception as exc:  # no gate may drop out of the table without a word
                    got = {"gate": g.name, "verdict": f"NOT HELD: its day broke off: {exc!r}"}
                done.append(got)
                print(f"{got['verdict']:60.60s} {g.name}", flush=True)
                (out / "gates.json").write_text(json.dumps(done, indent=1, default=str))

    threads = [threading.Thread(target=worker, args=(n,)) for n in range(parallel)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return done


def verdict(g: Gate, on: dict[str, Any], off: dict[str, Any]) -> str:
    mark = g.off.split(":", 1)[1]
    if on["status"] == "published":
        return "NOT HELD: the gate does not see its own day"
    if not any(mark in r for r in on["reasons"]):
        return f"held by another gate first: {on['reasons'][:1] or on['error']}"
    if off["status"] != "published":
        return f"also held by: {(off['reasons'] or [off['error']])[0]}"
    return f"alone; without it {len(off['wrong'])} wrong numbers go out"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--code", type=Path, default=ROOT)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--parallel", type=int, default=3)
    p.add_argument("--only", default="", help="only gates with one of these texts, by comma")
    a = p.parse_args()
    got = play(a.code, a.out, a.parallel, a.only)
    return int(any(g["verdict"].startswith("NOT HELD") for g in got))


if __name__ == "__main__":
    sys.exit(main())
