"""scripts/recount.py counts every public number a second time, by a way of its own: on a page of
the fixtures it agrees with every one, and one wrong digit anywhere is found."""

from __future__ import annotations

import ast
import contextlib
import importlib.util
import json
import re
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import ModuleType
from typing import Any

import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from jobpipe import fixtures, guards, ingest, publish, readme, warehouse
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
            "postings_listed": s.postings_listed, "boards_gone": 0,
            "ingest": {"boards": 3, "boards_ok": 3, "requests": 3, "duration_s": 500.0},
            "dbt": {"pass": 107, "success": 23},
            "started_at": at.isoformat(), "finished_at": (at + timedelta(minutes=10)).isoformat(),
        })  # fmt: skip
    publish.write_status(r / "public", today=days[-1])
    publish.summary_csvs(db, r / "public" / "summary")
    publish.readme_extracts(db, r / "public")
    publish.site_files(db, r / "public", r / "site")
    build.build(db, r / "public", r / "site")
    shutil.copytree("dbt/seeds", r / "dbt" / "seeds")
    shutil.copytree("templates", r / "templates")
    shutil.copytree("docs", r / "docs")
    shutil.copytree("dbt/models", r / "dbt" / "models")
    (r / "assets").mkdir()
    with contextlib.chdir(r):  # it writes the pictures, the README and the card
        readme.main()
    for link in re.findall(r"\]\(([^)#:\s]+)", (r / "README.md").read_text(encoding="utf-8")):
        (r / link).parent.mkdir(parents=True, exist_ok=True)
        (r / link).touch()  # the licences and the like: only their names matter here
    (r / "assets" / "dashboard.png").touch()
    card = r / "docs" / "dataset-card.md"  # its size class is that of the real data
    card.write_text(card.read_text(encoding="utf-8").replace("100K<n<1M", ""), encoding="utf-8")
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
        ("There are no numbers of 29, 30, 31 October and 1 November 2026",
         "There are no numbers of 30, 31 October and 1 November 2026"),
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


def test_a_wrong_status_and_a_wrong_file_are_found(recount: ModuleType, checkout: Path) -> None:
    path = checkout / "public" / "status.json"
    path.write_text(json.dumps(json.loads(path.read_text()) | {"jobs_tracked": 99}))
    table = checkout / "public" / "summary" / "remote_mix.csv"
    table.write_text(table.read_text().replace("remote,", "remote,1"))
    wrong = {(r[0], r[1]) for r in found(recount, checkout)}
    assert ("status.json", "jobs_tracked") in wrong
    assert any(where == "summary/remote_mix.csv" for where, _ in wrong)


@pytest.fixture
def checkout(root: Path, tmp_path: Path) -> Path:
    shutil.copytree(root, tmp_path / "checkout")
    return tmp_path / "checkout"


@pytest.mark.parametrize(
    ("name", "words"),
    [
        ("public/summary/remote_mix.csv", "remote,"),
        ("public/summary/providers.csv", "lever,"),
        ("public/summary/data_roles_current.csv", "data_engineer,"),
        ("public/summary/weekly_open_roles_by_family.csv", "data_engineer,"),
        ("public/status.json", '"jobs_tracked"'),
        ("public/summary/day.json", '"new"'),
        ("public/summary/open_roles.json", '"boards_read"'),
        ("README.md", "| `first_seen` |"),
        ("README.md", "](https://boards.greenhouse.io/"),
    ],
)
def test_a_line_that_is_gone_is_found(
    recount: ModuleType, checkout: Path, name: str, words: str
) -> None:
    path = checkout / name
    lines = path.read_text(encoding="utf-8").splitlines()
    gone = next(n for n, x in enumerate(lines) if words in x)
    text = "\n".join(lines[:gone] + lines[gone + 1 :]) + "\n"
    path.write_text(text, encoding="utf-8")
    assert found(recount, checkout)


@pytest.mark.parametrize(
    "name",
    ["public/summary/salary_bands.csv", "public/summary/day.json", "public/badges/last-run.json"],
)
def test_a_file_that_is_gone_is_found(recount: ModuleType, checkout: Path, name: str) -> None:
    (checkout / name).unlink()
    assert "missing" in {r[2] for r in found(recount, checkout)}


def test_a_tile_or_a_chart_that_is_gone_is_found(recount: ModuleType, checkout: Path) -> None:
    page = checkout / "site" / "index.html"
    text = page.read_text(encoding="utf-8")
    for start, end, what in (("<li class=\"kpi\">", "</li>", "page, tiles"),
                             ('<figure class="chart"', "</figure>", "page, charts")):  # fmt: skip
        a = text.index(start)
        b = text.index(end, a) + len(end)
        page.write_text(text[:a] + text[b:], encoding="utf-8")
        assert what in {r[0] for r in found(recount, checkout)}


def test_a_bar_of_another_length_is_found(recount: ModuleType, checkout: Path) -> None:
    page = checkout / "site" / "index.html"
    text = page.read_text(encoding="utf-8")
    assert "width:100.0%" in text
    page.write_text(text.replace("width:100.0%", "width:80.0%", 1), encoding="utf-8")
    assert any("another length" in r[1] for r in found(recount, checkout))


@pytest.mark.parametrize(
    ("field", "value"),
    [("remote_type", "hybrid"), ("seniority", "intern"), ("company_name", "Another Company"),
     ("state_code", "NV"), ("salary_max", 1.0), ("job_url", "https://example.org/")],
)  # fmt: skip
def test_a_wrong_field_of_one_job_is_found(
    recount: ModuleType, checkout: Path, field: str, value: Any
) -> None:
    """One job of the monthly files says something else than its ad."""

    def fits(r: dict[str, Any]) -> bool:
        if field == "state_code":
            return bool(r["location_raw"] == "Pittsburgh, PA")
        return r[field] is not None and r[field] != value

    for file in (checkout / "site" / "data").glob("*.parquet"):
        table = pq.read_table(file)
        rows = table.to_pylist()
        next(r for r in rows if fits(r))[field] = value
        pq.write_table(pa.Table.from_pylist(rows, schema=table.schema), file)
    names = {r[1].split(" (")[0] for r in found(recount, checkout)
             if r[0] == "table, against the ads"}  # fmt: skip
    assert names, f"no one saw another {field}"
