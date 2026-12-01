"""Puzzle validation, bank integrity, and session state tests.

- Each behavior: a "works" case, a "refused" case, and the edges between.
- A full hint/apply solve keeps both invariants; hints refuse to reason
  from a mistake; tampered state is rejected.
- test_whole_bank (marked slow) re-checks every bank puzzle.
"""

import random

import pytest

from nodoku.board import PEERS
from nodoku.game import Game, step_view
from nodoku.puzzles import (
    LEVELS,
    PuzzleError,
    conflicts,
    count_solutions,
    load_bank,
    parse,
    pick,
    rate,
    unique_solution,
)


WIKI = ("530070000600195000098000060800060003"
        "400803001700020006060000280000419005000080079")
WIKI_SOLUTION = ("534678912672195348198342567859761423"
                 "426853791713924856961537284287419635345286179")


# ---- puzzles.py ------------------------------------------------------------

def test_parse_accepts_dots_and_grid_characters():
    pretty = WIKI.replace("0", ".")
    framed = "\n".join("|".join(pretty[r * 9:r * 9 + 9]) for r in range(9))
    assert parse(framed) == parse(WIKI)


@pytest.mark.parametrize("bad", ["", "1" * 80, "1" * 82])
def test_parse_rejects_wrong_length(bad):
    with pytest.raises(PuzzleError, match="81 cells"):
        parse(bad)


def test_unique_solution_matches_known_answer():
    assert "".join(map(str, unique_solution(WIKI))) == WIKI_SOLUTION


def test_puzzle_with_repeated_digit_is_refused():
    broken = "55" + WIKI[2:]
    with pytest.raises(PuzzleError, match="repeats"):
        unique_solution(broken)


def test_puzzle_with_two_solutions_is_refused():
    top_band_only = WIKI_SOLUTION[:27] + "0" * 54        # 27 givens, many answers
    assert count_solutions(parse(top_band_only))[0] == 2  # counter stops at 2
    with pytest.raises(PuzzleError, match="more than one solution"):
        unique_solution(top_band_only)


def test_too_few_givens_is_refused_before_searching():
    with pytest.raises(PuzzleError, match="17 givens"):
        unique_solution("1" + "0" * 80)


def test_unsolvable_puzzle_is_refused():
    # 1 at r1c3 breaks no rule, but the puzzle's only answer has 4 there
    wrong_given = WIKI[:2] + "1" + WIKI[3:]
    assert not conflicts(parse(wrong_given))
    with pytest.raises(PuzzleError, match="no solution"):
        unique_solution(wrong_given)


def test_rate_labels_by_hardest_technique():
    r = rate(WIKI)
    assert r.level == "easy" and r.hardest_technique in (
        "Naked Single", "Hidden Single")


def test_bank_is_unique_logic_solvable_and_correctly_labeled():
    bank = load_bank()
    assert set(bank) == set(LEVELS)
    for level in LEVELS:
        assert len(bank[level]) >= 30
        for item in bank[level][:10]:                   # full check below
            assert rate(item["puzzle"]).level == level
            unique_solution(item["puzzle"])


@pytest.mark.slow
def test_whole_bank():
    for level, items in load_bank().items():
        for item in items:
            assert rate(item["puzzle"]).level == level
            unique_solution(item["puzzle"])


def test_pick_returns_requested_level_and_rejects_unknown():
    rng = random.Random(1)
    assert pick("hard", rng) in load_bank()["hard"]
    with pytest.raises(PuzzleError, match="Invalid level"):
        pick("extreme")


# ---- game.py: placing and erasing ------------------------------------------

def game():
    return Game(WIKI)


def test_correct_placement_is_ok_and_updates_peer_candidates():
    g = game()
    assert g.place(2, 4).status == "ok"                 # r1c3's answer is 4
    assert all(4 not in g.candidates(p) for p in PEERS[2])


def test_wrong_but_legal_placement_is_placed_and_flagged():
    g = game()
    assert g.place(2, 1).status == "wrong"              # legal, not the answer
    assert g.values[2] == 1 and g.mistakes == [2]


def test_conflicting_placement_is_refused_with_the_clashing_cells():
    g = game()
    move = g.place(2, 5)                                # 5 is at r1c1
    assert move.status == "conflict" and 0 in move.conflicts
    assert g.values[2] == 0


def test_givens_cannot_change():
    g = game()
    assert g.place(0, 1).status == "given"
    assert g.erase(0).status == "given"


def test_erase_and_erase_empty():
    g = game()
    g.place(2, 4)
    assert g.erase(2).status == "erased" and g.values[2] == 0
    assert g.erase(2).status == "empty"


@pytest.mark.parametrize("cell,digit", [(-1, 1), (81, 1), (2, 0), (2, 10)])
def test_out_of_range_placements_raise(cell, digit):
    with pytest.raises(ValueError):
        game().place(cell, digit)


# ---- game.py: hints, apply, undo -------------------------------------------

def test_hint_apply_loop_solves_the_puzzle_and_keeps_invariants():
    g = game()
    for _ in range(200):
        h = g.hint()
        if h.status != "step":
            break
        g.apply(h.step)
        assert not conflicts(g.values)                  # invariant 1
        assert all(g.solution[c] != d for c, d in g.eliminated)  # invariant 2
    assert h.status == "solved" and g.is_solved


def test_hint_refuses_to_reason_from_a_mistake():
    g = game()
    g.place(2, 1)
    h = g.hint()
    assert h.status == "mistakes" and h.mistakes == [2] and h.step is None


def test_hint_is_deterministic_so_a_stateless_server_can_repeat_it():
    a, b = game().hint(), game().hint()
    assert a.step.to_dict() == b.step.to_dict()


def test_undo_restores_each_change_in_reverse():
    g = game()
    start = g.to_state()
    g.place(2, 4)
    g.apply(g.hint().step)
    g.erase(2)
    assert g.undo() and g.undo() and g.undo()
    assert g.to_state() == start
    assert g.undo() is False                            # empty stack


def test_apply_rejects_a_step_that_no_longer_fits():
    g = game()
    step = g.hint().step
    g.apply(step)
    with pytest.raises(ValueError, match="doesn't fit"):
        g.apply(step)


def test_stuck_is_reported_honestly():
    # a hard bank puzzle with the advanced techniques switched off
    from nodoku import solver
    hard = load_bank()["hard"][0]["puzzle"]
    g = Game(hard)
    original = solver.TECHNIQUES[:]
    try:
        solver.TECHNIQUES[:] = original[:2]             # singles only
        for _ in range(200):
            h = g.hint()
            if h.status != "step":
                break
            g.apply(h.step)
        assert h.status == "stuck"
    finally:
        solver.TECHNIQUES[:] = original


# ---- game.py: saved state (what the web client sends back) -----------------

def test_state_round_trips_with_an_elimination():
    g = Game(load_bank()["medium"][0]["puzzle"])        # needs eliminations
    while not g.eliminated:                             # until a hint eliminates
        h = g.hint()
        assert h.status == "step"
        g.apply(h.step)
    again = Game(**g.to_state())
    assert again.to_state() == g.to_state()
    assert again.board.candidates == g.board.candidates


@pytest.mark.parametrize("values,eliminated,message", [
    ("1" + WIKI[1:], None, "given digit was changed"),
    (WIKI[:2] + "5" + WIKI[3:], None, "repeats"),
    ("9" * 81, None, "given digit"),
    (None, [[2, 4]], "removes the correct digit"),
    (None, [[2, 11]], "Invalid elimination"),
    (None, [[90, 1]], "Invalid elimination"),
    (None, [["2", 1]], "Invalid elimination"),
])
def test_tampered_state_is_rejected(values, eliminated, message):
    with pytest.raises(PuzzleError, match=message):
        Game(WIKI, values, eliminated)


def test_eliminations_on_filled_cells_are_dropped():
    g = Game(WIKI, WIKI[:2] + "4" + WIKI[3:], [[2, 1]])
    assert g.eliminated == frozenset()


def test_step_view_has_hodoku_notation():
    g = game()
    view = step_view(g.hint().step)
    assert view["kind"] == "placement" and view["level"] == "easy"
    assert view["moves"][0].startswith("r") and "=" in view["moves"][0]
