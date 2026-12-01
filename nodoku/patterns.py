"""Locked subsets, Multi-Colors, and Avoidable Rectangle detectors.

- Locked Pair / Triple: N cells where a box meets a line holding only N
  digits -> a naked subset in both houses, so the digits leave both.
- Multi-Colors: each digit's strong-link clusters 2-colored
  (breadth-first); one color per cluster is true -> two touching
  clusters give a proof by cases.
- Avoidable Rectangle (needs_unique): four corners, none a given, in two
  boxes; a/b/b/a would let the digits swap and give two solutions, so it
  cannot happen. Uses board.givens to tell printed digits from solved.

Reference:
    https://hodoku.sourceforge.net/en/techniques.php
"""

from __future__ import annotations

from collections import deque
from itertools import combinations

from nodoku.advanced import _needs_unique
from nodoku.board import BOXES, COLS, DIGITS, HOUSES, PEERS, ROWS, Board
from nodoku.models import TIER_ADVANCED, TIER_INTERMEDIATE, Step, cell_name


def _label(house: list[int]) -> str:
    for kind, houses in (("row", ROWS), ("column", COLS), ("box", BOXES)):
        if house in houses:
            return f"{kind} {houses.index(house) + 1}"
    return "house"


# ----------------------------------------------------------------------
# LOCKED PAIR AND LOCKED TRIPLE
# ----------------------------------------------------------------------

def _locked(board: Board, size: int, name: str) -> Step | None:
    """Find N cells where a box meets a line holding only N digits.

    They're a naked subset in both houses at once, so the N digits leave
    the rest of the line and the rest of the box.
    """
    for box in BOXES:
        for line in ROWS + COLS:
            inter = [c for c in set(box) & set(line) if not board.values[c]]
            for cells in combinations(sorted(inter), size):
                digits = set().union(*(board.candidates[c] for c in cells))
                if len(digits) != size:
                    continue
                elims = [(c, d) for house in (line, box) for c in house
                         if c not in cells for d in sorted(digits)
                         if d in board.candidates[c]]
                if elims:
                    names = ", ".join(cell_name(c) for c in cells)
                    ds = sorted(digits)
                    ds = (f"{ds[0]} and {ds[1]}" if len(ds) == 2
                          else f"{ds[0]}, {ds[1]} and {ds[2]}")
                    return Step(
                        name, TIER_INTERMEDIATE,
                        f"{names} ({_label(box)}, {_label(line)}) hold only "
                        f"{ds}.",
                        eliminations=sorted(set(elims)),
                        highlight_cells=list(cells))
    return None


def locked_pair(board: Board) -> Step | None:
    """Find a Locked Pair: a naked pair inside a box-line intersection."""
    return _locked(board, 2, "Locked Pair")


def locked_triple(board: Board) -> Step | None:
    """Find a Locked Triple: a naked triple inside a box-line intersection."""
    return _locked(board, 3, "Locked Triple")


# ----------------------------------------------------------------------
# MULTI-COLORS
# ----------------------------------------------------------------------

def _clusters(board: Board, digit: int) -> list[tuple[set, set]]:
    """2-color each connected cluster of a digit's strong links."""
    nbrs: dict[int, set[int]] = {}
    for house in HOUSES:
        spots = [c for c in house if digit in board.candidates[c]]
        if len(spots) == 2:
            a, b = spots
            nbrs.setdefault(a, set()).add(b)
            nbrs.setdefault(b, set()).add(a)
    seen: set[int] = set()
    out = []
    for start in sorted(nbrs):
        if start in seen:
            continue
        color = {start: 0}
        queue = deque([start])
        while queue:
            c = queue.popleft()
            for n in nbrs[c]:
                if n not in color:
                    color[n] = 1 - color[c]
                    queue.append(n)
        seen |= set(color)
        out.append(({c for c, k in color.items() if k == 0},
                    {c for c, k in color.items() if k == 1}))
    return out


def _sees(a: set, b: set) -> bool:
    return any(y in PEERS[x] for x in a for y in b)


def multi_colors(board: Board) -> Step | None:
    """Find Multi-Colors (Type 1 or Type 2).

    Each cluster of a digit's strong links splits into two colors, and
    exactly one color of each cluster is true.
    Type 1: a color of cluster A sees a color of cluster B, so those two
    cannot both be true; the other color of A or the other color of B is
    true, and the digit leaves cells that see both of those.
    Type 2: a color of A sees both colors of B. One color of B is true,
    so that color of A is false everywhere.
    """
    for digit in DIGITS:
        clusters = [c for c in _clusters(board, digit)
                    if len(c[0]) + len(c[1]) >= 2]
        for (a0, a1), (b0, b1) in combinations(clusters, 2):
            for x, x_other in ((a0, a1), (a1, a0)):
                for (y, y_other) in ((b0, b1), (b1, b0)):
                    if _sees(x, y) and _sees(x, y_other):
                        elims = [(c, digit) for c in sorted(x)]
                        return _mc_step(2, digit, x, y | y_other, elims)
                    if _sees(x, y):
                        targets = {c for c in range(81)
                                   if digit in board.candidates[c]
                                   and c not in a0 | a1 | b0 | b1
                                   and _sees({c}, x_other)
                                   and _sees({c}, y_other)}
                        elims = [(c, digit) for c in sorted(targets)]
                        if elims:
                            return _mc_step(1, digit, x_other, y_other,
                                            elims)
            for x in (b0, b1):
                if _sees(x, a0) and _sees(x, a1):
                    elims = [(c, digit) for c in sorted(x)]
                    return _mc_step(2, digit, x, a0 | a1, elims)
    return None


def _mc_step(kind: int, digit: int, p: set, q: set, elims) -> Step:
    if kind == 1:
        reason = ((f"Two color pairs on {digit} share a house, so one "
                   f"of the two opposite colors is true."))
    else:
        reason = ((f"One color on {digit} sees both colors of another "
                   f"pair, so it is false."))
    return Step(f"Multi-Colors (Type {kind})", TIER_ADVANCED, reason,
                eliminations=sorted(set(elims)),
                highlight_cells=sorted(p | q))


# ----------------------------------------------------------------------
# AVOIDABLE RECTANGLE
# ----------------------------------------------------------------------

def _rectangles():
    """Yield (r1, r2, c1, c2) for rectangles spanning exactly two boxes."""
    for r1, r2 in combinations(range(9), 2):
        for c1, c2 in combinations(range(9), 2):
            boxes = {(r // 3, c // 3) for r in (r1, r2) for c in (c1, c2)}
            if len(boxes) == 2:
                yield r1, r2, c1, c2


@_needs_unique
def avoidable_rectangle(board: Board) -> Step | None:
    """Find an Avoidable Rectangle (Type 1 or Type 2).

    Four corners in two rows, two columns and two boxes, none of them a
    given. If they ended up a/b/b/a, the a's and b's could swap and the
    puzzle would have two solutions, so that cannot happen.
    Type 1: three corners are solved as a, b, b; the fourth cannot be a.
    Type 2: two corners in a line are solved a and b; the other two hold
    {b, x} and {a, x}. They cannot be b and a, so one of them is x, and x
    leaves cells that see both.
    """
    v, g = board.values, board.givens
    for r1, r2, c1, c2 in _rectangles():
        corners = [r1 * 9 + c1, r1 * 9 + c2, r2 * 9 + c1, r2 * 9 + c2]
        if any(c in g for c in corners):
            continue
        # name corners so p, q share a line and s is diagonal to p
        for p, q, r, s in ((corners[0], corners[1], corners[2], corners[3]),
                           (corners[1], corners[0], corners[3], corners[2]),
                           (corners[2], corners[3], corners[0], corners[1]),
                           (corners[3], corners[2], corners[1], corners[0])):
            # type 1: p = a, q = b, r = b, s empty with a
            if (v[p] and v[q] and v[r] and not v[s] and v[q] == v[r]
                    and v[p] != v[q] and v[p] in board.candidates[s]):
                return Step(
                    "Avoidable Rectangle (Type 1)", TIER_ADVANCED,
                    f"{cell_name(p)}, {cell_name(q)} and {cell_name(r)} "
                    f"were solved as {v[p]}, {v[q]}, {v[q]}; {v[p]} in "
                    f"{cell_name(s)} would allow a swap (two solutions).",
                    eliminations=[(s, v[p])],
                    highlight_cells=[p, q, r, s])
        for (p, q), (r, s) in (((corners[0], corners[1]),
                                (corners[2], corners[3])),
                               ((corners[2], corners[3]),
                                (corners[0], corners[1])),
                               ((corners[0], corners[2]),
                                (corners[1], corners[3])),
                               ((corners[1], corners[3]),
                                (corners[0], corners[2]))):
            # type 2: p = a, q = b solved; r (under p) {b, x}, s {a, x}
            if not (v[p] and v[q] and not v[r] and not v[s]):
                continue
            a, b = v[p], v[q]
            cr, cs = board.candidates[r], board.candidates[s]
            if len(cr) != 2 or len(cs) != 2 or b not in cr or a not in cs:
                continue
            xr, xs = cr - {b}, cs - {a}
            if xr != xs:
                continue
            (x,) = xr
            elims = [(c, x) for c in sorted(PEERS[r] & PEERS[s])
                     if x in board.candidates[c]]
            if elims:
                return Step(
                    "Avoidable Rectangle (Type 2)", TIER_ADVANCED,
                    f"{cell_name(p)} and {cell_name(q)} were solved as {a} "
                    f"and {b}; to avoid a swap, {cell_name(r)} or "
                    f"{cell_name(s)} holds {x}.",
                    eliminations=elims, highlight_cells=[p, q, r, s])
    return None
