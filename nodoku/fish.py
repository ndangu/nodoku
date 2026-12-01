"""Detect complex fish patterns, with optional fins.

Techniques: Franken and Mutant X-Wing and Swordfish.

- Fish on digit d: N base houses whose spots for d do not overlap, N cover
  houses holding every base spot -> each base holds d once, inside the
  covers, so the covers' other spots lose d.
- Franken: boxes join the rows or columns; Mutant: rows and columns mixed
  on one side. Basic fish (rows against columns) come earlier.
- Fins: base spots outside the covers (at most 2) -> a fin holds d or the
  fish does, so only cover spots seeing every fin lose d.
- Houses and spots are 81-bit masks -> "covers hold every base spot" is
  one AND, not a loop.
- Sizes 2 and 3 only; bigger complex fish are left out.

Reference:
    https://hodoku.sourceforge.net/en/techniques.php
"""

from __future__ import annotations

from itertools import combinations

from nodoku.board import DIGITS, HOUSES, PEERS, Board
from nodoku.models import TIER_EXPERT, Step, cell_name


SIZE_NAME = {2: "X-Wing", 3: "Swordfish"}
MAX_FINS = 2
KIND = ["row"] * 9 + ["col"] * 9 + ["box"] * 9

HOUSE_MASK = [sum(1 << c for c in house) for house in HOUSES]
PEER_MASK = [sum(1 << p for p in PEERS[c]) for c in range(81)]


# ----------------------------------------------------------------------
# FISH HOUSE GEOMETRY
# ----------------------------------------------------------------------


def _cells(mask: int) -> list[int]:
    out = []
    while mask:
        low = mask & -mask
        out.append(low.bit_length() - 1)
        mask ^= low
    return out


def _label(i: int) -> str:
    kind = KIND[i]
    n = i % 9 + 1
    return {"row": f"row {n}", "col": f"column {n}", "box": f"box {n}"}[kind]


def _family(base: tuple, cover: tuple) -> str | None:
    """Return "Franken" or "Mutant", or None for a basic fish."""
    bk = {KIND[i] for i in base}
    ck = {KIND[i] for i in cover}
    if bk <= {"row"} and ck <= {"col"} or bk <= {"col"} and ck <= {"row"}:
        return None
    if (bk <= {"row", "box"} and ck <= {"col", "box"}
            or bk <= {"col", "box"} and ck <= {"row", "box"}):
        return "Franken"
    return "Mutant"


# ----------------------------------------------------------------------
# PATTERN SEARCH
# ----------------------------------------------------------------------


def find_fish(board: Board, sizes=(2, 3), families=("Franken", "Mutant"),
              finned=None):
    """Yield (name, digit, base, cover, fins, eliminations) for each fish.

    Args:
        board: the board to search.
        sizes: fish sizes to try (2 for X-Wing, 3 for Swordfish).
        families: which of "Franken" and "Mutant" to report.
        finned: True for finned only, False for plain only, None for both.
    """
    for d in DIGITS:
        spots = sum(1 << c for c in range(81) if d in board.candidates[c])
        live = [i for i in range(27) if HOUSE_MASK[i] & spots]
        for n in sizes:
            for base in combinations(live, n):
                masks = [HOUSE_MASK[i] & spots for i in base]
                union, ok = 0, True
                for m in masks:
                    if union & m:
                        ok = False
                        break
                    union |= m
                if not ok:
                    continue
                options = [i for i in live if i not in base
                           and HOUSE_MASK[i] & union]
                for cover in combinations(options, n):
                    family = _family(base, cover)
                    if family not in families:
                        continue
                    covered = 0
                    for i in cover:
                        covered |= HOUSE_MASK[i]
                    fins = union & ~covered
                    nfins = bin(fins).count("1")
                    if nfins > MAX_FINS or (finned is True and not fins) \
                            or (finned is False and fins):
                        continue
                    targets = covered & spots & ~union
                    for f in _cells(fins):
                        targets &= PEER_MASK[f]
                    if not targets:
                        continue
                    name = (("Finned " if fins else "") + f"{family} "
                            + SIZE_NAME[n])
                    elims = [(c, d) for c in _cells(targets)]
                    yield name, d, base, cover, _cells(fins), elims


# ----------------------------------------------------------------------
# DEDUCTION CONSTRUCTION
# ----------------------------------------------------------------------


def _step(board: Board, name, d, base, cover, fins, elims) -> Step:
    bases = ", ".join(_label(i) for i in base)
    covers = ", ".join(_label(i) for i in cover)
    fins_note = (" except for fins " + ", ".join(cell_name(c) for c in fins)
                 if fins else "")
    reason = f"In {bases}, {d} is confined to {covers}{fins_note}."
    spots = sorted({c for i in base for c in HOUSES[i]
                    if d in board.candidates[c]})
    return Step(name, TIER_EXPERT, reason, eliminations=elims,
                highlight_cells=spots)


def _first(board: Board, **kwargs) -> Step | None:
    for found in find_fish(board, **kwargs):
        name, d, base, cover, fins, elims = found
        # keep only spots that are still candidates
        elims = [(c, x) for c, x in elims if x in board.candidates[c]]
        if elims:
            return _step(board, name, d, base, cover, fins, elims)
    return None


def franken_fish(board: Board) -> Step | None:
    """Find a Franken X-Wing or Swordfish (boxes on one side), maybe finned."""
    return _first(board, families=("Franken",))


def mutant_fish(board: Board) -> Step | None:
    """Find a Mutant X-Wing or Swordfish (rows and columns mixed)."""
    return _first(board, families=("Mutant",))
