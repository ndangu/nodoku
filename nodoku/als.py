"""Detect Almost Locked Set (ALS) techniques and Sue de Coq.

Techniques: ALS-XZ, ALS-XY-Wing, ALS Chain, Death Blossom, Sue de Coq.

- ALS: N cells in one house holding N + 1 candidates -> take away one
  digit and the rest are locked.
- RCC x: every x in one ALS sees every x in the other -> at most one
  holds x, so at least one is locked without it. Each technique is a
  proof by cases on which one.
- Sue de Coq: two near-locked sets around one box-line intersection.
- ALSs are combinations within each house; ALS chains are found by
  depth-first search.
- Limits: ALSs of up to 4 cells, chains of up to 5 ALSs (larger ones are
  rare and hard to see).

Reference:
    https://hodoku.sourceforge.net/en/techniques.php
"""

from __future__ import annotations

from itertools import combinations

from nodoku.board import BOXES, COLS, HOUSES, PEERS, ROWS, Board
from nodoku.models import TIER_EXPERT, Step, cell_name


# biggest ALS searched; larger ones are rare and hard to see
MAX_ALS_CELLS = 4
# longest ALS chain searched, in ALSs
MAX_CHAIN = 5


# ----------------------------------------------------------------------
# ALMOST LOCKED SETS
# ----------------------------------------------------------------------

class ALS:
    """N cells in one house with N + 1 candidates.

    Attributes:
        cells: the cells.
        digits: the N + 1 candidates.
        where: per digit, the cells that hold it.
        house: the house's name, for explanations.
    """

    def __init__(self, board: Board, cells: frozenset, house: str) -> None:
        """Read an ALS's digits and where each sits from the board."""
        self.cells = cells
        self.digits = frozenset().union(*(board.candidates[c] for c in cells))
        self.where = {d: frozenset(c for c in cells
                                   if d in board.candidates[c])
                      for d in self.digits}
        self.house = house

    def name(self) -> str:
        """Name the set by its cells, like {r1c1, r1c2}."""
        cells = ", ".join(cell_name(c) for c in sorted(self.cells))
        return f"{{{cells}}}"


def _house_label(house: list[int]) -> str:
    for kind, houses in (("row", ROWS), ("column", COLS), ("box", BOXES)):
        if house in houses:
            return f"{kind} {houses.index(house) + 1}"
    return "house"


def find_alss(board: Board, max_cells: int = MAX_ALS_CELLS) -> list[ALS]:
    """Return every ALS of up to `max_cells` cells, without duplicates."""
    seen: set[frozenset] = set()
    out = []
    for house in HOUSES:
        empty = [c for c in house if not board.values[c]]
        for n in range(1, max_cells + 1):
            for cells in combinations(empty, n):
                key = frozenset(cells)
                if key in seen:
                    continue
                digits = set().union(*(board.candidates[c] for c in cells))
                if len(digits) == n + 1:
                    seen.add(key)
                    out.append(ALS(board, key, _house_label(house)))
    return out


def _sees_all(a: frozenset, b: frozenset) -> bool:
    return all(y in PEERS[x] for x in a for y in b)


def rccs(a: ALS, b: ALS) -> list[int]:
    """Return the restricted common candidates of two disjoint ALSs."""
    if a.cells & b.cells:
        return []
    return [d for d in sorted(a.digits & b.digits)
            if _sees_all(a.where[d], b.where[d])]


def _z_eliminations(board: Board, z: int, holders: list[frozenset],
                    exclude: frozenset) -> list:
    """Remove z from cells that see every z-holder in every set."""
    cells = frozenset().union(*holders)
    targets = set.intersection(*(PEERS[c] for c in cells)) - exclude
    return [(c, z) for c in sorted(targets) if z in board.candidates[c]]


# ----------------------------------------------------------------------
# DETECTORS
# ----------------------------------------------------------------------

def als_xz(board: Board) -> Step | None:
    """Find an ALS-XZ (singly or doubly linked).

    ALSs A and B share an RCC x, so at most one holds x and the other is
    locked. Singly linked: for another common digit z, either A or B holds
    z (whichever is locked must), so z leaves cells seeing every z of
    both. Doubly linked (two RCCs): both ALSs are locked, so every other
    digit of each leaves the cells that see all of that digit's spots.
    """
    alss = find_alss(board)
    for a, b in combinations(alss, 2):
        common = rccs(a, b)
        if not common:
            continue
        both = a.cells | b.cells
        elims: set = set()
        if len(common) >= 2:
            for s in (a, b):
                for d in s.digits:
                    if d in common[:2]:
                        continue
                    elims |= set(_z_eliminations(board, d, [s.where[d]],
                                                 both))
            for x in common[:2]:
                elims |= set(_z_eliminations(
                    board, x, [a.where[x], b.where[x]], both))
        x = common[0]
        for z in sorted((a.digits & b.digits) - {x}):
            elims |= set(_z_eliminations(board, z, [a.where[z], b.where[z]],
                                         both))
        if elims:
            link = (f"{common[0]} and {common[1]}" if len(common) >= 2
                    else str(x))
            return Step(
                "ALS-XZ", TIER_EXPERT,
                f"Almost locked sets {a.name()} ({a.house}) and "
                f"{b.name()} ({b.house}) share restricted digit "
                f"{link}.",
                eliminations=sorted(elims),
                highlight_cells=sorted(both))
    return None


def als_xy_wing(board: Board) -> Step | None:
    """Find an ALS-XY-Wing (three ALSs).

    C shares RCC x with A and RCC y with B (x ≠ y). C is N cells with N + 1
    digits, so it lacks at most one digit and holds x or y. If it holds x,
    A cannot, so A is locked; if y, B is locked. A digit z common to A and
    B (not x or y) is then in A or B, so it leaves cells that see every z
    of both.
    """
    alss = find_alss(board)
    links: dict[int, list[tuple[int, int]]] = {}
    for i, j in combinations(range(len(alss)), 2):
        for d in rccs(alss[i], alss[j]):
            links.setdefault(i, []).append((j, d))
            links.setdefault(j, []).append((i, d))
    for c, around in links.items():
        for (i, x), (j, y) in combinations(around, 2):
            if x == y or i == j:
                continue
            a, b, pivot = alss[i], alss[j], alss[c]
            if (a.cells & b.cells) or ((a.cells | b.cells) & pivot.cells):
                continue
            used = a.cells | b.cells | pivot.cells
            for z in sorted((a.digits & b.digits) - {x, y}):
                elims = _z_eliminations(board, z, [a.where[z], b.where[z]],
                                        used)
                if elims:
                    return Step(
                        "ALS-XY-Wing", TIER_EXPERT,
                        f"{pivot.name()} links to {a.name()} by {x} and to "
                        f"{b.name()} by {y}, so {a.name()} or {b.name()} "
                        f"holds {z}.",
                        eliminations=elims,
                        highlight_cells=sorted(used))
    return None


def als_chain(board: Board) -> Step | None:
    """Find an ALS Chain: ALSs joined one after another by RCCs.

    A1 -x1- A2 -x2- A3 ... with each RCC different from the one before.
    If A1 is not locked it holds x1, so A2 does not, so A2 is locked and
    holds x2, and so on: the last ALS is locked. So the first or the last
    is locked, and a digit z they share (not their RCC) leaves cells that
    see every z of both. Two ALSs is ALS-XZ, found earlier.
    """
    alss = find_alss(board)
    graph: dict[int, list[tuple[int, int]]] = {}
    for i, j in combinations(range(len(alss)), 2):
        for d in rccs(alss[i], alss[j]):
            graph.setdefault(i, []).append((j, d))
            graph.setdefault(j, []).append((i, d))

    def walk(path, used, last_rcc):
        if len(path) >= 3:
            first, end = alss[path[0]], alss[path[-1]]
            if not (first.cells & end.cells):
                bad = {first_rcc, last_rcc}
                for z in sorted((first.digits & end.digits) - bad):
                    elims = _z_eliminations(
                        board, z, [first.where[z], end.where[z]], used)
                    if elims:
                        return path, z, elims
        if len(path) == MAX_CHAIN:
            return None
        for nxt, d in graph.get(path[-1], []):
            if d == last_rcc or alss[nxt].cells & used:
                continue
            found = walk(path + [nxt], used | alss[nxt].cells, d)
            if found:
                return found
        return None

    for start in sorted(graph):
        for nxt, d in graph[start]:
            if alss[start].cells & alss[nxt].cells:
                continue
            first_rcc = d
            found = walk([start, nxt], alss[start].cells | alss[nxt].cells, d)
            if found:
                path, z, elims = found
                sets = [alss[i] for i in path]
                return Step(
                    "ALS Chain", TIER_EXPERT,
                    f"{len(sets)} almost locked sets chain from "
                    f"{sets[0].name()} to {sets[-1].name()} by restricted "
                    f"digits, so one end holds {z}.",
                    eliminations=elims,
                    highlight_cells=sorted(set().union(
                        *(s.cells for s in sets))))
    return None


def death_blossom(board: Board) -> Step | None:
    """Find a Death Blossom.

    A stem cell's candidates each lead to a petal: an ALS holding that
    digit only in cells that see the stem. Whatever the stem holds, its
    petal loses that digit and is locked, so it holds every other digit it
    has. A digit z in every petal (and not in the stem) therefore lands in
    whichever petal that is, and z leaves cells that see every z of every
    petal.
    """
    alss = find_alss(board)
    for stem in range(81):
        cands = sorted(board.candidates[stem])
        if len(cands) < 2 or len(cands) > 4:
            continue
        options = {}
        for d in cands:
            options[d] = [s for s in alss
                          if stem not in s.cells and d in s.digits
                          and all(stem in PEERS[c] for c in s.where[d])]
        if not all(options.values()):
            continue
        found = _blossom(board, stem, cands, options, 0, [], frozenset())
        if found:
            petals, z, elims = found
            used = frozenset([stem]).union(*(p.cells for p in petals))
            return Step(
                "Death Blossom", TIER_EXPERT,
                f"Each candidate of {cell_name(stem)} links to a petal "
                f"almost locked set, so whatever {cell_name(stem)} "
                f"holds, a petal holds {z}.",
                eliminations=elims, highlight_cells=sorted(used))
    return None


def _blossom(board, stem, cands, options, i, chosen, used):
    if i == len(cands):
        common = frozenset.intersection(*(p.digits for p in chosen))
        for z in sorted(common - board.candidates[stem]):
            elims = _z_eliminations(board, z, [p.where[z] for p in chosen],
                                    used | {stem})
            if elims:
                return chosen, z, elims
        return None
    for petal in options[cands[i]][:40]:
        if petal.cells & used:
            continue
        found = _blossom(board, stem, cands, options, i + 1,
                         chosen + [petal], used | petal.cells)
        if found:
            return found
    return None


def sue_de_coq(board: Board) -> Step | None:
    """Find a Sue de Coq.

    Two or three empty cells C where a box meets a line hold candidates V,
    at least two more than cells. Pick line-only cells D and box-only
    cells E whose candidates come from V, do not overlap (D's digits and
    E's digits differ), and fill the count: |C| + |D| + |E| = |V|. Then
    C, D and E hold each digit of V exactly once. A digit not in E must be
    in C or D, so it leaves the rest of the line; a digit not in D must be
    in C or E, so it leaves the rest of the box.
    """
    for box in BOXES:
        for line in ROWS + COLS:
            inter = [c for c in set(box) & set(line) if not board.values[c]]
            for size in (2, 3):
                for core in combinations(inter, size):
                    found = _sdc(board, box, line, core)
                    if found:
                        return found
    return None


def _sdc(board, box, line, core) -> Step | None:
    v = set().union(*(board.candidates[c] for c in core))
    if len(v) < len(core) + 2:
        return None
    line_only = [c for c in line if c not in box and not board.values[c]
                 and board.candidates[c] <= v]
    box_only = [c for c in box if c not in line and not board.values[c]
                and board.candidates[c] <= v]
    need = len(v) - len(core)
    for nd in range(1, need):
        for d_cells in combinations(line_only, nd):
            vd = set().union(*(board.candidates[c] for c in d_cells))
            for e_cells in combinations(box_only, need - nd):
                ve = set().union(*(board.candidates[c] for c in e_cells))
                if vd & ve:
                    continue
                used = set(core) | set(d_cells) | set(e_cells)
                elims = []
                for c in line:
                    if c not in used:
                        elims += [(c, d) for d in sorted(v - ve)
                                  if d in board.candidates[c]]
                for c in box:
                    if c not in used:
                        elims += [(c, d) for d in sorted(v - vd)
                                  if d in board.candidates[c]]
                if elims:
                    core_names = ", ".join(cell_name(c) for c in core)
                    return Step(
                        "Sue de Coq", TIER_EXPERT,
                        f"{core_names} ({_house_label(box)}, "
                        f"{_house_label(line)}) split their candidates with "
                        f"a bivalue cell on each side.",
                        eliminations=sorted(set(elims)),
                        highlight_cells=sorted(used))
    return None
