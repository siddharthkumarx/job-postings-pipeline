"""`uv run jobpipe ...` inside the storm: the real command line with the storm's clock, the
storm's servers instead of the network, and, when the day asks for it, a sudden end."""

from __future__ import annotations

import asyncio
import importlib.abc
import importlib.machinery
import importlib.util
import json
import os
import pickle
import re
import shutil
import socket
import sys
import time
import types
from datetime import datetime
from pathlib import Path
from typing import Any

import clock
import httpx

STORM = Path(os.environ["STORM_DIR"])
FAULTS: dict[str, str] = json.loads(os.environ.get("STORM_FAULTS", "{}"))
sys.path.insert(0, os.environ["STORM_ROOT"])

from tests.storm import servers  # noqa: E402

with (STORM / "world.pkl").open("rb") as fh:
    WORLD = pickle.load(fh)  # written by the storm itself

web = servers.Web(WORLD, clock.now, FAULTS)


def note(**kw: Any) -> None:
    with (STORM / "served.jsonl").open("a") as fh:
        fh.write(json.dumps({"at": clock.now().isoformat(), "run": os.environ.get("GITHUB_RUN_ID"),
                             **kw}) + "\n")  # fmt: skip


def die(where: str) -> None:
    """The process is gone in the middle of its work, as after a kill or a lost runner."""
    note(event="died", where=where, boards=web.served, fx=web.fx)
    clock.write_back()
    sys.stdout.flush()
    os._exit(137)


def after_upload(name: str) -> None:
    if FAULTS.get("dies") == "mid_publish" and name.startswith("job_postings_"):
        die("mid_publish")


storage = servers.Storage(
    servers.Releases(STORM / "releases"),
    clock.now,
    limit=int(FAULTS.get("limit", 2 * 1024**3)),
    break_upload=FAULTS.get("break_upload", ""),
    after_upload=after_upload,
)


# No request can leave: httpx gets the storm's transports, and sockets do not connect.
def _no_network(*a: Any, **k: Any) -> Any:
    raise OSError("the storm has no network")


httpx._client.AsyncHTTPTransport = lambda *a, **k: web  # type: ignore[attr-defined,misc,assignment]
httpx._client.HTTPTransport = lambda *a, **k: storage  # type: ignore[attr-defined,misc,assignment]
socket.create_connection = _no_network
socket.getaddrinfo = _no_network
asyncio.set_event_loop_policy(clock.StormPolicy())


def _keep_the_parsed_project() -> None:
    """dbt parses the whole project again when only the dates of the window changed. The short
    storm keeps the parsed one between its runs: the dates are used later, in the build."""
    from dbt.parser import manifest

    real = manifest.ManifestLoader.build_manifest_state_check

    def same(self: Any) -> Any:
        check = real(self)
        check.vars_hash = check.profile_hash
        return check

    manifest.ManifestLoader.build_manifest_state_check = same  # type: ignore[method-assign]

    # Nobody reads dbt's log here, and making its events takes as long as many tests.
    from dbt_common.events import event_manager

    event_manager.EventManager.fire_event = lambda *a, **k: None  # type: ignore[method-assign]


def _gate_day(args: list[str], data_dir: Path, duckdb_path: Path, **_: Any) -> list[str]:
    """The fault of one gate's day (tests/storm/gates.py): changes that a hook makes right
    after a table is built, or a change in the day's stored file; and the gate switched off."""
    import duckdb

    duckdb_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(duckdb_path))
    con.execute("create or replace table main.storm_fault (n integer, model text, sql text)")
    for n, (model, sql) in enumerate(json.loads(FAULTS.get("gate_sql", "[]"))):
        con.execute("insert into main.storm_fault values (?, ?, ?)", [n, model, sql])
    if change := FAULTS.get("gate_file"):
        f = max((data_dir / "bronze" / "postings").rglob("*.parquet"))
        con.execute(f"copy (select * replace ({change}) from '{f}') to '{f}.new' (format parquet)")
        os.replace(f"{f}.new", f)
    con.close()
    off = FAULTS.get("gate_off", "")
    return [*args, "--exclude", off.removeprefix("dbt:")] if off.startswith("dbt:") else args


def _patch(mod: types.ModuleType) -> None:
    if mod.__name__ == "jobpipe.guards" and FAULTS.get("gate_off", "").startswith("guard:"):
        pattern, judge = FAULTS["gate_off"].removeprefix("guard:"), mod.evaluate
        mod.evaluate = lambda *a: [  # type: ignore[attr-defined]
            r for r in judge(*a) if not re.search(pattern, r)
        ]
    if getattr(mod, "datetime", None) is datetime:
        mod.datetime = clock.StormDatetime  # type: ignore[attr-defined]
    if getattr(mod, "time", None) is time:
        mod.time = clock.StormTime()  # type: ignore[attr-defined]
    if mod.__name__ == "jobpipe.visuals.base" and os.environ.get("STORM_WARM"):
        mod.subset_woff2 = lambda *a: ""  # type: ignore[attr-defined]  # fonts show no number
    if mod.__name__ == "jobpipe.warehouse":
        real = mod.run_dbt
        warm = os.environ.get("STORM_WARM", "")
        if warm:
            _keep_the_parsed_project()

        def run_dbt(args: list[str], **kw: Any) -> Any:
            building = bool(args) and args[0] == "build"
            if warm and args[0] == "docs":  # shows no number of ours
                (mod.DBT_DIR / "target" / "static_index.html").write_text("dbt docs")
                return mod.DbtResult(True, [], {})
            if building and (mod.DBT_DIR / "macros" / "storm_fault.sql").exists():
                args = _gate_day(args, **kw)
            if building and FAULTS.get("dies") == "before_dbt":
                die("before_dbt")
            if warm:  # everything is built and tested; only its log is not written
                args = [*args, "--threads", "1", "--log-level", "none"]
                kept, manifest = STORM / "manifest.json", mod.DBT_DIR / "target" / "manifest.json"
                if kept.exists():  # the project's plan is the same every day
                    manifest.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy(kept, manifest)
                    args.append("--no-write-json")
            out = real(args, **kw)
            if warm and building and manifest.exists() and not kept.exists():
                shutil.copy(manifest, kept)
            if building and FAULTS.get("dies") == "after_dbt":
                die("after_dbt")
            return out

        mod.run_dbt = run_dbt  # type: ignore[attr-defined]


class _Hook(importlib.abc.MetaPathFinder):
    def find_spec(self, name: str, path: Any, target: Any = None) -> Any:
        if not name.startswith("jobpipe"):
            return None
        spec = importlib.machinery.PathFinder.find_spec(name, path)
        if spec is None or spec.loader is None:
            return spec
        loader, run = spec.loader, spec.loader.exec_module

        def exec_module(mod: types.ModuleType) -> None:
            run(mod)
            _patch(mod)

        loader.exec_module = exec_module  # type: ignore[method-assign]
        return spec


sys.meta_path.insert(0, _Hook())

from jobpipe.cli import main  # noqa: E402

code = 1
try:
    code = main(sys.argv[1:])
finally:
    if web.served or web.fx:
        note(event="read", boards=web.served, fx=web.fx, day=WORLD.day(clock.now().date()))
    clock.write_back()
sys.stdout.flush()
os._exit(code)  # nothing of the storm outlives the command
