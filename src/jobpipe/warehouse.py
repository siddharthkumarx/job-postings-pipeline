"""Run dbt programmatically against a data directory and DuckDB file."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from jobpipe.csvio import removed_boards

DBT_DIR = Path(__file__).resolve().parents[2] / "dbt"


@dataclass(frozen=True, slots=True)
class DbtResult:
    success: bool
    failures: list[str]
    counts: dict[str, int]


def release_duckdb() -> None:
    """Close the DuckDB database dbt-duckdb keeps open after an invocation.

    dbt-duckdb holds one database instance per process (``DuckDBConnectionManager._ENV``)
    after ``dbtRunner.invoke`` returns. On Windows that instance locks the file, so the
    warehouse snapshot could not be read for upload. Closing it also writes the WAL into the
    file; the next invocation opens a fresh instance.
    """
    from dbt.adapters.duckdb.connections import DuckDBConnectionManager

    with DuckDBConnectionManager._LOCK:
        env: Any = DuckDBConnectionManager._ENV
        DuckDBConnectionManager._ENV = None
        if env is not None:
            env.close()


def run_dbt(
    args: list[str],
    *,
    data_dir: Path,
    duckdb_path: Path,
    seeds_dir: Path = Path("seeds"),
    vars_: dict[str, Any] | None = None,
) -> DbtResult:
    from dbt.cli.main import dbtRunner

    os.environ["JOBPIPE_DATA"] = str(data_dir.resolve())
    os.environ["JOBPIPE_DUCKDB"] = str(duckdb_path.resolve())
    os.environ["JOBPIPE_SEEDS"] = str(seeds_dir.resolve())
    duckdb_path.parent.mkdir(parents=True, exist_ok=True)
    cli = [*args, "--project-dir", str(DBT_DIR), "--profiles-dir", str(DBT_DIR)]
    if removed := removed_boards(seeds_dir):
        vars_ = {**(vars_ or {}), "removed": removed}
    if vars_:
        cli += ["--vars", json.dumps(vars_)]
    try:
        res = dbtRunner().invoke(cli)
    finally:
        release_duckdb()
    failures: list[str] = []
    counts: dict[str, int] = {}
    results = getattr(res.result, "results", None) or []
    for r in results:
        status = str(getattr(r, "status", "")).lower()
        counts[status] = counts.get(status, 0) + 1
        if status in ("error", "fail", "runtime error"):
            node = getattr(r, "node", None)
            name = getattr(node, "unique_id", "?") if node is not None else "?"
            msg = str(getattr(r, "message", "") or "")
            if len(msg) > 700:  # keep the head and the end of a traceback, where the cause is
                msg = msg[:200] + " … " + msg[-500:]
            failures.append(f"{name}: {status} {msg}")
    if res.exception is not None:
        failures.append(f"dbt exception: {res.exception}"[:400])
    return DbtResult(bool(res.success) and not failures, failures, counts)
