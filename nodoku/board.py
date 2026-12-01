"""Sudoku board state, candidate sets, houses, and givens.

- Cells: 0-80, row-major (cell = row * 9 + col); 0 = empty ("." printed).
- Houses (HoDoKu's word): 9 rows, 9 columns, 9 boxes; each cell's 20
  peers precomputed once, since every technique asks "what does this cell
  see?"
- place: sets a digit -> removes it from every peer's candidates.
- givens: the printed clues (default: every filled cell, the safe
  assumption) -> Avoidable Rectangle only reasons about solved cells.
- Techniques never guess: only forced placements, provably impossible
  eliminations.

Reference:
    https://hodoku.sourceforge.net/en/techniques.php
"""

from nodoku.models import Cell, Digit, House


# ----------------------------------------------------------------------
# HOUSES AND PEERS (computed once at import)
# ----------------------------------------------------------------------

N = 9
DIGITS = set(range(1, 10))

ROWS: list[House] = [[r * 9 + c for c in range(9)] for r in range(9)]
COLS: list[House] = [[r * 9 + c for r in range(9)] for c in range(9)]
BOXES: list[House] = [
    [(box_row * 3 + dr) * 9 + (box_col * 3 + dc)
     for dr in range(3) for dc in range(3)]
    for box_row in range(3) for box_col in range(3)
]
HOUSES: list[House] = ROWS + COLS + BOXES

# HOUSES_OF[cell]: the cell's row, column and box
HOUSES_OF: list[list[House]] = [[] for _ in range(81)]
for _house in HOUSES:
    for _cell in _house:
        HOUSES_OF[_cell].append(_house)

# PEERS[cell]: every other cell that shares a house with it (always 20)
PEERS: list[set[Cell]] = [set() for _ in range(81)]
for _cell in range(81):
    for _house in HOUSES_OF[_cell]:
        PEERS[_cell].update(_house)
    PEERS[_cell].discard(_cell)


def house_name(house: House) -> str:
    """Name a house for explanations.

    Returns:
        "row N", "column N" or "box N", 1-based; "house" if the cells
        do not form one.
    """
    cells = set(house)
    for kind, houses in (("row", ROWS), ("column", COLS), ("box", BOXES)):
        for i, other in enumerate(houses):
            if cells == set(other):
                return f"{kind} {i + 1}"
    return "house"


# ----------------------------------------------------------------------
# BOARD
# ----------------------------------------------------------------------

class Board:
    """A 9x9 grid of values with the candidates each empty cell still has.

    Attributes:
        values: 81 digits, 0 for empty.
        candidates: per cell, the digits it may still hold; empty for a
            filled cell.
        givens: the cells filled in the original puzzle. Uniqueness
            techniques that swap digits (Avoidable Rectangle) must not
            touch them.
    """

    def __init__(self, values: list[Digit],
                 givens: frozenset[Cell] | None = None) -> None:
        """Build a board and derive every cell's candidates.

        Args:
            values: 81 digits, 0 for empty.
            givens: the puzzle's original clues; by default every filled
                cell, which is the safe assumption.
        """
        self.values = list(values)
        self.givens = (frozenset(givens) if givens is not None
                       else frozenset(c for c in range(81) if values[c]))
        self.candidates: list[set[Digit]] = [set() for _ in range(81)]
        self._recompute_candidates()

    @classmethod
    def from_string(cls, text: str) -> "Board":
        """Parse an 81-character puzzle string.

        Args:
            text: digits, with "0", "." or "_" for empty; other characters
                (spaces, newlines) are ignored.

        Raises:
            ValueError: If there are not exactly 81 cells.
        """
        cleaned = [ch for ch in text if ch in "0123456789._"]
        if len(cleaned) != 81:
            raise ValueError(f"Invalid cell count: {len(cleaned)}")
        return cls([0 if ch in "0._" else int(ch) for ch in cleaned])

    def _recompute_candidates(self) -> None:
        """Set each empty cell's candidates to the digits no peer holds."""
        for cell in range(81):
            if self.values[cell]:
                self.candidates[cell] = set()
            else:
                used = {self.values[p] for p in PEERS[cell] if self.values[p]}
                self.candidates[cell] = DIGITS - used

    def place(self, cell: Cell, digit: Digit) -> None:
        """Place a digit and remove it from every peer's candidates."""
        self.values[cell] = digit
        self.candidates[cell] = set()
        for peer in PEERS[cell]:
            self.candidates[peer].discard(digit)

    def eliminate(self, cell: Cell, digit: Digit) -> bool:
        """Remove one candidate.

        Returns:
            True if the candidate was there to remove.
        """
        if digit in self.candidates[cell]:
            self.candidates[cell].discard(digit)
            return True
        return False

    def is_solved(self) -> bool:
        """Return whether every cell is filled without breaking a rule."""
        return all(self.values) and self.is_valid()

    def is_valid(self) -> bool:
        """Return whether no house repeats a digit and no empty cell is stuck.

        A stuck cell is an empty cell with zero candidates left.
        """
        for house in HOUSES:
            seen = [self.values[c] for c in house if self.values[c]]
            if len(seen) != len(set(seen)):
                return False
        return all(self.values[cell] or self.candidates[cell]
                   for cell in range(81))

    def to_string(self) -> str:
        """Convert the values to an 81-character string, 0 for empty."""
        return "".join(str(v) for v in self.values)

    def __str__(self) -> str:
        """Draw the grid with box separators and "." for empty cells."""
        lines = []
        for r in range(9):
            if r in (3, 6):
                lines.append("------+-------+------")
            row = []
            for c in range(9):
                if c in (3, 6):
                    row.append("|")
                value = self.values[r * 9 + c]
                row.append(str(value) if value else ".")
            lines.append(" ".join(row))
        return "\n".join(lines)
