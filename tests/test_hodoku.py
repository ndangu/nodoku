"""Chain, ALS, complex fish, pattern, and last-resort detector tests.

- Each fixture (hodoku_positions.json) is a real hard-puzzle position
  where one detector fires: rebuild its candidates, rerun the detector,
  check the move against the solution and its template against the guard.
- Plus the cases that must not fire, and the rules the app relies on:
  last resort marked and last, the generator never digs with last resort
  or uniqueness, every name has a level and a definition.
"""

import json
from pathlib import Path

import pytest
from test_advanced import elims, grid

from nodoku import explain
from nodoku.board import Board
from nodoku.generator import _techniques_up_to
from nodoku.patterns import avoidable_rectangle, locked_pair, locked_triple
from nodoku.puzzles import LEVELS, TECHNIQUE_LEVEL, TECHNIQUE_ORDER
from nodoku.techniques import LAST_RESORT, TECHNIQUES_27, TECHNIQUES


FIXTURES = json.loads(
    (Path(__file__).parent / "data" / "hodoku_positions.json").read_text())
NEW = [t for t in TECHNIQUES if t not in TECHNIQUES_27]
BY_NAME = {t.__name__: t for t in TECHNIQUES}


def position(fixture: dict) -> Board:
    """Rebuild a fixture's board: "=5" is a solved cell, "137" candidates."""
    puzzle = fixture["puzzle"]
    cells = fixture["position"].split(",")
    values = [int(x[1]) if x.startswith("=") else 0 for x in cells]
    board = Board(values, givens=frozenset(
        c for c, ch in enumerate(puzzle) if ch != "0"))
    for c, x in enumerate(cells):
        if not x.startswith("="):
            board.candidates[c] = {int(d) for d in x}
    return board


def ids(fixture: dict) -> str:
    return fixture["technique"]


# ---- every new technique, on a real position -----------------------------------

@pytest.mark.parametrize("fixture", FIXTURES, ids=ids)
def test_detector_finds_the_same_sound_move(fixture):
    board = position(fixture)
    step = BY_NAME[fixture["detector"]](board)
    assert step is not None and step.technique == fixture["technique"]
    assert [list(p) for p in step.placements] == fixture["placements"]
    assert [list(e) for e in step.eliminations] == fixture["eliminations"]
    answer = [int(ch) for ch in fixture["solution"]]
    assert all(answer[c] == d for c, d in step.placements)
    assert all(answer[c] != d for c, d in step.eliminations)


@pytest.mark.parametrize("fixture", FIXTURES, ids=ids)
def test_explanation_template_passes_the_guard(fixture):
    board = position(fixture)
    step = BY_NAME[fixture["detector"]](board)
    for level in explain.LEVELS:
        for mode in explain.MODES:
            facts = explain.build_facts(board, step, level, mode)
            reply = {"technique": step.technique,
                     "text": explain.template(facts)}
            assert explain.check(reply, facts) == [], (level, mode)


def test_fixtures_cover_most_new_names():
    names = {f["technique"] for f in FIXTURES}
    assert {f["detector"] for f in FIXTURES} == {t.__name__ for t in NEW}
    assert len(names) >= 30


# ---- cases that must not fire ----------------------------------------------------

@pytest.mark.parametrize("detector", NEW, ids=lambda t: t.__name__)
def test_quiet_on_an_open_board(detector):
    """With every candidate open there's nothing to prove."""
    assert detector(Board([0] * 81)) is None


def test_locked_pair_on_a_hand_built_grid():
    b = grid({"r1c1": {1, 2}, "r1c2": {1, 2}})
    step = locked_pair(b)
    assert step.technique == "Locked Pair"
    lost = elims(step)
    assert ("r1c9", 1) in lost and ("r3c3", 2) in lost
    assert ("r4c1", 1) not in lost      # outside both houses
    assert ("r1c1", 1) not in lost      # the pair keeps its digits


def test_two_cells_in_different_boxes_are_not_locked():
    b = grid({"r1c3": {1, 2}, "r1c4": {1, 2}})
    assert locked_pair(b) is None and locked_triple(b) is None


def test_avoidable_rectangle_never_uses_givens():
    """The same position with every solved cell a given gives nothing."""
    fixture = next(f for f in FIXTURES
                   if f["technique"].startswith("Avoidable Rectangle"))
    board = position(fixture)
    assert avoidable_rectangle(board) is not None
    board.givens = frozenset(c for c in range(81) if board.values[c])
    assert avoidable_rectangle(board) is None


# ---- the rules the rest of the app relies on -------------------------------------

def test_last_resort_detectors_are_marked_and_run_last():
    assert TECHNIQUES[-len(LAST_RESORT):] == LAST_RESORT
    assert all(t.last_resort for t in LAST_RESORT)
    assert not any(getattr(t, "last_resort", False)
                   for t in TECHNIQUES[:-len(LAST_RESORT)])


@pytest.mark.parametrize("level", LEVELS)
def test_generator_never_digs_with_last_resort_or_uniqueness(level):
    for t in _techniques_up_to(level):
        assert not getattr(t, "last_resort", False)
        assert not getattr(t, "needs_unique", False)


def test_every_name_has_a_level_and_a_definition():
    for f in FIXTURES:
        assert f["technique"] in TECHNIQUE_LEVEL
    for name in TECHNIQUE_ORDER:
        assert explain._base_name(name) in explain.GLOSSARY, name


def test_searches_run_after_every_quick_technique():
    """fits() solves with the quick techniques first and only then adds
    the searches; that equals one full solve only if the searches come
    after every quick technique in the solver's order."""
    from nodoku.techniques import SEARCHES
    pattern = TECHNIQUES[:-len(LAST_RESORT)]
    assert pattern[-len(SEARCHES):] == SEARCHES
