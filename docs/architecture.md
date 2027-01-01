# Architecture

## One-paragraph summary

Once a day a GitHub Actions workflow reads every tracked company's public job
board (Greenhouse, Lever, Ashby: one GET per board), turns each posting into one
validated Pydantic record without free text or personal data, and writes a
**bronze** Parquet snapshot for that run date. The snapshot and the per-board
fetch log are uploaded as GitHub Release assets: they are the source of truth.
**dbt-duckdb** then builds **silver** (deduped, parsed postings), **history**
(first/last seen, closed, SCD2) and **gold** marts in a DuckDB file. Quality
gates (dbt tests, freshness, row-count and null-rate guards, enforced contracts)
decide whether the run is **published** or **held**. Published runs refresh the
public outputs: summary CSVs, `runs.jsonl`, `status.json` (shields.io badges),
the monthly Parquet dataset (Release asset and Hugging Face), dbt docs and the
static dashboard in `site/`.

```
seeds/boards.csv ──► ingest (httpx, polite) ──► bronze Parquet  ──► Release assets  (truth)
                        │  descriptions read in memory only:            bronze-YYYY-MM
                        │  salary / remote / seniority hints + sha256
                        ▼
ECB reference rates ─► bronze fx Parquet
                        ▼
                 dbt-duckdb (warehouse.duckdb)
   staging (silver) → intermediate (history, SCD2) → marts (gold, contracts)
                        ▼
            guards: dbt tests, freshness, row count, null rate
              │ pass                              │ fail
              ▼                                   ▼
   publish: public/*.csv, runs.jsonl,       hold: keep last good outputs,
   status.json, monthly dataset,            runs.jsonl status=held,
   dbt docs, site/                          alert issue opened
```

## Layers

| Layer | Where | Grain | Built by |
|---|---|---|---|
| bronze postings | `data/bronze/postings/run_date=D/part-0.parquet`; Release `bronze-YYYY-MM`, asset `postings_D.parquet` | one row per posting per run | `jobpipe.ingest` |
| bronze board log | `data/bronze/board_runs/run_date=D/part-0.parquet`; asset `board_runs_D.parquet` | one row per board per run (status, jobs, latency) | `jobpipe.ingest` |
| bronze remote places | `data/bronze/remote_places/run_date=D/part-0.parquet`; not stored on Releases, only the run of the day uses it | one row per posting that looks remote: all places of its board, marks of its ad (D-029) | `jobpipe.ingest` |
| bronze manifest | `data/bronze/manifests/run_date=D.json`; asset `manifest_D.json` | counts, HTTP stats, duration | `jobpipe.ingest` |
| bronze fx | `data/bronze/fx/ecb_eurofxref.parquet`; asset `fx_D.parquet` | one row per currency per ECB business day | `jobpipe.fx` |
| silver | `dbt/models/staging/` | posting × run date, parsed | dbt |
| history | `dbt/models/intermediate/` | posting lifecycle; SCD2 versions | dbt |
| gold | `dbt/models/marts/` | facts, dims, weekly aggregates | dbt (contracts enforced on public tables) |

### Bronze record (Pydantic `jobpipe.models.Posting`)

API fields minus free text and personal fields, plus derived fields extracted in
memory: `provider, board, posting_id, requisition_id, title, department, team,
location_raw, locations_all, workplace_type_raw, employment_type, country_hint,
is_listed, published_at, updated_at, job_url, api_salary_min, api_salary_max,
api_salary_currency, api_salary_period, api_salary_ranges, desc_salary_min, desc_salary_max,
desc_salary_currency, desc_salary_period, desc_salary_ranges, desc_remote_hint, desc_seniority_hint,
description_sha256, description_chars, run_date, fetched_at, schema_version`.

Never stored: description text/HTML, Greenhouse `metadata` custom fields,
Greenhouse questions, Lever `lists`/`additional`, Ashby `descriptionHtml/Plain`,
any name, email or phone number.

## Daily run (`jobpipe run --date D`)

1. **ingest**: fetch all boards with the polite client (`docs/decisions.md` D-002), write bronze for D, upload bronze assets (replacing any earlier upload for D, so the run is idempotent). This comes first: the boards cannot show the past (D-024).
2. **fx**: fetch ECB reference rates, write the bronze fx file; when the ECB cannot be read, use the newest stored one.
3. **restore the history**: download `history.tar` from the `state` Release. If it is absent or unreadable, take `history-previous.tar`, the one before it. If that fails too, or the file was made with other rules, download every bronze asset and replay it.
4. **catch up** (only when a snapshot was restored; a rebuild already has every day): download the bronze of every unpublished day since the snapshot (held runs, or runs that failed after storing bronze), once each, oldest first (`pipeline.load_unpublished`). An incomplete or damaged day is left out and reported.
5. **dbt build**: `dbt build --vars '{run_from: F, run_to: D}'`, where F is the oldest day loaded in step 4 (or D). Incremental models delete and re-insert the run dates in range; history and marts recompute from silver, so a run after a hold ends with the same tables as clean days.
6. **guards**: row-count change vs the last good run, null rates on key columns, share of boards fetched OK. A failure marks the run **held**.
7. **publish** (only if not held): build the public tables, summary CSVs, `status.json`, dbt docs and dashboard in a folder aside, upload the monthly dataset asset (and Hugging Face, when it is switched on), then put the folder in place in one step. The site's `data/` folder also gets the monthly files with their `index.json` (D-026) and `remote_places.parquet` with its `remote_places.json` (D-029).
8. **persist**: append to `public/runs.jsonl` (always), commit `public/` (`jobpipe.deliver`), upload `history.tar` (only when published, so state is always the last good build). Its `state.json` lists every bronze date it holds, held days included, so no day is loaded twice. A day without any postings (every board failed) is not listed, because it leaves no rows in silver to validate.
9. **alert**: a run that failed, was held or could not be pushed opens or updates a GitHub issue labelled `pipeline-alert`. A published run with something to look at keeps one issue labelled `pipeline-notes` (D-024).

`jobpipe backfill --from A --to B` re-processes stored bronze snapshots for that
date range: it first loads any unpublished days between the snapshot and A (as
step 4 does), then downloads the range, re-runs dbt for it and republishes. The
APIs show only currently open postings, so days that were never fetched cannot
be backfilled; they are counted as missed runs.

## State

The source of truth is bronze in GitHub Release assets (`docs/decisions.md`
D-007). `history.tar` is a cache of the last good build and can always be
rebuilt from bronze. Git holds only code, seeds, small public outputs (<1 MB each)
and check results; every file in git stays under 50 MB (CI enforces it).

## Repository layout

```
src/jobpipe/            Python package (ingest, http, providers, geo, extract, fx, state, guards, publish, site)
dbt/                    dbt project (profiles.yml in repo, paths from env vars)
seeds/boards.csv        tracked boards (from recon)
public/                 small published outputs committed by the daily run
checks/                 live-check requests and results (Actions-only network access)
tests/                  pytest, golden fixtures in tests/fixtures/<provider>/
site/                   built dashboard (gitignored; built in CI)
docs/                   decisions, sources, contracts, progress, incidents
.github/workflows/      ci.yml, checks.yml, daily.yml
```

## dbt models

| Layer (schema) | Model | Materialisation | Notes |
|---|---|---|---|
| silver | `stg_postings` | incremental, delete+insert on `run_date` | dedupe, cleaning, salary chosen api-first |
| silver | `stg_board_runs` | incremental, delete+insert on `run_date` | fetch outcome per board |
| silver | `stg_fx_rates`, `stg_tracked_boards` | view | ECB rates; seeds/boards.csv |
| history | `int_title_labels` | table | taxonomy seeds → role family, title seniority |
| history | `int_locations` | table (dbt Python model) | `jobpipe.geo.parse_location` |
| history | `int_postings_daily` | incremental | enriched posting × run date, `attr_hash` |
| history | `int_run_calendar` | table | run dates with ≥ 1 OK board |
| history | `int_posting_lifecycle` | table | first/last seen, closed, reopened, days open |
| history | `int_posting_versions` | table | SCD2 |
| gold | `fct_job_postings`, `dim_company`, `mart_*` | table, contract enforced | public tables (`docs/data-contracts.md`) |

Seeds (schema `ref`): `role_taxonomy`, `seniority_rules`. Custom generic tests:
`column_between`, `unique_combination`, `expression_is_true` (`dbt/tests/generic/`).

`dbt/models/marts/_marts.yml` is generated from `docs/data-contracts.md` by
`scripts/gen_marts_yml.py`; `tests/test_contracts_doc.py` fails when they drift.

## Code map

| Module | Job |
|---|---|
| `jobpipe.http` | polite async client (per-host limits, retries, Retry-After, blocks) |
| `jobpipe.providers.*` | one adapter per provider: URL, params, allowlisted fields |
| `jobpipe.extract` | in-memory description analysis (salary, remote, seniority, sha256) |
| `jobpipe.where` | in-memory reading of a remote ad: which places it names and how (marks, never a sentence; D-029) |
| `jobpipe.models` | Pydantic `Posting` / `BoardRun`, Parquet schema |
| `jobpipe.ingest` | fetch all boards → bronze Parquet + manifest |
| `jobpipe.fx` | ECB reference rates → bronze fx |
| `jobpipe.geo` | location → country / state / city |
| `jobpipe.state` | GitHub Release assets: bronze, warehouse snapshot |
| `jobpipe.warehouse` | dbt runner wrapper |
| `jobpipe.guards` | run stats + hold rules |
| `jobpipe.publish` | exports, summary CSVs, runs.jsonl, status.json, badges, HF |
| `jobpipe.schedule` | daily slot gate, watchdog check, on-time accounting, trigger token expiry (D-022) |
| `jobpipe.pipeline` | daily / backfill / rebuild / release-hold orchestration |
| `jobpipe.site` | static dashboard |
| `jobpipe.recon` | one-off board discovery (harvest, verify, select) |
| `jobpipe.checks` | live-check runner for Actions |
| `jobpipe.fixtures` | synthetic bronze for offline dbt builds |
