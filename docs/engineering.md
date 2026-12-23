# For engineers

How the pipeline is built, how to run it and why it is built this way.

## Architecture

Daily GitHub Actions run → polite async collector (httpx, per-host limits, retries only on 429/5xx, Retry-After honoured, a block stops that host) → one Pydantic record per posting, with free text dropped → **bronze** Parquet per run date, stored as GitHub Release assets → **dbt-duckdb**: silver (staging) → history (lifecycle, SCD2) → gold marts with enforced contracts → quality gates (dbt tests, row-count and null-rate guards) → publish or hold → summary CSVs, monthly dataset, `status.json` badges, static dashboard and the README, re-rendered every run. Details: [docs/architecture.md](architecture.md).

![dbt lineage graph: raw inputs feed cleaned staging models, then history models, then the published marts](../assets/dbt-lineage.svg)

## Data model

| Layer | Models | Notes |
|---|---|---|
| Bronze | `postings`, `board_runs`, `fx` Parquet per run date | API fields minus free text and personal fields; descriptions are read in memory only for salary, remote and seniority hints, plus a SHA-256 |
| Silver | `stg_postings`, `stg_board_runs`, `stg_fx_rates`, `stg_tracked_boards` | incremental, delete+insert by run date (idempotent) |
| History | `int_postings_daily`, `int_posting_lifecycle`, `int_posting_versions`, `int_title_labels`, `int_locations` | first/last seen, closed after 2 missed successful fetches, SCD2 on title/location/salary, versioned role taxonomy |
| Gold | `fct_job_postings`, `dim_company`, `mart_weekly_open_roles`, `mart_days_open_bands`, `mart_salary_bands`, `mart_hiring_velocity`, `mart_data_roles` | dbt contracts enforced; schema in [docs/data-contracts.md](data-contracts.md) |

## Repository layout

```
src/jobpipe/        collector, models, state, guards, publish, dashboard, visuals, README renderer
dbt/                dbt project (staging, intermediate, marts, seeds, tests)
seeds/boards.csv    the tracked boards (how they were chosen: docs/sources.md)
public/             run log, status.json, badges and summary CSVs (committed by every run)
templates/          README and dataset-card templates
checks/             live checks run on GitHub Actions and their results
tests/              pytest, golden fixtures from real boards
docs/               decisions, contracts, sources, incidents, architecture
```

## Run it locally

```bash
git clone https://github.com/siddharthkumarx/job-postings-pipeline.git && cd job-postings-pipeline
uv sync
uv run pytest
uv run jobpipe fixtures-build --dir data/fixtures
uv run jobpipe site --duckdb data/fixtures/warehouse.duckdb --public data/fixtures/public --out site
```

`jobpipe fixtures-build` runs the full dbt project on test fixtures, offline. A live run (`uv run jobpipe run`) needs network access and a `GITHUB_TOKEN` with `contents: write`, because state is stored in Release assets. `jobpipe backfill --from A --to B` replays stored snapshots, and `jobpipe rebuild` rebuilds the history from every stored day; a daily run does the same by itself when the history is missing, damaged or made with other rules.

## Tests and CI

`ruff`, `mypy --strict`, `pytest` (unit tests, golden fixtures from 5 real boards, end-to-end runs against a local stand-in for the GitHub API), a dbt build with its data tests on test fixtures, `pip-audit`, `gitleaks`, an internal link check, a 50 MB file guard and a commit-message check. Workflows: [ci.yml](../.github/workflows/ci.yml), [daily.yml](../.github/workflows/daily.yml), [checks.yml](../.github/workflows/checks.yml).

## Key decisions

- [Sources, terms and politeness](decisions.md#d-001-sources-official-public-job-board-apis-only-checked-2026-11-03): official public job-board APIs only; Lever at ≤ 1 request/s.
- [Where state lives](decisions.md#d-007-where-state-lives-github-release-assets): GitHub Release assets, with the warehouse rebuildable from bronze.
- [Lifecycle definitions](decisions.md#d-011-lifecycle-definitions) and [quality gates](decisions.md#d-012-quality-gates-and-holds).
- [How the companies were chosen](sources.md) and [run-time budget](decisions.md#d-009-daily-run-time-budget--45-min-lever-at-1-requests).
