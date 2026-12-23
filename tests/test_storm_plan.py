"""The storm itself (tests/storm): every pair of troubles meets, the seed fixes everything,
and nothing in it can reach the network. How to run it: docs/reviews/jobs-storm-1223.md."""

from __future__ import annotations

from collections import Counter, defaultdict
from itertools import combinations
from pathlib import Path

from tests.storm.machine import Storm
from tests.storm.plan import MACHINE, all_pairs, main_plan, side_plans
from tests.storm.world import KINDS, Config, World


def test_every_pair_of_board_troubles_shares_a_board() -> None:
    world = World(Config())
    had: dict[str, set[str]] = defaultdict(set)  # a company that moves has two boards
    for b in world.boards:
        had[b.company] |= {k for k, _ in b.kinds}
    met = {frozenset(p) for kinds in had.values() for p in combinations(sorted(kinds), 2)}
    assert {frozenset(p) for p in combinations(KINDS, 2)} <= met
    calm = Counter(not b.kinds for b in world.boards)
    assert calm[True] > 900, "most boards must be calm, as in real life"


def test_every_pair_of_machine_troubles_meets() -> None:
    assert all_pairs() <= main_plan().pairs()


def test_every_machine_trouble_meets_every_board_trouble_and_the_new_year(tmp_path: Path) -> None:
    plan = main_plan()
    storm = Storm(tmp_path, tmp_path, Config(), plan)
    storm.world = World(storm.cfg)
    storm._meet_everything()
    for machine in MACHINE:
        days = [d for d in plan.days if machine in plan.kinds(d)]
        for board in KINDS:
            # A posting that comes back after 30 days meets it on the day it leaves or returns.
            when = [*days, *(d + 30 for d in days if board == "reopened_30")]
            assert any(storm.world.active(board, d) for d in when), f"{machine} never meets {board}"
    turn = side_plans()
    assert set(turn) == set(MACHINE)
    assert {d for p in turn.values() for d in p.days} == {1, 2}, "31 December and 1 January"


def test_the_seed_fixes_the_storm() -> None:
    one, two = World(Config(boards=120, pairs=False)), World(Config(boards=120, pairs=False))
    assert one.truth() == two.truth()
    assert main_plan().days == main_plan().days
    assert World(Config(boards=120, pairs=False, seed=7)).truth() != one.truth()
