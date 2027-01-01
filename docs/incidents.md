# Incidents

What broke, the impact, and the fix, newest first. Every entry has the same fields. The two "In plain words" lines are what the README shows, so keep them short and free of jargon. The other fields are for engineers.

### 2026-12-31 · The page said 1,500 companies and meant job boards

- **Run / check:** daily runs 2026-11-04 to 2026-12-31; found by `scripts/recount.py`, which counts every public number a second time
- **In plain words:** The first line of the page spoke of open roles at 1,500 US tech companies. That is the number of job boards on our list. On 31 December, 1,446 companies had an open role. The number of open roles was right.
- **Fix in plain words:** The page now counts the companies that have an open role. All numbers that the stored days can prove were counted again, and labels that said more than was counted were corrected.
- **Symptom:** 90 public numbers and lines were wrong or did not agree with their label on 2026-12-31: 30 times the number of tracked boards (27 times "1,500") where 1,446 companies, 1,465 boards or 1,461 reads were meant, 15 amounts that were $1k too low and 12 texts at a touch of a bar with the same fault, 3 times "0" for new or closed roles of the first runs, and 24 counts that 73 titles with odd spaces had moved, 22 of them weekly counts off by 1 or 2, 4 times a delay of the scheduler that counted runs started by hand, and 2 lines for jobs whose place or remote work was not read as the ad says it.
- **Root cause:** The number of tracked boards was used for four different things. Python rounds a half to the even number ($182.5k to $182k). No-break spaces in a title hid words from the title rules.
- **Fix:** D-032 (`jobpipe.plain`, `companies_hiring`), D-030 for the titles.
- **Follow-up:** `tests/test_recount.py` recounts a page of the test days and changes digits, rows, files, bars and fields one at a time; `tests/test_site.py` and `tests/test_day.py` hold the labels.

### 2026-12-31 · About one job in twenty stood in the wrong group

- **Run / check:** daily runs 2026-11-04 to 2026-12-31; found by reading 300 open roles drawn by lot (`checks/results/jobs-audit-0101/roles-300.csv`)
- **In plain words:** Security guards were counted with information security, and some lawyers, IT engineers and chip engineers stood in the wrong group. On 31 December that was 3,226 of the 61,416 roles then open. The total of open roles was right.
- **Fix in plain words:** The rules that read a job title were repaired, and every day since the start was read again. Every job that moved is listed with its old and its new group.
- **Symptom:** Of 300 roles, 24 had the wrong job family, 4 the wrong level and 11 a wrong or missing place outside the remote jobs.
- **Root cause:** Rules that look for one word ("security", "hardware", "manager" next to "engineering") without the words around it.
- **Fix:** D-030, taxonomy `2026-12-31`; names of 89 companies in D-031. The lists of moved jobs are `checks/results/jobs-audit-0101/movers-*.csv`.
- **Follow-up:** `tests/test_titles.py` and `tests/test_geo.py` hold titles and places of the 300. 8 wrong places stay open and are listed in `checks/results/jobs-audit-0101/summary.md`.

### 2026-12-29 · Half of the "software engineers" had no word of software in their title

- **Run / check:** daily runs 2026-11-04 to 2026-12-28; found by reading rows of the published table one by one
- **In plain words:** Every engineer whose title fitted no other group was counted as a software engineer: chemical, civil and structures engineers too. On 28 December that was 6,906 of 13,617. The total of open roles was right.
- **Fix in plain words:** A job counts as software only when its title says so. Engineers of another or of no stated kind now have a group of their own, for every day since the start.
- **Symptom:** "Software engineer 13,617" stood first on the page. "DevOps / SRE" held about 900 others, most of them systems, production and release engineers of rockets, cars and factories, and the level "Staff / principal" 485 titles such as "Member of Technical Staff".
- **Root cause:** The last rule for engineers in `role_taxonomy.csv` took the bare word "engineer" for software. Every test compared the table with the same rules.
- **Fix:** D-027: new family `other_engineer`, taxonomy `2026-12-29`.
- **Follow-up:** `tests/test_titles.py` holds 60 titles against the rules (24 of them failed before). The whole history was read again from the 52 stored days: 61,489 open roles, 67 new and 39 closed on 28 December, as published.

### 2026-12-23 · Pay in pesos was shown as dollars, and Sydney was put in Great Britain

- **Run / check:** daily runs 2026-11-04 to 2026-12-22; found by a reviewer who invented bad days, and proven on the stored files (`docs/reviews/jobs-storm-1223.md`)
- **In plain words:** Four jobs in Mexico were listed at up to $1,975,000 a year, because the ad wrote pesos with a "$". And 61 jobs in New South Wales, Australia, were listed under Great Britain.
- **Fix in plain words:** A "$" in a country with its own dollar or peso is no longer read as US dollars; the pay stays empty unless the ad names the money. Places are now read by city, province and country together.
- **Symptom:** On 2026-12-22, 203 of 42,616 open roles with pay stood in US dollars, as read from the ad, in a country with its own dollar or peso (160 of them in Canada, where that may be right), and 16 roles of two companies showed "$10,000" as their pay for a year, which no such job pays. The country of 316 of 61,439 listed roles was wrong or empty. The medians by role use US roles only and did not move.
- **Root cause:** The pay reader took every "$" for USD and any amount with a unit for pay. The place reader knew "Wales" but not "New South Wales", and took "DE", "IL" and "CA" after a foreign city for US states.
- **Fix:** D-025 (`extract.py`, `providers/base.py`, `geo.py`).
- **Follow-up:** `tests/test_extract.py`, `tests/test_geo.py`, `tests/test_bad_days.py`. Places are read again for all days. Pay is read from the ad on the day itself and the text is not kept, so an open job gets the right pay on its next read, and a closed one keeps what was read then.

### 2026-12-23 · Roles of companies whose job board was gone stayed open

- **Run / check:** daily runs 2026-11-12 to 2026-12-22; found by a storm of made-up days and proven on the stored files (`docs/reviews/jobs-storm-1223.md`)
- **In plain words:** When a company closed or moved its job board, its last roles stayed in the count of open roles. By 22 December that was 811 of 63,253 roles, about 1 in 78.
- **Fix in plain words:** After a board is gone for a week, its roles leave the count, and they are not reported as closed, because nobody saw them close. I now get a message with the name of the board.
- **Symptom:** 26 boards answered 404 on every run for at least a week, 22 of them with roles still shown as open: 132 roles on 2026-11-25, 563 on 2026-12-09, 811 on 2026-12-22.
- **Root cause:** A posting closes after two successful reads of its board without it. A board that is gone is never read successfully again, so its postings could never close.
- **Fix:** D-023: a board is gone 7 days after its first 404; its roles are neither open nor closed (`board_gone_on`). The gate on the share of boards read leaves gone boards out, and only them. The owner is told (D-024).
- **Follow-up:** `tests/test_lifecycle.py` and `tests/test_guards.py`. The numbers of past days stay in the run log as written (append-only, D-015); the first run with the new rules rebuilds the whole history.

### 2026-12-23 · The same job under a new number was counted as closed and as new

- **Run / check:** daily runs 2026-11-05 to 2026-12-22; found and proven in the same way
- **In plain words:** Some job boards give a job a new number without changing the job. It was then counted once as closed and once as new, and for one day it was open twice. On 22 December that was 29 of 792 new roles.
- **Fix in plain words:** A job with the same title, place and text on the same board is now recognised, keeps its first date and is counted once.
- **Symptom:** 1,413 times in 46 days a board dropped a posting and listed the same title, place and text under another id in the same run or the next one. The other way round, 22 ids were used again for a different job, which then carried the dates of the first one.
- **Root cause:** `posting_key` was made of the board's id alone.
- **Fix:** D-023, `int_posting_keys`: an id given anew keeps the first key; an id used again for another job gets its own.
- **Follow-up:** `tests/test_lifecycle.py`. With the same rules two smaller errors went: weekly open roles counted the roles listed on the last run of the week instead of the open ones (61,439 instead of 62,413 for the week of 21 December), and the reading of places was put right ("Darmstadt, DE", "San Jose, Costa Rica" and "Latin America" were read as US, "Vancouver, WA" as Canada).

### 2026-11-27 · A held day was left out until a full rebuild

- **Run / check:** found by tests on the synthetic fixture days (`tests/test_pipeline.py`); no published day was affected, because every held attempt in `public/runs.jsonl` was re-run and published on its own date
- **In plain words:** When a day's data was held back, the next published day skipped it. A role that closed on the held day could then be counted as closed twice, or stay shown as open.
- **Fix in plain words:** The next published run now adds every held day first, in date order. Each closed role is counted once, and the result is the same as if no day had been held.
- **Symptom:** On the fixtures (published 10-26 to 11-02, held 11-03, published 11-04), posting 1002 was confirmed closed by the held 11-03 run and again by the published 11-04 run: `closed_postings` `[0, 0, 1, 0, 1, 2]`. With two held days in a row (11-02 and 11-03), 1002 was never confirmed and stayed open in the published tables: `[0, 0, 1, 0, 0, 0]`.
- **Root cause:** Only a published run uploads the warehouse snapshot. The next run restored it, downloaded nothing else and built `run_from = run_to = run date`, so the held day's bronze, although stored in the releases, was never loaded until `jobpipe rebuild`. The lifecycle then saw the held day's board fetches as missing, and the flow check compared against the day before the hold.
- **Fix:** `pipeline.load_unpublished` downloads the bronze of every day after the snapshot's `last_good_run` that its `state.json` does not list, once each, oldest first, and widens the dbt window to start at the oldest. A day with incomplete bronze is skipped with a note, never half-loaded. The new snapshot lists those days, so they are never loaded twice; a day without any postings (every board failed) is not listed, because it leaves no silver rows for the snapshot check. The daily run catches up only after its own bronze is stored, so a failed download never costs that day, and it keeps that day's FX file. `backfill` and `release-hold` do the same before their range (tested).
- **Follow-up:** Tests written first, failing with the numbers above: published → held → published, and published → held → held → published, end with the same silver, history and gold tables as clean days and as a full rebuild; 1002 is confirmed once, on 11-03; every unpublished day is downloaded once per run, in date order. While proving it, the pipeline tests also failed on Windows because dbt-duckdb kept the DuckDB file open after `dbt build`; `warehouse.run_dbt` now closes it.

### 2026-11-21 · The count of closed roles was always 0

- **Run / check:** daily runs 2026-11-04 to 2026-11-21 (`public/runs.jsonl`, `closed_postings`)
- **In plain words:** Every daily run reported 0 roles closed, even though about 1,000 roles close each day. The open-role count was right; only the closed count was wrong, in the README and on the dashboard.
- **Fix in plain words:** A role is still counted as closed once it is missing two days in a row, and it is now counted on that second day. The next daily run shows the real number.
- **Symptom:** `closed_postings = 0` in every run from 2026-11-04 to 2026-11-21 while open postings fell and about 1,000 postings arrived per run (20 Nov open 64,204; 21 Nov open 64,062 with 879 new, so 1,021 net closings). The README said "0 roles closed" and the dashboard's newest new-vs-closed bar was always 0; older bars were shifted one run early.
- **Root cause:** `int_posting_lifecycle` sets `closed_on` to the first successful board fetch after `last_seen`, but only once a second successful fetch also misses the posting. A closing is therefore known one run after its `closed_on`, and every "closed in this run" count (`guards.collect`, `publish.changes_today`, the dashboard flows) filtered on `closed_on = <run date>`, which can never match on the newest run.
- **Fix:** New column `close_confirmed_on` (the second missed successful fetch) in `int_posting_lifecycle`, `gold.fct_job_postings` and `mart_data_roles`, the contracts and the data dictionary. All per-run counts use it; the lifecycle marts (days open, weekly velocity, days-open bands) keep `closed_on`. A flow check (open today = open in the previous run + new + first fetch + reopened − closed) runs every day and writes a note to `runs.jsonl` when it does not balance. `runs.jsonl` also gets `reopened_postings`, `first_fetch_postings` and `open_previous`.
- **Follow-up:** Tests in `tests/test_pipeline.py` (written first; they failed with `[0, 0, 0, 0, 0, 0]` closings) check on the synthetic runs that each closing is counted once, in the run that confirms it, in `runs.jsonl`, the README changes and the dashboard; that a failed board fetch never confirms a closing; that a returning posting is reopened and not counted again; and that the flow check balances. Re-run on the 21 Nov warehouse snapshot: 1,053 closings confirmed on 21 Nov (1,093 on 20 Nov, 1,196 on 19 Nov), and the flow check balances on the last five run dates. Earlier lines of `runs.jsonl` stay as written (append-only, D-015).

### 2026-11-04 · A saved copy of the database was missing a table

- **Run / check:** site-screenshots-001
- **In plain words:** The nightly saved copy of the database was taken a moment too early, so it could miss the newest changes.
- **Fix in plain words:** Every copy is now completed and checked before it is saved. A bad copy is never used; the data is rebuilt from the raw daily files instead.
- **Symptom:** The screenshot check restored the `state` snapshot and found `gold.dim_company` missing.
- **Root cause:** `push_warehouse` gzipped the DuckDB file while dbt's in-process connection still held recent writes in the write-ahead log, so the snapshot could lack tables or incremental rows. The next incremental run would have built on it, losing history, without noticing.
- **Fix:** `FORCE CHECKPOINT` before every snapshot. `validate_warehouse` checks that the required tables exist and that every loaded bronze date is in silver, both before upload (it refuses to upload) and after restore (it falls back to a rebuild from bronze). Runs now note when they rebuilt.
- **Follow-up:** `test_pipeline` asserts that only day one rebuilds, and it fails without the checkpoint. The bad snapshot was replaced by a re-run.

### 2026-11-04 · Locations made only of dashes stopped the data model

- **Run / check:** daily run 41747584811
- **In plain words:** A few job ads gave their location as just a dash. The step that reads locations did not expect that, so the run was held back and nothing wrong was published.
- **Fix in plain words:** Empty locations are now handled. The same day's data was re-processed and published.
- **Symptom:** The run was held. Ingest was fine (1,500/1,500 boards OK, 64,314 postings, 8.2 min), but the dbt model `int_locations` errored and 75 nodes were skipped.
- **Root cause:** Some location strings contain only separators (e.g. `-`). `split_locations` returned an empty list and `parse_location` indexed `[0]`.
- **Fix:** Guard the empty case. Hold reasons now keep the end of a dbt traceback.
- **Follow-up:** Added a test for separator-only locations. Bronze for 2026-11-04 was stored, and the run was repeated.

### 2026-11-04 · An odd salary format stopped the first run

- **Run / check:** daily run 41747241373 (first real run)
- **In plain words:** One job ad wrote its salary as "140.000.00". The salary reader did not expect that format and stopped the whole first run.
- **Fix in plain words:** It now reads that format. One odd ad can only skip itself and can never stop a run again. A test guards it.
- **Symptom:** The run failed after 58 s; `runs.jsonl` status `failed`.
- **Root cause:** A Greenhouse description wrote a salary as `140.000.00`. `extract._num` raised `ValueError`, and the exception propagated out of the board task and the whole ingest.
- **Fix:** The number parser handles `140.000.00` / `140.000,00` / `120,000.00`. Salary extraction can no longer raise. A parsing error now marks one posting invalid or one board `error`, never the run.
- **Follow-up:** Regression tests in `tests/test_extract.py` and `tests/test_ingest.py`; the daily run was re-run.

### 2026-11-03 · The public web archive used to find companies was overloaded

- **Run / check:** recon-harvest-001
- **In plain words:** The public web archive used to find company job boards was overloaded, and many of its pages timed out.
- **Fix in plain words:** The collector waited and retried politely. It still found 9,904 candidate boards, and 1,500 companies were kept after checks.
- **Symptom:** The harvest took 92 min, and 42 Common Crawl index requests still failed with HTTP 504 after retries (335 retries in total). Some crawl/pattern pages were skipped (see the log in `summary.json`).
- **Root cause:** The Common Crawl index server was overloaded.
- **Fix:** The polite client kept retrying with backoff. The harvest finished with 9,904 candidates from the pages that loaded plus the YC directory.
- **Follow-up:** Added progress output and a time budget to the harvester. Lever coverage from the index is thin, so YC guesses matter most there.

### 2026-11-03 · One slow answer from the web archive

- **Run / check:** recon-cc-pages-001
- **In plain words:** One request to the public web archive timed out once.
- **Fix in plain words:** It was retried after a pause; nothing was lost.
- **Symptom:** One Common Crawl index request returned HTTP 504; 16 retries in total over 12 requests.
- **Root cause:** The shared Common Crawl index server was under load.
- **Fix:** The polite client retried with backoff; no data was lost.
- **Follow-up:** Kept index concurrency at 1 with 2 s spacing.
