# The storm: 60 days of the daily run against 1,500 boards that misbehave

**Continue here:** stage B. The storm plays (stage A done); three baseline storms on the unchanged code (67b1bfe) run into scratch folders. Next: `tests.storm.judge` on each, commit the table below, then stage C. Nothing in `src/`, `dbt/` or the workflows is changed yet.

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
