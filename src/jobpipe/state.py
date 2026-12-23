"""State in GitHub Release assets (docs/decisions.md D-007).

Releases used:

* ``bronze-YYYY-MM`` - bronze snapshots for that month (the source of truth):
  ``postings_D.parquet``, ``board_runs_D.parquet``, ``manifest_D.json``, ``fx_D.parquet``
* ``state``          - ``history.tar``: the tables the daily run adds to (last good build)
  and ``state.json``, in one file so that they always belong together
* ``dataset-YYYY-MM`` - the public monthly dataset

Uploads go to a temporary asset name first; the old asset is deleted and the new
one renamed only after GitHub confirmed the full size, so a failed upload never destroys
the previous version. Nothing that is read back is trusted: a file that cannot be read,
or a day whose two files do not belong together, is left out and reported (D-024).
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import tarfile
import time
from dataclasses import dataclass
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx

from jobpipe import USER_AGENT
from jobpipe.csvio import removed_boards

API = "https://api.github.com"
UPLOADS = "https://uploads.github.com"
STATE_TAG = "state"
SNAPSHOT = "history.tar"
PREVIOUS = "history-previous.tar"  # the one before it, for the day SNAPSHOT is damaged
UPLOADING = ".uploading"
MAX_ASSET_BYTES = 2 * 1024**3  # GitHub refuses a release asset of 2 GiB or more


def bronze_tag(d: date) -> str:
    return f"bronze-{d:%Y-%m}"


def dataset_tag(d: date) -> str:
    return f"dataset-{d:%Y-%m}"


BRONZE_ASSETS = {
    "postings": ("postings", "parquet"),
    "board_runs": ("board_runs", "parquet"),
}


@dataclass(frozen=True, slots=True)
class Asset:
    id: int
    name: str
    size: int
    state: str = "uploaded"  # "starter" while an upload is under way, and for ever if it broke off


class UnreachableError(RuntimeError):
    """GitHub has the file but does not hand it over now (a limit, an outage, a connection
    that broke): try again later. A file that is gone or damaged is a plain RuntimeError."""


class GitHubReleases:
    def __init__(
        self,
        repo: str | None = None,
        token: str | None = None,
        transport: httpx.BaseTransport | None = None,
        retries: int = 4,
    ) -> None:
        self.repo = repo or os.environ.get("GITHUB_REPOSITORY", "")
        token = token or os.environ.get("GITHUB_TOKEN", "")
        if not self.repo or not token:
            raise RuntimeError("GITHUB_REPOSITORY and GITHUB_TOKEN are required for state sync")
        self.retries = retries
        self._listed: dict[str, dict[str, Asset]] = {}
        self._c = httpx.Client(
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
                "User-Agent": USER_AGENT,
            },
            timeout=httpx.Timeout(120.0),
            follow_redirects=True,
            transport=transport,
        )

    def close(self) -> None:
        self._c.close()

    def _req(self, method: str, url: str, **kw: Any) -> httpx.Response:
        last: Exception | None = None
        for attempt in range(self.retries + 1):
            try:
                resp = self._c.request(method, url, **kw)
            except httpx.TransportError as exc:
                last = exc
            else:
                if resp.status_code < 500 and resp.status_code != 429:
                    return resp
                last = RuntimeError(f"{method} {url} -> HTTP {resp.status_code}")
            time.sleep(min(30, 2 ** (attempt + 1)))
        raise UnreachableError(f"GitHub API failed after retries: {last}")

    def release(self, tag: str, *, create: bool = False, body: str = "") -> dict[str, Any] | None:
        resp = self._req("GET", f"{API}/repos/{self.repo}/releases/tags/{tag}")
        if resp.status_code == 200:
            data: dict[str, Any] = resp.json()
            return data
        if resp.status_code != 404:
            raise RuntimeError(f"release lookup {tag}: HTTP {resp.status_code} {resp.text[:200]}")
        if not create:
            return None
        resp = self._req(
            "POST",
            f"{API}/repos/{self.repo}/releases",
            json={
                "tag_name": tag,
                "name": tag,
                "body": body or f"Pipeline data: {tag}",
                "prerelease": not tag.startswith("dataset-"),
                "make_latest": "true" if tag.startswith("dataset-") else "false",
            },
        )
        if resp.status_code not in (200, 201):
            raise RuntimeError(f"create release {tag}: HTTP {resp.status_code} {resp.text[:200]}")
        created: dict[str, Any] = resp.json()
        return created

    def mark_latest(self, tag: str) -> None:
        """Make this release the repository's "latest" (the README's download link)."""
        rel = self.release(tag)
        if rel is not None:
            self._req(
                "PATCH",
                f"{API}/repos/{self.repo}/releases/{rel['id']}",
                json={"make_latest": "true", "prerelease": False},
            )

    def assets(self, release: dict[str, Any]) -> list[Asset]:
        out: list[Asset] = []
        page = 1
        while True:
            resp = self._req(
                "GET",
                f"{API}/repos/{self.repo}/releases/{release['id']}/assets",
                params={"per_page": 100, "page": page},
            )
            resp.raise_for_status()
            batch = resp.json()
            out += [Asset(a["id"], a["name"], a["size"], a.get("state", "uploaded")) for a in batch]
            if len(batch) < 100:
                return out
            page += 1

    def files(self, tag: str) -> dict[str, Asset]:
        """The complete assets of a release by name (empty when there is no release). A run
        that died between deleting the old file and renaming the new one left the new one
        under its temporary name: it counts. Remembered until the next upload to the tag."""
        if tag not in self._listed:
            rel = self.release(tag)
            found = {a.name: a for a in self.assets(rel) if a.state == "uploaded"} if rel else {}
            for name in [n for n in found if n.endswith(UPLOADING)]:
                asset = found.pop(name)
                found.setdefault(name.removesuffix(UPLOADING), asset)
            self._listed[tag] = found
        return self._listed[tag]

    def _asset_url(self, asset_id: int) -> str:
        return f"{API}/repos/{self.repo}/releases/assets/{asset_id}"

    def _rename(self, asset_id: int, name: str) -> None:
        self._req("PATCH", self._asset_url(asset_id), json={"name": name}).raise_for_status()

    def upload(
        self, tag: str, path: Path, name: str | None = None, tries: int = 3, keep_as: str = ""
    ) -> Asset:
        """Store a file and confirm it. The old file of that name goes when the new one is
        complete, or stays under the name ``keep_as`` (in place of the one before it)."""
        name = name or path.name
        data = path.read_bytes()
        if len(data) >= MAX_ASSET_BYTES:
            raise RuntimeError(f"upload {name}: {len(data)} bytes, GitHub takes less than 2 GiB")
        rel = self.release(tag, create=True)
        assert rel is not None
        self._listed.pop(tag, None)
        tmp_name = name + UPLOADING
        problem = ""
        for _ in range(tries):
            existing = {a.name: a for a in self.assets(rel)}
            left = existing.pop(tmp_name, None)
            if left is not None and left.state == "uploaded" and name not in existing:
                self._rename(left.id, name)  # the only copy there is: keep it until the end
                existing[name] = left
            elif left is not None:
                self._req("DELETE", self._asset_url(left.id))
            resp = self._req(
                "POST",
                f"{UPLOADS}/repos/{self.repo}/releases/{rel['id']}/assets",
                params={"name": tmp_name},
                content=data,
                headers={"Content-Type": "application/octet-stream"},
            )
            if resp.status_code in (200, 201):
                new = resp.json()
                if new["size"] == len(data) and new.get("state", "uploaded") == "uploaded":
                    break
                problem = f"GitHub stored {new['size']} of {len(data)} bytes"
            else:
                problem = f"HTTP {resp.status_code} {resp.text[:200]}"
                if "already_exists" not in resp.text:  # left by an attempt that broke off
                    break
        else:
            raise RuntimeError(f"upload {name}: {problem}")
        if resp.status_code not in (200, 201):
            raise RuntimeError(f"upload {name}: {problem}")
        if name in existing and keep_as:
            if keep_as in existing:
                self._req("DELETE", self._asset_url(existing[keep_as].id))
            self._rename(existing[name].id, keep_as)
        elif name in existing:
            self._req("DELETE", self._asset_url(existing[name].id))
        self._rename(new["id"], name)
        self._listed.pop(tag, None)
        return Asset(new["id"], name, new["size"])

    def download(self, asset: Asset, dest: Path) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(dest.suffix + ".part")
        resp = self._req(
            "GET",
            f"{API}/repos/{self.repo}/releases/assets/{asset.id}",
            headers={"Accept": "application/octet-stream"},
        )
        if resp.status_code in (404, 410):
            raise RuntimeError(f"{asset.name}: HTTP {resp.status_code}")
        if resp.status_code != 200:
            raise UnreachableError(f"{asset.name}: HTTP {resp.status_code}")
        if asset.size and len(resp.content) != asset.size:
            raise UnreachableError(f"{asset.name}: {len(resp.content)} of {asset.size} bytes came")
        tmp.write_bytes(resp.content)
        os.replace(tmp, dest)
        return dest

    def find(self, tag: str, name: str) -> Asset | None:
        return self.files(tag).get(name)


# ---- bronze ---------------------------------------------------------------------------


def bronze_local(data_dir: Path, table: str, d: date) -> Path:
    return data_dir / "bronze" / table / f"run_date={d.isoformat()}" / "part-0.parquet"


def push_bronze(gh: GitHubReleases, data_dir: Path, d: date) -> list[str]:
    """Store the day's postings, board log and manifest. The exchange rates follow on their
    own (push_fx): the boards cannot be read again, so nothing may come before this."""
    names: list[str] = []
    for table in BRONZE_ASSETS:
        name = f"{table}_{d.isoformat()}.parquet"
        gh.upload(bronze_tag(d), bronze_local(data_dir, table, d), name)
        names.append(name)
    manifest = data_dir / "bronze" / "manifests" / f"run_date={d.isoformat()}.json"
    if manifest.exists():
        gh.upload(bronze_tag(d), manifest, f"manifest_{d.isoformat()}.json")
        names.append(manifest.name)
    return names


def boards_read(data_dir: Path, d: date) -> int:
    """How many boards one local day read OK."""
    import pyarrow.parquet as pq

    log = pq.read_table(bronze_local(data_dir, "board_runs", d), columns=["status"])
    return sum(s == "ok" for s in log["status"].to_pylist())


def keep_better_read(gh: GitHubReleases, data_dir: Path, d: date) -> tuple[int, int] | None:
    """A second start of the day can read worse than the first one, which stored its boards
    and then died: a host may block it by now. When the stored day is sound and has more boards,
    it takes the place of the new read. Returns (boards stored, boards read now) then."""
    if f"postings_{d.isoformat()}.parquet" not in gh.files(bronze_tag(d)):
        return None
    aside = data_dir / "stored"
    shutil.rmtree(aside, ignore_errors=True)
    try:
        if not pull_bronze(gh, aside, d):
            return None
        before, now = boards_read(aside, d), boards_read(data_dir, d)
        if before <= now:
            return None
        for table in BRONZE_ASSETS:
            bronze_local(aside, table, d).replace(bronze_local(data_dir, table, d))
        return before, now
    finally:
        shutil.rmtree(aside, ignore_errors=True)


def fx_local(data_dir: Path) -> Path:
    return data_dir / "bronze" / "fx" / "ecb_eurofxref.parquet"


def push_fx(gh: GitHubReleases, data_dir: Path, d: date) -> None:
    gh.upload(bronze_tag(d), fx_local(data_dir), f"fx_{d.isoformat()}.parquet")


def pull_latest_fx(gh: GitHubReleases, data_dir: Path, before: date, months: int = 3) -> str | None:
    """The newest exchange-rate file that can be read, stored on ``before`` or earlier.
    Returns its run date, None when there is none."""
    import pyarrow.parquet as pq

    month = before.replace(day=1)
    for _ in range(months):
        for name in sorted(gh.files(bronze_tag(month)), reverse=True):
            if not name.startswith("fx_") or name > f"fx_{before.isoformat()}.parquet":
                continue
            path = gh.download(gh.files(bronze_tag(month))[name], fx_local(data_dir))
            try:
                if pq.read_table(path).num_rows:
                    return name[len("fx_") : -len(".parquet")]
            except (OSError, ValueError):
                path.unlink(missing_ok=True)
        month = (month - timedelta(days=1)).replace(day=1)
    return None


def day_problem(data_dir: Path, d: date) -> str | None:
    """Why one stored day cannot be used, None when it can. Both files must be readable to
    the last byte, and every board read OK must have as many postings as its log line says:
    a day put together from two different reads would close postings that are open."""
    import pyarrow.compute as pc
    import pyarrow.parquet as pq

    tables = {}
    for table in BRONZE_ASSETS:
        path = bronze_local(data_dir, table, d)
        if not path.exists():
            return f"{path.parent.parent.name}_{d}.parquet is missing"
        try:
            t = tables[table] = pq.read_table(path, partitioning=None)
            days = pc.unique(t["run_date"]).to_pylist()
        except (OSError, ValueError, KeyError) as exc:
            return f"{table}_{d}.parquet cannot be read ({type(exc).__name__})"
        if days not in ([], [d]):
            return f"{table}_{d}.parquet holds another day"
    counted = tables["postings"].group_by(["provider", "board"]).aggregate([([], "count_all")])
    listed = {(r["provider"], r["board"]): r["count_all"] for r in counted.to_pylist()}
    log = tables["board_runs"].select(["provider", "board", "status", "postings"]).to_pylist()
    said = {(r["provider"], r["board"]): r["postings"] for r in log if r["status"] == "ok"}
    if any(n != listed.get(b, 0) for b, n in said.items()) or listed.keys() - said.keys():
        return f"postings_{d}.parquet and board_runs_{d}.parquet are from two different reads"
    return None


def pull_bronze(
    gh: GitHubReleases, data_dir: Path, d: date, problems: list[str] | None = None
) -> bool:
    """Download one run date's bronze; True when the day is complete. An incomplete day is
    removed again, and the reason goes to ``problems`` (none when nothing was stored). A file
    that is there but cannot be read right now is no such day: ``UnreachableError`` ends the run,
    or the history would go on without that day for good."""
    stored = gh.files(bronze_tag(d))
    names = {t: f"{t}_{d.isoformat()}.parquet" for t in BRONZE_ASSETS}
    if not any(n in stored for n in names.values()):
        return False
    problem = None
    for table, name in names.items():
        if name in stored:
            try:
                gh.download(stored[name], bronze_local(data_dir, table, d))
            except UnreachableError:
                drop_bronze_local(data_dir, d)
                raise
            except RuntimeError as exc:
                problem = str(exc)
    problem = problem or day_problem(data_dir, d)
    if problem:
        drop_bronze_local(data_dir, d)
        if problems is not None:
            problems.append(f"the stored day {d} is not used: {problem}")
    return problem is None


def bronze_postings_rows(data_dir: Path, d: date) -> int | None:
    """Rows in one run date's local postings file; None when it is not on disk."""
    import pyarrow.parquet as pq

    path = bronze_local(data_dir, "postings", d)
    return int(pq.read_metadata(path).num_rows) if path.exists() else None


def drop_bronze_local(data_dir: Path, d: date) -> None:
    """Remove one run date's local bronze tables (for example after a partial download)."""
    for table in BRONZE_ASSETS:
        bronze_local(data_dir, table, d).unlink(missing_ok=True)


def bronze_dates(gh: GitHubReleases, months: list[str]) -> list[date]:
    """Run dates with a postings asset in the given ``YYYY-MM`` months."""
    out: list[date] = []
    for m in months:
        for name in gh.files(f"bronze-{m}"):
            if name.startswith("postings_") and name.endswith(".parquet"):
                out.append(date.fromisoformat(name[len("postings_") : -len(".parquet")]))
    return sorted(set(out))


def stored_sizes(gh: GitHubReleases, dates: list[str]) -> dict[str, int]:
    """Name and size of every stored bronze table of these run dates."""
    out: dict[str, int] = {}
    for month in sorted({d[:7] for d in dates}):
        for name, asset in gh.files(f"bronze-{month}").items():
            table, _, day = name.removesuffix(".parquet").rpartition("_")
            if table in BRONZE_ASSETS and day in dates:
                out[name] = asset.size
    return out


def damaged_days(gh: GitHubReleases, st: dict[str, Any], today: date) -> list[str]:
    """Stored days that lost a file, or whose file changed its size, since the last good run.
    Their numbers are still in the history, but it could no longer be rebuilt from bronze."""
    before: dict[str, int] = st.get("stored", {})
    now = stored_sizes(gh, [d for d in st.get("bronze_dates", []) if d < today.isoformat()])
    return [
        f"the stored file {name} is {'missing' if name not in now else 'damaged'}: its day is "
        "in the history, but could not be rebuilt"
        for name, size in sorted(before.items())
        if today.isoformat() not in name and now.get(name) != size
    ]


# ---- warehouse snapshot ----------------------------------------------------------------


# The tables the daily run adds to; every other table is built from them in each run. Sorted
# by posting they shrink to about 1 MB a day (the whole warehouse was 14 MB a day and would
# have reached GitHub's 2 GiB in April 2027).
SNAPSHOT_TABLES = {
    ("silver", "stg_postings"): "posting_key, run_date",
    ("silver", "stg_board_runs"): "company_id, run_date",
    ("history", "int_postings_daily"): "posting_key, run_date",
    ("history", "int_title_labels"): "title",
}

REQUIRED_TABLES = [
    ("silver", "stg_postings"),
    ("silver", "stg_board_runs"),
    ("history", "int_postings_daily"),
    ("history", "int_title_labels"),
    *[("gold", t) for t in (
        "fct_job_postings", "dim_company", "mart_weekly_open_roles", "mart_days_open_bands",
        "mart_salary_bands", "mart_hiring_velocity", "mart_data_roles",
    )],
]  # fmt: skip


def rules_id(seeds_dir: Path = Path("seeds")) -> str:
    """One short id for everything that turns bronze into the snapshot's tables: the place
    rules, the taxonomy, the SQL. A snapshot made with other rules is rebuilt from bronze,
    or old and new days would be read by different rules."""
    from jobpipe.warehouse import DBT_DIR

    models = DBT_DIR / "models"
    files = [
        Path(__file__).parent / "geo.py",
        *sorted((DBT_DIR / "macros").glob("*.sql")),
        *sorted((DBT_DIR / "seeds").glob("*.csv")),
        *(models / "staging" / f"{t}.sql" for t in ("stg_postings", "stg_board_runs")),
        *(models / "intermediate" / f for f in (
            "int_postings_daily.sql", "int_title_labels.sql", "int_locations.py")),
        DBT_DIR / "dbt_project.yml",
    ]  # fmt: skip
    h = hashlib.sha256()
    for f in files:
        h.update(f.name.encode() + b"\0" + f.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    for board in removed_boards(seeds_dir):  # a company that asked to leave leaves every day
        h.update(board.encode() + b"\0")
    return h.hexdigest()[:16]


def validate_warehouse(
    duckdb_path: Path, bronze_dates: list[str], tables: list[tuple[str, str]] | None = None
) -> list[str]:
    """Problems with a warehouse (empty list = usable for an incremental run)."""
    import duckdb

    problems: list[str] = []
    con = duckdb.connect(str(duckdb_path))
    try:
        have = {
            (r[0], r[1])
            for r in con.execute(
                "select table_schema, table_name from information_schema.tables"
            ).fetchall()
        }
        problems += [
            f"missing table {s}.{t}" for s, t in tables or REQUIRED_TABLES if (s, t) not in have
        ]
        if ("silver", "stg_postings") in have and bronze_dates:
            loaded = {
                str(r[0])
                for r in con.execute("select distinct run_date from silver.stg_postings").fetchall()
            }
            missing = sorted(set(bronze_dates) - loaded)
            if missing:
                problems.append(f"silver.stg_postings lacks run dates {missing[:5]}")
    finally:
        con.close()
    return problems


def push_warehouse(
    gh: GitHubReleases, duckdb_path: Path, state: dict[str, Any], keep_previous: bool = False
) -> None:
    """Store the history. ``keep_previous``: the stored one was read back whole by this run,
    so it is worth more than the copy before it and takes that one's place."""
    import duckdb

    problems = validate_warehouse(duckdb_path, list(state.get("bronze_dates", [])))
    if problems:
        raise RuntimeError(f"refusing to store an incomplete warehouse: {problems}")
    work = duckdb_path.parent / "snapshot"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    con = duckdb.connect(str(duckdb_path))
    try:
        for (schema, table), order in SNAPSHOT_TABLES.items():
            con.execute(
                f"copy (select * from {schema}.{table} order by {order}) "  # noqa: S608
                f"to '{work / table}.parquet' (format parquet, compression zstd)"
            )
    finally:
        con.close()
    (work / "state.json").write_text(json.dumps(state, indent=2, default=str) + "\n")
    out = duckdb_path.parent / SNAPSHOT
    with tarfile.open(out, "w") as tar:
        for f in sorted(work.iterdir()):
            tar.add(f, arcname=f.name)
    shutil.rmtree(work)
    gh.upload(STATE_TAG, out, keep_as=PREVIOUS if keep_previous else "")
    out.unlink()


def pull_warehouse(
    gh: GitHubReleases, duckdb_path: Path, problems: list[str] | None = None
) -> dict[str, Any] | None:
    """Restore the history of the last good run, or the one before it when that is missing or
    damaged; None when neither can be used (the caller rebuilds it from bronze). ``problems``
    gets the reasons, and the state's ``restored`` says which one it was."""
    for name in (SNAPSHOT, PREVIOUS):
        asset = gh.find(STATE_TAG, name)
        data = _read_snapshot(gh, asset, duckdb_path, problems) if asset else None
        if data is not None:
            if name == PREVIOUS and problems is not None:
                problems.append(
                    f"the history of {data.get('last_good_run')} was used in place of {SNAPSHOT}, "
                    f"which was missing or damaged; the days after it were loaded again"
                )
            return {**data, "restored": name}
    return None


def _read_snapshot(
    gh: GitHubReleases, asset: Asset, duckdb_path: Path, problems: list[str] | None
) -> dict[str, Any] | None:
    import duckdb

    work = duckdb_path.parent / "snapshot"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    try:
        path = gh.download(asset, duckdb_path.parent / SNAPSHOT)
        with tarfile.open(path) as tar:
            tar.extractall(work, filter="data")
        data: dict[str, Any] = json.loads((work / "state.json").read_text())
        duckdb_path.unlink(missing_ok=True)
        con = duckdb.connect(str(duckdb_path))
        try:
            for schema, table in SNAPSHOT_TABLES:
                con.execute(f"create schema if not exists {schema}")
                con.execute(
                    f"create table {schema}.{table} as "  # noqa: S608 - constant names
                    f"select * from read_parquet('{work / table}.parquet')"
                )
        finally:
            con.close()
        bad = validate_warehouse(
            duckdb_path, list(data.get("bronze_dates", [])), list(SNAPSHOT_TABLES)
        )
        if bad:
            raise RuntimeError("; ".join(bad))
    except (OSError, ValueError, RuntimeError, tarfile.TarError, duckdb.Error) as exc:
        duckdb_path.unlink(missing_ok=True)
        if problems is not None:
            problems.append(
                f"the stored history {asset.name} cannot be used ({type(exc).__name__})"
            )
        return None
    finally:
        shutil.rmtree(work, ignore_errors=True)
        (duckdb_path.parent / SNAPSHOT).unlink(missing_ok=True)
    return data
