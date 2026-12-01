"""Pure HoDoKu technique detectors over a Sudoku board.

- Detector: Board -> Step (one logical move) or None.
- Pure: never changes the board; the solver applies the move.
- TECHNIQUES: 48 detectors (73 technique names), easiest first; chains,
  ALS, complex fish, patterns and the last resort live in their own
  modules.
- needs_unique: uniqueness detectors -> sound only on a puzzle known to
  have one solution; never used to prove it.
- SEARCHES (.search): chain, ALS, Sue de Coq and Franken/Mutant fish
  searches; slow on an open board -> the generator runs them only after
  a quick uniqueness check.
- LAST_RESORT (.last_resort): forcing chains and nets, Kraken Fish,
  templates; last in the order -> they run only when nothing simpler
  fires, and the generator and bank never rely on them.
- ORIGINAL_TECHNIQUES (8), TECHNIQUES_16, TECHNIQUES_27: smaller sets,
  kept for the benchmark.
- Each elimination's proof is in its detector's docstring.

Reference:
    https://hodoku.sourceforge.net/en/techniques.php
"""

from itertools import combinations

from nodoku.advanced import (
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
from nodoku.als import (
    als_chain,
    als_xy_wing,
    als_xz,
    death_blossom,
    sue_de_coq,
)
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
from nodoku.chains import (
    grouped_nice_loop,
    nice_loop,
    remote_pair,
    x_chain,
    xy_chain,
)
from nodoku.fish import franken_fish, mutant_fish
from nodoku.last_resort import (
    forcing_chain,
    forcing_net,
    kraken_fish,
    template_delete,
    template_set,
)
from nodoku.models import (
    TIER_ADVANCED,
    TIER_BASIC,
    TIER_EXPERT,
    TIER_INTERMEDIATE,
    Cell,
    Digit,
    House,
    Step,
    cell_name,
)
from nodoku.patterns import (
    avoidable_rectangle,
    locked_pair,
    locked_triple,
    multi_colors,
)


# ----------------------------------------------------------------------
# SHARED HELPERS
# ----------------------------------------------------------------------

def _cells_with(board: Board, house: House, digit: Digit) -> list[Cell]:
    """Return the cells of a house where `digit` is still a candidate."""
    return [c for c in house if digit in board.candidates[c]]


def _box_of(cell: Cell) -> int:
    """Return the box index (0-8) of a cell."""
    return (cell // 9 // 3) * 3 + (cell % 9 // 3)


def _cross(cell: Cell, by_row: bool) -> int:
    """Return the cross coordinate: the column when scanning rows."""
    return cell % 9 if by_row else cell // 9


def _base(cell: Cell, by_row: bool) -> int:
    """Return the base coordinate: the row when scanning rows."""
    return cell // 9 if by_row else cell % 9


def _cell(base_index: int, cross_index: int, by_row: bool) -> Cell:
    """Return the cell at a base line and cross line."""
    if by_row:
        return base_index * 9 + cross_index
    return cross_index * 9 + base_index


def _bivalue_cells(board: Board) -> list[Cell]:
    """Return the cells with exactly two candidates."""
    return [c for c in range(81) if len(board.candidates[c]) == 2]


# ----------------------------------------------------------------------
# SINGLES
# ----------------------------------------------------------------------

def naked_single(board: Board) -> Step | None:
    """Find a cell with one candidate left; it must be that digit."""
    for cell in range(81):
        if not board.values[cell] and len(board.candidates[cell]) == 1:
            digit = next(iter(board.candidates[cell]))
            return Step("Naked Single", TIER_BASIC,
                        f"{cell_name(cell)} has only one candidate left: "
                        f"{digit}.",
                        placements=[(cell, digit)], highlight_cells=[cell])
    return None


def hidden_single(board: Board) -> Step | None:
    """Find a digit with only one spot in a house; it must go there."""
    for house in HOUSES:
        for digit in DIGITS:
            spots = _cells_with(board, house, digit)
            if len(spots) == 1:
                cell = spots[0]
                return Step("Hidden Single", TIER_BASIC,
                            f"In {house_name(house)}, {digit} can only go in "
                            f"{cell_name(cell)}.",
                            placements=[(cell, digit)],
                            highlight_cells=[cell],
                            highlight_house=house_name(house))
    return None


# ----------------------------------------------------------------------
# LOCKED CANDIDATES
# ----------------------------------------------------------------------

def pointing(board: Board) -> Step | None:
    """Find Locked Candidates (Pointing).

    If every spot for a digit in a box lies on one row or column, the
    box's copy of the digit is on that line, so the rest of the line
    cannot hold it (box ∩ line).
    """
    for box in BOXES:
        for digit in DIGITS:
            spots = _cells_with(board, box, digit)
            if len(spots) < 2:
                continue
            rows = {c // 9 for c in spots}
            cols = {c % 9 for c in spots}
            line = None
            if len(rows) == 1:
                line = ROWS[next(iter(rows))]
            elif len(cols) == 1:
                line = COLS[next(iter(cols))]
            if not line:
                continue
            eliminations = [(c, digit) for c in line
                            if c not in box and digit in board.candidates[c]]
            if eliminations:
                return Step("Locked Candidates (Pointing)", TIER_INTERMEDIATE,
                            f"In {house_name(box)}, {digit} is confined to "
                            f"{house_name(line)}.",
                            eliminations=eliminations, highlight_cells=spots,
                            highlight_house=house_name(box))
    return None


def claiming(board: Board) -> Step | None:
    """Find Locked Candidates (Claiming).

    If every spot for a digit in a row or column lies in one box, the
    line's copy of the digit is in that box, so the rest of the box cannot
    hold it.
    """
    for line in ROWS + COLS:
        for digit in DIGITS:
            spots = _cells_with(board, line, digit)
            if len(spots) < 2:
                continue
            box_indexes = {_box_of(c) for c in spots}
            if len(box_indexes) != 1:
                continue
            box = BOXES[next(iter(box_indexes))]
            eliminations = [(c, digit) for c in box
                            if c not in line and digit in board.candidates[c]]
            if eliminations:
                return Step("Locked Candidates (Claiming)", TIER_INTERMEDIATE,
                            f"In {house_name(line)}, {digit} is confined to "
                            f"{house_name(box)}.",
                            eliminations=eliminations, highlight_cells=spots,
                            highlight_house=house_name(line))
    return None


# ----------------------------------------------------------------------
# SUBSETS (PIGEONHOLE)
# ----------------------------------------------------------------------

def naked_pair(board: Board) -> Step | None:
    """Find a Naked Pair.

    Two cells of a house holding the same two candidates need both
    digits, so the rest of the house cannot have them (pigeonhole).
    """
    for house in HOUSES:
        pair_cells = [c for c in house if len(board.candidates[c]) == 2]
        for first, second in combinations(pair_cells, 2):
            if board.candidates[first] != board.candidates[second]:
                continue
            digits = board.candidates[first]
            eliminations = [(c, d) for c in house if c not in (first, second)
                            for d in digits if d in board.candidates[c]]
            if eliminations:
                low, high = sorted(digits)
                return Step("Naked Pair", TIER_INTERMEDIATE,
                            f"In {house_name(house)}, {cell_name(first)} and "
                            f"{cell_name(second)} hold only {low} and {high}.",
                            eliminations=eliminations,
                            highlight_cells=[first, second],
                            highlight_house=house_name(house))
    return None


def naked_triple(board: Board) -> Step | None:
    """Find a Naked Triple.

    Three cells of a house whose candidates use only three digits between
    them take all three, so the rest of the house cannot have them.
    """
    for house in HOUSES:
        cells = [c for c in house if 2 <= len(board.candidates[c]) <= 3]
        for trio in combinations(cells, 3):
            union = set().union(*(board.candidates[c] for c in trio))
            if len(union) != 3:
                continue
            eliminations = [(c, d) for c in house if c not in trio
                            for d in union if d in board.candidates[c]]
            if eliminations:
                d1, d2, d3 = sorted(union)
                return Step("Naked Triple", TIER_INTERMEDIATE,
                            f"In {house_name(house)}, {cell_name(trio[0])}, "
                            f"{cell_name(trio[1])} and {cell_name(trio[2])} "
                            f"hold only {d1}, {d2} and {d3} between them.",
                            eliminations=eliminations,
                            highlight_cells=list(trio),
                            highlight_house=house_name(house))
    return None


def hidden_pair(board: Board) -> Step | None:
    """Find a Hidden Pair.

    Two digits that fit only in the same two cells of a house take those
    cells, so every other candidate leaves them.
    """
    for house in HOUSES:
        for a, b in combinations(sorted(DIGITS), 2):
            spots_a = set(_cells_with(board, house, a))
            spots_b = set(_cells_with(board, house, b))
            if len(spots_a) != 2 or spots_a != spots_b:
                continue
            eliminations = [(c, d) for c in spots_a
                            for d in board.candidates[c] if d not in (a, b)]
            if eliminations:
                first, second = sorted(spots_a)
                return Step("Hidden Pair", TIER_INTERMEDIATE,
                            f"In {house_name(house)}, {a} and {b} are "
                            f"confined "
                            f"to {cell_name(first)} and {cell_name(second)}.",
                            eliminations=eliminations,
                            highlight_cells=[first, second],
                            highlight_house=house_name(house))
    return None


def hidden_triple(board: Board) -> Step | None:
    """Find a Hidden Triple.

    Three digits that fit only in the same three cells of a house take
    those cells, so every other candidate leaves them (pigeonhole, the
    hidden way).
    """
    for house in HOUSES:
        for trio in combinations(sorted(DIGITS), 3):
            spots: set[Cell] | None = set()
            for digit in trio:
                cells = _cells_with(board, house, digit)
                if not cells:
                    # the digit is already placed in this house
                    spots = None
                    break
                spots.update(cells)
            if not spots or len(spots) != 3:
                continue
            eliminations = [(c, d) for c in sorted(spots)
                            for d in sorted(board.candidates[c])
                            if d not in trio]
            if eliminations:
                cells = sorted(spots)
                names = ", ".join(cell_name(c) for c in cells)
                return Step("Hidden Triple", TIER_INTERMEDIATE,
                            f"In {house_name(house)}, "
                            f"{trio[0]}, {trio[1]} and {trio[2]} are confined "
                            f"to "
                            f"{names}.",
                            eliminations=eliminations, highlight_cells=cells,
                            highlight_house=house_name(house))
    return None


# ----------------------------------------------------------------------
# FISH
# ----------------------------------------------------------------------

def x_wing(board: Board) -> Step | None:
    """Find an X-Wing, row-based first, then column-based.

    For one digit, two lines where it fits only in the same two cross
    lines form a rectangle. Each line needs the digit, in different cross
    lines, so those cross lines' copies are used up by the rectangle.
    """
    for digit in DIGITS:
        for by_row in (True, False):
            step = _x_wing_oriented(board, digit, by_row)
            if step:
                return step
    return None


def _x_wing_oriented(board: Board, digit: Digit, by_row: bool) -> Step | None:
    """Find an X-Wing on `digit` with rows (or columns) as the base."""
    lines = ROWS if by_row else COLS
    cross_lines = COLS if by_row else ROWS

    # base line index -> the two cross indexes where the digit fits
    base: dict[int, tuple[int, int]] = {}
    for i, line in enumerate(lines):
        cross = [_cross(c, by_row) for c in line
                 if digit in board.candidates[c]]
        if len(cross) == 2:
            base[i] = (min(cross), max(cross))

    for i1, i2 in combinations(base, 2):
        if base[i1] != base[i2]:
            continue
        x1, x2 = base[i1]
        corners = [_cell(i1, x1, by_row), _cell(i1, x2, by_row),
                   _cell(i2, x1, by_row), _cell(i2, x2, by_row)]
        eliminations = [(c, digit) for x in (x1, x2) for c in cross_lines[x]
                        if c not in corners and digit in board.candidates[c]]
        if eliminations:
            orientation = "rows" if by_row else "columns"
            names = ", ".join(cell_name(c) for c in corners)
            return Step("X-Wing", TIER_ADVANCED,
                        f"In two {orientation}, {digit} is confined to "
                        f"{names}.",
                        eliminations=eliminations, highlight_cells=corners)
    return None


SIZE_WORD = {2: "two", 3: "three", 4: "four"}


def _fish(board: Board, size: int, name: str) -> Step | None:
    """Find a basic fish of `size` base lines (Swordfish 3, Jellyfish 4).

    For one digit, `size` base lines whose spots fall in exactly `size`
    cross lines. The digit sits once per base line inside those cross
    lines, so it leaves the cross lines everywhere else.
    """
    for digit in DIGITS:
        for by_row in (True, False):
            lines = ROWS if by_row else COLS
            cross_lines = COLS if by_row else ROWS
            base: dict[int, set[int]] = {}
            for i, line in enumerate(lines):
                cross = {_cross(c, by_row) for c in line
                         if digit in board.candidates[c]}
                if 2 <= len(cross) <= size:
                    base[i] = cross
            for combo in combinations(sorted(base), size):
                cover = set().union(*(base[i] for i in combo))
                if len(cover) != size:
                    continue
                eliminations = [(c, digit) for x in sorted(cover)
                                for c in cross_lines[x]
                                if _base(c, by_row) not in combo
                                and digit in board.candidates[c]]
                if not eliminations:
                    continue
                cells = [c for i in combo for c in lines[i]
                         if digit in board.candidates[c]]
                orientation = "rows" if by_row else "columns"
                other = "columns" if by_row else "rows"
                return Step(name, TIER_ADVANCED,
                            f"In {SIZE_WORD[size]} {orientation}, {digit} is "
                            f"confined to {SIZE_WORD[size]} {other}.",
                            eliminations=eliminations, highlight_cells=cells)
    return None


def swordfish(board: Board) -> Step | None:
    """Find a Swordfish (a fish of size 3)."""
    return _fish(board, 3, "Swordfish")


def jellyfish(board: Board) -> Step | None:
    """Find a Jellyfish (a fish of size 4), rated expert like HoDoKu."""
    step = _fish(board, 4, "Jellyfish")
    if step:
        step.tier = TIER_EXPERT
    return step


# ----------------------------------------------------------------------
# WINGS
# ----------------------------------------------------------------------

def xy_wing(board: Board) -> Step | None:
    """Find an XY-Wing.

    A pivot {x,y} sees two pincers {x,z} and {y,z}. Whichever digit the
    pivot takes, one pincer becomes z, so a cell seeing both pincers
    cannot be z (proof by cases).
    """
    bivalue = _bivalue_cells(board)
    for pivot in bivalue:
        pivot_digits = board.candidates[pivot]
        wings = [c for c in bivalue if c in PEERS[pivot]]
        for a, b in combinations(wings, 2):
            a_digits, b_digits = board.candidates[a], board.candidates[b]
            shared_a = a_digits & pivot_digits
            shared_b = b_digits & pivot_digits
            if (len(shared_a) != 1 or len(shared_b) != 1
                    or shared_a == shared_b):
                continue
            extra_a = a_digits - pivot_digits
            extra_b = b_digits - pivot_digits
            if extra_a != extra_b or len(extra_a) != 1:
                continue
            z = next(iter(extra_a))
            targets = (PEERS[a] & PEERS[b]) - {pivot}
            eliminations = [(c, z) for c in sorted(targets)
                            if z in board.candidates[c]]
            if eliminations:
                return Step("XY-Wing", TIER_ADVANCED,
                            f"Pivot {cell_name(pivot)}, pincers "
                            f"{cell_name(a)} "
                            f"and {cell_name(b)}: one pincer is {z}.",
                            eliminations=eliminations,
                            highlight_cells=[pivot, a, b])
    return None


def xyz_wing(board: Board) -> Step | None:
    """Find an XYZ-Wing.

    A pivot {x,y,z} sees pincers {x,z} and {y,z}. One of the three must be
    z, so a cell seeing all three cannot be z.
    """
    bivalue = _bivalue_cells(board)
    for pivot in (c for c in range(81) if len(board.candidates[c]) == 3):
        pivot_digits = board.candidates[pivot]
        wings = [c for c in bivalue
                 if c in PEERS[pivot] and board.candidates[c] <= pivot_digits]
        for a, b in combinations(wings, 2):
            a_digits, b_digits = board.candidates[a], board.candidates[b]
            if a_digits == b_digits or (a_digits | b_digits) != pivot_digits:
                continue
            common = a_digits & b_digits
            if len(common) != 1:
                continue
            z = next(iter(common))
            targets = PEERS[pivot] & PEERS[a] & PEERS[b]
            eliminations = [(c, z) for c in sorted(targets)
                            if z in board.candidates[c]]
            if eliminations:
                return Step("XYZ-Wing", TIER_ADVANCED,
                            f"Pivot {cell_name(pivot)}, pincers "
                            f"{cell_name(a)} "
                            f"and {cell_name(b)}: one of the three is {z}.",
                            eliminations=eliminations,
                            highlight_cells=[pivot, a, b])
    return None


def w_wing(board: Board) -> Step | None:
    """Find a W-Wing.

    Two identical bivalue cells {x,y} that do not see each other, bridged
    by a strong link on x (one end sees each cell). If neither were y,
    both would be x and the link would have no x; so one of them is y,
    and y leaves every cell that sees both.
    """
    bivalue = _bivalue_cells(board)
    for a, b in combinations(bivalue, 2):
        if board.candidates[a] != board.candidates[b] or b in PEERS[a]:
            continue
        x, y = sorted(board.candidates[a])
        for link_digit, target_digit in ((x, y), (y, x)):
            for s1, s2 in _strong_links(board, link_digit):
                for e1, e2 in ((s1, s2), (s2, s1)):
                    if ({e1, e2} & {a, b} or e1 not in PEERS[a]
                            or e2 not in PEERS[b]):
                        continue
                    targets = (PEERS[a] & PEERS[b]) - {a, b}
                    eliminations = [(c, target_digit) for c in sorted(targets)
                                    if target_digit in board.candidates[c]]
                    if eliminations:
                        return Step("W-Wing", TIER_ADVANCED,
                                    f"{cell_name(a)} and {cell_name(b)} ({x}, "
                                    f"{y}) are "
                                    f"linked by a strong link on "
                                    f"{link_digit}, so one "
                                    f"is {target_digit}.",
                                    eliminations=eliminations,
                                    highlight_cells=[a, b, e1, e2])
    return None


# ----------------------------------------------------------------------
# SINGLE-DIGIT CHAINS
# ----------------------------------------------------------------------

def _strong_links(board: Board, digit: Digit) -> list[tuple[Cell, Cell]]:
    """Return the digit's strong links: houses where it has exactly 2 spots.

    Exactly one of the two cells of a strong link holds the digit.
    """
    links = set()
    for house in HOUSES:
        spots = _cells_with(board, house, digit)
        if len(spots) == 2:
            links.add((min(spots), max(spots)))
    return sorted(links)


def _link_kind(a: Cell, b: Cell) -> str:
    """Return the house a strong link runs along: row, col or box."""
    if a // 9 == b // 9:
        return "row"
    if a % 9 == b % 9:
        return "col"
    return "box"


def turbot_fish(board: Board) -> Step | None:
    """Find a Skyscraper, 2-String Kite or Turbot Fish (a 4-cell X-chain).

    Strong link a1=a2, weak link a2-b2 (they see each other), strong link
    b2=b1. If a1 is not the digit, a2 is, so b2 is not, so b1 is. One of
    a1 and b1 is the digit, so a cell seeing both cannot be.
    """
    for digit in DIGITS:
        links = _strong_links(board, digit)
        for p, q in combinations(links, 2):
            for a1, a2 in (p, p[::-1]):
                for b1, b2 in (q, q[::-1]):
                    if len({a1, a2, b1, b2}) < 4 or b2 not in PEERS[a2]:
                        continue
                    targets = (PEERS[a1] & PEERS[b1]) - {a1, a2, b1, b2}
                    eliminations = [(c, digit) for c in sorted(targets)
                                    if digit in board.candidates[c]]
                    if not eliminations:
                        continue
                    kinds = {_link_kind(*p), _link_kind(*q)}
                    if kinds in ({"row"}, {"col"}):
                        name = "Skyscraper"
                    elif kinds == {"row", "col"}:
                        name = "2-String Kite"
                    else:
                        name = "Turbot Fish"
                    return Step(name, TIER_ADVANCED,
                                f"{digit} has strong links "
                                f"{cell_name(a1)}={cell_name(a2)} and "
                                f"{cell_name(b2)}={cell_name(b1)}, joined by "
                                f"{cell_name(a2)}-{cell_name(b2)}, so one of "
                                f"{cell_name(a1)} / {cell_name(b1)} is "
                                f"{digit}.",
                                eliminations=eliminations,
                                highlight_cells=[a1, a2, b2, b1])
    return None


def simple_coloring(board: Board) -> Step | None:
    """Find a Simple Coloring color wrap or color trap.

    Chain a digit's strong links and 2-color them with a depth-first
    search; exactly one color is true. Wrap: two
    same-color cells see each other, so that color is false. Trap: an
    uncolored cell sees both colors, so it cannot be the digit.
    """
    for digit in DIGITS:
        neighbors: dict[Cell, set[Cell]] = {}
        for a, b in _strong_links(board, digit):
            neighbors.setdefault(a, set()).add(b)
            neighbors.setdefault(b, set()).add(a)

        visited: set[Cell] = set()
        for start in sorted(neighbors):
            if start in visited:
                continue

            # 2-color one connected chain
            color, stack = {start: 0}, [start]
            while stack:
                cell = stack.pop()
                for neighbor in neighbors[cell]:
                    if neighbor not in color:
                        color[neighbor] = 1 - color[cell]
                        stack.append(neighbor)
            visited |= set(color)
            if len(color) < 3:
                continue  # a lone pair adds nothing new
            groups = {k: sorted(c for c in color if color[c] == k)
                      for k in (0, 1)}

            # color wrap
            for k in (0, 1):
                group = groups[k]
                if any(b in PEERS[a] for a, b in combinations(group, 2)):
                    eliminations = [(c, digit) for c in group
                                    if digit in board.candidates[c]]
                    if eliminations:
                        return Step("Simple Coloring (Color Wrap)",
                                    TIER_ADVANCED,
                                    f"Two cells of one color in {digit}'s "
                                    f"chain share a "
                                    f"house, so that color is false.",
                                    eliminations=eliminations,
                                    highlight_cells=sorted(color))

            # color trap
            eliminations = [(c, digit) for c in range(81)
                            if c not in color
                            and digit in board.candidates[c]
                            and any(x in PEERS[c] for x in groups[0])
                            and any(x in PEERS[c] for x in groups[1])]
            if eliminations:
                return Step("Simple Coloring (Color Trap)", TIER_ADVANCED,
                            f"These cells see both colors of {digit}'s chain.",
                            eliminations=eliminations,
                            highlight_cells=sorted(color))
    return None


# ----------------------------------------------------------------------
# TECHNIQUE ORDER
# ----------------------------------------------------------------------

# the original 16-detector set, kept for the before/after benchmark
ORIGINAL_TECHNIQUES = [
    naked_single, hidden_single,
    pointing, claiming,
    naked_pair, hidden_pair, naked_triple,
    x_wing,
]

# the 16 techniques of Stages 1-4, kept for the before/after benchmark
TECHNIQUES_16 = [
    naked_single, hidden_single,
    pointing, claiming,
    naked_pair, hidden_pair, naked_triple, hidden_triple,
    x_wing, turbot_fish, swordfish, xy_wing, xyz_wing, w_wing,
    simple_coloring, jellyfish,
]

# the 38 techniques before chains were added, kept for the benchmark
TECHNIQUES_27 = [
    full_house, naked_single, hidden_single,
    pointing, claiming,
    naked_pair, hidden_pair, naked_triple, hidden_triple,
    x_wing, turbot_fish, empty_rectangle,
    naked_quadruple, hidden_quadruple,
    unique_rectangle, hidden_rectangle, bug_plus_one,
    swordfish, xy_wing, xyz_wing, w_wing, simple_coloring,
    finned_x_wing, wxyz_wing, jellyfish, finned_swordfish, finned_jellyfish,
]

# easiest first, following HoDoKu's scores; the solver walks this every
# move, so the expensive last-resort techniques only run when nothing
# simpler applies
TECHNIQUES = [
    full_house, naked_single, hidden_single,
    locked_pair, locked_triple, pointing, claiming,
    naked_pair, hidden_pair, naked_triple, hidden_triple,
    x_wing, turbot_fish, empty_rectangle, remote_pair,
    naked_quadruple, hidden_quadruple,
    unique_rectangle, hidden_rectangle, avoidable_rectangle, bug_plus_one,
    swordfish, xy_wing, xyz_wing, w_wing, simple_coloring, multi_colors,
    finned_x_wing, wxyz_wing, jellyfish, finned_swordfish, finned_jellyfish,
    sue_de_coq, x_chain, xy_chain, nice_loop, grouped_nice_loop,
    als_xz, als_xy_wing, als_chain, death_blossom,
    franken_fish, mutant_fish,
    kraken_fish, forcing_chain, forcing_net, template_set, template_delete,
]

# graph and set searches: cheap once a board is nearly solved, slow on an
# open one; the generator runs them only after a quick uniqueness check
SEARCHES = [sue_de_coq, x_chain, xy_chain, nice_loop, grouped_nice_loop,
            als_xz, als_xy_wing, als_chain, death_blossom,
            franken_fish, mutant_fish]
for _t in SEARCHES:
    _t.search = True

# last-resort techniques: proofs by contradiction or by cases that people
# find hard to follow; the generator and the puzzle bank do not use them
LAST_RESORT = [kraken_fish, forcing_chain, forcing_net,
               template_set, template_delete]
for _t in LAST_RESORT:
    _t.last_resort = True
