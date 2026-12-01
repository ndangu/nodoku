"""Advanced detector tests using controlled candidate grids.

- Each grid sets only the candidates a technique reasons about (every
  other cell keeps all nine), then checks the exact move.
- Cases that must not fire, the needs_unique markers, and a small
  soundness run on real puzzles (full run: check_soundness.py).
"""

import pytest

from nodoku.advanced import (
    box_of,
    bug_plus_one,
    empty_rectangle,
    finned_jellyfish,
    finned_swordfish,
    finned_x_wing,
    full_house,
    hidden_quadruple,
    hidden_rectangle,
    naked_quadruple,
    unique_rectangle,
    wxyz_wing,
)
from nodoku.board import COLS, ROWS, Board
from scripts.check_soundness import check


def cell(name: str) -> int:
    """'r5c4' -> 39."""
    return (int(name[1]) - 1) * 9 + int(name[3]) - 1


def grid(candidates: dict[str, set] | None = None,
         only: dict[int, list[str]] | None = None) -> Board:
    """An empty board where every cell has 1-9, then:
    `only[d]` keeps digit d in just those cells; `candidates` sets cells exactly."""
    b = Board([0] * 81)
    for d, keep in (only or {}).items():
        keep_cells = {cell(n) for n in keep}
        for c in range(81):
            if c not in keep_cells:
                b.candidates[c].discard(d)
    for name, values in (candidates or {}).items():
        b.candidates[cell(name)] = set(values)
    return b


def elims(step) -> set[tuple[str, int]]:
    return {(f"r{c // 9 + 1}c{c % 9 + 1}", d) for c, d in step.eliminations}


# ---- Full House and quadruples ---------------------------------------------------

SOLVED = ("534678912672195348198342567859761423"
          "426853791713924856961537284287419635345286179")


def test_full_house_places_the_missing_digit():
    b = Board.from_string("0" + SOLVED[1:])
    step = full_house(b)
    assert step.technique == "Full House" and step.placements == [(0, 5)]


def test_full_house_partitions():
    two_in_row = [0, 0] + [int(x) for x in SOLVED[2:]]  # column 1 has one gap
    assert full_house(Board(two_in_row)).placements in ([(0, 5)], [(1, 3)])
    square = [int(x) for x in SOLVED]
    for c in (0, 1, 9, 10):                       # every house has 2+ gaps
        square[c] = 0
    assert full_house(Board(square)) is None


def test_naked_quadruple():
    b = grid({"r1c1": {1, 2}, "r1c2": {2, 3}, "r1c4": {3, 4}, "r1c7": {1, 4}})
    step = naked_quadruple(b)
    assert step.technique == "Naked Quadruple"
    assert elims(step) == {(f"r1c{c}", d) for c in (3, 5, 6, 8, 9)
                           for d in (1, 2, 3, 4)}


def test_hidden_quadruple():
    row1 = ["r1c1", "r1c3", "r1c5", "r1c8"]
    others = [n for n in (f"r1c{c}" for c in range(1, 10)) if n not in row1]
    b = grid(only={d: row1 + [f"r{r}c{c}" for r in range(2, 10)
                              for c in range(1, 10)] for d in (1, 2, 3, 4)})
    assert all(d not in b.candidates[cell(n)] for n in others for d in (1, 2, 3, 4))
    step = hidden_quadruple(b)
    assert step.technique == "Hidden Quadruple"
    assert elims(step) == {(n, d) for n in row1 for d in range(5, 10)}


def test_no_quadruple_when_five_digits_are_used():
    b = grid({"r1c1": {1, 2}, "r1c2": {2, 3}, "r1c4": {3, 4}, "r1c7": {1, 5}})
    assert naked_quadruple(b) is None


# ---- Empty Rectangle -----------------------------------------------------------

def er_board(link=("r1c5", "r6c5"), box=("r1c2", "r1c3", "r2c1", "r3c1")):
    """Digit 1 lives only in the box, the link, and the target r6c1."""
    return grid(only={1: list(box) + list(link) + ["r6c1"]})


def test_empty_rectangle_column_link():
    step = empty_rectangle(er_board())
    assert step.technique == "Empty Rectangle"
    assert elims(step) == {("r6c1", 1)}


def test_empty_rectangle_row_link():
    # turned 90 degrees: box 1 in row 1 / column 1, link in row 5.
    # r9c6 keeps column 6 from being a second link.
    b = grid(only={1: ["r1c2", "r1c3", "r2c1", "r3c1", "r5c1", "r5c6",
                       "r1c6", "r9c6"]})
    step = empty_rectangle(b)
    assert step.technique == "Empty Rectangle"
    assert elims(step) == {("r1c6", 1)}


def test_box_in_one_line_is_not_an_empty_rectangle():
    assert empty_rectangle(er_board(box=("r1c1", "r1c2", "r1c3"))) is None


def test_link_ending_in_the_box_rows_gives_nothing():
    assert empty_rectangle(er_board(link=("r1c5", "r2c5"))) is None


# ---- finned and sashimi fish -----------------------------------------------------

def fish_board(row5):
    """Digit 1 only in rows 1 and 5, plus r4c8 and r6c8 (the targets)."""
    return grid(only={1: ["r1c2", "r1c8", *row5, "r4c8", "r6c8"]})


def test_finned_x_wing():
    step = finned_x_wing(fish_board(["r5c2", "r5c8", "r5c9"]))
    assert step.technique == "Finned X-Wing"
    assert elims(step) == {("r4c8", 1), ("r6c8", 1)}


def test_sashimi_x_wing():
    # r5c8 is missing: without the fin r5c9, row 5 has one cell
    step = finned_x_wing(fish_board(["r5c2", "r5c9"]))
    assert step.technique == "Sashimi X-Wing"
    assert elims(step) == {("r4c8", 1), ("r6c8", 1)}


def test_plain_x_wing_is_not_finned():
    assert finned_x_wing(fish_board(["r5c2", "r5c8"])) is None


def test_fin_outside_a_cover_box_gives_nothing():
    assert finned_x_wing(fish_board(["r5c2", "r5c8", "r5c5"])) is None


def test_finned_swordfish():
    b = grid(only={1: ["r1c1", "r1c5", "r4c5", "r4c9", "r7c1", "r7c9",
                       "r7c8", "r8c9", "r9c9"]})
    step = finned_swordfish(b)
    assert step.technique == "Finned Swordfish"
    assert elims(step) == {("r8c9", 1), ("r9c9", 1)}


def test_no_jellyfish_on_an_open_board():
    assert finned_jellyfish(Board([0] * 81)) is None


# ---- WXYZ-Wing -------------------------------------------------------------------

def test_wxyz_wing():
    b = grid({"r5c5": {1, 2, 3, 4}, "r5c1": {1, 4}, "r5c9": {2, 4},
              "r4c4": {3, 4}})
    step = wxyz_wing(b)
    assert step.technique == "WXYZ-Wing"
    assert elims(step) == {("r5c4", 4), ("r5c6", 4)}


def test_wxyz_needs_exactly_one_loose_digit():
    # all four in one row: every digit restricted, so it's a naked quad
    b = grid({"r5c5": {1, 2, 3, 4}, "r5c1": {1, 4}, "r5c9": {2, 4},
              "r5c3": {3, 4}})
    assert wxyz_wing(b) is None


# ---- uniqueness ----------------------------------------------------------------

A, B, C, D = "r1c1", "r1c4", "r2c1", "r2c4"      # boxes 1 and 2


def test_rectangle_corners_span_two_boxes():
    assert len({box_of(cell(n)) for n in (A, B, C, D)}) == 2


def test_ur_type_1():
    step = unique_rectangle(grid({A: {1, 2}, B: {1, 2}, C: {1, 2},
                                  D: {1, 2, 3}}))
    assert step.technique == "Unique Rectangle (Type 1)"
    assert elims(step) == {(D, 1), (D, 2)}


def test_ur_type_2():
    step = unique_rectangle(grid({A: {1, 2}, B: {1, 2}, C: {1, 2, 3},
                                  D: {1, 2, 3}}))
    assert step.technique == "Unique Rectangle (Type 2)"
    assert elims(step) == {(f"r2c{c}", 3) for c in (2, 3, 5, 6, 7, 8, 9)}


def test_ur_type_5_diagonal():
    step = unique_rectangle(grid({A: {1, 2}, D: {1, 2}, B: {1, 2, 3},
                                  C: {1, 2, 3}}))
    assert step.technique == "Unique Rectangle (Type 5)"
    assert elims(step) == {("r1c2", 3), ("r1c3", 3), ("r2c5", 3),
                           ("r2c6", 3)}


def test_ur_type_4():
    row2 = [f"r2c{c}" for c in (2, 3, 5, 6, 7, 8, 9)]
    b = grid({A: {1, 2}, B: {1, 2}, C: {1, 2, 5}, D: {1, 2, 6}})
    for n in row2:
        b.candidates[cell(n)].discard(1)
    step = unique_rectangle(b)
    assert step.technique == "Unique Rectangle (Type 4)"
    assert elims(step) == {(C, 2), (D, 2)}


def test_ur_type_3():
    b = grid({A: {1, 2}, B: {1, 2}, C: {1, 2, 3}, D: {1, 2, 4},
              "r2c7": {3, 4}})
    step = unique_rectangle(b)
    assert step.technique == "Unique Rectangle (Type 3)"
    assert elims(step) == {(f"r2c{c}", d) for c in (2, 3, 5, 6, 8, 9)
                           for d in (3, 4)}


def test_ur_type_6():
    b = grid({A: {1, 2}, D: {1, 2}, B: {1, 2, 5}, C: {1, 2, 6}})
    for r in (0, 1):
        for c in ROWS[r]:
            if c not in (cell(A), cell(B), cell(C), cell(D)):
                b.candidates[c].discard(1)
    step = unique_rectangle(b)
    assert step.technique == "Unique Rectangle (Type 6)"
    assert elims(step) == {(B, 1), (C, 1)}


def test_no_rectangle_inside_one_box_or_across_four():
    # r1c1 r1c2 r2c1 r2c2: one box; r1c1 r1c4 r4c1 r4c4: four boxes
    assert unique_rectangle(grid({"r1c1": {1, 2}, "r1c2": {1, 2},
                                  "r2c1": {1, 2}, "r2c2": {1, 2, 3}})) is None
    assert unique_rectangle(grid({"r1c1": {1, 2}, "r1c4": {1, 2},
                                  "r4c1": {1, 2}, "r4c4": {1, 2, 3}})) is None


def test_hidden_rectangle():
    b = grid({A: {1, 2}, D: {1, 2, 7, 8}})
    for c in ROWS[1] + COLS[3]:
        if c not in (cell(B), cell(C), cell(D)):
            b.candidates[c].discard(1)
    step = hidden_rectangle(b)
    assert step.technique == "Hidden Rectangle"
    assert elims(step) == {(D, 2)}


def test_hidden_rectangle_needs_both_lines_locked():
    b = grid({A: {1, 2}, D: {1, 2, 7, 8}})
    for c in ROWS[1]:                              # only the row is locked
        if c not in (cell(C), cell(D)):
            b.candidates[c].discard(1)
    assert hidden_rectangle(b) is None


def test_uniqueness_detectors_are_marked():
    assert unique_rectangle.needs_unique and hidden_rectangle.needs_unique
    assert bug_plus_one.needs_unique
    assert not getattr(wxyz_wing, "needs_unique", False)


def test_bug_plus_one_on_a_real_position():
    # found by check_soundness.py; the answer at r9c7 is 4
    values = ("410832070507140328300750010251968743800274951974513862"
              "705091086040085097000027030")
    eliminated = [[6, 1], [19, 1], [19, 3], [19, 6], [19, 9], [20, 3],
                  [20, 6], [20, 9], [24, 1], [55, 9], [63, 3], [65, 6],
                  [73, 2], [73, 6], [74, 2], [74, 6]]
    b = Board.from_string(values)
    for c, d in eliminated:
        b.eliminate(c, d)
    step = bug_plus_one(b)
    assert step.technique == "BUG+1" and step.placements == [(78, 4)]


def test_bug_plus_one_needs_one_trivalue_cell():
    assert bug_plus_one(Board([0] * 81)) is None


# ---- soundness against real solutions ---------------------------------------------

@pytest.fixture(scope="module")
def soundness():
    return check(6, seed=11)


def test_every_detector_is_sound_on_real_puzzles(soundness):
    """Every detector at every position of 6 solves agrees with the answer."""
    assert soundness["failures"] == []
    assert soundness["steps_checked"] > 1000


@pytest.mark.parametrize("name", ["Finned X-Wing", "Empty Rectangle",
                                  "Unique Rectangle (Type 1)", "WXYZ-Wing",
                                  "Hidden Rectangle", "Naked Quadruple"])
def test_new_techniques_fire_on_real_puzzles(soundness, name):
    assert soundness["fires"][name] > 0
