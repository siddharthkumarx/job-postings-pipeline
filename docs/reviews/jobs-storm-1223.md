# The storm: 60 days of the daily run against 1,500 boards that misbehave

**Continue here:** stage C. The baseline (stage B) is measured and stands below. Fixed with tests so far: boards that say something false, boards that are gone, ids given anew or used again (D-023), storage, publishing, the slot after midnight, the commit, telling the owner (D-024). Now: the same storms again on the fixed code, then what is still wrong in them.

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
