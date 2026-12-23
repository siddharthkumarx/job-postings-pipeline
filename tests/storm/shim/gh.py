"""`gh` as the workflows use it: labels, issues, dispatches and run counts, kept in a file."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import clock

DB = Path(os.environ["STORM_DIR"]) / "github.json"
db: dict[str, Any] = json.loads(DB.read_text())
argv = sys.argv[1:]


def opt(name: str, default: str = "") -> str:
    return argv[argv.index(name) + 1] if name in argv else default


def body() -> str:
    return Path(opt("--body-file")).read_text() if "--body-file" in argv else opt("--body")


def out(value: Any) -> None:
    text = json.dumps(value)
    if "--jq" in argv:
        text = subprocess.run(["jq", "-r", f"{opt('--jq')} // empty"], input=text, text=True,
                              capture_output=True, check=True).stdout  # fmt: skip
        sys.stdout.write(text)
    else:
        print(text)


def issue(number: str) -> dict[str, Any]:
    return next(i for i in db["issues"] if i["number"] == int(number))


at = clock.now().isoformat(timespec="seconds")
match argv[:2]:
    case ["label", "create"]:
        if argv[2] in db["labels"]:
            sys.exit(1)
        db["labels"].append(argv[2])
    case ["issue", "list"]:
        state, label = opt("--state", "open"), opt("--label")
        out([{"number": i["number"], "title": i["title"]} for i in reversed(db["issues"])
             if (state == "all" or i["state"] == state) and (not label or label in i["labels"])])  # fmt: skip
        sys.exit(0)
    case ["issue", "create"]:
        if opt("--label") not in db["labels"]:
            sys.exit("could not add label: not found")
        db["issues"].append({
            "number": len(db["issues"]) + 1, "title": opt("--title"), "labels": [opt("--label")],
            "state": "open", "body": body(), "log": [[at, "opened", body()]],
        })  # fmt: skip
    case ["issue", "comment"]:
        issue(argv[2])["log"].append([at, "comment", body()])
    case ["issue", "view"]:
        out({"body": issue(argv[2])["body"]})
        sys.exit(0)
    case ["issue", "edit"]:  # GitHub sends no mail for an edit
        issue(argv[2])["body"] = body()
    case ["issue", "close"]:
        i = issue(argv[2])
        i["state"] = "closed"
        i["log"].append([at, "closed", opt("--comment")])
    case ["workflow", "run"]:
        inputs = dict(argv[k + 1].split("=", 1) for k, a in enumerate(argv) if a == "-f")
        db["dispatches"].append({"at": at, "workflow": argv[2], "inputs": inputs})
    case ["api", path] if "/actions/workflows/" in path:
        status = path.rsplit("status=", 1)[-1]
        out({"total_count": sum(r == status for r in db["running"])})
        sys.exit(0)
    case _:
        sys.exit(f"gh: not in the storm: {argv}")
DB.write_text(json.dumps(db, indent=1))
