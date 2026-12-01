"""Detect alternating chains and loops in a candidate-link graph.

Techniques: Remote Pair, X-Chain, XY-Chain, Nice Loops, and AICs.

- LinkGraph: a node is a digit in a cell, or in a group of 2-3 cells
  where a box meets a row or column.
- Strong link (=): at least one node is true. Weak link (-): at most one.
- AIC: strong, weak, ..., strong -> the first or the last node is true,
  so a candidate weakly linked to both ends is false. Ends equal -> that
  node is true; ends weakly linked -> a loop, every weak link turns
  strong.
- Breadth-first from every start, at most 14 links -> the hint shows the
  shortest chain on the board, the easiest to follow.
- Names follow HoDoKu: one digit -> X-Chain; bivalue cells -> XY-Chain
  (Remote Pair when all hold one pair); closed -> Nice Loop; else AIC.
  "Grouped" -> uses a group node.

Reference:
    https://hodoku.sourceforge.net/en/techniques.php
"""

from __future__ import annotations

from collections import deque
from itertools import combinations

from nodoku.board import BOXES, COLS, DIGITS, HOUSES, PEERS, ROWS, Board
from nodoku.models import TIER_ADVANCED, TIER_EXPERT, Step, cell_name


# longest chain searched, in links; longer chains are hard to follow
MAX_LINKS = 14


# ----------------------------------------------------------------------
# NODES AND LINKS
# ----------------------------------------------------------------------

Node = tuple[frozenset, int]   # (cells, digit)


def node_name(node: Node) -> str:
    """Name a node as the explanations do: "4 in r1c2" or "4 in r1c2/r1c3"."""
    cells, digit = node
    return f"{digit} in " + "/".join(cell_name(c) for c in sorted(cells))


def _groups(board: Board) -> list[Node]:
    """Return the group nodes: a digit's 2-3 spots where a box meets a line."""
    out = []
    for box in BOXES:
        box_set = set(box)
        for line in ROWS + COLS:
            cells = box_set & set(line)
            if not cells:
                continue
            for d in DIGITS:
                spots = frozenset(c for c in cells
                                  if d in board.candidates[c])
                if len(spots) >= 2:
                    out.append((spots, d))
    return out


def _sees_all(a: frozenset, b: frozenset) -> bool:
    """Return whether every cell of a sees every cell of b (all distinct)."""
    return not (a & b) and all(y in PEERS[x] for x in a for y in b)


class LinkGraph:
    """The strong and weak links between a board's nodes.

    Attributes:
        nodes: every node, single cells first, then groups.
        strong: node -> nodes it's strongly linked to.
        weak: node -> nodes it's weakly linked to.
    """

    def __init__(self, board: Board, grouped: bool = True) -> None:
        """Build the graph.

        Args:
            board: the board to read.
            grouped: whether to include group nodes.
        """
        self.board = board
        singles = [(frozenset([c]), d) for c in range(81)
                   for d in sorted(board.candidates[c])]
        groups = _groups(board) if grouped else []
        self.nodes: list[Node] = singles + groups
        self.strong: dict[Node, set[Node]] = {n: set() for n in self.nodes}
        self.weak: dict[Node, set[Node]] = {n: set() for n in self.nodes}
        self._conflicts: dict[Node, set] = {}
        self._link_cells()
        self._link_houses(groups)

    def _add(self, kind: dict, a: Node, b: Node) -> None:
        kind[a].add(b)
        kind[b].add(a)

    def _link_cells(self) -> None:
        """Link the digits of one cell: weak always, strong if exactly two."""
        for c in range(81):
            cands = sorted(self.board.candidates[c])
            for x, y in combinations(cands, 2):
                a, b = (frozenset([c]), x), (frozenset([c]), y)
                self._add(self.weak, a, b)
                if len(cands) == 2:
                    self._add(self.strong, a, b)

    def _link_houses(self, groups: list[Node]) -> None:
        """Link a digit's nodes across each house."""
        by_digit: dict[int, list[Node]] = {d: [] for d in DIGITS}
        for n in self.nodes:
            by_digit[n[1]].append(n)
        for d in DIGITS:
            for house in HOUSES:
                spots = frozenset(c for c in house
                                  if d in self.board.candidates[c])
                if len(spots) < 2:
                    continue
                inside = [n for n in by_digit[d] if n[0] <= spots]
                for a, b in combinations(inside, 2):
                    if a[0] & b[0]:
                        continue
                    self._add(self.weak, a, b)
                    if a[0] | b[0] == spots:
                        self._add(self.strong, a, b)

    @staticmethod
    def weakly_linked(a: Node, b: Node) -> bool:
        """Return whether a and b cannot both be true."""
        if a[1] == b[1]:
            return _sees_all(a[0], b[0])
        return len(a[0]) == 1 and a[0] == b[0]

    def conflicts(self, node: Node) -> set:
        """Return every candidate (cell, digit) that cannot be true with node.

        Cached per node, since chain ends repeat across the search.
        """
        if node not in self._conflicts:
            cells, d = node
            out = set()
            if len(cells) == 1:
                (cell,) = cells
                out |= {(cell, x) for x in self.board.candidates[cell]
                        if x != d}
            common = set.intersection(*(PEERS[c] for c in cells)) - cells
            out |= {(c, d) for c in common if d in self.board.candidates[c]}
            self._conflicts[node] = out
        return self._conflicts[node]


# ----------------------------------------------------------------------
# CHAIN SEARCH
# ----------------------------------------------------------------------

def _chains(graph: LinkGraph, start: Node):
    """Yield every alternating chain from `start`, shortest first.

    Each chain begins with a strong link and ends with one, so it has an
    even number of nodes. Breadth-first search keeps one path per
    (node, parity) state, which is the shortest way to reach it.
    """
    parent: dict[tuple[Node, int], tuple[Node, int] | None] = {
        (start, 0): None}
    queue = deque([(start, 0, 0)])
    while queue:
        node, parity, depth = queue.popleft()
        if depth >= MAX_LINKS:
            continue
        # parity 0: arrived after a weak link (or at the start), so the
        # next link is strong; parity 1: the next link is weak
        nexts = graph.strong[node] if parity == 0 else graph.weak[node]
        for nxt in sorted(nexts, key=_order):
            state = (nxt, 1 - parity)
            if state in parent:
                continue
            parent[state] = (node, parity)
            if state[1] == 1:   # just crossed a strong link: a chain ends here
                yield _path(parent, state)
            queue.append((nxt, 1 - parity, depth + 1))


def _order(node: Node) -> tuple:
    return (len(node[0]), node[1], sorted(node[0]))


def _path(parent: dict, state) -> list[Node]:
    path = []
    while state is not None:
        path.append(state[0])
        state = parent[state]
    return path[::-1]


def _eliminations(graph: LinkGraph, chain: list[Node]) -> list:
    """Return the candidates weakly linked to both ends of a chain."""
    on_chain = {(c, n[1]) for n in chain for c in n[0]}
    both = graph.conflicts(chain[0]) & graph.conflicts(chain[-1])
    return sorted(both - on_chain)


def _loop_eliminations(board: Board, chain: list[Node]) -> list:
    """Return what a continuous nice loop removes.

    The loop is chain[0] = ... = chain[-1] - chain[0]. Every weak link of
    it is now strong, so a digit joined by a weak link leaves the cells
    that see both of its nodes, and a cell joined to itself by a weak link
    keeps only its two loop digits.
    """
    loop = chain + [chain[0]]
    on_chain = {(c, n[1]) for n in chain for c in n[0]}
    out = set()
    for i in range(1, len(loop) - 1, 2):    # the weak links
        a, b = loop[i], loop[i + 1]
        if a[1] == b[1]:
            d = a[1]
            for c in range(81):
                if (d in board.candidates[c] and (c, d) not in on_chain
                        and all(c in PEERS[x] for x in a[0] | b[0])):
                    out.add((c, d))
        else:
            (cell,) = a[0]
            for d in board.candidates[cell] - {a[1], b[1]}:
                out.add((cell, d))
    return sorted(out)


# ----------------------------------------------------------------------
# NAMING AND EXPLAINING
# ----------------------------------------------------------------------

def _bivalue_chain(board: Board, chain: list[Node]) -> bool:
    """Return whether every strong link is inside a two-candidate cell."""
    for i in range(0, len(chain) - 1, 2):
        a, b = chain[i], chain[i + 1]
        if not (len(a[0]) == 1 and a[0] == b[0]):
            return False
    return True


def _name(board: Board, chain: list[Node], kind: str) -> str:
    """Name a chain the HoDoKu way.

    Args:
        board: the board, to tell whether every cell is bivalue.
        chain: the chain's nodes, in order.
        kind: "aic", "discontinuous" or "continuous".
    """
    grouped = any(len(n[0]) > 1 for n in chain)
    digits = {n[1] for n in chain}
    if not grouped and kind == "aic":
        if len(digits) == 1:
            return "X-Chain"
        if _bivalue_chain(board, chain):
            return "XY-Chain"
    prefix = "Grouped " if grouped else ""
    if kind == "aic":
        return f"{prefix}AIC"
    return f"{prefix}Nice Loop ({kind.capitalize()})"


def _cells_of(chain: list[Node]) -> list[int]:
    seen = []
    for n in chain:
        for c in sorted(n[0]):
            if c not in seen:
                seen.append(c)
    return seen


def _step(board: Board, chain: list[Node], kind: str,
          placements=(), eliminations=()) -> Step:
    """Build the Step for a chain conclusion."""
    name = _name(board, chain, kind)
    links = len(chain) - 1
    first, last = node_name(chain[0]), node_name(chain[-1])
    if kind == "discontinuous" and placements:
        reason = ((f"If {first} were false, a chain of {links} links "
                   f"would force it true."))
    elif kind == "continuous":
        reason = ((f"A closed loop of {len(chain)} links runs through "
                   f"{first}; every weak link becomes strong."))
    else:
        reason = ((f"A chain of {links} links runs from {first} to "
                   f"{last}; if the first is false, the last is true."))
    return Step(name, TIER_EXPERT, reason,
                placements=list(placements),
                eliminations=list(eliminations),
                highlight_cells=_cells_of(chain))


# ----------------------------------------------------------------------
# DETECTORS
# ----------------------------------------------------------------------

def remote_pair(board: Board) -> Step | None:
    """Find a Remote Pair.

    A chain of cells that all hold the same pair {x, y}, each seeing the
    next, alternates x, y, x, y. Two cells an odd number of links apart
    hold different digits, so together they are x and y, and both digits
    leave any cell that sees the two of them. Needs at least four cells
    (three would be an XY-Wing).
    """
    pairs: dict[frozenset, list[int]] = {}
    for c in range(81):
        if len(board.candidates[c]) == 2:
            pairs.setdefault(frozenset(board.candidates[c]), []).append(c)
    for pair, cells in sorted(pairs.items(), key=lambda kv: sorted(kv[0])):
        if len(cells) < 4:
            continue
        for start in cells:
            # bfs over the pair's cells, tracking the color (parity)
            color = {start: 0}
            order = [start]
            queue = deque([start])
            while queue:
                c = queue.popleft()
                for n in cells:
                    if n not in color and n in PEERS[c]:
                        color[n] = 1 - color[c]
                        order.append(n)
                        queue.append(n)
            if len(order) < 4:
                continue
            for a, b in combinations(order, 2):
                if color[a] == color[b]:
                    continue
                chain_len = _distance(a, b, cells)
                if chain_len < 3:
                    continue
                elims = [(c, d) for c in sorted(PEERS[a] & PEERS[b])
                         if c not in color for d in sorted(pair)
                         if d in board.candidates[c]]
                if elims:
                    x, y = sorted(pair)
                    path = _cell_path(a, b, cells)
                    return Step(
                        "Remote Pair", TIER_ADVANCED,
                        f"A chain of {len(path)} cells with only {x} and {y} "
                        f"runs from {cell_name(a)} to {cell_name(b)}; its "
                        f"ends hold opposite digits.",
                        eliminations=elims, highlight_cells=path)
    return None


def _distance(a: int, b: int, cells: list[int]) -> int:
    return len(_cell_path(a, b, cells)) - 1


def _cell_path(a: int, b: int, cells: list[int]) -> list[int]:
    """Shortest path from a to b through cells that see each other."""
    parent = {a: None}
    queue = deque([a])
    while queue:
        c = queue.popleft()
        if c == b:
            break
        for n in cells:
            if n not in parent and n in PEERS[c]:
                parent[n] = c
                queue.append(n)
    path, c = [], b
    while c is not None:
        path.append(c)
        c = parent[c]
    return path[::-1]


def _search(board: Board, grouped: bool, want) -> Step | None:
    """Return the shortest useful chain the filter accepts, as a Step.

    Each start node's breadth-first search gives its shortest chains
    first; the best one over every start wins, so the explanation shows
    the simplest chain on the board.

    Args:
        board: the board to search.
        grouped: allow group nodes.
        want: want(kind, chain) -> bool, which chains this detector names.
    """
    graph = LinkGraph(board, grouped=grouped)
    best = None
    starts = [n for n in graph.nodes if graph.strong[n]]
    for start in sorted(starts, key=_order):
        for chain in _chains(graph, start):
            if len(chain) < 4 or (best and len(chain) >= len(best[1])):
                if best and len(chain) >= len(best[1]):
                    break
                continue
            found = _conclude(board, graph, chain)
            if found and want(found[0], chain):
                best = (found[0], chain, found[1], found[2])
                break
        if best and len(best[1]) <= 4:
            break
    if best is None:
        return None
    kind, chain, places, elims = best
    return _step(board, chain, kind, places, elims)


def _conclude(board: Board, graph: LinkGraph, chain: list[Node]):
    """Return (kind, placements, eliminations) for a chain, or None."""
    if chain[0] == chain[-1]:
        if len(chain[0][0]) == 1:
            (cell,) = chain[0][0]
            return "discontinuous", [(cell, chain[0][1])], []
        return None
    if len(set(chain)) < len(chain):
        return None   # a lasso: sound, but confusing to teach
    if graph.weakly_linked(chain[-1], chain[0]):
        elims = _loop_eliminations(board, chain)
        if elims:
            return "continuous", [], elims
    elims = _eliminations(graph, chain)
    if elims:
        return "aic", [], elims
    return None


def _plain(chain: list[Node]) -> bool:
    return all(len(n[0]) == 1 for n in chain)


def x_chain(board: Board) -> Step | None:
    """Find an X-Chain: an alternating chain on one digit.

    Strong links on digit d (a house with only two spots) alternate with
    weak links (two spots that see each other). One end of the chain is d,
    so d leaves every cell that sees both ends. Shorter cases already have
    their own names (Skyscraper, 2-String Kite, Turbot Fish), so they are
    found earlier.
    """
    return _search(board, False, lambda kind, chain: (
        kind == "aic" and len({n[1] for n in chain}) == 1))


def xy_chain(board: Board) -> Step | None:
    """Find an XY-Chain: an alternating chain through two-candidate cells.

    Each cell's two candidates are its strong link; consecutive cells
    share a digit and see each other (the weak link). If the first cell
    is not its end digit, the last cell is its end digit; with the same
    digit at both ends, it leaves cells that see both ends.
    """
    return _search(board, False, lambda kind, chain: (
        kind == "aic" and _bivalue_chain(board, chain)))


def nice_loop(board: Board) -> Step | None:
    """Find a Nice Loop or an AIC, without groups.

    Discontinuous: a chain from a candidate back to itself forces it true.
    Continuous: a chain whose ends are weakly linked closes into a loop,
    so every weak link in it becomes strong (see _loop_eliminations).
    AIC: anything weakly linked to both ends of the chain is false.
    """
    return _search(board, False, lambda kind, chain: True)


def grouped_nice_loop(board: Board) -> Step | None:
    """Find a Nice Loop or an AIC that uses group nodes.

    A group node is a digit's 2-3 spots where a box meets a row or column;
    it's true when one of them holds the digit. Links and conclusions are
    the same as for single cells, because a group can hold the digit at
    most once and every cell of a weakly linked node sees the whole group.
    """
    return _search(board, True, lambda kind, chain: not _plain(chain))
