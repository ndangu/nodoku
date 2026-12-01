"""Board parsing, candidate invariants, detectors, and solver tests.

- Each technique: fires on a hand-built position with the exact move.
- Full solves: match the known solution; no step removes a true digit
  (also on generated and hard puzzles).
"""
from nodoku.board import COLS, PEERS, Board
from nodoku.solver import apply_step, find_next_step, solve
from nodoku.techniques import (
    claiming,
    hidden_pair,
    hidden_single,
    hidden_triple,
    naked_pair,
    naked_single,
    naked_triple,
    pointing,
    swordfish,
    turbot_fish,
    x_wing,
    xy_wing,
    xyz_wing,
)


# canonical Wikipedia puzzle + its unique solution
WIKI = ("530070000600195000098000060800060003"
        "400803001700020006060000280000419005000080079")
WIKI_SOLUTION = ("534678912672195348198342567859761423"
                 "426853791713924856961537284287419635345286179")


def blank():
    """All-empty board: every cell has candidates {1..9}."""
    return Board.from_string("0" * 81)


# ---- board basics ---------------------------------------------------------

def test_parse_accepts_dots_and_zeros():
    b = Board.from_string(WIKI.replace("0", "."))
    assert b.to_string() == WIKI
    assert b.values[0] == 5 and b.values[2] == 0


def test_bad_length_rejected():
    import pytest
    with pytest.raises(ValueError):
        Board.from_string("123")


def test_candidates_exclude_peers():
    b = Board.from_string(WIKI)
    # r1c1 = 5 is filled; its empty peer r1c3 cannot be 5
    assert 5 not in b.candidates[2]


# ---- full solve -----------------------------------------------------------

def test_solves_wikipedia_puzzle_exactly():
    b = Board.from_string(WIKI)
    solved, steps = solve(b)
    assert solved
    assert b.to_string() == WIKI_SOLUTION
    assert b.is_valid()
    assert len(steps) > 0


def test_solver_never_guesses_or_corrupts():
    # an empty board has no forced move; the solver must stop, not guess
    b = blank()
    solved, steps = solve(b)
    assert not solved and steps == []


# ---- individual techniques ------------------------------------------------

def test_naked_single():
    b = blank()
    b.candidates[40] = {7}
    step = naked_single(b)
    assert step and step.placements == [(40, 7)]


def test_hidden_single():
    b = blank()
    for c in range(1, 9):        # remove 7 from the rest of row 0
        b.candidates[c].discard(7)
    step = hidden_single(b)
    assert step and step.placements == [(0, 7)]


def test_pointing():
    b = blank()
    for c in (9, 10, 11, 18, 19, 20):   # box 0 minus its top row
        b.candidates[c].discard(4)
    step = pointing(b)
    assert step is not None
    # 4 is now confined to row 0 inside box 0 -> removed from rest of row 0
    assert set(step.eliminations) == {(c, 4) for c in range(3, 9)}


def test_claiming():
    b = blank()
    for c in range(3, 9):        # row 0 outside box 0
        b.candidates[c].discard(4)
    step = claiming(b)
    assert step is not None
    # 4 confined to box 0 within row 0 -> removed from rest of box 0
    assert set(step.eliminations) == {(c, 4) for c in (9, 10, 11, 18, 19, 20)}


def test_naked_pair():
    b = blank()
    b.candidates[0] = {1, 2}
    b.candidates[1] = {1, 2}
    step = naked_pair(b)
    assert step is not None
    assert (2, 1) in step.eliminations and (8, 2) in step.eliminations
    assert all(c not in (0, 1) for c, _ in step.eliminations)


def test_hidden_pair():
    b = blank()
    for c in range(2, 9):        # 8 and 9 only possible in r1c1, r1c2
        b.candidates[c].discard(8)
        b.candidates[c].discard(9)
    step = hidden_pair(b)
    assert step is not None
    # the two cells keep only {8,9}; everything else is eliminated from them
    for c in (0, 1):
        elim_digits = {d for cc, d in step.eliminations if cc == c}
        assert elim_digits == {1, 2, 3, 4, 5, 6, 7}


def test_naked_triple():
    b = blank()
    b.candidates[0] = {1, 2}
    b.candidates[1] = {2, 3}
    b.candidates[2] = {1, 3}
    step = naked_triple(b)
    assert step is not None
    # 1,2,3 locked to the three cells -> removed from the rest of row 0
    assert (3, 1) in step.eliminations
    assert all(c not in (0, 1, 2) for c, _ in step.eliminations)


def test_x_wing():
    b = blank()
    # confine digit 3 in rows 0 and 4 to columns 2 and 5 only
    for r in (0, 4):
        for col in range(9):
            if col not in (2, 5):
                b.candidates[r * 9 + col].discard(3)
    step = x_wing(b)
    assert step is not None and step.technique == "X-Wing"
    corners = {2, 5, 38, 41}
    # 3 removed from columns 2 and 5 in every non-corner cell
    expected = {(c, 3) for col in (2, 5) for c in COLS[col] if c not in corners}
    assert set(step.eliminations) == expected


def test_find_next_step_prefers_easiest():
    # prefer the naked single when both a single and pair apply
    b = blank()
    b.candidates[40] = {7}
    b.candidates[0] = {1, 2}
    b.candidates[1] = {1, 2}
    step = find_next_step(b)
    assert step.technique == "Naked Single"


# ---- expanded techniques --------------------------------------------------


def test_hidden_triple():
    b = blank()
    for c in range(3, 9):              # 1, 2, 3 only possible in r1c1..r1c3
        for d in (1, 2, 3):
            b.candidates[c].discard(d)
    step = hidden_triple(b)
    assert step is not None and step.technique == "Hidden Triple"
    for c in (0, 1, 2):
        assert {d for cc, d in step.eliminations if cc == c} == {4, 5, 6, 7, 8, 9}


def test_swordfish():
    b = blank()
    allowed = {0: {1, 4}, 3: {4, 7}, 6: {1, 7}}   # digit 5's columns in rows 1, 4, 7
    for r, cols in allowed.items():
        for col in range(9):
            if col not in cols:
                b.candidates[r * 9 + col].discard(5)
    step = swordfish(b)
    assert step is not None and step.technique == "Swordfish"
    expected = {(r * 9 + col, 5) for col in (1, 4, 7) for r in range(9) if r not in allowed}
    assert set(step.eliminations) == expected


def test_xy_wing():
    b = blank()
    b.candidates[0] = {1, 2}     # pivot r1c1
    b.candidates[4] = {1, 3}     # pincer r1c5 (same row)
    b.candidates[18] = {2, 3}    # pincer r3c1 (same box/column)
    step = xy_wing(b)
    assert step is not None and step.technique == "XY-Wing"
    expected = {(c, 3) for c in (PEERS[4] & PEERS[18]) - {0}}
    assert set(step.eliminations) == expected


def test_xyz_wing():
    b = blank()
    b.candidates[0] = {1, 2, 3}  # pivot
    b.candidates[4] = {1, 3}
    b.candidates[18] = {2, 3}
    step = xyz_wing(b)
    assert step is not None and step.technique == "XYZ-Wing"
    expected = {(c, 3) for c in (PEERS[0] & PEERS[4] & PEERS[18])}
    assert set(step.eliminations) == expected


def test_invariant_on_generated_puzzles():
    """No technique may ever eliminate the true digit, on real unique puzzles."""
    import random

    from scripts.benchmark import invariant_holds, make_unique_puzzle
    rng = random.Random(1)
    for _ in range(8):
        puzzle, solution = make_unique_puzzle(rng, 26)
        b = Board.from_string(puzzle)
        solved, _ = solve(b)
        assert invariant_holds(b, solution)
        if solved:
            assert b.values == solution


def test_skyscraper_fires_and_is_sound():
    b = blank()
    for col in range(9):                 # digit 6: row 1 only at c2,c5; row 3 only at c2,c6
        if col not in (1, 4):
            b.candidates[0 * 9 + col].discard(6)
        if col not in (1, 5):
            b.candidates[2 * 9 + col].discard(6)
    step = turbot_fish(b)
    assert step is not None and step.technique in ("Skyscraper", "2-String Kite", "Turbot Fish")
    a1, _, _, b1 = step.highlight_cells
    for c, d in step.eliminations:        # every target sees both chain ends
        assert d == 6 and c in PEERS[a1] and c in PEERS[b1]


def test_every_step_is_sound_on_hard_puzzles():
    """Walk the solver one step at a time on hard unique puzzles and check every
    placement and elimination against the known solution."""
    import random

    from nodoku.solver import find_next_step
    from scripts.benchmark import make_unique_puzzle
    rng = random.Random(3)
    fired = set()
    for _ in range(12):
        puzzle, solution = make_unique_puzzle(rng, 24)
        b = Board.from_string(puzzle)
        while not b.is_solved():
            step = find_next_step(b)
            if step is None:
                break
            fired.add(step.technique)
            for c, d in step.placements:
                assert solution[c] == d, f"{step.technique} placed a wrong digit"
            for c, d in step.eliminations:
                assert solution[c] != d, f"{step.technique} eliminated the true digit"
            apply_step(b, step)
    assert "Naked Single" in fired or "Hidden Single" in fired
