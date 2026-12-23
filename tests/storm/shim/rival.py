"""Somebody else pushes to main in the seconds before the run's own push: a harmless file, or
a new wording of the very README lines the run has just rewritten."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

STORM = Path(os.environ["STORM_DIR"])
tmp = STORM / "rival"
shutil.rmtree(tmp, ignore_errors=True)


def git(*a: str, cwd: Path = STORM) -> None:
    subprocess.run(["/usr/bin/git", *a], cwd=cwd, check=True, capture_output=True)


git("clone", "-q", str(STORM / "remote.git"), str(tmp))
if sys.argv[1] == "conflict":
    for name in ("README.md", "templates/README.md.j2"):
        p = tmp / name
        text = p.read_text()
        word = "Latest run" if "Latest run, " in text else "Newest run"
        p.write_text(
            text.replace(f"{word}, ", "Newest run, " if word == "Latest run" else "Latest run, ", 1)
        )
else:
    p = tmp / "docs" / "notes.md"
    p.write_text((p.read_text() if p.exists() else "") + "One more line.\n")
git("add", "-A", cwd=tmp)
git("commit", "-q", "-m", "docs: a change by the owner", cwd=tmp)
git("push", "-q", "origin", "HEAD:main", cwd=tmp)
shutil.rmtree(tmp)
