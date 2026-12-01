"""Difficulty-constrained generation and technique drill tests.

- Generated puzzles: unique (backtracking re-check), symmetric, rated at
  the level asked; same seed -> same puzzle; the budget stops the search.
- fits agrees with the rating without uniqueness techniques.
- Every stored drill asks for exactly its technique, and its template
  passes the explanation guard.
"""

import json
import random
from pathlib import Path

import pytest

from nodoku import explain
from nodoku.board import Board
from nodoku.game import Game
from nodoku.generator import (
    _TIERS,
    Drill,
    drills_in,
    find_drill,
    fits,
    generate,
    symmetric_pairs,
)
from nodoku.puzzles import (
    LEVEL_OF_TIER,
    LEVELS,
    TECHNIQUE_ORDER,
    count_solutions,
    load_bank,
    parse,
    rate,
)
from nodoku.techniques import TECHNIQUES


DRILLS = json.loads((Path(__file__).parents[1] / "nodoku" / "data" / "drills.json").read_text())


# ---- generating at a level ----------------------------------------------------

def test_symmetric_pairs_cover_every_cell_once():
    cells = [c for group in symmetric_pairs() for c in group]
    assert sorted(cells) == list(range(81))
    assert all(len(g) == 1 or g[0] + g[1] == 80 for g in symmetric_pairs())


@pytest.mark.parametrize("level", LEVELS)
@pytest.mark.parametrize("seed", [1, 2])
def test_generated_puzzle_is_unique_symmetric_and_at_the_level(level, seed):
    g = generate(level, random.Random(seed), budget_s=60)
    grid = parse(g.puzzle)
    assert g.level == level and rate(g.puzzle).level == level
    assert count_solutions(grid)[0] == 1         # independent of the dig's proof
    assert all((grid[i] == 0) == (grid[80 - i] == 0) for i in range(81))
    assert g.clues == sum(1 for v in grid if v)


def test_asymmetric_option():
    g = generate("easy", random.Random(3), symmetric=False)
    assert rate(g.puzzle).level == "easy"
    assert count_solutions(parse(g.puzzle))[0] == 1


def test_same_seed_same_puzzle():
    a = generate("medium", random.Random(9), budget_s=60)
    b = generate("medium", random.Random(9), budget_s=60)
    assert a.puzzle == b.puzzle


def test_unknown_level_raises():
    with pytest.raises(ValueError, match="Invalid level"):
        generate("extreme")


def test_budget_stops_between_grids():
    # find a seed whose first grid misses the level, then make time run out
    seed = next(s for s in range(50)
                if generate("hard", random.Random(s), budget_s=60).attempts > 1)
    ticks = iter([0.0, 100.0, 100.0])      # start, then the check after grid 1
    assert generate("hard", random.Random(seed), budget_s=3,
                    clock=lambda: next(ticks)) is None


def test_fits_agrees_with_the_rating_without_uniqueness():
    """fits() leaves uniqueness techniques out (the dig cannot assume what
    it's proving), so it matches the rating made without them."""
    for items in load_bank().values():
        for item in items[:8]:
            grid = list(parse(item["puzzle"]))
            level = rate(item["puzzle"], use_uniqueness=False).level
            for ceiling in LEVELS:
                expected = (level is not None
                            and LEVELS.index(level) <= LEVELS.index(ceiling))
                assert fits(grid, ceiling) is expected


def test_tier_table_matches_what_detectors_report():
    """The generator's detector -> level table must agree with each Step."""
    checked = 0
    for drills in DRILLS["drills"].values():
        for d in drills[:2]:
            board = Board.from_string(d["puzzle"])
            for c, digit in d["eliminated"]:
                board.eliminate(c, digit)
            for detector in TECHNIQUES:
                step = detector(board)
                if step:
                    expected = _TIERS.get(detector.__name__, "hard")
                    assert LEVEL_OF_TIER[step.tier] == expected
                    checked += 1
    assert checked > 20


# ---- drills -------------------------------------------------------------------

def test_every_stored_drill_asks_for_exactly_its_technique():
    total = 0
    for technique, drills in DRILLS["drills"].items():
        for d in drills:
            g = Game(d["puzzle"], eliminated=d["eliminated"])
            hint = g.hint()
            assert hint.status == "step"
            assert hint.step.technique == technique
            total += 1
    assert total >= 100


def test_every_drill_template_passes_the_explanation_guard():
    """New techniques too: the fallback wording is always faithful."""
    checked = set()
    for technique, drills in DRILLS["drills"].items():
        for d in drills[:2]:
            g = Game(d["puzzle"], eliminated=d["eliminated"])
            step = g.hint().step
            for level in explain.LEVELS:
                for mode in explain.MODES:
                    facts = explain.build_facts(g.board, step, level, mode)
                    reply = {"technique": step.technique,
                             "text": explain.template(facts)}
                    assert explain.check(reply, facts) == [], (
                        technique, level, mode)
            checked.add(technique)
    assert len(checked) >= 20


def test_drill_counts_are_consistent():
    assert set(DRILLS["drills"]) == set(TECHNIQUE_ORDER)
    for technique, drills in DRILLS["drills"].items():
        assert len(drills) <= DRILLS["appears_in"][technique]


def test_drills_in_returns_first_use_positions():
    item = load_bank()["hard"][0]
    found = drills_in(item["puzzle"])
    assert item["hardest"] in found
    for technique, drill in found.items():
        assert isinstance(drill, Drill)
        assert Game(drill.puzzle, eliminated=drill.eliminated) \
            .hint().step.technique == technique


def test_find_drill_on_request():
    d = find_drill("Locked Candidates (Pointing)", random.Random(5),
                   budget_s=60)
    assert d.technique == "Locked Candidates (Pointing)"
    assert Game(d.puzzle, eliminated=d.eliminated).hint().step.technique \
        == d.technique


def test_find_drill_rejects_unknown_and_times_out():
    with pytest.raises(ValueError, match="Invalid technique"):
        find_drill("Guessing")
    ticks = iter([0.0, 100.0])
    assert find_drill("Jellyfish", budget_s=1,
                      clock=lambda: next(ticks)) is None
