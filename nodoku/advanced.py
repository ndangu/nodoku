"""Advanced HoDoKu detectors, including uniqueness-based techniques.

- Full House, Naked/Hidden Quadruple, Empty Rectangle, finned and sashimi
  X-Wing / Swordfish / Jellyfish, WXYZ-Wing, Unique Rectangle (Types
  1-6), Hidden Rectangle, BUG+1.
- Same contract as techniques.py: pure, Board -> Step or None; each
  elimination argued by cases in its docstring.
- Uniqueness detectors add one premise: the puzzle has exactly one
  solution -> sound here, since Nodoku only teaches on proven-unique
  puzzles.
- They carry needs_unique -> never used to prove uniqueness (the
  generator's dig leaves them out).

Reference:
    https://hodoku.sourceforge.net/en/techniques.php
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from itertools import combinations

from nodoku.board import (
    BOXES,
    COLS,
    DIGITS,
    HOUSES,
    PEERS,
    ROWS,
    Board,
    house_name,
)
from nodoku.models import (
    TIER_ADVANCED,
    TIER_BASIC,
    TIER_EXPERT,
    Step,
    cell_name,
)


# ----------------------------------------------------------------------
# SHARED HELPERS
# ----------------------------------------------------------------------


def box_of(cell: int) -> int:
    """Return the box index (0-8) of a cell."""
    return (cell // 9 // 3) * 3 + cell % 9 // 3


def _spots(board: Board, house: list[int], digit: int) -> list[int]:
    """Return the cells of a house where `digit` is still a candidate."""
    return [c for c in house if digit in board.candidates[c]]


SIZE_WORD = {2: "two", 3: "three", 4: "four"}


def _and(digits) -> str:
    """Return digits as words read: "2, 4, 7 and 9"."""
    items = [str(d) for d in digits]
    return items[0] if len(items) == 1 else (
        ", ".join(items[:-1]) + " and " + items[-1])


def _or(digits) -> str:
    """Return digits as alternatives: "6 or 9"."""
    return " or ".join(str(d) for d in digits)


def _names(cells: list[int] | tuple[int, ...]) -> str:
    return ", ".join(cell_name(c) for c in cells)


def _needs_unique(detector: Callable) -> Callable:
    """Mark a detector that requires a proven-unique puzzle."""
    detector.needs_unique = True
    return detector


# ----------------------------------------------------------------------
# SINGLES AND SUBSETS
# ----------------------------------------------------------------------


def full_house(board: Board) -> Step | None:
    """Full House: a house with one empty cell gets the one missing digit."""
    for house in HOUSES:
        empty = [c for c in house if not board.values[c]]
        if len(empty) != 1:
            continue
        cell = empty[0]
        missing = DIGITS - {board.values[c] for c in house}
        if len(missing) == 1 and missing <= board.candidates[cell]:
            d = next(iter(missing))
            return Step("Full House", TIER_BASIC,
                        f"{cell_name(cell)} is the last empty cell in "
                        f"{house_name(house)}; {d} is missing.",
                        placements=[(cell, d)], highlight_cells=[cell],
                        highlight_house=house_name(house))
    return None


def naked_quadruple(board: Board) -> Step | None:
    """Detect four cells restricted to four digits within one house.

    Four cells of a house whose candidates use only four digits own those
    digits (pigeonhole), so the rest of the house cannot hold them.
    """
    for house in HOUSES:
        cells = [c for c in house if 2 <= len(board.candidates[c]) <= 4]
        for quad in combinations(cells, 4):
            union = set().union(*(board.candidates[c] for c in quad))
            if len(union) != 4:
                continue
            elims = [(c, d) for c in house if c not in quad
                     for d in sorted(union) if d in board.candidates[c]]
            if elims:
                return Step("Naked Quadruple", TIER_ADVANCED,
                            f"In {house_name(house)}, {_names(quad)} hold "
                            f"only {_and(sorted(union))} between them.",
                            eliminations=elims, highlight_cells=list(quad),
                            highlight_house=house_name(house))
    return None


def hidden_quadruple(board: Board) -> Step | None:
    """Detect four digits restricted to four cells within one house.

    Four digits that fit only in the same four cells of a house own those
    cells, so every other candidate leaves them.
    """
    for house in HOUSES:
        open_digits = [d for d in sorted(DIGITS) if _spots(board, house, d)]
        for quad in combinations(open_digits, 4):
            cells = sorted({c for d in quad for c in _spots(board, house, d)})
            if len(cells) != 4:
                continue
            elims = [(c, d) for c in cells for d in sorted(board.candidates[c])
                     if d not in quad]
            if elims:
                return Step("Hidden Quadruple", TIER_ADVANCED,
                            f"In {house_name(house)}, "
                            f"{_and(quad)} are confined to {_names(cells)}.",
                            eliminations=elims, highlight_cells=cells,
                            highlight_house=house_name(house))
    return None


# ----------------------------------------------------------------------
# SINGLE-DIGIT PATTERNS: EMPTY RECTANGLE
# ----------------------------------------------------------------------


def empty_rectangle(board: Board) -> Step | None:
    """Detect an Empty Rectangle using a box intersection and strong link.

    The box's candidates for d all lie on one row and one column of the
    box, and a strong link on d sits outside the box.

    Row version (the column version is the same, turned 90 degrees): the
    box's d-cells lie in row R or column C. A column holds d in exactly two
    cells, one in row R (outside the box) and one in row R2 (outside the
    box's rows). Target: the cell at row R2, column C.

    - If the link's row-R end is d, the box's d cannot be in row R, so it's
      in column C inside the box, and the target (same column) cannot be d.
    - If it is not d, the link's other end, in row R2, is d, and the target
      (same row) cannot be d.
    """
    for d in sorted(DIGITS):
        for b, box in enumerate(BOXES):
            spots = _spots(board, box, d)
            rows, cols = {c // 9 for c in spots}, {c % 9 for c in spots}
            if len(spots) < 2 or len(rows) == 1 or len(cols) == 1:
                continue                    # one line is Locked Candidates
            box_rows = {b // 3 * 3 + i for i in range(3)}
            box_cols = {b % 3 * 3 + i for i in range(3)}
            for r in sorted(rows):
                for c in sorted(cols):
                    if not all(x // 9 == r or x % 9 == c for x in spots):
                        continue
                    step = (_er_link(board, d, b, spots, r, c, box_rows,
                                     box_cols, by_col=True)
                            or _er_link(board, d, b, spots, r, c, box_rows,
                                        box_cols, by_col=False))
                    if step:
                        return step
    return None


def _er_link(board: Board, d: int, b: int, spots: list[int], r: int, c: int,
             box_rows: set[int], box_cols: set[int],
             by_col: bool) -> Step | None:
    """Find the strong link and target for one Empty Rectangle."""
    lines = range(9)
    for i in lines:
        if (i in box_cols) if by_col else (i in box_rows):
            continue
        line = COLS[i] if by_col else ROWS[i]
        link = _spots(board, line, d)
        if len(link) != 2:
            continue
        near = [x for x in link if (x // 9 == r if by_col else x % 9 == c)]
        if len(near) != 1:
            continue
        far = link[1] if link[0] == near[0] else link[0]
        if by_col:
            if far // 9 in box_rows:
                continue
            target = far // 9 * 9 + c
        else:
            if far % 9 in box_cols:
                continue
            target = r * 9 + far % 9
        if d in board.candidates[target]:
            return Step("Empty Rectangle", TIER_ADVANCED,
                        f"In box {b + 1}, {d} is confined to row {r + 1} and "
                        f"column {c + 1}; with strong link "
                        f"{cell_name(near[0])}={cell_name(far)}, "
                        f"{cell_name(target)} sees a {d} either way.",
                        eliminations=[(target, d)],
                        highlight_cells=sorted({*spots, near[0], far}),
                        highlight_house=f"box {b + 1}")
    return None


# ----------------------------------------------------------------------
# FINNED AND SASHIMI FISH
# ----------------------------------------------------------------------


_FISH = {2: "X-Wing", 3: "Swordfish", 4: "Jellyfish"}


def _finned_fish(board: Board, size: int) -> Step | None:
    """Finned / Sashimi fish of a given size.

    Base lines: `size` rows (or columns) with d. Cover lines: `size`
    columns (or rows). Fins: base candidates outside the cover lines, all in
    one box. Target: a d-candidate in a cover line, outside the base lines,
    in the fin box.

    - If no fin is d, every base line's d is in the cover lines: `size`
      base lines fill `size` cover lines, so the cover lines hold no other
      d, and the target is not d.
    - If a fin is d, the target shares that fin's box, so it is not d.

    "Sashimi" means a base line keeps only one candidate once the fins are
    set aside, so without the fins it would not be a fish at all.
    """
    tier = TIER_EXPERT
    for d in sorted(DIGITS):
        for by_row in (True, False):
            lines, cross_lines = (ROWS, COLS) if by_row else (COLS, ROWS)

            def cross(c: int, by_row: bool = by_row) -> int:
                return c % 9 if by_row else c // 9

            def base_of(c: int, by_row: bool = by_row) -> int:
                return c // 9 if by_row else c % 9

            spots = {i: _spots(board, lines[i], d) for i in range(9)}
            live = [i for i in range(9) if spots[i]]
            for base in combinations(live, size):
                cells = [c for i in base for c in spots[i]]
                for b in sorted({box_of(c) for c in cells}):
                    zone = [c for c in cells if box_of(c) == b]
                    body_x = {cross(c) for c in cells if box_of(c) != b}
                    extra = sorted({cross(c) for c in zone} - body_x)
                    need = size - len(body_x)
                    if need < 0 or need > len(extra):
                        continue
                    for add in combinations(extra, need):
                        cover = body_x | set(add)
                        fins = [c for c in zone if cross(c) not in cover]
                        if not fins:
                            continue        # a plain fish: techniques.py
                        rest = {i: [c for c in spots[i] if c not in fins]
                                for i in base}
                        if any(not v for v in rest.values()):
                            continue
                        elims = [(c, d) for x in sorted(cover)
                                 for c in cross_lines[x]
                                 if base_of(c) not in base and box_of(c) == b
                                 and d in board.candidates[c]]
                        if not elims:
                            continue
                        sashimi = any(len(v) == 1 for v in rest.values())
                        name = ("Sashimi " if sashimi else "Finned ") \
                            + _FISH[size]
                        orient = "rows" if by_row else "columns"
                        keep = "columns" if by_row else "rows"
                        return Step(
                            name, tier,
                            f"In {SIZE_WORD[size]} {orient}, {d} is confined "
                            f"to "
                            f"{SIZE_WORD[size]} {keep}, except for the "
                            f"fin{'s' if len(fins) > 1 else ''} "
                            f"{_names(fins)} "
                            f"in box {b + 1}.",
                            eliminations=elims,
                            highlight_cells=sorted(cells))
    return None


def finned_x_wing(board: Board) -> Step | None:
    """Finned or Sashimi X-Wing (two base lines)."""
    return _finned_fish(board, 2)


def finned_swordfish(board: Board) -> Step | None:
    """Finned or Sashimi Swordfish (three base lines)."""
    return _finned_fish(board, 3)


def finned_jellyfish(board: Board) -> Step | None:
    """Finned or Sashimi Jellyfish (four base lines)."""
    return _finned_fish(board, 4)


# ----------------------------------------------------------------------
# WXYZ-WING
# ----------------------------------------------------------------------


def wxyz_wing(board: Board) -> Step | None:
    """WXYZ-Wing: four cells, four digits, only one digit unrestricted.

    A hinge and three cells it sees hold only four digits between them,
    and every digit but one, z, is restricted (all its cells see each
    other, so it fits in at most one of them).

    If none of the four were z, they'd need four values from the three
    restricted digits, each usable once: impossible. So some z-cell is z,
    and z leaves every cell that sees all the z-cells.
    """
    small = [c for c in range(81) if 2 <= len(board.candidates[c]) <= 4]
    for hinge in small:
        hc = board.candidates[hinge]
        wings = [c for c in small if c in PEERS[hinge]
                 and len(hc | board.candidates[c]) <= 4]
        for trio in combinations(wings, 3):
            cells = (hinge, *trio)
            union = set().union(*(board.candidates[c] for c in cells))
            if len(union) != 4:
                continue
            loose = [z for z in sorted(union)
                     if not all(y in PEERS[x] for x, y in combinations(
                         [c for c in cells if z in board.candidates[c]], 2))]
            if len(loose) != 1:
                continue
            z = loose[0]
            holders = [c for c in cells if z in board.candidates[c]]
            targets = set.intersection(*(PEERS[c] for c in holders))
            elims = [(c, z) for c in sorted(targets - set(cells))
                     if z in board.candidates[c]]
            if elims:
                return Step("WXYZ-Wing", TIER_EXPERT,
                            f"{_names(cells)} hold only "
                            f"{_and(sorted(union))}, all restricted but {z}, "
                            f"so one of them is {z}.",
                            eliminations=elims, highlight_cells=list(cells))
    return None


# ----------------------------------------------------------------------
# UNIQUENESS
# ----------------------------------------------------------------------


def _rectangles(board: Board) -> Iterator[tuple[list[int], int, int]]:
    """Yield (corners, a, b) for every possible deadly pattern.

    Four empty cells in two rows and two columns, spanning exactly two
    boxes, each still holding both a and b. If all four came down to just
    a/b, the a's and b's could swap places: two solutions.
    Corners are ordered r1c1, r1c2, r2c1, r2c2.
    """
    for r1, r2 in combinations(range(9), 2):
        for c1, c2 in combinations(range(9), 2):
            corners = [r1 * 9 + c1, r1 * 9 + c2, r2 * 9 + c1, r2 * 9 + c2]
            if len({box_of(c) for c in corners}) != 2:
                continue
            if any(board.values[c] for c in corners):
                continue
            common = set.intersection(*(board.candidates[c] for c in corners))
            for a, b in combinations(sorted(common), 2):
                yield corners, a, b


def _shared_houses(x: int, y: int) -> list[list[int]]:
    """Return the houses that contain both cells."""
    return [u for u in HOUSES if x in u and y in u]


def _ur(name_type: int, why: str, corners: list[int], elims: list,
        house: str = "") -> Step:
    return Step(f"Unique Rectangle (Type {name_type})", TIER_ADVANCED, why,
                eliminations=elims, highlight_cells=list(corners),
                highlight_house=house)


@_needs_unique
def unique_rectangle(board: Board) -> Step | None:
    """Unique Rectangle, types 1 to 6.

    Every type rests on one fact: the four corners cannot all end up a/b,
    because then a and b could swap and the puzzle would have two
    solutions. So at least one "roof" corner (a corner with more than a/b)
    must take one of its extra digits, and each type turns that into an
    elimination.
    """
    for corners, a, b in _rectangles(board):
        pair = {a, b}
        floor = [c for c in corners if board.candidates[c] == pair]
        roof = [c for c in corners if c not in floor]
        extras = {c: board.candidates[c] - pair for c in roof}
        ab = f"{a} and {b}"

        # type 1: one roof corner. it cannot be a or b.
        if len(roof) == 1:
            (r,) = roof
            elims = [(r, d) for d in (a, b)]
            return _ur(1, f"{_names(floor)} hold only {ab}, so "
                          f"{cell_name(r)} can't be {a} or {b} (two "
                          f"solutions).", corners, elims)

        # types 2 and 5: every roof corner is a/b plus the same one digit x.
        # one of them must be x, so x leaves cells that see all of them.
        one_extra = {frozenset(e) for e in extras.values()}
        if len(one_extra) == 1 and len(next(iter(one_extra))) == 1:
            x = next(iter(next(iter(one_extra))))
            seen = set.intersection(*(PEERS[c] for c in roof)) - set(corners)
            elims = [(c, x) for c in sorted(seen) if x in board.candidates[c]]
            if elims:
                adjacent = len(roof) == 2 and _shared_houses(*roof)
                return _ur(2 if adjacent else 5,
                           f"{_names(roof)} hold {ab} plus {x}; one of them "
                           f"is {x}, or there would be two solutions.",
                           corners, elims)

        if len(roof) != 2:
            continue
        r1, r2 = roof
        houses = _shared_houses(r1, r2)

        # type 4: in a house both roof corners share, one of a/b sits only
        # in the roof. that digit is in the roof, so the other cannot be.
        for keep, drop in ((a, b), (b, a)):
            for house in houses:
                if set(_spots(board, house, keep)) == {r1, r2}:
                    elims = [(c, drop) for c in roof]
                    return _ur(4, f"In {house_name(house)}, {keep} is "
                                  f"confined to {cell_name(r1)} and "
                                  f"{cell_name(r2)}, so neither "
                                  f"can be {drop} (two solutions).",
                               corners, elims, house_name(house))

        # type 6: roof corners on a diagonal, and one of a/b sits only in
        # the rectangle in both rows. it cannot be in the roof.
        if not houses:
            rows = {c // 9 for c in corners}
            cols = {c % 9 for c in corners}
            for x in (a, b):
                locked = (all(set(_spots(board, ROWS[r], x)) <= set(corners)
                              for r in rows)
                          or all(set(_spots(board, COLS[c], x))
                                 <= set(corners) for c in cols))
                if locked:
                    elims = [(c, x) for c in roof]
                    return _ur(6, f"{x} is confined to the rectangle in "
                                  f"both rows and columns, so "
                                  f"{_names(roof)} can't be "
                                  f"{x} "
                                  f"(two solutions).",
                               corners, elims)
            continue

        # type 3: the roof acts as one cell holding its extra digits; with
        # k more cells of a shared house it can form a naked subset.
        virtual = extras[r1] | extras[r2]
        for house in houses:
            others = [c for c in house
                      if c not in roof and not board.values[c]]
            for k in (1, 2, 3):
                for group in combinations(others, k):
                    union = virtual.union(
                        *(board.candidates[c] for c in group))
                    if len(union) != k + 1:
                        continue
                    elims = [(c, d) for c in others if c not in group
                             for d in sorted(union)
                             if d in board.candidates[c]]
                    if elims:
                        return _ur(3, f"One of {_names(roof)} takes "
                                      f"{_or(sorted(virtual))} (else "
                                      f"two solutions); with {_names(group)} "
                                      f"that "
                                      f"locks {_and(sorted(union))} in "
                                      f"{house_name(house)}.",
                                   corners, elims, house_name(house))
    return None


@_needs_unique
def hidden_rectangle(board: Board) -> Step | None:
    """Hidden Rectangle: strong links at the corner opposite an a/b cell.

    One corner is exactly a/b. At the opposite corner X, if a sits only in
    the rectangle along X's row and X's column, then X cannot be b.

    If X were b, X's row and column would put a in the two corners next to
    X, the a/b corner would be forced to b, and the rectangle would swap.
    """
    for corners, a, b in _rectangles(board):
        for i, corner in enumerate(corners):
            if board.candidates[corner] != {a, b}:
                continue
            x = corners[3 - i]               # the opposite corner
            for keep, drop in ((a, b), (b, a)):
                row = set(_spots(board, ROWS[x // 9], keep))
                col = set(_spots(board, COLS[x % 9], keep))
                if row <= set(corners) and col <= set(corners) \
                        and drop in board.candidates[x]:
                    return Step("Hidden Rectangle", TIER_ADVANCED,
                                f"{cell_name(corner)} holds only {a} and {b}, "
                                f"and "
                                f"{keep} is confined to the rectangle in "
                                f"{cell_name(x)}'s row and column, so "
                                f"{cell_name(x)} can't be {drop}.",
                                eliminations=[(x, drop)],
                                highlight_cells=list(corners))
    return None


@_needs_unique
def bug_plus_one(board: Board) -> Step | None:
    """BUG+1 (Bivalue Universal Grave plus one).

    Every empty cell has two candidates except one with three, and every
    candidate appears exactly twice in every house, except that one digit d
    appears three times in that cell's houses. If the cell weren't d, the
    whole grid would be a "grave": every cell a/b, every digit twice per
    house, which never has exactly one solution. So the cell is d.
    """
    empty = [c for c in range(81) if not board.values[c]]
    odd = [c for c in empty if len(board.candidates[c]) != 2]
    if len(odd) != 1 or len(board.candidates[odd[0]]) != 3:
        return None
    cell = odd[0]
    for d in sorted(board.candidates[cell]):
        fits = True
        for house in HOUSES:
            for digit in DIGITS:
                n = len(_spots(board, house, digit))
                want = 3 if (digit == d and cell in house) else 2
                if n and n != want:
                    fits = False
                    break
                if not n and digit == d and cell in house:
                    fits = False
                    break
            if not fits:
                break
        if fits:
            return Step("BUG+1", TIER_ADVANCED,
                        f"Every unsolved cell is bivalue except "
                        f"{cell_name(cell)}, whose {d} appears three times "
                        f"in one of its houses.",
                        placements=[(cell, d)], highlight_cells=[cell])
    return None
