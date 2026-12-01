"""Template, Kraken Fish, and forcing chain/net detectors.

Design:
- Run only when nothing simpler applies (last in TECHNIQUES, marked
  last_resort); the generator and the bank never rely on them.
- Never a guess: each step is a proof by contradiction (an assumption
  breaks a rule) or by cases (every option forces the same fact).
- Brute Force (HoDoKu's trial and error) is left out on purpose: a tutor
  shouldn't teach guessing.

Techniques:
- Template Set / Delete: a digit's final layout is one of 46,656
  templates (one cell per row, column and box), built once by
  backtracking and cached. Cells every surviving template uses hold the
  digit; candidates none uses go.
- Forcing Chain: each implication has one premise (a bivalue cell, a
  digit with two spots in a house, a peer of a placed digit).
- Forcing Net: an implication may combine earlier ones (a cell or a
  digit left with one option).
- Kraken Fish: a finned fish where each fin, through a forcing chain,
  removes the same candidate the fish would.

Reference:
    https://hodoku.sourceforge.net/en/techniques.php
"""

from __future__ import annotations

from functools import lru_cache
from itertools import combinations

from nodoku.board import DIGITS, HOUSES, PEERS, Board, house_name
from nodoku.fish import HOUSE_MASK, SIZE_NAME, _cells, _family
from nodoku.models import TIER_EXPERT, Step, cell_name


Candidate = tuple[int, int]


# ----------------------------------------------------------------------
# TEMPLATES
# ----------------------------------------------------------------------

@lru_cache(maxsize=1)
def templates() -> tuple[int, ...]:
    """Return all 46,656 one-per-row, column and box layouts as masks."""
    out = []

    def place(row, mask, cols, boxes):
        if row == 9:
            out.append(mask)
            return
        for col in range(9):
            box = (row // 3) * 3 + col // 3
            if col in cols or box in boxes:
                continue
            place(row + 1, mask | (1 << (row * 9 + col)),
                  cols | {col}, boxes | {box})

    place(0, 0, frozenset(), frozenset())
    return tuple(out)


def _surviving(board: Board, d: int) -> list[int]:
    allowed = placed = 0
    for c in range(81):
        if board.values[c] == d:
            placed |= 1 << c
            allowed |= 1 << c
        elif d in board.candidates[c]:
            allowed |= 1 << c
    blocked = ~allowed
    return [t for t in templates() if not t & blocked and t & placed == placed]


def template_set(board: Board) -> Step | None:
    """Find a Template Set: a cell every surviving template of a digit uses."""
    for d in DIGITS:
        alive = _surviving(board, d)
        if not alive:
            continue
        common = alive[0]
        for t in alive[1:]:
            common &= t
        cells = [c for c in _cells(common) if not board.values[c]]
        if cells:
            c = cells[0]
            return Step(
                "Template Set", TIER_EXPERT,
                f"All {len(alive)} remaining templates for {d} use "
                f"{cell_name(c)}.",
                placements=[(c, d)], highlight_cells=[c])
    return None


def template_delete(board: Board) -> Step | None:
    """Find a Template Delete: candidates no surviving template uses."""
    for d in DIGITS:
        alive = _surviving(board, d)
        if not alive:
            continue
        union = 0
        for t in alive:
            union |= t
        elims = [(c, d) for c in range(81)
                 if d in board.candidates[c] and not union >> c & 1]
        if elims:
            return Step(
                "Template Delete", TIER_EXPERT,
                f"None of the {len(alive)} remaining templates for "
                f"{d} use the eliminated cells.",
                eliminations=elims,
                highlight_cells=[c for c, _ in elims])
    return None


# ----------------------------------------------------------------------
# PROPAGATION
# ----------------------------------------------------------------------

class Outcome:
    """What an assumption forces.

    Attributes:
        true: candidates forced true.
        false: candidates forced false.
        broken: None, or a short description of the contradiction.
        where: the cell the contradiction shows up in, if any.
    """

    def __init__(self) -> None:
        """Start with nothing forced."""
        self.true: set[Candidate] = set()
        self.false: set[Candidate] = set()
        self.broken: str | None = None
        self.where: int | None = None


def _strong_partners(board: Board):
    """Return candidate -> candidates it forces true when it is false."""
    partners: dict[Candidate, set[Candidate]] = {}
    for c in range(81):
        cands = board.candidates[c]
        if len(cands) == 2:
            x, y = sorted(cands)
            partners.setdefault((c, x), set()).add((c, y))
            partners.setdefault((c, y), set()).add((c, x))
    for house in HOUSES:
        for d in DIGITS:
            spots = [c for c in house if d in board.candidates[c]]
            if len(spots) == 2:
                a, b = spots
                partners.setdefault((a, d), set()).add((b, d))
                partners.setdefault((b, d), set()).add((a, d))
    return partners


def _conflicts(board: Board, cand: Candidate) -> set[Candidate]:
    """Return the candidates that are false when `cand` is true."""
    c, d = cand
    out = {(c, x) for x in board.candidates[c] if x != d}
    out |= {(p, d) for p in PEERS[c] if d in board.candidates[p]}
    return out


def chain_forcing(board: Board, start: Candidate, value: bool,
                  partners=None) -> Outcome:
    """Follow single-premise implications from one assumption.

    A true candidate makes its conflicts false; a false candidate makes
    its strong partner (the other candidate of a two-candidate cell, or
    the other spot of a two-spot house) true. A candidate forced both ways
    is a contradiction.
    """
    partners = partners if partners is not None else _strong_partners(board)
    out = Outcome()
    queue = [(start, value)]
    while queue:
        cand, val = queue.pop()
        mine, other = (out.true, out.false) if val else (out.false, out.true)
        if cand in mine:
            continue
        if cand in other:
            out.broken = (f"{cand[1]} in {cell_name(cand[0])} is forced "
                          f"both ways")
            out.where = cand[0]
            return out
        mine.add(cand)
        if val:
            queue += [(x, False) for x in _conflicts(board, cand)]
        else:
            queue += [(x, True) for x in partners.get(cand, ())]
    # two true digits in one cell, or one digit twice in a house
    seen_cell: dict[int, int] = {}
    for c, d in out.true:
        if seen_cell.setdefault(c, d) != d:
            out.broken = f"{cell_name(c)} would hold two digits"
            out.where = c
            return out
    return out


def net_forcing(board: Board, start: Candidate, value: bool) -> Outcome:
    """Propagate an assumption with singles until nothing changes.

    Works on a copy of the candidates. After each round of changes, a cell
    left with one candidate gets it, and a digit left with one spot in a
    house goes there. A cell with no candidates, or a digit with no spot
    left in a house that still needs it, is a contradiction.
    """
    cands = [set(s) for s in board.candidates]
    values = list(board.values)
    out = Outcome()
    work = [(start, value)]
    while work:
        while work:
            (c, d), val = work.pop()
            if not val:
                if d in cands[c]:
                    cands[c].discard(d)
                    out.false.add((c, d))
                continue
            if values[c] == d:
                continue
            if values[c] or d not in cands[c]:
                out.broken = f"{cell_name(c)} can't hold {d}"
                out.where = c
                return out
            values[c] = d
            out.true.add((c, d))
            out.false |= {(c, x) for x in cands[c] - {d}}
            cands[c] = set()
            for p in PEERS[c]:
                if d in cands[p]:
                    cands[p].discard(d)
                    out.false.add((p, d))
        # singles, once per round
        for cell in range(81):
            if not values[cell]:
                if not cands[cell]:
                    out.broken = f"{cell_name(cell)} has no candidate left"
                    out.where = cell
                    return out
                if len(cands[cell]) == 1:
                    (only,) = cands[cell]
                    work.append(((cell, only), True))
        for house in HOUSES:
            placed = {values[c] for c in house if values[c]}
            for dd in DIGITS - placed:
                spots = [c for c in house if dd in cands[c]]
                if not spots:
                    out.broken = (f"{house_name(house)} has no place left "
                                  f"for {dd}")
                    out.where = house[0]
                    return out
                if len(spots) == 1:
                    work.append(((spots[0], dd), True))
    return out


# ----------------------------------------------------------------------
# FORCING CHAINS AND NETS
# ----------------------------------------------------------------------

def _forcing(board: Board, kind: str) -> Step | None:
    """Find a contradiction or a verity, using chains or nets."""
    partners = _strong_partners(board) if kind == "Chain" else None

    def run(cand, val):
        if kind == "Chain":
            return chain_forcing(board, cand, val, partners)
        return net_forcing(board, cand, val)

    name = f"Forcing {kind}"
    cells = sorted((c for c in range(81) if len(board.candidates[c]) > 1),
                   key=lambda c: len(board.candidates[c]))

    # contradiction: assuming a candidate true breaks a rule
    for c in cells:
        for d in sorted(board.candidates[c]):
            o = run((c, d), True)
            if o.broken:
                return Step(
                    f"{name} (Contradiction)", TIER_EXPERT,
                    f"Assuming {d} in {cell_name(c)} leads to a "
                    f"contradiction: {o.broken}.",
                    eliminations=[(c, d)],
                    highlight_cells=sorted({c} | ({o.where} - {None})))

    # verity: every candidate of a cell, or every spot of a digit in a
    # house, forces the same fact
    groups = [[(c, d) for d in sorted(board.candidates[c])] for c in cells]
    for house in HOUSES:
        for d in DIGITS:
            spots = [c for c in house if d in board.candidates[c]]
            if 2 <= len(spots) <= 4:
                groups.append([(c, d) for c in spots])
    for options in sorted(groups, key=len):
        outcomes = [run(o, True) for o in options]
        if any(o.broken for o in outcomes):
            continue
        forced_true = set.intersection(*(o.true for o in outcomes))
        forced_false = set.intersection(*(o.false for o in outcomes))
        forced_true = {x for x in forced_true if not board.values[x[0]]}
        forced_false = {x for x in forced_false
                        if x[1] in board.candidates[x[0]]}
        if forced_true:
            c, d = sorted(forced_true)[0]
            return _verity(name, options, placements=[(c, d)],
                           fact=f"puts {d} in {cell_name(c)}", cell=c)
        if forced_false:
            elims = sorted(forced_false)
            c, d = elims[0]
            more = " (and more)" if len(elims) > 1 else ""
            return _verity(name, options, eliminations=elims,
                           fact=f"takes {d} out of {cell_name(c)}{more}",
                           cell=c)
    return None


def _verity(name, options, placements=(), eliminations=(), fact="",
            cell=None) -> Step:
    cells = sorted({c for c, _ in options})
    if len(cells) == 1:
        premise = (f"Whichever candidate {cell_name(cells[0])} holds "
                   f"({', '.join(str(d) for _, d in options)})")
    else:
        d = options[0][1]
        premise = (f"Wherever {d} goes among "
                   f"{', '.join(cell_name(c) for c in cells)}")
    return Step(
        f"{name} (Verity)", TIER_EXPERT,
        f"{premise}, every case {fact}.",
        placements=list(placements), eliminations=list(eliminations),
        highlight_cells=sorted(set(cells) | ({cell} - {None})))


def forcing_chain(board: Board) -> Step | None:
    """Find a Forcing Chain (Contradiction or Verity).

    Contradiction: assume a candidate is true and follow single-premise
    implications; if some candidate ends up forced both true and false,
    the assumption was false. Verity: if every candidate of a cell (or
    every spot of a digit in a house) forces the same fact, it's true.
    """
    return _forcing(board, "Chain")


def forcing_net(board: Board) -> Step | None:
    """Find a Forcing Net (Contradiction or Verity).

    Same as a forcing chain, but implications may combine several earlier
    ones: after each step, any cell with one candidate left takes it and
    any digit with one spot left in a house goes there.
    """
    return _forcing(board, "Net")


# ----------------------------------------------------------------------
# KRAKEN FISH
# ----------------------------------------------------------------------

def kraken_fish(board: Board) -> Step | None:
    """Find a Kraken Fish.

    A finned fish removes d only from cover spots that see every fin. A
    cover spot that does not see the fins can still lose d if, for each
    fin, assuming the fin holds d forces that spot to lose d (a forcing
    chain). Then whichever is true, the fish or one of the fins, the spot
    cannot be d.
    """
    partners = _strong_partners(board)
    for size in (2, 3):
        for _name, d, base, cover, fins, _ in _all_finned(board, size):
            covered = 0
            for i in cover:
                covered |= sum(1 << c for c in HOUSES[i])
            union = 0
            for i in base:
                union |= sum(1 << c for c in HOUSES[i]
                             if d in board.candidates[c])
            targets = [c for c in _cells(covered & ~union)
                       if d in board.candidates[c]]
            seeing_all = [c for c in targets
                          if all(c in PEERS[f] for f in fins)]
            for t in targets:
                if t in seeing_all:
                    continue
                if all((t, d) in chain_forcing(board, (f, d), True,
                                               partners).false
                       for f in fins):
                    return Step(
                        "Kraken Fish", TIER_EXPERT,
                        f"A finned fish on {d} eliminates it from "
                        f"{cell_name(t)}, and a chain from each fin does too.",
                        eliminations=[(t, d)],
                        highlight_cells=sorted(set(fins) | {t}))
    return None


def _all_finned(board: Board, size: int):
    """Yield finned fish of every family, even with no plain eliminations.

    A Kraken needs the fish, not its usual result.
    """
    for d in DIGITS:
        spots = sum(1 << c for c in range(81) if d in board.candidates[c])
        live = [i for i in range(27) if HOUSE_MASK[i] & spots]
        for base in combinations(live, size):
            union, ok = 0, True
            for i in base:
                m = HOUSE_MASK[i] & spots
                if union & m:
                    ok = False
                    break
                union |= m
            if not ok:
                continue
            options = [i for i in live if i not in base
                       and HOUSE_MASK[i] & union]
            for cover in combinations(options, size):
                covered = 0
                for i in cover:
                    covered |= HOUSE_MASK[i]
                fins = union & ~covered
                if not fins or bin(fins).count("1") > 2:
                    continue
                if not covered & spots & ~union:
                    continue
                family = _family(base, cover) or "Basic"
                yield (f"{family} {SIZE_NAME[size]}", d, base, cover,
                       _cells(fins), [])
