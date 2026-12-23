"""GitHub, played offline: runs the steps of daily.yml and watchdog.yml as they stand in the
repository, one start after the other, on the storm's clock.

Every run gets a fresh clone of a local repository (the "remote"), its own shell for each
step, and commands on PATH that stand in for the network (`gh`, `uv`, `git push` against a
rival). The pipeline inside is the real one, started by the real step.

    python -m tests.storm.machine --code <repository> --out <folder> [--days 60] [--side late]
"""

from __future__ import annotations

import argparse
import json
import os
import pickle
import random
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import yaml

from tests.storm import servers
from tests.storm.plan import NEVER, Plan, main_plan, short_plan, side_plans
from tests.storm.world import KINDS, Config, World

ROOT = Path(__file__).resolve().parents[2]
SHIM = Path(__file__).parent / "shim"
REPO = "owner/storm"
SECOND = timedelta(seconds=1)
SNAPSHOT = "history.tar"
SHORT = Config(
    start=date(2026, 12, 27), days=10, boards=60, pairs=False,
    singles=tuple((k, 1 if k in ("deleted", "moved") else 1 + n % 5)
                  for n, k in enumerate(KINDS) if k != "reopened_30"),
)  # fmt: skip

SHIMS = {
    "uv": """#!/bin/bash
[ "$1" = sync ] && exit 0
shift
while [[ "$1" == --* ]]; do if [ "$1" = --with ]; then shift; fi; shift; done
cmd="$1"; shift
case "$cmd" in
  jobpipe) [ -n "$STORM_WARM" ] && exec "$STORM_PY" -S -E "$STORM_SHIM/warm.py" call "$STORM_WARM" "$@"
           PYTHONPATH="$PWD/src" exec "$STORM_PY" "$STORM_SHIM/entry.py" "$@" ;;
  playwright) exit 0 ;;
  python)
    if [ "$1" = scripts/screenshots.py ]; then
      mkdir -p data/screens && cp assets/dashboard.png data/screens/dashboard-top.png; exit 0
    fi
    [ -n "$STORM_WARM" ] && [ "$2" = jobpipe.deliver ] &&
      exec "$STORM_PY" -S -E "$STORM_SHIM/warm.py" call "$STORM_WARM" "$@"
    PYTHONPATH="$PWD/src" exec python3 "$@" ;;
esac
exit 127
""",
    "python3": """#!/bin/bash
PYTHONPATH="$STORM_SHIM${PYTHONPATH:+:$PYTHONPATH}" exec "$STORM_PY" "$@"
""",
    "gh": """#!/bin/bash
PYTHONPATH="$STORM_SHIM" exec "$STORM_PY" "$STORM_SHIM/gh.py" "$@"
""",
    "sleep": """#!/bin/bash
exec "$STORM_PY" -c "import datetime as d,sys;p=sys.argv[1];t=d.datetime.fromisoformat(open(p).read().strip());open(p,'w').write((t+d.timedelta(seconds=float(sys.argv[2]))).isoformat())" "$STORM_CLOCK" "$1"
""",
    "date": """#!/bin/bash
exec /bin/date -d "$(cat "$STORM_CLOCK")" "$@"
""",
    # A rival's commit lands on the remote just before the first push of the run.
    "git": """#!/bin/bash
if [ "$1" = push ] && [ -n "$STORM_RIVAL" ] && [ ! -f "$STORM_DIR/rival.done" ]; then
  touch "$STORM_DIR/rival.done"
  "$STORM_PY" "$STORM_SHIM/rival.py" "$STORM_RIVAL"
fi
exec /usr/bin/git "$@"
""",
}


# ---- the expressions the workflows use ---------------------------------------------------


def expression(text: str, ctx: dict[str, Any], failed: bool) -> Any:
    """Evaluate one ${{ }} expression: ==, !=, &&, ||, !, always(), cancelled(), format()."""

    def look(path: str) -> Any:
        cur: Any = ctx
        for part in path.split("."):
            cur = cur.get(part, "") if isinstance(cur, dict) else ""
        return cur

    strings: list[str] = []

    def keep(m: re.Match[str]) -> str:
        strings.append(m.group(1))
        return f"_s[{len(strings) - 1}]"

    code = re.sub(r"'((?:[^']|'')*)'", keep, text)
    code = re.sub(r"\b(?!_s\b)([a-z_]\w*(?:\.[\w-]+)+)", lambda m: f"_look({m.group(1)!r})", code)
    code = code.replace("&&", " and ").replace("||", " or ")
    code = re.sub(r"!(?!=)", " not ", code)
    env = {
        "_s": strings, "_look": look, "always": lambda: True, "cancelled": lambda: False,
        "success": lambda: not failed, "failure": lambda: failed, "true": True, "false": False,
        "format": lambda f, *a: re.sub(r"\{(\d+)\}", lambda m: str(a[int(m.group(1))]), f),
    }  # fmt: skip
    return eval(code.strip(), {"__builtins__": {}}, env)  # the repository's own file


def fill(text: str, ctx: dict[str, Any], failed: bool = False) -> str:
    def one(m: re.Match[str]) -> str:
        v = expression(m.group(1), ctx, failed)
        return (
            {True: "true", False: "false", None: ""}.get(v, str(v)) if not isinstance(v, str) else v
        )

    return re.sub(r"\$\{\{(.*?)\}\}", one, str(text), flags=re.S)


def condition(text: str | None, ctx: dict[str, Any], failed: bool) -> bool:
    if text is None:
        return not failed
    inner = re.sub(r"^\s*\$\{\{(.*)\}\}\s*$", r"\1", str(text), flags=re.S)
    value = bool(expression(inner, ctx, failed))
    if not re.search(r"\b(always|cancelled|failure|success)\(\)", inner):
        value = value and not failed
    return value


@dataclass
class Start:
    """One start of a workflow."""

    at: datetime
    workflow: str
    event: str
    inputs: dict[str, str] = field(default_factory=dict)
    note: str = ""


@dataclass
class Storm:
    code: Path  # the repository whose src/, dbt/ and workflows run
    out: Path
    cfg: Config
    plan: Plan
    log: list[dict[str, Any]] = field(default_factory=list)
    quiet: bool = False
    limit_share: float = 0.5
    half_files: bool = True  # False: no half-uploaded daily file (it stops the old code for good)
    gate: dict[str, str] = field(default_factory=dict)  # a fault for one gate (gates.py)
    warm: bool = (
        False  # dbt stays loaded between the runs (shim/warm.py), and its docs are left out
    )

    def __post_init__(self) -> None:
        self.run_no = 0
        self.clock = self.out / "clock"
        self.remote = self.out / "remote.git"
        self.gh_db = self.out / "github.json"
        self.releases = servers.Releases(self.out / "releases")
        self.biggest = 0

    # ---- setting up ---------------------------------------------------------------------

    def git(self, *args: str, cwd: Path | None = None) -> str:
        return subprocess.run(["/usr/bin/git", *args], cwd=cwd or self.remote, check=True,
                              capture_output=True, text=True, env=self.env()).stdout  # fmt: skip

    def env(self) -> dict[str, str]:
        keep = {k: v for k, v in os.environ.items()
                if k in ("HOME", "LANG", "TMPDIR", "SSL_CERT_FILE")}  # fmt: skip
        return {
            **keep,
            "PATH": f"{self.out / 'bin'}:/usr/local/bin:/usr/bin:/bin",
            "GIT_CONFIG_GLOBAL": str(self.out / "gitconfig"),
            "GIT_CONFIG_NOSYSTEM": "1",
            "STORM_PY": sys.executable,
            "STORM_SHIM": str(SHIM),
            "STORM_ROOT": str(ROOT),
            "STORM_DIR": str(self.out),
            "STORM_CLOCK": str(self.clock),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONUTF8": "1",
            "LC_ALL": "C.UTF-8",
            "DBT_SEND_ANONYMOUS_USAGE_STATS": "false",
            "DO_NOT_TRACK": "1",
            **(self.warm_env() if self.warm else {}),
        }

    def warm_env(self) -> dict[str, str]:
        parsed = self.out / "partial_parse.msgpack"
        return {
            "STORM_WARM": str(self.out / "warm.sock"),
            "DBT_LOG_LEVEL_FILE": "none",
            "PYTHONDONTWRITEBYTECODE": "",  # compiled once, not in every fresh checkout
            "PYTHONPYCACHEPREFIX": str(self.out / "pyc"),
            **({"DBT_PARTIAL_PARSE_FILE_PATH": str(parsed)} if parsed.exists() else {}),
        }

    def setup(self) -> None:
        cfg = self.cfg
        self.world = World(cfg)
        self._meet_everything()
        (self.out / "bin").mkdir(parents=True)
        for name, text in SHIMS.items():
            p = self.out / "bin" / name
            p.write_text(text)
            p.chmod(0o755)
        (self.out / "gitconfig").write_text(
            "[user]\n\tname = Owner\n\temail = owner@storm.invalid\n[init]\n\tdefaultBranch = main\n"
            "[advice]\n\tdetachedHead = false\n[safe]\n\tdirectory = *\n"
        )
        self.set_clock(self.when(0, 0, 30))
        with (self.out / "world.pkl").open("wb") as fh:
            pickle.dump(self.world, fh)
        self.world.write_truth(self.out / "truth.json")
        self.gh_db.write_text(
            json.dumps({"labels": [], "issues": [], "dispatches": [], "running": []})
        )
        seedrepo = self.out / "seed"
        skip = {".git", ".venv", "data", "site", "tests", "node_modules", "warehouse",
                "dbt/target", "dbt/logs", "checks/results"}  # fmt: skip
        shutil.copytree(self.code, seedrepo, ignore=lambda d, names: [
            n for n in names if n.startswith("__pycache__") or n.endswith("_cache")
            or str((Path(d) / n).relative_to(self.code)) in skip])  # fmt: skip
        pub = seedrepo / "public"
        shutil.rmtree(pub)
        pub.mkdir()
        (seedrepo / "seeds" / "boards.csv").write_text(self.world.boards_csv(0))
        self.git("init", "-q", "--bare", "-b", "main", str(self.remote), cwd=self.out)
        self.git("init", "-q", "-b", "main", cwd=seedrepo)
        self.git("add", "-A", cwd=seedrepo)
        self.git("commit", "-q", "-m", "the code under test", cwd=seedrepo)
        self.git("push", "-q", str(self.remote), "main", cwd=seedrepo)
        shutil.rmtree(seedrepo)

    def _meet_everything(self) -> None:
        """Add a calm board's trouble where a board trouble has not yet met a machine trouble."""
        if not self.cfg.pairs:
            return
        rng = random.Random(self.cfg.seed + 1)
        for m in sorted({k for d in self.plan.days for k in self.plan.kinds(d)}):
            days = [d for d in self.plan.days if m in self.plan.kinds(d)]
            for b in KINDS:
                if not any(self.world.active(b, d) for d in days):
                    ok = [d for d in days if not (b == "reopened_30" and d > self.cfg.days - 33)]
                    self.world.add(b, rng.choice(ok or days))
        self.world.boards.sort(key=lambda b: (b.provider, b.token))
        self.world.index = {b.key: b for b in self.world.boards}

    # ---- time -----------------------------------------------------------------------------

    def when(self, day: int, hour: int, minute: int, second: int = 0) -> datetime:
        d = self.cfg.start + timedelta(days=day)
        return datetime(d.year, d.month, d.day, tzinfo=UTC) + timedelta(
            hours=hour, minutes=minute, seconds=second
        )

    def now(self) -> datetime:
        return datetime.fromisoformat(self.clock.read_text().strip()).astimezone(UTC)

    def set_clock(self, t: datetime) -> None:
        self.clock.write_text(t.isoformat())

    # ---- one run of a workflow ---------------------------------------------------------------

    def workflow(self, start: Start, faults: dict[str, str]) -> dict[str, Any]:
        self.run_no += 1
        run_id = str(9_000_000_000 + self.run_no)
        self.set_clock(max(self.now() + SECOND, start.at))
        began = self.now()
        head = self.git("rev-parse", "main").strip()
        wf = yaml.safe_load(self.git("show", f"main:.github/workflows/{start.workflow}"))
        ctx: dict[str, Any] = {
            "github": {
                "event_name": start.event, "repository": REPO, "ref_name": "main",
                "run_id": run_id, "server_url": "https://github.com", "token": "t",
                "event": {"repository": {"default_branch": "main"}}, "sha": head,
            },
            "inputs": start.inputs, "secrets": {"GITHUB_TOKEN": "t", "HF_TOKEN": ""},
            "vars": {"PAGES_ENABLED": "true"}, "needs": {}, "steps": {},
        }  # fmt: skip
        base = {
            **self.env(), "GITHUB_REPOSITORY": REPO, "GITHUB_RUN_ID": run_id, "GITHUB_SHA": head,
            "GITHUB_REF_NAME": "main", "GITHUB_EVENT_NAME": start.event, "CI": "true",
            "STORM_FAULTS": json.dumps(faults), "STORM_RIVAL": faults.get("rival", ""),
        }  # fmt: skip
        (self.out / "rival.done").unlink(missing_ok=True)
        jobs, results = {}, {}
        lost = False
        for name, job in wf["jobs"].items():
            needs = [job["needs"]] if isinstance(job.get("needs"), str) else job.get("needs") or []
            ctx["needs"] = {n: {"outputs": jobs.get(n, {}), "result": results[n]} for n in needs}
            bad = any(results[n] != "success" for n in needs)
            if not condition(job.get("if"), ctx, bad):
                results[name] = "skipped"
                continue
            results[name], jobs[name], gone = self.job(job, ctx, base, faults)
            lost = lost or gone
        wrong = [n for n, r in results.items() if r == "failure"]
        entry = {
            "run_id": run_id, "workflow": start.workflow, "event": start.event,
            "inputs": start.inputs, "note": start.note, "day": self.day_of(began),
            "began": began.isoformat(timespec="seconds"),
            "ended": self.now().isoformat(timespec="seconds"),
            "result": "failure" if wrong else "success", "jobs": results,
            "outputs": {k: v for k, v in jobs.items() if v}, "faults": faults, "runner_lost": lost,
        }  # fmt: skip
        self.write_log(entry)
        return entry

    def job(
        self, job: dict[str, Any], ctx: dict[str, Any], base: dict[str, str], faults: dict[str, str]
    ) -> tuple[str, dict[str, str], bool]:
        work = self.out / "work"
        shutil.rmtree(work, ignore_errors=True)
        work.mkdir()
        failed = False
        ctx["steps"] = {}
        jobenv = {k: fill(v, ctx) for k, v in (job.get("env") or {}).items()}
        for step in job["steps"]:
            if not condition(step.get("if"), ctx, failed):
                if step.get("id"):
                    ctx["steps"][step["id"]] = {"outputs": {}, "outcome": "skipped"}
                continue
            label = step.get("name") or step.get("uses", "?").split("@")[0]
            if "uses" in step:
                self.action(step, ctx, work)
                continue
            out = self.out / "gh_output"
            out.write_text("")
            env = {**base, **jobenv, **{k: fill(v, ctx) for k, v in (step.get("env") or {}).items()},
                   "GITHUB_OUTPUT": str(out), "GITHUB_STEP_SUMMARY": str(self.out / "summary.md")}  # fmt: skip
            script = self.out / "step.sh"
            script.write_text(fill(step["run"], ctx))
            shell = ["bash", "-e"] if step.get("shell") != "bash" else ["bash", "-eo", "pipefail"]
            died = self.out / "served.jsonl"
            before = died.stat().st_size if died.exists() else 0
            p = subprocess.run([*shell, str(script)], cwd=work, env=env, text=True,
                               capture_output=True)  # fmt: skip
            with (self.out / "steps.log").open("a") as fh:
                fh.write(f"\n##### run {self.run_no} · {label} · exit {p.returncode}\n")
                fh.write((p.stdout + p.stderr)[-6000:])
            values = dict(x.split("=", 1) for x in out.read_text().splitlines() if "=" in x)
            if step.get("id"):
                outcome = "failure" if p.returncode else "success"
                ctx["steps"][step["id"]] = {"outputs": values, "outcome": outcome}
            if p.returncode:
                failed = True
            if faults.get("lose_runner") and died.exists() and died.stat().st_size > before:
                last = json.loads(died.read_text().splitlines()[-1])
                if last["event"] == "died":  # nothing after this step runs, not even always()
                    return "failure", {}, True
        outputs = {k: fill(v, ctx) for k, v in (job.get("outputs") or {}).items()}
        parsed = work / "dbt" / "target" / "partial_parse.msgpack"
        if self.warm and parsed.exists():
            os.replace(parsed, self.out / parsed.name)
        built = work / "data" / "warehouse.duckdb"
        if not failed and built.exists():  # the judge reads the history of 500 postings from it
            os.replace(built, self.out / "last.duckdb")
        return ("failure" if failed else "success"), outputs, False

    def action(self, step: dict[str, Any], ctx: dict[str, Any], work: Path) -> None:
        name = step["uses"].split("@")[0]
        if name == "actions/checkout":
            self.git("clone", "-q", str(self.remote), str(work), cwd=self.out)
            if self.warm:
                for f in (work / "src").rglob("*.py"):
                    os.utime(f, (1, 1))
        elif name == "actions/upload-pages-artifact":
            shutil.rmtree(self.out / "pages-artifact", ignore_errors=True)
            shutil.copytree(work / fill(step["with"]["path"], ctx), self.out / "pages-artifact")
        elif name == "actions/deploy-pages":
            shutil.rmtree(self.out / "pages", ignore_errors=True)
            shutil.copytree(self.out / "pages-artifact", self.out / "pages")
        elif name not in ("astral-sh/setup-uv", "actions/upload-artifact", "actions/cache"):
            raise RuntimeError(f"action not in the storm: {name}")

    # ---- the public state after a run -------------------------------------------------------------

    def write_log(self, entry: dict[str, Any]) -> None:
        self.log.append(entry)
        with (self.out / "log.jsonl").open("a") as fh:
            fh.write(json.dumps(entry) + "\n")

    def day_of(self, t: datetime) -> int:
        return (t.date() - self.cfg.start).days

    def snapshot(self, day: int, why: str) -> None:
        """Everything a visitor can see right now, kept for the judge."""
        n = len(list((self.out / "public").glob("*"))) if (self.out / "public").exists() else 0
        dest = self.out / "public" / f"{n:03d}"
        dest.mkdir(parents=True)
        tar = subprocess.run(["/usr/bin/git", "archive", "main", "public", "README.md",
                              "docs/dataset-card.md"], cwd=self.remote, check=True,
                             capture_output=True, env=self.env()).stdout  # fmt: skip
        subprocess.run(["tar", "-x", "-C", str(dest)], input=tar, check=True)
        page = self.out / "pages" / "index.html"
        if page.exists():
            shutil.copy(page, dest / "index.html")
        for name, (tag, aid) in self.releases.names().items():
            if tag.startswith("dataset-"):
                os.link(self.releases.blob(aid), dest / name)
        info = {
            "day": day, "at": self.now().isoformat(timespec="seconds"), "why": why,
            "runs": self.run_no, "issues": json.loads(self.gh_db.read_text())["issues"],
        }  # fmt: skip
        (dest / "snapshot.json").write_text(json.dumps(info))

    # ---- what happens on a day ----------------------------------------------------------------------

    def starts(self, day: int) -> list[Start]:
        """The starts GitHub and the owner's trigger make for ``day``'s slot."""
        rng = random.Random(self.cfg.seed * 1000 + day)
        troubles = {t.kind: t for t in self.plan.on(day)}
        alone = any(t.how.endswith("alone") for t in self.plan.on(day))
        trigger = day >= self.plan.trigger_from
        delay = timedelta(minutes=rng.randint(70, 150))
        slot = self.when(day, 7, 41)
        gh = Start(slot + (delay if not trigger else timedelta(hours=rng.randint(3, 9))), "daily.yml",
                   "schedule", note="GitHub's schedule")  # fmt: skip
        own = Start(slot + timedelta(seconds=rng.randint(1, 40)), "daily.yml", "workflow_dispatch",
                    {"slot": "auto", "mode": "run"}, "the owner's trigger")  # fmt: skip
        dogs = [
            Start(self.when(day, h, 11) + timedelta(minutes=rng.randint(1, 25)), "watchdog.yml",
                  "schedule", note="watchdog")
            for h in (10, 15)
        ]  # fmt: skip
        if "not_at_all" in troubles:
            return []
        if "late_next_day" in troubles:
            gh.at = self.when(day + 1, 0, rng.randint(20, 55))
            for n, dog in enumerate(dogs):
                dog.at = self.when(day + 1, 1 + 2 * n, rng.randint(5, 55))
            return [gh, *dogs]
        if "late" in troubles:
            if troubles["late"].how == "evening":
                gh.at = self.when(day, 22, rng.randint(5, 50))
                dogs = [replace(d, at=self.when(day, 23, 20 + 9 * n)) for n, d in enumerate(dogs)]
            else:
                gh.at = self.when(day, 17, rng.randint(5, 50))
            return sorted([gh, *dogs], key=lambda s: s.at)
        if "twice" in troubles:
            hand = Start(self.when(day, 13, 30), "daily.yml", "workflow_dispatch", {"mode": "run"},
                         "by hand")  # fmt: skip
            both = [own] if trigger else []
            return sorted([*both, gh, replace(gh, at=gh.at + timedelta(minutes=2)), *dogs, hand],
                          key=lambda s: s.at)  # fmt: skip
        if alone:  # nobody comes to help that day
            return [own] if trigger else [gh]
        return sorted(([own] if trigger else []) + [gh, *dogs], key=lambda s: s.at)

    def before(self, day: int) -> None:
        """What breaks in the storage during the night before ``day``."""
        yesterday = (self.cfg.start + timedelta(days=day - 1)).isoformat()
        for t in self.plan.on(day):
            if t.kind not in ("asset_missing", "asset_half") or t.how == "upload":
                continue
            if t.kind == "asset_half" and "." not in t.how and not self.half_files:
                continue
            want = t.how if "." in t.how else f"{t.how}_{yesterday}.parquet"
            names = self.releases.names()
            if t.how in ("warehouse.duckdb.gz", "state.json") and want not in names:
                want = SNAPSHOT  # one file since D-024
            if want not in names:  # that day stored nothing: take the newest one there is
                old = sorted(n for n in names if n.startswith(t.how) and n.endswith(".parquet"))
                if not old:
                    continue
                want = old[-1]
            tag, aid = names[want]
            data = self.releases.load()
            rel = data["releases"][tag]
            if t.kind == "asset_missing":
                rel["assets"] = [a for a in rel["assets"] if a["id"] != aid]
            else:
                blob = self.releases.blob(aid).read_bytes()
                self.releases.blob(aid).unlink()
                self.releases.blob(aid).write_bytes(blob[: len(blob) // 2])
                for a in rel["assets"]:
                    if a["id"] == aid:
                        a["size"] = len(blob) // 2
            self.releases.save(data)
            self.write_log({"day": day, "storage": t.kind, "asset": want})

    def faults(self, day: int, first: bool, uploads: bool) -> dict[str, str]:
        """What goes wrong in a pipeline run on ``day``. A death, a rival and a broken upload
        happen once; a provider or the ECB stays away the whole day."""
        out: dict[str, str] = {}
        for t in self.plan.on(day):
            if t.kind == "no_fx":
                out["no_fx"] = "yes"
            elif t.kind == "provider_blocks":
                out["provider_blocks"] = t.how
            elif t.kind == "too_big":
                out["limit"] = str(int(self.biggest * self.limit_share))
            elif not first:
                continue
            elif t.kind.startswith("dies_"):
                out["dies"] = {"dies_bronze_dbt": "before_dbt", "dies_dbt_publish": "after_dbt",
                               "dies_mid_publish": "mid_publish"}[t.kind]  # fmt: skip
                if t.how.startswith("runner"):
                    out["lose_runner"] = "yes"
            elif t.kind == "push_race":
                out["rival"] = "harmless"
            elif t.kind == "push_conflict":
                out["rival"] = "conflict"
            elif t.kind == "asset_half" and t.how == "upload" and uploads:
                out["break_upload"] = (
                    f"postings_{(self.cfg.start + timedelta(days=day)).isoformat()}"
                )
        return out

    def owner(self, day: int) -> None:
        """The owner changes boards.csv on the day a company's new board is known."""
        if day not in self.world.owner_days():
            return
        tmp = self.out / "owner"
        shutil.rmtree(tmp, ignore_errors=True)
        self.git("clone", "-q", str(self.remote), str(tmp), cwd=self.out)
        (tmp / "seeds" / "boards.csv").write_text(self.world.boards_csv(day))
        self.git("commit", "-q", "-am", "boards: a company moved to another provider", cwd=tmp)
        self.git("push", "-q", "origin", "HEAD:main", cwd=tmp)
        shutil.rmtree(tmp)

    def play(self, days: range | None = None) -> None:
        queue: list[Start] = []
        for day in days or range(self.cfg.days):
            t0 = time.monotonic()
            self.owner(day)
            self.before(day)
            queue += self.starts(day)
            first: dict[int, bool] = {}
            midnight = self.when(day + 1, 0, 0)
            while queue:
                queue.sort(key=lambda s: s.at)
                if queue[0].at >= midnight:
                    break
                start = queue.pop(0)
                self.set_clock(max(self.now(), start.at))
                d = self.day_of(self.now())
                runs_before = self._reads()
                main = self.git("rev-parse", "main")
                f = (
                    self.faults(d, first.get(d, True), True)
                    if start.workflow == "daily.yml"
                    else {}
                ) | self.gate
                e = self.workflow(start, f)
                if self._reads() > runs_before:
                    first[d] = False
                db = json.loads(self.gh_db.read_text())
                for x in db["dispatches"]:
                    queue.append(Start(datetime.fromisoformat(x["at"]) + 20 * SECOND, x["workflow"],
                                       "workflow_dispatch", {"mode": "run", **x["inputs"]},
                                       "started by the watchdog"))  # fmt: skip
                db["dispatches"] = []
                self.gh_db.write_text(json.dumps(db))
                if self.git("rev-parse", "main") != main or self._reads() > runs_before:
                    self.snapshot(d, e["note"])
                names = self.releases.names()
                for name in ("warehouse.duckdb.gz", SNAPSHOT):
                    if name in names:
                        size = self.releases.blob(names[name][1]).stat().st_size
                        self.biggest = max(self.biggest, size)
            if not self.quiet:
                what = " ".join(f"{t.kind}:{t.how}" if t.how else t.kind for t in self.plan.on(day))
                last = [x for x in self.log if x.get("day") == day and "jobs" in x]
                done = [x["outputs"].get("pipeline", {}).get("status", "lost" if x["runner_lost"] else "-")
                        for x in last if x["jobs"].get("pipeline") not in (None, "skipped")]  # fmt: skip
                print(f"{self.cfg.start + timedelta(days=day)} {','.join(done) or 'no run':22s} "
                      f"{time.monotonic() - t0:5.1f} s  {what}", flush=True)  # fmt: skip
        if days is None:
            self.snapshot(self.cfg.days - 1, "the end")

    def _reads(self) -> int:
        p = self.out / "served.jsonl"
        return p.read_text().count("\n") if p.exists() else 0


@contextmanager
def warm_process(out: Path, code: Path) -> Iterator[Callable[[], None]]:
    """The process that keeps dbt loaded, listening in ``out``; yields a wait until it does."""
    sock = out / "warm.sock"
    server = subprocess.Popen(
        [sys.executable, str(SHIM / "warm.py"), "serve", str(sock), str(code / "dbt")],
        cwd=out, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1",
                      "DBT_SEND_ANONYMOUS_USAGE_STATS": "false", "DO_NOT_TRACK": "1"},
    )  # fmt: skip

    def ready() -> None:
        while not sock.exists():
            if server.poll() is not None:
                raise RuntimeError("the warm process did not start")
            time.sleep(0.05)

    try:
        yield ready
    finally:
        server.kill()
        server.wait()


def run(code: Path, out: Path, cfg: Config, plan: Plan, quiet: bool = False,
        half_files: bool = True, warm: bool = False) -> Storm:  # fmt: skip
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)
    s = Storm(code.resolve(), out.resolve(), cfg, plan, quiet=quiet, half_files=half_files,
              warm=warm)  # fmt: skip
    with warm_process(s.out, s.code) if warm else nullcontext(lambda: None) as ready:
        s.setup()
        ready()
        s.play()
    return s


def short(code: Path, out: Path, quiet: bool = False) -> Storm:
    """Ten days with every trouble that ever put a wrong number on the page, in a minute: every
    board trouble but the one that takes 30 days, and the days of ``plan.short_plan``."""
    return run(code, out, SHORT, short_plan(), quiet=quiet, warm=True)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--code", type=Path, default=ROOT)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--days", type=int, default=60)
    p.add_argument("--boards", type=int, default=1500)
    p.add_argument("--no-swapped-pay", action="store_true",
                   help="the same storm without the one trouble that stops everything")  # fmt: skip
    p.add_argument("--no-half-files", action="store_true", help="nor half-uploaded daily files")
    p.add_argument("--short", action="store_true", help="the ten days of the normal tests")
    p.add_argument("--side", help="one machine trouble at the turn of the year, a short storm")
    a = p.parse_args()
    if a.short:
        short(a.code, a.out)
        return 0
    if a.side:
        cfg = Config(start=date(2026, 12, 30), days=5, boards=60, pairs=False,
                     singles=tuple((k, 1 + n % 3) for n, k in enumerate(KINDS) if k != "reopened_30"))  # fmt: skip
        run(a.code, a.out, cfg, side_plans()[a.side])
        return 0
    cfg = Config(days=a.days, boards=a.boards, pairs=a.boards >= 700,
                 swapped_pay=not a.no_swapped_pay)  # fmt: skip
    run(a.code, a.out, cfg, main_plan() if a.days >= 6 else Plan(trigger_from=NEVER),
        half_files=not a.no_half_files)  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
