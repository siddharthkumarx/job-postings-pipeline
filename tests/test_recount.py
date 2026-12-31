"""scripts/recount.py counts every public number a second time, by a way of its own: on a page of
the fixtures it agrees with every one, and one wrong digit anywhere is found."""

from __future__ import annotations

import ast
import importlib.util
import json
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import ModuleType

import pytest

from jobpipe import fixtures, guards, ingest, publish, warehouse
from jobpipe.site import build

SCRIPT = Path("scripts/recount.py")


@pytest.fixture(scope="module")
def recount() -> ModuleType:
    spec = importlib.util.spec_from_file_location("recount", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["recount"] = module
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def root(tmp_path_factory: pytest.TempPathFactory) -> Path:
    """A checkout after six runs: the stored days, public/ and the page with its files."""
    r = tmp_path_factory.mktemp("recount")
    days = fixtures.write(r / "data", r / "seeds")
    db = r / "data" / "warehouse.duckdb"
    res = warehouse.run_dbt(["build"], data_dir=r / "data", duckdb_path=db, seeds_dir=r / "seeds")
    assert res.success, res.failures
    for n, d in enumerate(days):
        s = guards.collect(db, d, str(days[n - 1]) if n else None)
        at = datetime.fromisoformat(f"{d}T08:41:00+00:00")
        publish.append_run(r / "public" / "runs.jsonl", {
            "run_date": str(d), "status": "published", "kind": "daily", "boards": s.boards_total,
            "boards_ok": s.boards_ok, "companies": s.boards_total, "duration_s": 600.0,
            "companies_hiring": s.companies_hiring, "open_postings": s.open_postings,
            "postings_listed": s.postings_listed, "boards_gone": 0, "ingest": {},
            "started_at": at.isoformat(), "finished_at": (at + timedelta(minutes=10)).isoformat(),
        })  # fmt: skip
    publish.write_status(r / "public", today=days[-1])
    publish.summary_csvs(db, r / "public" / "summary")
    publish.readme_extracts(db, r / "public")
    publish.site_files(db, r / "public", r / "site")
    build.build(db, r / "public", r / "site")
    shutil.copytree("dbt/seeds", r / "dbt" / "seeds")
    (r / "stored").mkdir()
    for d in days:
        for t in ("postings", "board_runs"):
            shutil.copy(ingest.partition_path(r / "data", t, d), r / "stored" / f"{t}_{d}.parquet")
    shutil.copy(r / "data/bronze/fx/ecb_eurofxref.parquet", r / "stored" / f"fx_{days[-1]}.parquet")
    (r / "stored" / f"manifest_{days[-1]}.json").write_text("{}")
    return r


def found(recount: ModuleType, root: Path, page: Path | None = None) -> list[tuple[str, ...]]:
    out, _ = recount.recount(str(page or root / "site"), root, root / "stored")
    assert sum(r[4] == "same" for r in out.rows) > 200, "it counted next to nothing"
    return [r for r in out.rows if r[4] == "DIFFERS"]


def test_it_imports_nothing_of_the_page() -> None:
    tree = ast.parse(SCRIPT.read_text())
    names = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    names |= {n.module or "" for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    ours = {n.split(".")[0] for n in names} - set(sys.stdlib_module_names)
    assert ours == {"pyarrow"}


def test_it_agrees_with_a_right_page(recount: ModuleType, root: Path) -> None:
    wrong = found(recount, root)
    assert not wrong, "\n".join(" | ".join(r) for r in wrong)


@pytest.mark.parametrize(
    ("old", "new"),
    [
        ("open on 4 November", "open on 5 November"),
        ('<span class="value">7</span>', '<span class="value">8</span>'),
        ("Numbers of 4 November 2026", "Numbers of 3 November 2026"),
        ("at 3 US tech companies", "at 4 US tech companies"),
        ("There is no run of 29, 30, 31 October and 1 November 2026",
         "There is no run of 30, 31 October and 1 November 2026"),
    ],
)  # fmt: skip
def test_one_wrong_number_is_found(
    recount: ModuleType, root: Path, tmp_path: Path, old: str, new: str
) -> None:
    shutil.copytree(root / "site", tmp_path / "site")
    page = tmp_path / "site" / "index.html"
    text = page.read_text(encoding="utf-8")
    assert old in text
    page.write_text(text.replace(old, new), encoding="utf-8")
    assert found(recount, root, tmp_path / "site")


def test_a_wrong_status_and_a_wrong_file_are_found(
    recount: ModuleType, root: Path, tmp_path: Path
) -> None:
    for part in ("public", "seeds", "dbt", "site", "stored"):
        shutil.copytree(root / part, tmp_path / part)
    path = tmp_path / "public" / "status.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | {"jobs_tracked": 99}))
    table = tmp_path / "public" / "summary" / "remote_mix.csv"
    table.write_text(table.read_text().replace("remote,", "remote,1"))
    wrong = {(r[0], r[1]) for r in found(recount, tmp_path)}
    assert ("status.json", "jobs_tracked") in wrong
    assert any(where == "summary/remote_mix.csv" for where, _ in wrong)
