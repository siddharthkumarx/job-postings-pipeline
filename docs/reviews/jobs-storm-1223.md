# The storm: 60 days of the daily run against 1,500 boards that misbehave

**Continue here:** all is done: stages A to D, the reviewer, extras 1 to 3, the merge of main (39b5749, the run of 23 December) and the gate after it. What is left is under "Decisions for Siddharth".

## The storm (stage A)

`tests/storm/` plays 24 December 2026 to 21 February 2027 with about 1,500 made-up job boards and a truth that is known. No network, one fixed seed (1223).

| File | What it is |
|---|---|
| `facts.py` | Titles, places, pay and dates with what is true about each, written by hand |
| `world.py` | The boards: 33 board troubles, one board for every pair of two, about 970 calm boards |
| `plan.py` | The machine: 14 troubles over 60 days, chosen so that every pair meets; 14 short storms over the turn of the year |
| `servers.py` | The three providers, the ECB and GitHub's Release storage, answering from the world |
| `machine.py` | GitHub: runs the real steps of `daily.yml` and `watchdog.yml`, start by start, on the storm's clock |
| `shim/` | What stands in for the network inside a step: the clock, `gh`, a rival who pushes first |
| `book.py`, `judge.py` | The judge: works out every public number from the truth alone and compares |

Run it (about 25 minutes for 60 days):

```bash
uv run python -m tests.storm.machine --code . --out /tmp/storm
```

```bash
uv run python -m tests.storm.judge /tmp/storm
```

`tests/test_storm_plan.py` proves the promises: every pair of two troubles meets (board with board, machine with machine, machine with board, machine with the turn of the year), and the seed fixes everything.

## The baseline (stage B): the code of 67b1bfe, unchanged

`tests/storm/judge.py` shares no code with `src/` or `dbt/`. It works out every public number of every day (summary CSVs, `status.json`, `runs.jsonl`, badges, dashboard, README, dataset card, monthly dataset) from the truth and compares, and it reads the history of 500 postings line by line.

The storm as ordered stops on its second day, so it hides everything after that. It was therefore played three times: as ordered (A), without the one posting whose pay is swapped (B), and without half-uploaded daily files as well (C).

| | A: as ordered | B: no swapped pay | C: nor half daily files | 14 short storms at the turn of the year (70 days) |
|---|---:|---:|---:|---:|
| Days published, of 60 | 1 | 5 | 20 | 60 of 70 |
| **Wrong number public** (number and day) | 122 | 28,512 | 27,049 | 4,914 |
| Days with a wrong number on the page | 45 | 50 | 50 | |
| Wrong rows in the monthly dataset | 0 | 50 | 955 | 246 |
| History of 500 postings: wrong lines | no snapshot to read | no snapshot to read | 3 | |
| **Day lost** (not in the history) | 11 | 12 | 38 | 7 |
| **Trouble nobody was told about** | 65 | 65 | 68 | 3 |
| **Good day held without need** | 28 | 40 | 1 | 3 |

What stood behind them, the worst first:

| Find | What it did |
|---|---|
| One posting with pay "from" above "to" fails a dbt test | 59 of 60 days held: nothing newer than 24 December was ever published again |
| One daily file uploaded by half | every later run stops on the unreadable file: held for good from 1 January |
| `state.json` uploaded by half | 29 days without a run, until the file was gone altogether |
| `warehouse.duckdb.gz` uploaded by half | every run of the day dies before it reads a single board |
| The ECB cannot be reached on a fresh machine | the run dies before the day's boards are stored: the day is lost |
| GitHub refuses the snapshot (over its limit) | the finished day is thrown away; real snapshots reach the 2 GB limit in April 2027 |
| A board answers 404 for good | its roles stay "open" for ever, and nobody is told; by May the 90 % rule would hold every day |
| Ids given anew | the same jobs are counted as closed and as new, days open start again |
| Ids used again | two different jobs become one, with the first one's dates |
| Open roles per week | counts postings listed on the last day of the week, not open ones as the contract says: every row is off |
| A posting comes back after it was closed | the closed count of the earlier day changes on the dashboard |
| "$10 - $20 billion" in a text | published as pay of $10 to $20 per hour |
| "Vancouver, WA", "Georgia" alone, "Latin America" | published as Canada, as the US state of Georgia, as the US |
| A publish date in year 1, 1970 or 2031 | published as it came |
| Every start arrives after midnight, or none at all | the day is missing and nobody hears about it |
| A run dies while it writes its results | the page mixes numbers of two days |

## Before and after

The same three storms and the 14 short ones, on the unchanged code and on the final code, both judged by the final judge. It is stricter than the one of the table above: it also knows that a bare "$" in Toronto does not say which dollar, and which boards somebody should have heard about.

| | A: as ordered, before | after | B: before | after | C: before | after | 14 short storms, before | after |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Days published, of 60 (short: 70) | 1 | 45 | 5 | 45 | 20 | 45 | 60 | 66 |
| **Wrong number public** | 1,190 | **0** | 28,770 | **0** | 31,569 | **0** | 5,124 | **0** |
| Wrong rows in the monthly dataset | 86 | **0** | 152 | **0** | 1,372 | **0** | 301 | **0** |
| History of 500 postings: wrong | none to read | **0** | none to read | **0** | 10 | **0** | | |
| **Day lost** | 15 | 9 | 16 | 9 | 40 | 8 | 7 | 2 |
| **Trouble nobody was told about** | 57 | **0** | 54 | **0** | 20 | **0** | 3 | **0** |
| **Good day held without need** | 24 | 4 | 36 | 4 | 1 | 4 | 3 | 2 |

About 6.3 million numbers and cells were compared per long storm. The days that are left in storm A:

- **8 lost: nothing read the boards that day.** GitHub started no run at all, or only after midnight. The boards cannot show a past day, so no code in this repository can bring it back; only a start from outside can (D-022).
- **1 lost: 31 December.** The history could not be stored that day, and the day's own file went bad on the next one, so both copies were gone. The run says so.
- **4 published a day late:** the machine died in the middle of the run and nothing started another one before midnight. The next run published the day.
- **3 held as they must be** (3, 15 and 22 January), because a provider refused us: more than a tenth of the boards could not be read.

## The numbers we already published (stage D)

`scripts/recheck_published.py` works out ten past days once more from the stored files of the `bronze-*` releases and from GitHub's own list of runs. It is plain Python without a database, and shares no code with `src/` or `dbt/`; the one thing it reads from there is the published table of role names, which is the definition of a role. The published side is the commit each run made on its day.

| Day | Runs due / delivered / missed | Boards read | Open roles | New | Closed | Remote share | All of these equal? | Median pay per role, 24 rows: equal, largest gap | Of the open roles: on boards that no longer exist | Of the new roles: a known job under a new id |
|---|---|---:|---:|---:|---:|---:|---|---|---:|---:|
| 2026-11-25 | 22 / 22 / 0 | 1,489 | 64,072 | 896 | 1,075 | 16.17 % | yes | 17, 1.4 % | 132 | 37 |
| 2026-11-28 | 25 / 25 / 0 | 1,489 | 63,199 | 51 | 145 | 16.07 % | yes | 18, 1.4 % | 142 | 2 |
| 2026-11-30 | 27 / 27 / 0 | 1,489 | 63,882 | 693 | 39 | 16.08 % | yes | 14, 1.2 % | 150 | 36 |
| 2026-12-02 | 29 / 28 / 1 | 1,486 | 64,744 | 1,629 | 876 | 16.03 % | yes | 18, 0.3 % | 176 | 89 |
| 2026-12-05 | 32 / 31 / 1 | 1,484 | 64,010 | 730 | 1,345 | 15.99 % | yes | 14, 0.6 % | 176 | 15 |
| 2026-12-09 | 36 / 35 / 1 | 1,480 | 64,373 | 1,307 | 1,044 | 15.88 % | yes | 17, 0.6 % | 563 | 46 |
| 2026-12-12 | 39 / 37 / 2 | 1,476 | 64,224 | 1,124 | 1,175 | 15.68 % | yes | 17, 0.3 % | 649 | 114 |
| 2026-12-15 | 42 / 39 / 3 | 1,474 | 64,189 | 1,000 | 46 | 15.63 % | yes | 15, 0.3 % | 728 | 44 |
| 2026-12-19 | 46 / 43 / 3 | 1,469 | 63,528 | 852 | 1,169 | 15.44 % | yes | 19, 0.6 % | 802 | 23 |
| 2026-12-22 | 49 / 46 / 3 | 1,468 | 63,253 | 792 | 482 | 15.30 % | yes | 18, 0.6 % | 811 | 29 |

What this says:

- **The counts were counted right.** Runs due, delivered and missed, boards read, listed, open, new, closed, remote and hybrid roles are equal to the last digit on all ten days.
- **Two of them did not mean what they said.** Open roles held roles of boards that no longer exist, and new roles held known jobs under a new id (docs/incidents.md, 2026-12-23). Both are fixed. The recheck also proves the number after the fix: 63,253 − 811 − 29 = 62,413 open roles on 22 December, which is what the new rules give on the same files; 792 − 29 = 763 new.
- **Runs on time.** Published: none, because on time is counted only for the owner's own trigger (D-022), and that has not started a single run yet. The recheck agrees. Two runs happened to start within two hours after 07:41 UTC, one by hand (5 November) and one by GitHub (3 December); they are not claimed.
- **The delay sentence** of 22 December ("5.9 to 15.7 hours late, median 8.5; 12 of those 14 days delivered") follows from GitHub's list of runs.
- **Pay by role.** The differences come from one thing alone, how a place written in free words is read as US or not. With the published country of each job, all 24 rows of 22 December are equal to the dollar (one differs by rounding). Read independently, the counts are 0.6 % apart and no median moves by more than 1.4 %. The comparison of all 98,029 places, one by one, found places that the pipeline read wrong; they are fixed and in `tests/test_bad_boards.py`.
- **What cannot be proven from here:** the pay figure itself, as read from the text of an ad. The text is never stored (a rule of this project), so only the reading of it can be tested, not the past days. No number on the page depends on more than that.

No number had to leave the page.

## The fixes (stage C)

Every row has its test. The rules are in docs/decisions.md D-023, D-024 and D-025.

| What was wrong | What it does now | Test |
|---|---|---|
| Pay "from" above "to", pay of 0, "competitive", billions | put in order, or left empty; one odd ad never holds a day | `tests/test_bad_boards.py` |
| An answer that is JSON but no job board was read as an empty board | a failed read, which closes nothing | `tests/test_bad_boards.py` |
| Impossible publish dates, places read as the wrong country | left out; read by city, province and country | `tests/test_bad_boards.py`, `tests/test_geo.py` |
| Roles of boards that are gone stayed open for ever | gone after 7 days: neither open nor closed | `tests/test_lifecycle.py` |
| Ids given anew or used again | the job counts, not the id | `tests/test_lifecycle.py` |
| Weekly open roles counted listed ones; past closings changed later | open on the last run of the week; past days keep their numbers | `tests/test_lifecycle.py` |
| A half-uploaded file stopped every later run | uploads are confirmed; nothing read back is trusted | `tests/test_storage_faults.py` |
| A dead ECB or history cost the day | the boards are read and stored first | `tests/test_run_faults.py` |
| The history file was about to reach GitHub's 2 GB in April 2027 | four tables, sorted and packed: 49 MB instead of 682 MB, with a second copy | `tests/test_storage_faults.py` |
| A death while writing left numbers of two days on the page | all files are made aside and change places at the end | `tests/test_run_faults.py` |
| A lost push race cost the day | the commit goes on top; on a conflict the run's files are written again | `tests/test_run_faults.py` |
| Nobody heard of dead boards, damaged files, missed days | one `pipeline-notes` issue that closes by itself | `tests/test_run_faults.py`, `tests/test_guards.py` |
| Starts after midnight skipped the day for ever | they run for the new day | `tests/test_schedule.py` |

## The bad days of a fresh reviewer

A reviewer who had not seen this work got a copy of the repository after these fixes, and tried 22 bad days of his own to get a wrong number public. What he got through is fixed now, each with a test (`tests/test_bad_days.py`, unless another file is named).

| Bad day | What went wrong | Now |
|---|---|---|
| A provider renames a field, or sends empty lists for many companies | every job closed, and reopened later | failed reads; the lists of many boards at once are not believed (D-025) |
| A list with half of the jobs that it says it has | the other half closed | a failed read below 90 % of its own total |
| A redirect that never ends, a broken gzip, JSON without end, an answer that drips, a second source that crashed | the whole run died: the day was lost | that board fails, or the spot check is left out |
| Bonus, stipend, deal size, pesos, Hong Kong dollars in the text | published as pay in US dollars | no pay, or the right money (`tests/test_extract.py`) |
| "Stuttgart, DE", "New South Wales" | the US, Great Britain | Germany, Australia (`tests/test_geo.py`) |
| A held weekend with broken lists | its false closings came in by the back door on Monday | stays out until the owner releases it |
| A backfill on a machine without a history | the page went back to an older day | later stored days are loaded as well |
| A rebuild while one day's file is missing | the day left the history without a word | refused, with the day named |
| A company asks to leave | its line in the list was the only thing that went | `seeds/removed.csv`: out of every table and monthly file |
| An ad outgrows a field | set aside, so counted as closed | the text is cut |
| A company stands twice in the list, or its board leads to another tracked one | the day was lost, or one list counted for two | read once; a failed read |
| A second start of the day reads less than the first | the worse read replaced the better one | the better read stays |
| We read a pay range differently from before | "edited by the companies" on the page | only if the text of the ad changed |
| "US \| Remote" or "TBD" in a title | a broken table, or no README at all | escaped; our own words are checked, not theirs |
| A board answers 401 for weeks; a host refuses us near the end | nobody was told | both are in the owner's note |

What he tried and the code already held: Greenhouse out for a day, boards that fail one by one, a missing or half stored file, a cut-off gzip or HTML answer, an id used again.

## Ten days in the normal tests (extra 1)

`tests/test_storm_short.py` plays 27 December to 5 January with about 60 boards that hold every trouble that ever put a wrong number on the page, and the machine's worst: a death while writing, half files, a lost push, a start after midnight, a day without a start. It runs the real steps of the workflows and takes about 50 seconds. On the old code it ends with 1,519 wrong numbers and one of ten days published; on the new code with none, and the only days missing are the two that nobody read.

## Every gate switched off once (extra 2)

`python -m tests.storm.gates --out <folder>` takes the last day of the short storm once per gate, breaks it in the way that the gate was made for, and plays it twice: with the gate, and in a copy without it. 13 limits of `guards.py` and all 106 dbt tests, 119 gates.

- **All 119 hold their day**, and the run names them.
- **Without it, 46 of them let wrong numbers out** (from 1 to 719 on that one day).
- **For 56 another gate holds the same day**: a second lock on the same door. They stay, because the first one may be changed one day.
- **For 17 the day goes out and no number on the page is wrong**: the fault sits in a column that is only in the download or in a table between (such as `employment_type`, `salary_source`, `last_fetch_status`). For these the gate is the only one who notices.

| Limit in `guards.py` | Its day | Without it |
|---|---|---|
| no postings listed | a day without a single posting | held by the number of postings |
| no boards fetched | a day without a board | held by "company_null" |
| boards fetched OK | a fifth of the boards not read | 153 wrong numbers go out |
| were not read on | answers of another day | the day goes out under a wrong date |
| title_null | empty titles | 90 wrong numbers go out |
| job_url_null | empty links | a dbt test holds it first |
| company_null | empty company names | a dbt test holds it first |
| location_null | empty places | held by "country_unknown" |
| role_other | roles that nobody can name | 719 wrong numbers go out |
| country_unknown | countries unknown | 582 wrong numbers go out |
| tracked boards fell | the board list cut by a fifth | 161 wrong numbers go out |
| postings listed changed | half of the postings gone | 340 wrong numbers go out |
| postings listed on one provider (new) | one provider lists 60 % less | 236 wrong numbers go out |

The limits on answers of another day and on one provider alone are new on this branch. The normal tests keep the round alive: `tests/test_lifecycle.py` breaks the tables once for every dbt test, `tests/test_guards.py` and `tests/test_bad_days.py` do it for the limits.

## Growth over two years (extra 3)

Measured, not guessed: a history grown with the real rate (about 61,400 listed postings and 740 new ones a day), and on it one more daily run without the reading, on a machine of the size GitHub gives us (4 cores, 16 GB). Day 1 is 4 November 2026.

| | today, day 50 | day 228, 19 June 2027 | day 411, 19 December 2027 | day 729, 1 November 2028 | limit |
|---|---:|---:|---:|---:|---:|
| `history.tar` | 54 MB | 170 MB | 270 MB | 434 MB | 2 GB per file |
| Read the history back | | 14 s | 25 s | 52 s | |
| dbt build, one day more | | 26 s | 38 s | 89 s | |
| Guards | | 2 s | 10 s | 84 s | |
| Store the history | | 27 s | 54 s | 286 s | |
| These four together | | 1.2 min | 2.1 min | 8.5 min | 60 min with the reading (8 to 9 min) |
| Most memory | 6.4 GB (first run, rebuild) | 11.9 GB | 12.0 GB | 12.3 GB | 16 GB |
| Most disk | | 3.2 GB | 7.4 GB | **30.2 GB** | 14 GB |

DuckDB takes up to 80 % of the memory when it can and moves the rest to disk, so memory stays flat and the disk pays.

**What breaks first, in this order:**

1. **About 4 October 2027 (day 335): a rebuild from the raw days.** It needs about three requests per stored day, and the token of a workflow has 1,000 an hour. Only a run that must rebuild is hit: after a change of the rules, or when both copies of the history are gone. It then fails with a clear message and the old history stays.
2. **About April 2028 (day 530): every run, for lack of disk.** Storing the history needs more than the 14 GB that GitHub promises. This date is read off the line between day 411 and day 729.
3. Not within two years: file size on a Release, the run's time limit, memory, the repository (10 MB today, about 36 KB more a day), the monthly dataset (about 6 MB a file).

Neither comes within six months, so both stay as they are. One that did was already fixed on this branch: the old single copy of the whole warehouse (682 MB, 14 to 15 MB more a day) would have hit GitHub's 2 GB in about April 2027, and the run would have failed every day from then on.

## The first run after a merge, rehearsed

The real daily run was played once on the real stored files of 4 November to 23 December, with the answers of 23 December from the storage in place of the boards and no network. It rebuilds the history in 74 seconds with 137 requests to GitHub, passes every gate and publishes:

| 23 December | published by the old code | the new code |
|---|---:|---:|
| Open roles | 63,236 | 62,403 |
| New | 851 | 838 |
| Closed | 931 | 902 |
| Share in the US | 83.24 % | 83.15 % |
| Share with pay | 67.52 % | 67.52 % |

The step down in open roles is the 27 boards that no longer exist: their roles leave the counts. The run names each of them in one `pipeline-notes` issue.

## Decisions for Siddharth

Each was taken on the side that holds data back or changes less.

1. **A start from outside.** If GitHub starts no run, nothing inside the repository can read the boards or raise an alarm. All 8 days that storm C lost are such days. An outside timer (D-022) and the date in `token_expires` of `config/trigger.yml` are yours to set.
2. **32 of 1,500 boards could not be read on 23 December, and 27 of them have been gone for a week or more.** Replace or remove them in `seeds/boards.csv`. The guard on the board list allows 10 % at once.
3. **"Georgia" alone is published as unknown**, and pay with a bare "$" in a country that has its own dollar or peso is left empty.
4. **A provider that jumps by more than 35 % holds the day**, and that day stays out of the history until `release-hold`. If more than 10 % of a provider's boards halve on one day, their answers are doubted (D-025). Should that ever be real, somebody has to say so.
5. **A company that asks to leave** goes into `seeds/removed.csv` and disappears from every table and file that is built from then on. The raw files in the Releases and the old commits still hold its rows; deleting those is your call.
6. **Old files `warehouse.duckdb.gz` and `state.json` on the `state` release** are no longer used. They can be deleted once the new history has been stored for a few days.
7. **Before October 2027:** give the rebuild fewer requests (one file per month) if you still plan to change rules by then. **Before April 2028:** give the storing step less to sort.
8. **Not proven here:** the check of a provider's own total against the postings it sent was tested on made-up answers only, because no live read was allowed.

## The gate

After the merge of main: `ruff check`, `ruff format --check` and `mypy` are clean, all 27 test files pass (404 tests, the eight that need a browser included), `dbt build` on the fixtures ends with 129 of 129, `actionlint` is clean on the one changed workflow (`daily.yml`). `src/`, `dbt/` and `seeds/` are byte for byte what the last storms played. No job board was asked, no live run was started, `checks/request.yml` is as it was.

