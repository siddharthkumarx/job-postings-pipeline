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


def _patch(mod: types.ModuleType) -> None:
    if getattr(mod, "datetime", None) is datetime:
        mod.datetime = clock.StormDatetime  # type: ignore[attr-defined]
    if getattr(mod, "time", None) is time:
        mod.time = clock.StormTime()  # type: ignore[attr-defined]
    if mod.__name__ == "jobpipe.warehouse":
        real = mod.run_dbt

        def run_dbt(args: list[str], **kw: Any) -> Any:
            building = bool(args) and args[0] == "build"
            if os.environ.get("STORM_WARM") and args[0] == "docs":  # shows no number of ours
                (mod.DBT_DIR / "target" / "static_index.html").write_text("dbt docs")
                return mod.DbtResult(True, [], {})
            if building and FAULTS.get("dies") == "before_dbt":
                die("before_dbt")
            out = real(args, **kw)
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
