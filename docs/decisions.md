# Decisions

Each decision states what was chosen and why. Add new ones at the end; never renumber.

## D-001 Sources: official public job-board APIs only (checked 2026-11-03)

| Provider | Endpoint used | Docs read | Terms read |
|---|---|---|---|
| Greenhouse | `GET https://boards-api.greenhouse.io/v1/boards/{token}/jobs` (`?content=true` in daily ingest) | https://docs.greenhouse.io/job-board.html (moved from developers.greenhouse.io) | https://www.greenhouse.com/legal, Master Subscription Agreement (last updated 2026-02-01) |
| Lever | `GET https://api.lever.co/v0/postings/{site}?mode=json` | https://github.com/lever/postings-api (README) | https://www.lever.co/legal/terms-of-service (last updated 2023-08-25) |
| Ashby | `GET https://api.ashbyhq.com/posting-api/job-board/{name}?includeCompensation=true` | https://developers.ashbyhq.com/docs/public-job-posting-api (page updatedAt 2026-10-23) | https://www.ashbyhq.com/terms (last updated 2025-09-29), product-specific terms (2026-06-24) |

What the documents say:

- Greenhouse docs: "Job Board data is publicly available, so authentication is not required for any GET endpoints." No rate limit is documented for the Job Board API. `boards-api.greenhouse.io/robots.txt` disallows only `/embed/`, which we never call.
- Lever README: "all job postings in the `published` state are publicly viewable. These jobs may be scraped by third parties." The only documented rate limit (2 req/s) is for application POSTs. `api.lever.co/robots.txt` says `Crawl-delay: 1`, which we honour (≤ 1 request start per second to that host).
- Ashby docs: the API returns "all currently published Job Postings" for an organisation. No rate limit is documented. Responses carry `cache-control: public, max-age=60`.
- None of the three publishes API or website terms that bind a third party reading these unauthenticated GET endpoints. The legal documents found are customer agreements (MSA / ToS). Their fair-use clauses (no "excessive" or "overburdening" use, possible rate limiting, Lever's bar on direct competitors and competitive benchmarking) bind customers, but we follow their spirit anyway: one request per board per day, low per-host concurrency, an identifying User-Agent (`job-postings-pipeline/<version> (+https://siddharthkumar.com)`).
- Copyright and privacy: description text is the employer's content, and `jobs.lever.co/robots.txt` reserves AI-training rights. We never store or publish descriptions; they are read in memory only to extract structured fields, and a hash is kept for change detection. Greenhouse `metadata` holds employer-defined custom fields that can contain names, so it is dropped entirely in bronze.

## D-002 Politeness rules (implemented in `src/jobpipe/http.py`)

- Per-host concurrency cap and minimum interval between request starts: Greenhouse 4 / 0.25 s, Lever 2 / 1.0 s (crawl-delay), Ashby 3 / 0.35 s, Common Crawl index 1 / 2.0 s.
- Retries only for HTTP 429, 5xx and network/timeout errors: exponential backoff with jitter, at most 4 retries, `Retry-After` honoured.
- A block stops that host for the rest of the run. A block is any of: HTTP 403; HTTP 429 after the last retry; `Retry-After` above the cap; 20 consecutive network errors. Later requests to the host return `host_blocked` without touching the network.
- 404/410 means the board does not exist (or no longer exists) and is never retried.

## D-003 Live checks run on GitHub Actions

The development sandbox is not used to call the job boards. Every live call runs in `.github/workflows/checks.yml`, triggered by a push that changes `checks/request.yml`; the workflow commits `checks/results/<id>/` back to the branch. Only commands whitelisted in `src/jobpipe/checks.py` can run.

## D-004 Recon seed sources

See `docs/sources.md` for the funnel. Seed sources:

1. Common Crawl URL index (https://index.commoncrawl.org/): every captured URL under `boards.greenhouse.io`, `job-boards.greenhouse.io`, `jobs.lever.co` and `jobs.ashbyhq.com` in the latest crawls. The board name is the first path segment (or `for=` on Greenhouse embed URLs). Capture count is kept as `cc_hits`.
2. Y Combinator company directory (https://www.ycombinator.com/companies), read through the yc-oss JSON mirror (https://yc-oss.github.io/api/companies/all.json). Active, hiring, US-region companies with team size ≥ 15 give guessed board names (website domain label, compacted name, hyphenated name), which the verify step tries on each provider.

## D-005 Stack versions (PyPI, checked 2026-11-03)

| Package | Version | License |
|---|---|---|
| Python | 3.12 | PSF |
| uv | 0.11.x | MIT / Apache-2.0 |
| httpx | 0.28.1 | BSD-3-Clause |
| pydantic | 2.14.2 | MIT |
| PyYAML | 6.0.3 | MIT |
| duckdb | 2.0.0 (works with dbt-duckdb 1.11.1, verified by the fixture build) | MIT |
| dbt-core | 1.12.6 | Apache-2.0 |
| dbt-duckdb | 1.11.1 | Apache-2.0 |
| pyarrow | 26.0.1 | Apache-2.0 |
| ruff | 0.17.3 | MIT |
| mypy | 2.4.1 | MIT |
| pytest | 9.2.0 | MIT |
| pip-audit | 2.10.1 | Apache-2.0 |
| huggingface-hub | 2.4.0 | Apache-2.0 |

GitHub Actions are pinned by commit SHA: actions/checkout v7.0.1, astral-sh/setup-uv v10.3.3, actions/upload-artifact v7.0.2, actions/upload-pages-artifact v5.0.0, actions/deploy-pages v5.0.1. gitleaks v8.30.1 (MIT) runs as the release binary, checksum-verified, instead of the action, which needs a licence key for organisations.

dbt now advertises "dbt v2" as the default for new installs. The brief specifies dbt-core + dbt-duckdb, so this project stays on dbt Core 1.12 (Apache-2.0) with dbt-duckdb 1.11. Fonts: Instrument Sans and IBM Plex Mono, both SIL OFL 1.1, from @fontsource 5.3.0 (WOFF2 latin subsets, licences shipped next to the files).

## D-006 Role taxonomy and seniority (versioned)

- `dbt/seeds/role_taxonomy.csv` lists `taxonomy_version, priority, role_family, pattern` (case-insensitive regex on the title). The lowest priority that matches wins; no match gives `other`, and an engineer of another or of no stated kind is `other_engineer` (D-027). Specific families come before generic ones (e.g. `analytics engineer` before `data analyst` before `analyst`).
- `dbt/seeds/seniority_rules.csv` lists `taxonomy_version, priority, seniority, pattern`. Levels: `intern`, `junior`, `mid`, `senior`, `staff_principal`, `manager`, `director`, `vp_exec`. No match gives `mid`, with `seniority_source = default`.
- When the title has no seniority signal, the description hint extracted during ingest (`desc_seniority_hint`, e.g. "5+ years") is used, with `seniority_source = description`.
- The version is a date string (`2026-12-31`), stored on every silver row (`taxonomy_version`). A change to a seed bumps the version, and `docs/decisions.md` gets a line describing it. `int_title_labels` is incremental (only new titles are matched, because the regex join took 71 s for one day's 40k titles), so a taxonomy change re-labels all history: the next daily run sees that the rules changed and rebuilds it from bronze (D-024).
- The "data roles" mart covers `data_engineer`, `analytics_engineer`, `data_analyst`, `ml_engineer` (`data_scientist` is shown alongside but is not part of the four).

## D-007 Where state lives: GitHub Release assets

- **Bronze (truth)**: one Release per month (`bronze-YYYY-MM`), assets `postings_D.parquet`, `board_runs_D.parquet` and `fx_D.parquet` (D = run date). A re-run replaces that day's assets, so runs are idempotent. Assets are durable, versioned by name, up to 2 GB each, outside git history, and downloadable by anyone once the repo is public.
- **Warehouse cache**: Release `state`, asset `warehouse.duckdb.gz`, plus `state.json` (last good run date, schema version, list of bronze dates loaded). Uploaded only after a published run, so it always holds the last good build. Before upload the file is checkpointed (`FORCE CHECKPOINT`) and validated: all required tables are present, and every loaded bronze date is in silver. After download it is validated again. If it is missing, corrupt or incomplete, the run rebuilds from every bronze asset (`jobpipe rebuild` does the same on demand).
- **Changed by D-024**: the cache is one small file, `history.tar`; the old `warehouse.duckdb.gz` and `state.json` are no longer read or written.
- **Small public outputs** (`public/runs.jsonl`, `public/status.json`, `public/summary/*.csv`): committed to git by the daily run. They are tiny, diffable, and drive the shields.io badges through raw URLs.
- Rejected: **git** for bronze (about 5 MB a day would bloat history past 1 GB a year and break the 50 MB per-file rule within months); **Actions cache** as the only store (evicted after 7 days without access, 10 GB cap, not public). The Actions cache is used only to speed up uv.

## D-008 FX reference rates

ECB euro foreign exchange reference rates (https://www.ecb.europa.eu/stats/policy_and_exchange_rates/euro_reference_exchange_rates/html/index.en.html), full history file `eurofxref-hist.zip`, fetched on every run and stored as bronze fx. USD per unit of currency X on day d = `USD_rate(d) / X_rate(d)` (both quoted per EUR). A salary converts at the latest ECB business day on or before the posting's `first_seen` date, so a posting keeps a stable USD value. Currencies the ECB does not quote keep `salary_*_usd = null` and `fx_rate_date = null`. The original currency, period and amounts are always kept.

## D-009 Daily run-time budget (< 45 min, Lever at 1 request/s)

The estimate uses request timings measured in `checks/results/recon-verify-001/verify.csv` for the 1,500 tracked boards (one GET each, on Actions runners). Throughput per host = min(1 / interval, concurrency / mean latency), and hosts run in parallel:

| Host | Boards | Policy | Mean / p95 latency | Payload (recon) | Fetch time | With 3× latency |
|---|---:|---|---|---|---:|---:|
| Greenhouse | 779 | 4 concurrent, 0.25 s spacing | 0.56 s / 1.01 s | 37 MB | 3.2 min | 5.5 min |
| Lever | 52 | 2 concurrent, 1.0 s spacing (≤ 1 req/s) | 2.62 s / 10.4 s | 45 MB | 1.1 min | 3.4 min |
| Ashby | 669 | 3 concurrent, 0.35 s spacing | 0.64 s / 1.09 s | 250 MB | 3.9 min | 7.1 min |

The daily ingest asks Greenhouse for `content=true` and Ashby for compensation, so payloads grow. The "3× latency" column covers that and still gives under 8 minutes of fetching. Adding warehouse restore and upload (< 2 min), the dbt build (2–4 min at this size) and publishing (< 3 min), the estimate is about **15–20 minutes** per full daily run. The step timeout is 60 min and the job timeout 75 min. A failed host never stalls the run, because blocks short-circuit. The first real daily runs check this estimate; their durations go to `public/runs.jsonl` (`duration_s`, `ingest.duration_s`).

## D-010 Bronze schema and privacy

The Pydantic model `jobpipe.models.Posting` (schema_version 1) is the only shape that reaches disk. Fields are listed in `docs/architecture.md`. Each adapter builds a `Posting` from an explicit allowlist of API fields (no `**raw`), so a new API field never leaks into storage by accident. Description text (Greenhouse `content`, Lever `description*`/`lists`/`additional`, Ashby `description*`) is passed to `jobpipe.extract` in memory, which returns only salary, remote and seniority hints, the SHA-256 hash and the character count. Anything that looks like an email or phone number is never extracted.

## D-011 Lifecycle definitions

- Extended by D-023: boards that are gone, ids given anew or used again.
- `first_seen` / `last_seen`: first and last run date the posting was listed.
- A posting is **closed** when it has been missing from **2 consecutive runs in which its board was fetched successfully** (`board_runs.status = ok`). Failed board fetches never count as absences. `closed_on` is the first missing run date; `close_confirmed_on` is the second, the run that confirms the closing. Every "closed in this run" count (`runs.jsonl` `closed_postings`, the README's "What changed today", the dashboard's new-vs-closed chart) uses `close_confirmed_on`, because a closing is only known one run after `closed_on`. The lifecycle marts (days open, weekly velocity, days-open bands) keep `closed_on`. A posting that reappears after closing reopens: the same `posting_key` continues, `reopened_count` increments and both dates are cleared.
- Flow check (every run, a note in `runs.jsonl` when it fails, never a hold): open today = open in the previous run + new + first fetch + reopened − closed. "First fetch" are the left-censored postings of a board's first successful fetch, which are open but not new. `guards.flow_asof` recomputes each term from history as that run saw it.
- `days_open` = `last_seen - first_seen + 1` for closed postings, `run_date - first_seen + 1` for open ones. Postings already open on the first run are flagged `left_censored = true` and excluded from days-open bands.
- SCD2 tracks `title`, `location_raw` and the salary tuple (min, max, currency, period). A new version starts on the first run date where the tracked hash differs. `valid_to` is exclusive, and `is_current` marks the latest version.

## D-012 Quality gates and holds

- Changed by D-023: boards that are gone leave the 90 % share, and a tracked list that lost more than 10 % of its boards is held.
- dbt tests (unique, not_null, accepted_values, relationships, plus custom range tests) run in `dbt build`. Any error fails the build, and the run is **held**.
- Source freshness: every board's `fetched_at` lies on the run date or in the 36 hours after its start; one answer of another day holds the run. (A guard since 2026-12-23. Before, the rule stood only in dbt's source file, which nothing ran.)
- Guards (`jobpipe.guards`), measured against the last published run:
  - open postings must not change by more than ±35 %;
  - boards fetched OK ≥ 90 % of tracked boards;
  - null rate thresholds: `title` 0 %, `job_url` 0 %, `company` 0 %, `location_raw` ≤ 10 %, `role_family` (not null; `other` ≤ 40 %), `country` unknown ≤ 25 %.
- A held run keeps the last good marts published, appends `status: held` with reasons to `runs.jsonl`, and opens or updates a `pipeline-alert` issue. Its bronze is still stored, because it is raw truth, and the next run loads it before its own day (every unpublished day since the last published snapshot, once each, in date order), so a closing confirmed on a held day is confirmed once, on that day. `jobpipe release-hold --date D` lets a human accept a held run, for example a genuine mass closing.
- Contracts: public marts use dbt `contract: {enforced: true}` with declared column types; a breaking change needs a new model version (see `docs/data-contracts.md`).

## D-013 Dashboard

The colours and fonts below were replaced by the light system v1 on 2026-11-21 (D-018).

Static HTML generated by Python (`jobpipe.site`), with charts drawn as inline SVG at build time, so no client-side charting library or external script is needed. A small inline script only handles tab switching, and the page works without it. Fonts are self-hosted WOFF2 subsets of Instrument Sans and IBM Plex Mono (both SIL OFL 1.1), from the @fontsource npm packages. Colours come from the brief, and every text/background pair is checked for ≥ 4.5:1 contrast in a unit test (`tests/test_site.py`). The dataviz palette validator, run on teal vs amber over the panel colour, passes CVD separation (ΔE 13.4 protan) and contrast. It flags both colours as brighter than its dark-mode lightness band; they are the brand colours from the brief, so they stay, and every two-series chart also carries a legend and a table view. Charts are mostly single-series teal, and amber marks the thing to look at (data roles, closed roles).

## D-014 Board selection rules (approved 2026-11-03)

Selection runs in `jobpipe.recon.select` over `checks/results/recon-verify-001/verify.csv`:
1. HTTP 200 with ≥ 1 listed job and ≥ 1 US job.
2. Mostly US: ≥ 50 % of jobs with a known country are in the US, and the country is known for ≥ 50 % of jobs.
3. Tech company: ≥ 40 % of titles match the broad tech-title signal. At 20 %, clearly non-tech organisations got in (a civil-liberties NGO, a sports league, a live-events company). At 40 %, the companies at the boundary are tech companies (Datadog, Samsara, Rubrik), and 2,054 boards still pass, so the 1,500 cut still applies.
4. Companies only: staffing/recruiting agencies, job aggregators (VC or venture-studio portfolio boards, talent pools, placement boards) and test/demo boards are dropped. Narrow name rules catch the obvious cases; a manual review of the kept list is recorded in `seeds/exclusions.csv`. A company's own board named "X Careers" or "X Job Board" is not an aggregator. Separately branded subsidiaries with their own board (e.g. Samsung Semiconductor vs Samsung Research America, the Fanatics business units) count as companies.
5. One board per company (normalised company name, plus the reviewed same-company pairs in `seeds/exclusions.csv`). The board with more open jobs wins, and the other is listed as dropped ("duplicate: …").
6. At least 1,000 companies, target 1,500, all three providers represented. 2,665 → 2,054 boards passed rules 1–5, and the 1,500 with the most US tech roles were kept: Greenhouse 779, Ashby 669, Lever 52. Lever is small because the Common Crawl index returned few Lever pages (see `docs/incidents.md`).
7. Display names: the Greenhouse API returns a company name, but Lever and Ashby do not. For those boards the name comes from the YC directory when matched, otherwise from the board name (CamelCase split, domain suffix and corporate suffix dropped, known endings such as "ai" or "health" split off). A reviewed list in `seeds/company_names.csv` fixes brand casing (OpenAI, 1Password, ClickUp …).

## D-015 Run ledger is append-only

`public/runs.jsonl` keeps every attempt (failed, held and published), one line each. `status.json` counts the final attempt of each run date for `runs_published`, `runs_held`, `runs_failed` and `missed_runs`, and reports `attempts`, `failed_attempts` and `held_attempts` separately, so a re-run never hides an earlier failure. The first day's three attempts (failed, held, published) were restored from git history when this changed.

## D-016 README, visuals and portfolio polish (2026-11-04)

**Generated README.** `README.md` is rendered from `templates/README.md.j2` by `jobpipe readme` in every daily run (after publishing, and also after a held run, so the run log and badges stay honest). Numbers come from `public/` (status, run log, summaries) and `seeds/boards.csv`. Growing numbers in the badge row (last run, days running, missed runs, rows today) are shields.io endpoint badges reading `public/badges/*.json` from the public repo. The renderer refuses to write a README that contains template syntax, HTML comments, empty links or placeholder words (`readme.check_rendered`, tested). The public URLs live in `templates/readme.yml`.

**Second-source check.** Every run re-reads 30 random Greenhouse and Lever postings from the official single-posting endpoint and compares title and location (`ingest.spot_check`). Ashby has no single-posting endpoint and is excluded. A posting that disappeared in between counts as "gone", not as a mismatch. The README reports matched/checked.

**Visuals** (`src/jobpipe/visuals/`), regenerated every run: `hero.svg`, `pipeline.svg`, `maintenance-loop.svg`, `data-roles.svg`, `dbt-lineage.svg` and the 1080×1080 `hero-square.svg` behind the LinkedIn video.
- Fonts: WOFF2 subsets of only the glyphs each SVG uses, base64-embedded (fontTools + brotli). Each SVG is 19–32 KB.
- Motion: CSS animation only, 8–10 s loops. The final frame is the default state, so it doubles as the still image. `prefers-reduced-motion` shows the final frame (verified with Playwright by inlining the SVG, because Chromium's emulation does not reach images).
- Logos: from Simple Icons, used only for tools the repo uses (`assets/LICENSES.md`). dbt has no Simple Icons logo, and the job boards are data sources rather than tools, so all of them are plain text.
- Exceptions to the "≥ 22 px in a 1000-px viewBox, ≤ 3 data rows" rule:
  - `data-roles.svg` has 4 bars, because the brief names four data roles.
  - `dbt-lineage.svg` is an engineering diagram 1,670 px wide with 26 px labels (1.6 %), and it sits inside the engineers' section.

**Dashboard image.** `assets/dashboard.png` is the top of the real dashboard at 2×. The daily workflow refreshes it on Mondays (or when it is missing) rather than every day, because installing a browser costs about a minute of Actions time per run on a 2,000-minute monthly budget.

**Added beyond the brief** (what a top data or scraping portfolio repo usually has):
- `LICENSE` and a data licence note for the compiled metadata, since each posting belongs to its company and is linked (current terms in D-019; the first terms are in `LICENSE-HISTORY.md`).
- `CITATION.cff` and a Hugging Face-style dataset card (`docs/dataset-card.md`, rendered every run and uploaded as the HF README).
- `SECURITY.md` with a contact and the opt-out promise, plus a "Data removal request" issue template.
- An internal link checker in CI (`scripts/check_links.py`).
- `docs/repo-settings.md` (About text, topics, settings to switch on after publishing).
- A social preview image and a LinkedIn video (`scripts/render_media.js`).
- A machine-readable incident log with plain-words fields (`docs/incidents.md`), which the README and the maintenance visual read.

`.gitleaks.toml` keeps the default gitleaks rules and allowlists exactly one pattern: `"posting_key"` / `"company_id"` followed by 32 hex characters. These are MD5 surrogate keys of public identifiers, and their entropy trips the generic-api-key rule.

Not added on purpose: Dependabot. It would open pull requests and spend CI minutes while the repo is private. Enable it after publishing if wanted.

## D-017 Review fixes: still frames, phone sizes, neutral commit rule, fresh public repo (2026-11-04)

- **Still frames.** An SVG loaded as an image is not reached by Chromium's reduced-motion emulation (measured: `<img>` evaluates `no-preference` even when the page emulates `reduce`). Some README renderers also capture at t = 0. Two fixes:
  - Every animation now starts on its final frame, through a negative `animation-delay` (`visuals.base.start_on_final_frame`), so any capture at t = 0 shows the result.
  - The reduced-motion block pins every animated element to its final state: beat opacities, rows, bar transforms, stage outlines (`final_state_css`).
  - `tests/test_visual_frames.py` renders each SVG in Chromium with `reduce`, and again at t = 0 without it, and checks the last beat, full bars, lit outlines and the real result number. With the fixes reverted the test fails. CI installs Chromium for it.
- **Phone sizes.** In a 1000-px viewBox, headings are ≥ 36 px and row/body text ≥ 30 px. Hero beat 2 is now a heading, a "3 job boards → check + clean → one table" line and three full-width real rows. The lineage graph uses 44 px headings and 30 px labels in a wider viewBox; it remains the documented exception for the engineers' section.
- **Second-source line** always shows the latest real result ("Latest run (date): N of M matched"), taken from the newest run that ran the spot check. Without such a run the line is omitted, never filled with placeholder text.
- **Badges** use shields.io's default flat style, to match the sister repo.
- **Commit rule, tool-neutral:** no trailers except `Signed-off-by`, and no "Generated with" footer. One implementation (`scripts/commit_guard.py`) backs the hook (removes such lines), the CI check (fails on them) and `tests/test_commit_guard.py` (neutral examples such as "Reviewed-by: A").
- **Publishing** is a fresh public repo `job-postings-pipeline` with a clean `main`, not a rename of this one. It also copies the release assets, so history continues. Steps are in `docs/publish-checklist.md`.

## D-018 Light system v1 and the SteadyData brand (2026-11-21, owner's brief)

- **Brand.** The repo is a public proof project of SteadyData; Siddharth Kumar appears as its founder. Contact and opt-out move to hello@steadydata.co. The README call to action, the FAQ, the dashboard header and footer, `CITATION.cff`, `pyproject.toml`, the dataset card, `SECURITY.md` and the issue-template contact link all carry the same wording as the sister repo `ecommerce-price-monitor`: free sample of up to 1,000 rows within 48 hours, then a fixed quote; Excel, CSV, JSON or Google Sheets, daily or weekly; no sales calls, everything by email. The dashboard stays at siddharthkumar.com/job-postings-pipeline/.
- **Palette.** Page `#FFFFFF`, alt sections `#F3F8F7`, cards `#FFFFFF` with border `#E2EAE8`, radius 14 px and a soft shadow; headings `#0B1416`, body `#3D4B49`, muted `#5F716E`; accent `#0B7468` (hover `#095E55`, soft `#E3F3F0`); data `#0E8A7D` (good / verified) and `#D98E14` (change / look here). Measured contrast on white: ink 18.7, body 9.1, muted 5.2, accent 5.7; on `#F3F8F7` muted is 4.8. `#0E8A7D` (4.2) and `#D98E14` (2.7) fail 4.5:1 as text, so they colour marks only, and every look-here mark has a direct text label (the "data role" tags, the "held or failed" label, the line end labels). Tests: `tests/test_site.py`, `tests/test_readme.py`.
- **Fonts.** Plus Jakarta Sans (400/600/700, tabular numbers) for all text, IBM Plex Mono 400 only for IDs and code. Instrument Sans and Plex Mono 500 are removed. The SVGs embed base64 WOFF2 subsets that keep the `tnum` feature.
- **Visuals.** One idea each; in the 1000-px viewBox headings ≥ 36 px and row text ≥ 30 px. `dbt-lineage.svg` is now four layer cards with the real number of inputs and models per layer and the number of dbt tests, read from dbt's manifest, instead of a 2,130-px graph with small labels. The pipeline visual shows the Hugging Face logo only once a run note says the upload happened (today it is skipped while `HF_TOKEN` is unset). The video plays the hero from its first beat and holds the final frame; the SVGs themselves still start on the final frame for still previews.
- **Schedule honesty.** The daily cron is 07:41 UTC, but GitHub's scheduler started the run 6.6 to 10.1 hours late on each of the 14 days from 7 to 20 November 2026 (median 8.3 h; Actions API `created_at`, matching `started_at` in `public/runs.jsonl`). Every day was still delivered. The README and dashboard therefore say "Daily runs delivered: X of Y", state the measured delay from the run log, and no longer say "every morning at 07:41 UTC". There is no on-time counter; if one is added, it starts from the first on-time trigger and is labelled with that date.

## D-019 Noncommercial licences (2026-11-27, owner's decision)

- **Code:** PolyForm Noncommercial License 1.0.0 (`LICENSE`, SPDX `PolyForm-Noncommercial-1.0.0`). **Data:** CC BY-NC 4.0 with attribution to SteadyData (`LICENSE-DATA.md`, SPDX `CC-BY-NC-4.0`, Hugging Face `cc-by-nc-4.0`). Commercial use or a managed feed: hello@steadydata.co. The earlier terms and the commit where they ended are only in `LICENSE-HISTORY.md`.
- **Where it shows:** README licence section and two licence badges, `CITATION.cff` (software and dataset reference), the dataset card (front matter and text), `pyproject.toml`, `assets/LICENSES.md` and the dashboard footer. README and dataset card are generated, so the wording lives in `templates/README.md.j2` and `templates/dataset-card.md.j2`; editing only the rendered files would be undone by the next daily run.
- The pipeline is called source-available, not open source, because a noncommercial licence is not an open-source licence. `tests/test_licenses.py` fails if an old licence name appears anywhere else.


## D-020 One number, one name: "open roles" (2026-11-28)

- **Problem.** The run of 2026-11-27 showed three different numbers called "open roles": the dashboard headline 63,282 (`fct_job_postings.is_open`), the "Open roles per run" chart 62,949 (postings listed in the run) and the provider chart 63,106 (open postings on boards read OK that day only). The README said "The full table has 63,282 rows today" next to a "rows today 62,949" badge. Each was right by its own definition, but together they looked like an error.
- **Definition.** "Open roles" is always `fct_job_postings.is_open` on the latest run (not closed, D-011). It splits exactly into three parts, computed by `publish.open_roles()` from the warehouse: **listed today** (in `int_postings_daily` for the latest run), **missing once** (not listed, board read OK: the first miss, closed only after a second) and **on boards not read today** (not listed, board not read OK: a failed read is never a miss). On 2026-11-27 that is 62,949 + 157 + 176 on 11 boards, as far as the published figures show (the provider chart's 63,106 minus 62,949, and 63,282 minus 63,106).
- **Changes.** The dashboard shows the line "<open> open = <listed> listed today + <missing once> missing once (closed after a 2nd miss) + <unread> on <n> boards not read today" under the headline figures; the README ("What changed today") and the dataset card show the same line, read from the new file `public/summary/open_roles.json` (written by every published run, left out until then or if it belongs to another run). The per-run trend charts are renamed "Postings listed per run" (the exact per-run history of the open count would need a lifecycle replay per date). The provider chart and the top-companies table count every tracked board, so the provider bars add up to the headline. The age chart states its n. "Boards read in the latest run" comes from the latest run's board reads, not from each board's last status. The hero and alt texts say "open roles" instead of "open jobs".
- **Public names stay.** `status.json` keeps `jobs_tracked` (open roles) and `rows_today` (listed today); the badge files keep their names, and only their labels change: `jobs-tracked.json` now reads "open roles" and `rows-today.json` "listed today". The README shows the open-roles badge. `open_roles.json` is a new file (additive). The `is_open` description in `docs/data-contracts.md` said "listed on the latest run", which was never what the column held; it now states the D-011 meaning. The data did not change.
- **Test.** `tests/test_open_roles.py` builds the fixture warehouse with all three parts non-zero, builds the dashboard, badges, README, dataset card and hero from it, and fails if any figure labelled "open roles" differs from the headline, if the parts do not add up, or if the provider or role-family bars do not sum to it. It also checks the committed README against `public/status.json`.

## D-021 Dashboard on jobs.steadydata.co (2026-12-13, owner's decision)

- **Address.** The dashboard moves from the owner's founder site (siddharthkumar.com/job-postings-pipeline/) to https://jobs.steadydata.co/ (GitHub Pages custom domain; CNAME `jobs` at the steadydata.co DNS host; domain verified on the account). GitHub forwards the old address.
- **Why.** Owner, 12-13 Dec: the business site carries the business; the founder domain is only the founder's page and is named nowhere in SteadyData's public proof.
- **Changed.** `PAGE_URL`, `templates/readme.yml`, README, CITATION.cff, pyproject `Dashboard`, the user agent contact (`+https://steadydata.co/bot`), docs/repo-settings.md, docs/maintainers.md, the site test's canonical.

## D-022 On-time trigger: the owner's own cron with `slot: auto` (2026-12-11)

- **Problem.** GitHub starts the 07:41 UTC `daily` schedule 9 to 15 hours late: from 25 Nov to 9 Dec 2026 its runs were created between 04:56 and 22:43 UTC, and 1 Dec 2026 had no run of its own. D-018 states the delay; this decision removes it.
- **Trigger.** The owner's own cron calls `POST https://api.github.com/repos/siddharthkumarx/job-postings-pipeline/actions/workflows/daily.yml/dispatches` with the headers `Authorization: Bearer <token>` and `Accept: application/vnd.github+json` and the fixed body `{"ref":"main","inputs":{"slot":"auto"}}`, in UTC at `41 7 * * *`. The token is fine-grained, this repository only, Actions read and write, 90 days, and never in the repository: `config/trigger.yml` holds only its expiry date (`token_expires`). Setup and test: `docs/maintainers.md`, "On-time trigger". The design is the one of the owner's public monitor `siddharthkumarx/cross-store-price-comparison` (its D-019), with this repository's run log, statuses and run-date rules.
- **Gate** (`jobpipe.schedule`, the `slot` job of `daily.yml`). One slot; `CRONS` equals the cron line of `daily.yml` (tested). A slot can be filled from its time to the end of its UTC day, by a daily run that is published or held; a failed run leaves it open, so a later event retries it. Inputs:
  - `auto`: the slot within 10 minutes of now, before or after; with none, skip with a one-line reason and no run. A dispatch up to 10 minutes early waits for the slot. The run logs the resolved slot, not `auto`.
  - an explicit slot time (such as `2026-12-11T07:41Z`): the same rule, while the slot is open.
  - `check`: runs nothing; it proves that the trigger and its token work.
  - empty: a manual run, as before, in any `mode` (`run`, `backfill`, `rebuild`, `release-hold`). A slot dispatch needs `mode` `run`.
  - GitHub's `schedule` event runs only an open slot that no run has filled. At most one pipeline run fills a slot: the late schedule event and any later dispatch find it filled and skip with a one-line reason. If the gate itself fails, the pipeline runs (a `check` never does).
- **Watchdog** (`watchdog.yml`, 10:11 and 15:11 UTC; `WATCHDOG_CRONS`, tested). If the open slot has no run and no daily run is queued or running, it dispatches `daily.yml` with that slot and `by=watchdog`, opens or updates a `pipeline-alert` issue and fails, so GitHub emails the owner. Its own schedule can be late too; after the slot's UTC day it does nothing.
- **Run log.** Every daily run from now on records `event` (`schedule`, `workflow_dispatch`) and, when the gate named a slot, `slot` = `{at, by, timing}`: `by` is `trigger` (the on-time trigger), `watchdog`, `manual` or `schedule`; `timing` is `on_time` only for `by` `trigger` and a start within 2 hours of the slot, else `late`. Earlier lines are never rewritten.
- **Accounting.** `status.json` gains a `schedule` block: from the first slot the trigger dispatched (`on_time_since`), each slot is on time, late (GitHub's schedule event, the watchdog or a manual run), held or missed, with counts and the latest late and missed slots. Before that slot all counts are 0 and `on_time_pct` is null. Runs before it are not re-judged, and days running and missed runs keep their run-date definition (D-015). The `on-time` badge ("on time since <date>: N of M") appears in the README from that slot on.
- **Delay sentence.** The README and dashboard sentence on GitHub's delay now covers the last 14 days before the trigger, as recorded: a day counts as delivered when a daily run published its run date, and the delay is that of its first published run that started at or after 07:41 UTC. It used to say "every one of those days was still delivered", which was no longer true after 1 Dec, and counted the 2 Dec run that started at 04:56 as 0.0 h late; it now states the delivered count and leaves such runs out of the hours.
- **Token expiry.** From 14 days before `token_expires`, or while it is not set, the daily run opens one `token-expiry` issue; it closes the issue once the date is further away.

## D-023 Boards that are gone, and ids that are not the job (2026-12-23)

- **Problem.** A storm of 60 made-up days (docs/reviews/jobs-storm-1223.md) and the 46 real ones showed the same four errors. A board that answers 404 for good is never read again, so its roles stayed open for ever: 811 roles on 22 boards on 2026-12-22. The same boards pull down the "≥ 90 % of boards read" share of D-012 by about 1 board every 2 days: by May 2027 it would have held every day. A provider can give the same job a new id: 1,413 times in 46 days, each counted once as closed and once as new. And it can use an id again for another job: 22 times, each shown with the first job's dates.
- **Gone boards.** A board is gone from the first run at least 7 days after its first 404, when it answered 404 at least twice and was not read OK in between. A provider that answers 404 for half of its boards or more is out of order, and none of its boards is gone. Timeouts, blocks and server errors never make a board gone. A board taken off `seeds/boards.csv` is gone from the next run on (the opt-out promise). A gone board that is read OK again is back.
- **Their roles** are neither open nor closed: `is_open` is false, `closed_on` stays null, and the new column `board_gone_on` says from when. They leave "open roles", the weekly counts and the share of boards read, and they are never counted as closed. The daily flow check gains two terms: open today = open before + new + first fetch + reopened + back − closed − on gone boards.
- **Gate.** "≥ 90 % of boards read OK" leaves out boards that are gone, and nothing else: a day on which a tenth of the living boards cannot be read is still held. New: a run is held when the tracked list lost more than 10 % of its boards since the last published run (a list cut short).
- **The owner is told.** Every published run lists the boards that are gone (D-024).
- **A job with a new id** keeps its first `posting_key`, `first_seen` and history when an id is gone and, on the first or second successful fetch without it, the same board lists a new id with the same title, place and text (`description_sha256`). It is then neither closed nor new. Anything less alike is another job.
- **An id used again** is another job when title, text and role family changed, the publish date is newer (or the first job had none that can be true), and the two titles share no word that names the work (or the place changed as well). An edited title stays the same job. Rules and exceptions are in `int_posting_keys`.
- **Past days keep their numbers.** Weekly open roles are the roles that were open on the last run of the week (as the contract always said), read from `int_posting_spans`; they used to be the postings listed that day. Closings per run come from the same table, so a posting that comes back later no longer lowers the count of the day it closed.
- **What cannot be true is left out**: a publish date before 2000 or later than tomorrow, pay of 0 or without a currency, "$10 - $20 billion" as pay. Pay with "from" above "to" is put in order. An answer that is JSON but not a job board is a failed read, not an empty board.
- **Places.** The first country named counts when a line names several. "Georgia" alone is unknown (a country and a state), "Latin America" is a region (`XX`), "Vancouver, WA" is in Washington. The provider's own country field wins over the text, unless the text is a country and nothing else. On the 61,439 roles of 2026-12-22 this changes the country of 316: 240 were wrong, 76 were empty.

## D-024 A run that survives its surroundings (2026-12-23)

- **Problem.** In the storm of made-up days (docs/reviews/jobs-storm-1223.md) most lost days had nothing to do with the job boards. A state file uploaded by half stopped every run until somebody deleted it. A run that could not read the exchange rates, or restore its history, ended before it had stored the day's boards. A death while the results were written left a page with numbers of two days. The warehouse copy grew by 14 to 15 MB a day and would have reached GitHub's limit of 2 GiB per file in April 2027; from then on every finished day would have been thrown away.
- **Order.** The boards are read and stored first. They cannot show the past; everything else can be done again.
- **Uploads** are confirmed: GitHub must report the full size and the state `uploaded`. An upload that broke off is removed and made again. The old file goes only when the new one is complete, and a file that a dying run left under its temporary name still counts.
- **Nothing read back is trusted.** A stored day is used only when both files can be read to the end, hold that day, and every board read OK has as many postings as its log line says. Else the day is left out and reported, never guessed. All 46 real days pass. A file that is there but that GitHub does not hand over now (a limit, an outage, a broken connection) is something else: the run ends as failed and the watchdog starts it again, because a history built without that day would stay without it.
- **The history** is one file, `history.tar`: the four tables that the daily run adds to, sorted and compressed, together with their state. It is 49 MB for 46 days (the whole warehouse was 682 MB) and grows by about 1 MB a day. When it is missing or damaged, or was made with other rules (`state.rules_id`: place rules, taxonomy, the SQL of those tables), the run rebuilds it from bronze. When it cannot be stored, the day is still published; the next run loads that day again. The file before it stays as `history-previous.tar` and is read first when `history.tar` is gone or damaged, so a stored day that went bad earlier is not lost with it.
- **Exchange rates.** When the ECB cannot be read, the newest stored rates are used. After 7 days without a new rate the owner is told.
- **Publishing in one step.** All public files are built in a folder aside, and take the place of the old ones only when everything is done and uploaded. The commit goes on top of whatever was pushed meanwhile; on a conflict the run's own files are written again and the run log keeps the lines of both sides (`jobpipe.deliver`).
- **The gate remembers.** The limits of D-012 compare with the last published run in `runs.jsonl`, so they also work on the day the history had to be rebuilt.
- **Months.** A day that is published late also reaches its own monthly file: 31 December read on time and published by the run of 1 January is in the file of December.
- **The owner is told.** A published run lists what needs a look (`warnings` in `runs.jsonl`): boards that are gone, a stored file that is missing or damaged, a history that cannot be stored, old exchange rates, a day without any run. `daily.yml` keeps one issue with the label `pipeline-notes` for it, comments only when a line is new, and closes it when nothing is left. A run that was killed is logged as failed by the next step of the workflow, and a push that never works opens an alert.
- **After midnight.** When GitHub starts yesterday's schedule event after midnight and nothing had filled yesterday's slot, the event runs for the new day (D-022 skipped it, so a schedule that is always that late would never have run at all).
- **`jobpipe run` reads today only.** Another date is refused: the boards would answer with today's roles. Stored days are for `backfill`.
- **A day keeps its best result** in `status.json`: a second start that fails after the day was published takes nothing back.

## D-025 Answers that are not believed (2026-12-23)

- **Problem.** A reviewer who had not seen the code before invented bad days until a wrong number was public (docs/reviews/jobs-storm-1223.md). Most of them were answers that look right: a list cut short, a list of another company, a field with a new name, the lists of many companies cut at once. Every job such a list lacks was counted as closed, and as reopened when the provider was well again.
- **One answer** counts as a failed read, which never closes a role, when it is not a job board, when it lists less than 90 % of the total that it names itself, when more than half of its ads cannot be read, when a redirect ends at another tracked board, when it cannot be unpacked, or when it is not complete after three times the time limit. Whatever goes wrong with one board fails that board and never the run.
- **Many answers of one provider.** When more than 10 % of a provider's boards, and at least 5, list less than half of what they listed the time before, the provider is at fault and not all those companies. These lists count as failed reads until the board lists half of its old number again. `stg_board_runs.answer` keeps what came, `status` says whether it is believed. The rule is part of the history, so a rebuild decides the same. On the 46 real days at most 2 % of a provider's boards fell like that on one day, so no stored day changes. If such a fall is ever real, the roles stay open and the owner is told every day, until the owner decides.
- **Gate.** The ±35 % limit of D-012 now also holds for each provider alone (from 200 postings on, over the boards read both times). The total hardly moves when one provider breaks: without any Ashby posting it falls by 27 %.
- **A day held for such a jump stays out of the history** until `release-hold` publishes it. Until now the next published run loaded it like any other held day, and its false closings became public one day late. The run names the day every time.
- **The owner is told** of boards that nobody could read for 7 days (a 401, HTML in place of JSON), of doubted lists, and of a host that refused us in the middle of a run.
- **Repairs by hand.** A second start of a day that reads fewer boards than the first keeps the first read. A `backfill` without a stored history also loads the days after its range, so the page never goes back to an older day. A `rebuild` refuses to drop a day that only the history still has.
- **Pay.** A "$" alone is not read as US dollars for a job in a country that writes its own money with it (Canada, Australia, Mexico, Singapore, Brazil and others): the pay stays empty. Bonuses, stipends, budgets, quotas and deal sizes are no pay, an amount without a unit above $100 is no hourly pay, and a currency we do not know leaves the pay empty. A range that we read differently from the same text is no longer reported as "edited by the company".
- **Places.** "Stuttgart, DE", "Tel-Aviv, IL" and "London, CA" are read with the city, not the code alone; "New South Wales" is Australia and "New England" the US; Canadian provinces are known.
- **Long fields** are cut to their limit. Until now the whole ad was set aside, and an ad that outgrew a limit counted as closed.
- **Opt-out.** One line in `seeds/removed.csv` takes a company out of every table and every monthly file, of all days, on the next run (docs/maintainers.md). A line taken off `seeds/boards.csv` only stops the reading.
- **Monthly files** hold each job as of the run that wrote the file last; the file says so itself (`as_of` in its metadata). A December job that closed in January is shown as closed in a December file that was written again in January.

## D-026 The monthly files on our own address (2026-12-28)

- **Problem.** GitHub's robots.txt closes `/*/*/download/*`, the address of every release file, to all crawlers. The SteadyData actor that searches this table keeps to robots.txt, and GitHub's API gives 60 answers an hour to all who share an address.
- **Now.** Every published run also puts this month's file and the three before it under `data/` of the dashboard: `https://jobs.steadydata.co/data/job_postings_2026-12.parquet`. `data/index.json` names them with size and SHA-256, next to the day and the counts of `status.json`. GitHub Pages swaps the whole site in one step, so index and files always belong together.
- **All of them are written again every day**, from the same history. A job last seen on 31 December that closed on 2 January is shown as closed in December's file here; the file on the Releases page keeps the state of the run that wrote it last (D-025).
- **Not in git.** The files are part of the Pages artifact only, about 6 MB a month's file. When they cannot be made, the day is published without them.
- **License** as before: CC BY-NC 4.0 (LICENSE-DATA.md).

## D-027 An engineer is a software engineer only when the title says so (2026-12-29)

- **Problem.** Rule 125 gave every title with "engineer" or "engineering" that no other rule took to `software_engineer`: 6,906 of 13,617 on 2026-12-28. "Systems engineer", "production engineer", "build engineer" and "release engineer" went to `devops_sre`, also at makers of rockets and cars. "Member of Technical Staff" read as the level staff, "Chief of Staff" as an executive.
- **Now.** Taxonomy `2026-12-29`. New family `other_engineer` ("Other engineering") for those titles. Software needs a word of software: software, developer, programmer, front end, back end, full stack, a language, iOS, Android and a few more; CNC programmers, product developers and developer relations are not software. Mechanical, electrical and RF engineers are hardware engineers, also with a word in between. `devops_sre` needs a word of servers next to "systems engineer", and design release engineers and spacecraft production engineers are out.
- **Effect on the 61,489 open roles of 2026-12-28:** software engineer 13,617 to 6,550, other engineering 0 to 7,225, DevOps / SRE 2,177 to 1,260, hardware engineer 3,685 to 4,232, other 12,057 to 12,193. The four data roles do not change. The median pay of a software engineer in the US moves from $188k to $202k.
- **Second opinion.** A fresh reviewer read samples of every movement and found about 85 titles that were right before; the rules were changed for them. The stricter title rules of the SteadyData actor for US tech jobs, from which the list of languages comes, call none of the other engineers a software engineer.
- **Known and left:** "Member of Technical Staff", "Research Engineer" and "Product Engineer" name no kind and stand under other engineering, also at software companies. Technicians and assistants with "engineering" in the title stand there too.
- **Rejected:** leaving these titles in `other`. It would then hold a third of all roles and say nothing.
- **On the page** the two collecting groups stand last, whatever their size, and the note names the version that the warehouse really used (it was typed into the page before).

## D-028 "Between A and B" is a range (2026-12-30)

- **Problem.** An ad that writes its pay as "between $112,000 and $176,000 a year" was read as one amount, $176,000, the upper end only. Without a unit of time ("the base salary is between ...") the pay stayed empty.
- **Now.** Both ends are read, but only when the words before lead straight into it ("the base salary for this role is between", "you will earn between") or the phrase opens the sentence and names its unit. What customers pay, spend or earn, budgets, equity, commission and bonuses are written the same way and stay out. So does pay by the month, visit or shift when the unit is not one we know. One end of such a phrase is not taken as an amount of its own.
- **Order.** "A - B" anywhere in the ad is read first, exactly as before; "between A and B" and single amounts follow, in the order of the text.
- **Checked** by a fresh reviewer with 223 sentences made to break it: the first version read 24 right salaries wrongly and was not published. This one loses none of the salaries that were read right before, and gives 5 wrong values where the old reader gives 70. Made-up sentences: how often real ads write it this way is not known.
- **Past days** keep what was read on them: ad texts are not stored (docs/method.md). An open job gets its range with the next run, and a range that we read differently from the same text is not reported as "edited by the company" (D-025).
- **The page as bare text.** The labels and numbers of the charts and tiles stood without a space in between, so a search engine read "Software engineer6,548". They stand apart now; the look does not change. A test reads the page without its layout.

## D-029 Where a remote job may be done from (2026-12-31)

- **Problem.** `location_raw` is the first place that a board names, and the ad often allows less: "Remote - United States" above, and in the text a list of the states the company hires in. On 31 December 134 remote jobs were drawn by lot and read against their ads: for 23 of them the first place was wrong or not the whole answer, for 10 of these because the board names more places, for 13 because of the text.
- **Now.** A second file for each published day, `https://jobs.steadydata.co/data/remote_places.parquet`: one row for each open remote job that its board listed that day, with `posting_key`, `places` (all places of the board, in its own order) and `marks`. `remote_places.json` names the day (`as_of`), the number of rows, the version of the rules, the size and the SHA-256.
- **A mark stands for one sentence of the ad that can speak of where one lives, and holds no word of it.** `=US|CA`: the sentence was understood to the last word, it is about the person for this job, and names these areas. `~US`: the right to work there is asked for and nothing else. `-`, `+`, `$`, `?` and `!` with twelve characters and the names in the sentence: a line of names and nothing else (`W` for the whole world); a wish with nothing beside it ("Denver preferred", and not "based in the Midwest, ideally near Chicago"); the pay for this job in those countries, so that it may be open there too; a sentence that was not understood; and one that was not and holds something that can turn its names or shut somebody out: "only", "except", "hybrid", "not remote", "outside", "time zone", "residents", or a place that stands in none of our lists. The twelve characters are a fingerprint (SHA-256 of the board and the sentence in small letters; digits are left out, but not those of "38 states" or "50 miles"), so that a person can note once what a sentence means and find it again the next day. Nobody gets a sentence back out of it; whoever has the ad can see that it is the same one. The names are codes out of our own lists. A town that stands in none of them is written `T:US-MD:?`, because "Jane Doe, MD" looks the same.
- **Every sentence is asked twice.** The rules know families that say nothing about a home (pay, law, perks, the company about itself). A fresh reviewer wrote 1,400 sentences to get past them. Of the 1,225 that can shut somebody out or let somebody in, 546 got no mark: "This is not a remote job.", "We can only run payroll in Ohio.", "Must be in NC.". So `second_look.py` asks the other way round whether a sentence that was called harmless speaks of a home, an office or who may apply. Now 44 of them get none, mostly slips of the pen and hints ("we'd like you to be a train ride from London"). The price: about 4 in 100 of the real sentences that were called harmless now ask for a reader. What his sentences taught is in `tests/test_where_strangers.py`.
- **An empty list means that the ad was read and says nothing about it.** A job without a row was not read: its ad came without text, has more than 40 marks, is longer than 500,000 characters, or is broken so that a part of it would be lost; or its board names more than the 25 places that a posting keeps, or a place that is written like an address and can name a person. A reader of the file has to keep the two apart.
- **The job table does not change**, nor does `index.json`: others read them. The marks are not mixed into `country_code`, `state_code` or `remote_type`.
- **Never worth a lost day.** When the marks or the file fail, the day is published without them, and a file of the day before is never left standing. No ad can hold up the run either: every pattern cuts a text in one way only. Before that, a made-up line of dashes behind "This role" was not done after two minutes, and four more dashes took sixteen times as long. Mail addresses are cut out of the text before anything else looks at it.
- **The rules were tried** on 48,237 sentences of 823 boards, and every sentence with a name and a word of living or hiring that got no mark was read by eye. A change that can change a mark raises `RULES`, because the notes that a reader has made belong to a version.
- **License** as before: CC BY-NC 4.0 (LICENSE-DATA.md).
- **Rejected:** storing the sentences (they are the employer's text, D-001); guessing one place out of the text (a wrong state sends somebody to a job that is closed to him); a new column in the public table (a contract that others stand on, for a thing that most readers do not need).

## D-030 Titles and places, read again after 300 roles drawn by lot (2026-12-31)

- **How it was found.** 300 of the 61,416 open roles of 2026-12-31 were drawn by lot (`random.Random(20270101).sample` over the sorted keys) and read one by one against their title and place. 24 had the wrong job family, 4 the wrong level, 11 a wrong or missing place outside the remote jobs, 1 was remote and shown as on-site. Every verdict is in `checks/results/jobs-audit-0101/roles-300.csv`, every role that a rule moves in the `movers-*.csv` files next to it.
- **Families, taxonomy `2026-12-31`.** Guards, instructors and sellers are not information security. Managers of funds, sites and data entry are no engineering managers, and "Manager, Software Engineering" is one in any word order. A title that says "software engineer" is one, also for robots and devices; embedded and firmware engineers without that word stay in hardware. Technicians, buyers and sellers of hardware are not hardware engineers; engineers of chips and circuits are. A guard, a technician or a behaviour therapist is not in sales, marketing or operations for a word beside the job ("Commercial HVAC Service Technician", "Board Certified Behavior Analyst"). An integration engineer of software is a software engineer, one of vehicles and systems is an other engineer. "Mechanical Engineer - Forward Deployed" stays in hardware. IT engineers and administrators are IT support. Counsels and compliance officers are legal, accounts payable is finance, partner managers and account directors are sales, program and project management is operations.
- **Levels.** An assistant to a chief is no chief. An architect of solutions, sales or customers has the level that the title says and none by itself. Every other architect is under staff and principal, a senior or lead one too, because a plain one is; a junior or associate one is not. Grades V and VI, and 1 to 4, are read.
- **Places.** What boards write after the state no longer hides it: "Red Oak, TX.", "Dublin, CA (HQ)", "Meridian, ID 83642", "Arvada, CO - US". "US | Illinois | Chicago" is read. Of several cities the first one named counts, not the first one of our table, as the contract says for the country. The state goes with it: "San Francisco, New York" is San Francisco in California. "New York City", "NYC" and "New York" are one city, "Washington DC" is Washington.
- **Remote.** A title with "(Remote)", "- Remote" or "REMOTE" at its end is remote when the board says nothing itself, before the ad text is asked and before a named city makes it on-site (`remote_type_source = title`). "Remote Sensing", "Remote Vehicle Assistance", "Remote-Eligible" and "Hybrid-Remote" are not.
- **Spaces.** 73 titles held no-break or other spaces that the rules do not see. They are plain spaces now.
- **Effect on all 99,370 roles (61,416 open):** family 4,976 (3,226), level 1,155 (704), place 1,691 (1,065), remote or not 202 (125). The number of open roles stays 61,416. Open roles before and after: software engineer 6,513 to 6,758, other engineering 7,220 to 6,889, hardware 4,258 to 3,838, security 1,949 to 1,657, engineering manager 1,071 to 1,266, data engineer 383 to 393, ML engineer 1,354 to 1,416, no family of its own ("other") 12,247 to 12,343.
- **Two roles change more.** A board gave the number of one job to another. Whether it is another job is decided with the family (D-023), so one role is now a new one, and one is no longer two.
- **Places of remote jobs** have a decision of their own (D-029). A place text with the word "remote" is read as before, and a test holds that.
- **Known and left:** cities outside the US that are not in our list ("Milano"), 479 open roles, remote jobs aside, with a place text and no country, "SOC Engineer" and "Security Specialist" (the title does not say which kind), managers of sales and demand (no level for them), "Mechanical Engineering Technician" and the like, which stay in other engineering (D-027).

## D-031 The company's name, not the name of its job board (2026-12-31)

- **Problem.** Greenhouse returns the name of the board, and some companies write more into it: "Rubrik Job Board", "ATOMS Careers page", "Five Rings LLC - Careers", "Bluestaq US External". For Ashby and Lever the name comes from the web address, which gave "Monarchmoney" and "Sek AI".
- **Now.** `jobpipe recon-select` takes such an ending off, and `seeds/company_names.csv` holds 70 more names, each read by eye; the companies' sites were not asked. `seeds/boards.csv` and `docs/sources.md` are written by that command again, from the stored results of 2026-11-04 and with no request. 89 names change (3,239 roles, 1,895 of them open); the 1,500 boards are the same ones, with the same counts.
- **Picking and showing are two names.** Boards are compared by the name as the source gives it (`listed_name`), so a better name to show never changes which companies are tracked.
- **Two boards, one company.** Tenstorrent and Rithum have two boards each in the list. The company counts once.
- **Two companies, one name.** Tempo of San Diego (`tempo`) and Tempo of tempo.xyz (`tempo-xyz`) are two. Companies are counted by name, so the second one is shown as "Tempo.xyz". A test holds that no other two boards share a name.
- **Not judged:** "SpaceXSI" (the board `xai`, gone since 9 December), "Air" and "Everpure" (the board `purestorage`) are the names that the boards give.

## D-032 A label says what was counted (2026-12-31)

- **How it was found.** `scripts/recount.py` counts every public number again from the stored daily files, by a way of its own: it imports nothing of this project. It also reads every job of the monthly files against the ad as it was stored, looks for files, rows, keys, tiles and charts that are gone, and measures the bars. On the page of 2026-12-31 and its README, card, pictures and files, 90 numbers and lines were wrong or did not agree with their label. The totals of open, new and closed roles did.
- **Companies.** "61,416 open roles at 1,500 US tech companies" named the job boards on our list. 1,446 companies had an open role that day, 1,465 of the 1,500 boards still existed and 1,461 were read. Each place now says which of them it means. New key `companies_hiring` in `status.json`, `runs.jsonl` and `open_roles.json`; all old keys stay.
- **Halves are rounded up.** Python rounds $182.5k to $182k and $183.5k to $184k. 15 amounts were $1k too low. One function does it now for every place (`jobpipe.plain`).
- **Dates, not "today".** The page stays the same until the next published run, so it names the day of its numbers.
- **One name, one thing.** The pay of data roles said "US" next to numbers of all countries; both are named now, and `data_roles_current.csv` has a column of its own for US pay. New and closed roles of the first runs are "–", not 0: nobody can know them. Ages of roles are cut off by the start of our own history, and the page says so.
- **What the page did not say, and says now:** how many ads repeat company, title and place of another one (they are not merged: 847 of 61,416), that some ads are open applications, that part-time pay is turned into a full year, and that the publish date can be a later edit.
- **A buyer on a phone.** No column is hidden: the text of a cell wraps. Bars of one chart share one scale. Lists longer than 10 are folded and the fold says how many there are.
- **Salaries are those of all roles seen, open or not.** The page showed them next to the open roles and did not say so. It says so now, in the heading of the charts and below it.
- **The list is not all tech.** The rule of D-014 (half of the jobs in the US, 40 % technical titles on the day of picking) let in a therapy provider and a security service. The page and the card say so. The list itself is the owner's decision and stays.
- **How late the runs start.** The sentence took runs that were started by hand for runs of GitHub's scheduler. It counts the scheduler's own ones now and names the others: 10 runs, 5.9 to 9.5 hours late, and 4 by hand.
- **Pictures** that a program draws once (`og.png`, `social-preview.png`) hold no number any more.
- **What a second count cannot see.** It checks numbers, names, rows and lengths. A sentence without a number is read by people only.
- **Rejected:** counting companies by board. Tenstorrent and Rithum have two boards each and would count twice.

## D-033 What a run could not see is said in one sentence (2026-12-31)

- **Problem.** On a bad day the page looked like on a good one. A missed day made the next day's new roles look like a jump, a provider that did not answer left its old roles without a word, and a held run left the page of the day before without a sign.
- **Now.** `jobpipe.day` counts for the newest run which boards were read, not read, doubted (D-025), gone (D-023) or back, and how the open roles got from the run before to this one. The daily run writes it to `public/summary/day.json`; the page and the README say it in the same sentences, at the top when it changes how the numbers read (from 1 % of the boards, or 10 % more or fewer open roles). On a normal day there is one line that adds up: open before + new − closed = open now.
- **No number that nobody counted.** A first run shows no new roles, the first two no closed ones, and after a gap the sentence says for how many days the number stands. When the numbers do not add up, the page says that.
- **Held, failed and late runs.** The page is not published again on such a day, so it cannot say it by itself. It always names its day and when the next run is due. A script of a few lines compares that with the reader's clock, and 2 hours after the due time it says that the run is late or was held back, and after more days how many runs are not in. Without scripts the line with the dates stands there. The README is written on such days and names the run.
- **A day that was held is not a day without a run.** The sentence reads the run log: a day that nobody ran, one that failed and one that was held back are three things, and each is named as what it was. A held day that is loaded later says that it was never shown and that its roles are counted now.
- **A day is lost only when it is over.** `release-hold` and `backfill` write the status file too, and they counted the current day as missed before its run was due.
- **A damaged `day.json` costs a sentence, not the README.** It counts as missing, with a line in the log.
- **No gate changes.** The limits that hold a run (D-012, D-023, D-025) are what they were.
- **Rejected:** publishing the page again on a held day. It needs the monthly files of the last good run, which are not in git (D-026), so a mistake there could take the downloads away on the very day something is wrong.

## D-034 An ad with several pay ranges says so in its row (2027-01-02)

- **Problem.** "$184,000 - $230,000 in New York, the Bay Area and Seattle, $163,600 - $204,500 for the rest of the US": the row of this ad had the first range and no sign of the second. Somebody who reads the row for a job in Texas takes the wrong one.
- **How often.** All ads of 100 boards drawn by lot (60 Greenhouse, 40 Ashby, one request each, 2,636 ads): 200 of the 1,626 ads with a pay in their text name more than one range (12 %), and 145 of the 887 with a pay in the job board's own field (16 %). Most of them differ by place or by level; in sales jobs the second is often the total beside the base.
- **Now.** New column `salary_ranges`, the last one of `fct_job_postings`: how many different ranges the ad names for the pay that is shown. Nothing is chosen: `salary_min` and `salary_max` are what they were, the first range of the text or the whole span of the board's own field.
- **What counts as different.** The same range written twice, or by the hour and by the year (2 % room), is one. Equity, bonuses and other money on top of the pay are none. Where a sentence is in doubt the range is not counted, so the true number can be higher.
- **Checked.** The pay of all 2,636 ads is the same with the old and the new reader. One or two ads of each of the 25 boards with several ranges were read: 44 of 44 name more than one.
- **Old days.** A day stored before has no number, and neither has a job that was last read then. The column is null there.
- **Rejected:** taking the range that fits the place of the job (the place of most remote jobs is a country, and many ads name cities that have no state), and leaving the pay empty (one pay in eight would be gone).
