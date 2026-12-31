# Maintainers' guide

Read this first, then `docs/build-progress.md` ("Continue here" is at the bottom of this file).

## Goal

A daily hiring-data pipeline for about 1,500 US tech companies, built from their
public job boards (Greenhouse, Lever, Ashby) and loaded into a DuckDB + dbt
warehouse, with a public dashboard and dataset. It is a public proof project of
SteadyData (steadydata.co), built and maintained by Siddharth Kumar, Founder of
SteadyData. It must show production-grade data
engineering: layers, incremental loads, history, tests and data contracts.
**Every number shown anywhere must come from real runs.**

## Hard rules

### Git
- Commit as `Siddharth Kumar <273157498+siddharthkumarx@users.noreply.github.com>` (repo-local `git config`).
- Commit messages carry no trailers except `Signed-off-by`, and no "Generated with" footer. `.githooks/commit-msg` removes them (`git config core.hooksPath .githooks`; rule in `scripts/commit_guard.py`), and the CI job `commit-messages` fails on any commit that has one.
- Never open a PR. Work on the designated branch only. Small, meaningful commits.
- Every file in git stays under 50 MB (CI guard). Bulk data lives in GitHub Release assets.

### Live checks
- The dev sandbox does **not** call the job boards. Every live call runs on GitHub Actions: change `checks/request.yml` (new `id`, a whitelisted `command`, `params`), push, wait for the `checks` workflow to commit `checks/results/<id>/`, then `git pull`.

### Sources
- Official public job-board APIs only: Greenhouse Job Board API, Lever Postings API, Ashby Posting API. Docs and terms are recorded in `docs/decisions.md` D-001.
- Polite: per-host concurrency cap + delay (Lever ≤ 1 request/s per its robots.txt crawl-delay); retries only on 429/5xx/network errors; honour Retry-After; a block (403, 429 after retries, Retry-After above the cap) stops that host for the run.

### Privacy and copyright
- Never store or publish full job-description text, or recruiter / hiring-manager names, emails or phone numbers.
- Descriptions may be read **in memory during the run only** to extract structured fields (salary, remote/hybrid, seniority hints; for remote jobs the marks of `jobpipe.where`, D-029). Keep `description_sha256` for change detection. No sentence of an ad, and no part of one, goes into a file, a log or a test: the tests of `jobpipe.where` are written in our own words.
- Greenhouse `metadata` custom fields are dropped (they can hold names).
- Public outputs carry only metadata and derived fields: title, company, department, location, remote type, salary min/max/currency/period, dates, job URL.

### Selection rules (approved by the owner)
- Companies only: drop staffing/recruiting agencies, job aggregators, test/demo boards and boards with 0 US roles.
- One board per company: if a company is on two providers, keep the one with more open jobs and note it.
- Keep ≥ 1,000 companies (target ~1,500) with all three providers represented; record counts per provider.
- One full daily run must finish in under 45 minutes with Lever at 1 request/s (estimate in `docs/decisions.md` D-009).
- `docs/sources.md` lists the final boards, the seed sources and every dropped board with its reason.

### Brand and voice (owner's rules, 2026-11-21)
- SteadyData is the brand and the subject of the copy; "I" only for the founder (Siddharth Kumar, Founder of SteadyData); never "our team".
- Contact and opt-out: hello@steadydata.co. Free sample: https://steadydata.co/contact/ (up to 1,000 rows within 48 hours, then a fixed quote). Monitoring plans: https://steadydata.co/pricing/.
- Footer: "Built and maintained by Siddharth Kumar, Founder of SteadyData · steadydata.co". The dashboard lives at jobs.steadydata.co (since 13 Dec 2026).
- Claim only what is proven. Never: bypassing anti-bot systems or CAPTCHAs, stealth, anonymity, IP masking, 100 % accuracy, client counts, logos, testimonials, years of experience, "AI-powered". The spot check re-reads a sample from a second source; never imply every row was second-sourced.
- Keep sections, wording and footer consistent with the sister repo `siddharthkumarx/ecommerce-price-monitor`.

### Dashboard look (light system v1, D-018)
Page `#FFFFFF`; alt sections `#F3F8F7`; cards `#FFFFFF` with border `#E2EAE8`, radius 14px, soft shadow. Headings `#0B1416`; body `#3D4B49`; small/muted `#5F716E`. Accent (buttons, links) `#0B7468`, hover `#095E55`, soft `#E3F3F0`. Data: `#0E8A7D` = good / verified; `#D98E14` = change / look here, always with a direct label (marks only, never text). Fonts: Plus Jakarta Sans (text, tabular numbers) and IBM Plex Mono (IDs and code only), self-hosted. No 3D, glow or dark sections; motion only where it explains. No external scripts; text contrast ≥ 4.5:1; works from 360 to 1920 px; respects reduced motion; aim for Lighthouse 100. GitHub Pages turns on only after the public publish. Until then, check with Playwright screenshots at 360, 768 and 1440 px.

### Canvas rule (owner decision, 2026-11-22)
Every image's outermost background is `#F3F8F7`: never pure white `#FFFFFF`, never dark `#0B1416`, never transparent with dark text. Cards inside stay `#FFFFFF` with border `#E2EAE8`, radius 14px. A screenshot of a white page is shown framed: the page as a card (radius 14, border `#E2EAE8`) on about 40 px of `#F3F8F7`.
- `scripts/render_media.js` draws the social preview and `src/jobpipe/site/assets/og.png`, the picture that a link to the page shows, on the canvas (text in a white card, footer on the canvas). Neither holds a number, so none can go out of date. `scripts/screenshots.py` frames every shot, `dashboard-top.png` (the README's `assets/dashboard.png`) included; `--raw` gives the bare page.
- Exceptions: the dashboard page itself (`#FFFFFF` with `#F3F8F7` bands), the favicon and app-icon tiles in `src/jobpipe/site/assets/`, and the tool logos in `src/jobpipe/visuals/icons/` drawn inside the README visuals.
- `node scripts/check_canvas.js` (run by `tests/test_canvas_rule.py`) checks every edge pixel of every tracked PNG and the first `<rect>` fill of every SVG, and fails on anything else outside the exceptions.

### README and visuals (owner's rules, 2026-11-04)
- `README.md` is generated: edit `templates/README.md.j2` (and `templates/readme.yml` for the public URLs), never README.md itself. Every daily run re-renders it with `jobpipe readme`, together with `docs/dataset-card.md` and `assets/*.svg`.
- Readers are clients first (recruiters, HR-tech teams, analysts, data hiring managers), engineers second. Use plain words, short sentences and no jargon above the "For engineers" section. Keep the section order fixed (the test in `tests/test_readme.py` enforces it).
- Every number, row and log line shown comes from real runs. Growing numbers come from `status.json` badges or regenerated sections. Nothing is drawn from made-up data, so no "EXAMPLE" label exists.
- Wording rule (owner's permanent rule): no invented content, and none of these words in public files (README, templates, dataset card, visuals, alt text, workflow step names): example(s), sample (only "free sample" is allowed), illustrative, synthetic, invented, dummy, placeholder, mock data, demo data, fake, lorem; prose says "such as". The data dictionary column is "Real value" with the run date. Stores by category only, product names generic. `readme.check_rendered` (with `readme.template_words` for every template branch) fails `jobpipe readme` on a banned word; the companies' own text is left out of that check (`tests/test_readme.py`).
- Visuals: one idea per visual, CSS-only animation, 6–10 s loops, the final frame holds and is the still, reduced motion shows the final frame. Fonts are embedded base64 WOFF2 subsets. At most 3 lines of text, in a 1000-px viewBox headings ≥ 36 px and row text ≥ 30 px, colours from the light palette, text contrast ≥ 4.5:1. Real tool logos only for tools this repo uses (licence notes in `assets/LICENSES.md`). Render them with Playwright at 390 and 1280 px, and with reduced motion, after changes.
- No HTML comments, notes or placeholders in the rendered README (`readme.check_rendered`).

## Stack
Python 3.12 with uv, httpx, pydantic, PyYAML, duckdb, dbt-core + dbt-duckdb, pyarrow. Versions and licenses are in `docs/decisions.md` D-005.

## Commands

```bash
uv sync                                   # install (Python 3.12)
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run pytest
uv run jobpipe checks checks/request.yml  # what the checks workflow runs (Actions only)
uv run jobpipe recon-select --verify checks/results/<verify-id>/verify.csv --harvest checks/results/<harvest-id>/summary.json
uv run jobpipe run --date 2026-11-04      # daily run (Actions only: needs network + GITHUB_TOKEN)
uv run jobpipe backfill --from 2026-11-04 --to 2026-11-10
uv run jobpipe rebuild                    # rebuild the warehouse from all bronze assets
uv run jobpipe fixtures-build             # run dbt on golden fixtures (offline, used by CI)
uv run jobpipe site --out site            # build the dashboard from the warehouse/public outputs
uv run jobpipe readme                     # re-render README.md, docs/dataset-card.md, assets/*.svg
node scripts/render_media.js              # assets/social-preview.png, og.png + media/linkedin-hero.mp4 (playwright + ffmpeg)
python3 scripts/check_links.py            # internal Markdown links
uv run python scripts/recount.py          # count every number of the live page, README and public/ again (D-032)
cd dbt && uv run dbt build --profiles-dir . # needs JOBPIPE_DATA / JOBPIPE_DUCKDB env vars
```

## Count the public numbers again
`scripts/recount.py` reads the stored daily files from the releases (about 330 MB, kept in
`data/recount/`), the page, `public/`, the README, the card and the pictures, and counts
every number again. It imports nothing of this project, so a mistake in our code does not
hide itself. It also compares every job of the monthly files with its ad as stored (link, title,
level, work type, pay, plain US places, company name), measures the bars and reports tiles,
charts, rows, keys, files and links that are gone. Words without a number are not checked: read
the page after a change of its text. It prints each number that differs or that it could not check, and ends with 1
when one differs. Run it from a checkout of the newest `main`, after the daily run and before
the next one; `--page site --root .` checks a page that was built here. When you add a number
or change a sentence on the page, add it there too: a number that no rule knows is reported
as not checked. `tests/test_recount.py` runs it on the test days.

What the page says about a bad day (a missed or held run, boards that did not answer, a first
run, a large change) comes from `public/summary/day.json` and `jobpipe.day` (D-033).

## Remove a company's postings (opt-out)
The promise in `SECURITY.md`: out of the published data within 24 hours.
1. Add one line to `seeds/removed.csv` (`provider,board,removed_on`), take its line off `seeds/boards.csv`, and push to `main`.
2. The next daily run no longer reads the board, reads the whole history again without it (a few minutes more) and writes every table, the page and all monthly files again. To have it at once, start `daily.yml` with `mode` `rebuild`.
3. Two places are not cleaned by the run: the raw daily files (`postings_*.parquet` in the `bronze-*` releases) still hold its rows, and old commits still hold files that showed one of its jobs. Whether to clean those as well is the owner's decision (D-025).

## On-time trigger

GitHub starts the 07:41 UTC schedule hours late, so the owner's own cron starts the
daily run on time (`docs/decisions.md` D-022). The token is never put in the repository.

- URL: `https://api.github.com/repos/siddharthkumarx/job-postings-pipeline/actions/workflows/daily.yml/dispatches`
- Method: `POST`
- Headers: `Authorization: Bearer <token>` and `Accept: application/vnd.github+json`
- Body (fixed): `{"ref":"main","inputs":{"slot":"auto"}}`
- Schedule: `41 7 * * *`, in UTC.
- Token: fine-grained, this repository only, Actions read and write, 90 days. Set its
  expiry date as `token_expires` in `config/trigger.yml`; from 14 days before it (or while
  it is not set) the daily run keeps one `token-expiry` issue open.
- Test: the same request with the body `{"ref":"main","inputs":{"slot":"check"}}`. Success is
  HTTP `204` (no content); a `daily` run named "daily, slot check" appears in Actions, runs
  nothing, and its summary says the trigger and its token work.
- What follows: `auto` fills the slot within 10 minutes of the call (an early call waits
  for 07:41). GitHub's late schedule event, the watchdog (`watchdog.yml`, 10:11 and 15:11
  UTC) and any later dispatch find the slot filled and skip with a one-line reason in the
  run summary. If no run filled the slot, the watchdog starts one with `by=watchdog`
  (counted as late) and opens a `pipeline-alert` issue.
- By hand: Actions, `daily`, Run workflow. Leave `slot` empty for a manual run in any
  mode; an explicit slot time with `by` `manual` fills an open slot and counts as late.
- What the gate would decide now: `PYTHONPATH=src python3 -m jobpipe.schedule gate --event=workflow_dispatch --slot=auto --runs public/runs.jsonl`

## Where things are
- `docs/architecture.md`: layers, daily run, state, layout.
- `docs/decisions.md`: every decision with its reason (sources, terms, politeness, state, taxonomy, FX, run-time estimate).
- `docs/data-contracts.md`: public tables, columns, types, guarantees.
- `docs/sources.md`: tracked boards, seed sources, funnel, dropped boards.
- `docs/incidents.md`: what broke and how it was fixed.
- `docs/build-progress.md`: numbered build items and status.

## Continue here

Status (2026-11-04): all build items 1–21 are done (`docs/build-progress.md`). The
pipeline is scheduled daily at 07:41 UTC on the default branch and re-renders the
README and visuals each time. GitHub's scheduler starts it hours late (6.6–10.1 h,
median 8.3 h, 7–20 Nov 2026); every day has still been delivered. The README states
"Daily runs delivered: X of Y" and the measured delay; any future on-time count
must start from the first on-time trigger and carry its start date.

Status (2026-12-11): the on-time trigger is built (D-022): slot gate, watchdog,
per-slot accounting in `public/status.json` and the `on-time` badge, which start with
the first slot the trigger dispatches. Until the owner's cron is set up, GitHub's late
schedule event and the watchdog still deliver each day, counted as before.

Next:
1. Set up the on-time trigger (section above), test it with the `check` body, and set
   `token_expires` in `config/trigger.yml`.
2. When GitHub mails about a `pipeline-alert` issue (a day was held, failed or not
   pushed) or a `pipeline-notes` issue (published, but something needs a look: a board
   that is gone, a damaged file, a missed day; D-024), look at it. A day with neither
   needs nobody. Fix problems and log them in `docs/incidents.md`, filling in
   both "In plain words" lines, because the README shows them. After a week of runs,
   tune the guard thresholds (D-012).
3. Publishing was done in place on 2026-11-05 (see `docs/publish-checklist.md`). The
   remaining manual settings are listed there and in `docs/repo-settings.md`.
4. Re-render `media/linkedin-hero.mp4` and `assets/social-preview.png` with
   `node scripts/render_media.js` whenever you post them, so they show current numbers.
