"""Commit a run's public files and push them, whoever else pushes at the same time.

``python -m jobpipe.deliver <status>`` is the "Commit public outputs" step of daily.yml. When
the branch moved, the commit is put on top of it. When someone changed the same lines, the
run's own files win (they are generated, and rendered again from the new templates), and the
run log keeps the lines of both sides: a finished day is never thrown away over a conflict.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from jobpipe import publish, readme

RUN_LOG = "public/runs.jsonl"
TRIES = 6


def _git(*args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    done = subprocess.run(["git", *args], capture_output=True, text=True, check=False)
    if check and done.returncode:
        raise RuntimeError(f"git {' '.join(args)}: {done.stderr.strip()[-300:]}")
    return done


def merge_logs(theirs: str, ours: str) -> str:
    """Every line of both run logs once: the branch's lines first, then the ones only this
    run has. The log is append-only (D-015), so no line of either side may go."""
    lines = dict.fromkeys(x for x in [*theirs.splitlines(), *ours.splitlines()] if x.strip())
    return "".join(f"{x}\n" for x in lines)


def _onto(branch: str, mine: str, message: str) -> None:
    """Put the commit ``mine`` on top of ``origin/<branch>``."""
    if _git("rebase", f"origin/{branch}", check=False).returncode == 0:
        return
    _git("rebase", "--abort", check=False)
    print("the same lines were changed on the branch: this run's files are written again")
    _git("reset", "--hard", f"origin/{branch}")
    theirs = Path(RUN_LOG).read_text(encoding="utf-8") if Path(RUN_LOG).exists() else ""
    changed = _git("diff", "--name-status", "--no-renames", f"{mine}~1", mine).stdout
    for line in changed.splitlines():
        kind, name = line.split("\t", 1)
        if kind == "D":
            Path(name).unlink(missing_ok=True)
        else:
            _git("checkout", mine, "--", name)
    log = Path(RUN_LOG)
    if log.exists():
        log.write_text(merge_logs(theirs, log.read_text(encoding="utf-8")), encoding="utf-8")
        publish.write_status(log.parent)
    readme.main()
    _git("add", *[p for p in publish.OUTPUTS if Path(p).exists()])
    _git("commit", "--allow-empty", "-m", message)


def deliver(status: str, branch: str, pause: float = 2.0) -> int:
    _git("add", *publish.OUTPUTS)
    if _git("diff", "--cached", "--quiet", check=False).returncode == 0:
        print("nothing to commit")
        return 0
    day = json.loads(Path("public/status.json").read_text()).get("last_run", "?")
    message = f"data: run {day} ({status})"
    _git("commit", "-m", message)
    for n in range(TRIES):
        try:
            _git("fetch", "origin", branch)
            _onto(branch, _git("rev-parse", "HEAD").stdout.strip(), message)
            _git("push", "origin", f"HEAD:{branch}")
        except RuntimeError as exc:
            print(exc)
            time.sleep(pause * 2**n)
        else:
            print(f"pushed: {message}")
            return 0
    print(f"::error::the public files of {day} could not be pushed")
    return 1


if __name__ == "__main__":
    sys.exit(deliver(sys.argv[1] if len(sys.argv) > 1 else "", os.environ["GITHUB_REF_NAME"]))
