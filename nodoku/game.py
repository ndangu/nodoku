"""Tutoring session state, move validation, hints, and undo.

State (everything else is derived):
- puzzle: the givens; never change.
- values: the digit in each cell, given or yours (0 = empty).
- eliminated: candidates removed by hints you applied.

Design:
- Candidates are recomputed from values and eliminated, never stored ->
  they cannot drift out of sync.
- board: built with the puzzle's givens -> Avoidable Rectangle can tell
  printed digits from solved ones.
- Undo: a stack of immutable snapshots (push on every change, pop).
- State a client sends back is re-validated -> tampered or mismatched
  state raises PuzzleError.
- step_view: a Step plus HoDoKu notation (r5c4=7, r1c2<>5), its puzzle
  level, and look_cells (where a hint points: a region, never the answer
  cell).

Invariants (tested):
1. values never repeats a digit in a row, column or box -> a placement
   that would is refused.
2. Every eliminated candidate is wrong in the one solution -> hints are
   refused while a digit is wrong, so the solver never reasons from a
   mistake.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from nodoku.board import BOXES, COLS, PEERS, ROWS, Board
from nodoku.models import Step, cell_name
from nodoku.puzzles import (
    LEVEL_OF_TIER,
    PuzzleError,
    conflicts,
    parse,
    unique_solution,
)
from nodoku.solver import find_next_step


Candidate = tuple[int, int]                 # (cell 0-80, digit 1-9)


# ----------------------------------------------------------------------
# RESULTS
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class Move:
    """What happened when you tried to place or erase a digit.

    Attributes:
        status: 'ok' (placed and right), 'wrong' (placed, but not the
            solution's digit), 'conflict' (refused: a peer has that digit),
            'given' (refused: a printed digit can't change), 'erased', or
            'empty' (nothing to erase).
        conflicts: peers holding the same digit, for a 'conflict'.
    """

    status: str
    conflicts: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class Hint:
    """The tutor's answer to "what's my next move?".

    Attributes:
        status: 'step' (a verified move), 'solved', 'stuck' (no technique
            Nodoku knows applies; it will not guess), or 'mistakes' (fix the
            wrong digits first).
        step: the move, for 'step'.
        mistakes: cells whose digit does not match the solution, for
            'mistakes'.
    """

    status: str
    step: Step | None = None
    mistakes: list[int] = field(default_factory=list)


@dataclass(frozen=True)
class _Snapshot:
    """An immutable copy of the state, pushed on the undo stack."""

    values: tuple[int, ...]
    eliminated: frozenset[Candidate]


# ----------------------------------------------------------------------
# THE GAME
# ----------------------------------------------------------------------


class Game:
    """A puzzle in progress."""

    def __init__(self, puzzle: str,
                 values: str | list[int] | tuple[int, ...] | None = None,
                 eliminated: list[Candidate] | None = None) -> None:
        """Start a game, or rebuild one from saved state.

        Args:
            puzzle: the 81-cell puzzle (givens only).
            values: the board so far, as an 81-cell string or list; None
                starts from the givens.
            eliminated: (cell, digit) candidates removed by applied hints.

        Raises:
            PuzzleError: If the puzzle is not uniquely solvable, or the saved
                state does not fit it.
        """
        self.givens = parse(puzzle)
        self.puzzle = "".join(map(str, self.givens))
        self.solution = unique_solution(self.puzzle)
        self.values = (self.givens if values is None else
                       parse(values) if isinstance(values, str) else
                       tuple(values))
        self.eliminated = frozenset(map(tuple, eliminated or ()))
        self._history: list[_Snapshot] = []
        self._board: Board | None = None
        self._check_state()

    # ---- validation ---------------------------------------------------------

    def _check_state(self) -> None:
        """Reject saved state that does not belong to this puzzle."""
        if len(self.values) != 81 or any(
                type(v) is not int or not 0 <= v <= 9 for v in self.values):
            raise PuzzleError("Invalid state: values must be 81 digits 0-9")
        pairs = zip(self.givens, self.values, strict=True)
        if any(g and v != g for g, v in pairs):
            raise PuzzleError("Invalid state: a given digit was changed")
        if conflicts(self.values):
            raise PuzzleError("Invalid state: a digit repeats in a house")
        cleaned = set()
        for item in self.eliminated:
            if (len(item) != 2 or any(type(x) is not int for x in item)
                    or item[0] not in range(81)
                    or item[1] not in range(1, 10)):
                raise PuzzleError(f"Invalid elimination: {list(item)}")
            cell, digit = item
            if self.values[cell]:
                continue                    # cell filled since: drop it
            if self.solution[cell] == digit:
                raise PuzzleError("Invalid state: an elimination removes the "
                                  "correct digit")
            cleaned.add((cell, digit))
        self.eliminated = frozenset(cleaned)

    # ---- derived views ------------------------------------------------------

    @property
    def board(self) -> Board:
        """Return the solver's view: values plus candidates."""
        if self._board is None:
            givens = [c for c, ch in enumerate(self.puzzle) if ch != "0"]
            board = Board(self.values, givens=frozenset(givens))
            for cell, digit in self.eliminated:
                board.eliminate(cell, digit)
            self._board = board
        return self._board

    def candidates(self, cell: int) -> set[int]:
        """Return the digits still possible in a cell (empty if filled)."""
        return set(self.board.candidates[cell])

    @property
    def mistakes(self) -> list[int]:
        """Return your filled cells that do not match the solution."""
        return [c for c, v in enumerate(self.values)
                if v and v != self.solution[c]]

    def marks_missing(self, marks: dict[int, set[int]]) -> list[int]:
        """Return empty cells whose pencil marks leave out the answer.

        Args:
            marks: cell -> the pencil marks shown there (yours, or the
                computer's after your erasures).

        Returns:
            the cells, sorted. Filled cells are skipped: their digit is
            checked by mistakes instead.
        """
        return sorted(c for c, digits in marks.items()
                      if not self.values[c]
                      and self.solution[c] not in digits)

    @property
    def is_solved(self) -> bool:
        """Return whether every cell holds the solution's digit."""
        return self.values == self.solution

    def to_state(self) -> dict:
        """Return the state as JSON-ready data (what the web client keeps)."""
        return {
            "puzzle": self.puzzle,
            "values": "".join(map(str, self.values)),
            "eliminated": sorted([c, d] for c, d in self.eliminated),
        }

    # ---- changes (each one is undoable) -------------------------------------

    def _push(self) -> None:
        self._history.append(_Snapshot(self.values, self.eliminated))

    def _set(self, values: tuple[int, ...],
             eliminated: frozenset[Candidate]) -> None:
        self.values, self.eliminated, self._board = values, eliminated, None

    def place(self, cell: int, digit: int) -> Move:
        """Place a digit, refusing it if a peer already holds it.

        Raises:
            ValueError: If the cell or digit is out of range.
        """
        if cell not in range(81) or digit not in range(1, 10):
            raise ValueError(f"Invalid placement: {cell}, {digit}")
        if self.givens[cell]:
            return Move("given")
        clashes = sorted(p for p in PEERS[cell] if self.values[p] == digit)
        if clashes:
            return Move("conflict", clashes)
        self._push()
        values = list(self.values)
        values[cell] = digit
        self._set(tuple(values), frozenset(
            (c, d) for c, d in self.eliminated if c != cell))
        return Move("ok" if digit == self.solution[cell] else "wrong")

    def erase(self, cell: int) -> Move:
        """Clear one of your digits."""
        if cell not in range(81):
            raise ValueError(f"Invalid cell index: {cell}")
        if self.givens[cell]:
            return Move("given")
        if not self.values[cell]:
            return Move("empty")
        self._push()
        values = list(self.values)
        values[cell] = 0
        self._set(tuple(values), self.eliminated)
        return Move("erased")

    def hint(self) -> Hint:
        """Find the easiest applicable logical deduction without guessing."""
        if self.is_solved:
            return Hint("solved")
        if self.mistakes:
            return Hint("mistakes", mistakes=self.mistakes)
        step = find_next_step(self.board)
        return Hint("step", step) if step else Hint("stuck")

    def apply(self, step: Step) -> None:
        """Apply a hint's placements and eliminations.

        Raises:
            ValueError: If the step does not fit the current board.
        """
        board = self.board
        for cell, digit in step.placements:
            if board.values[cell] or digit not in board.candidates[cell]:
                raise ValueError(
                    f"Step doesn't fit: {cell_name(cell)}={digit}")
        for cell, digit in step.eliminations:
            if digit not in board.candidates[cell]:
                raise ValueError(
                    f"Step doesn't fit: {cell_name(cell)}<>{digit}")
        self._push()
        values = list(self.values)
        for cell, digit in step.placements:
            values[cell] = digit
        eliminated = {(c, d) for c, d in self.eliminated if not values[c]}
        eliminated.update(
            (c, d) for c, d in step.eliminations if not values[c])
        self._set(tuple(values), frozenset(eliminated))

    def undo(self) -> bool:
        """Undo the last change; return False if there was nothing to undo."""
        if not self._history:
            return False
        snap = self._history.pop()
        self._set(snap.values, snap.eliminated)
        return True


def look_cells(step: Step) -> list[int]:
    """Return where a spoiler-free hint points: a region, not the answer.

    The step's house when it names one; otherwise the pattern cells that
    are not part of the result; otherwise (a Naked Single) the box around
    the cell, so the hint narrows the search without giving the cell away.
    """
    kind, _, number = step.highlight_house.partition(" ")
    houses = {"row": ROWS, "column": COLS, "box": BOXES}
    if kind in houses and number.isdigit():
        return sorted(houses[kind][int(number) - 1])
    result = {c for c, _ in step.placements + step.eliminations}
    pattern = sorted(set(step.highlight_cells) - result)
    if pattern:
        return pattern
    cell = (step.placements or step.eliminations)[0][0]
    return sorted(BOXES[(cell // 9 // 3) * 3 + cell % 9 // 3])


def step_view(step: Step) -> dict:
    """Return a Step as display-ready data for the CLI and the web UI.

    Adds HoDoKu move notation ('r5c4=7', 'r1c2<>5') and the puzzle level of
    the technique, on top of the Step's own wire format.
    """
    data = step.to_dict()
    data["moves"] = ([f"{cell_name(c)}={d}" for c, d in step.placements]
                     + [f"{cell_name(c)}<>{d}" for c, d in step.eliminations])
    data["level"] = LEVEL_OF_TIER[step.tier]
    data["kind"] = "placement" if step.placements else "elimination"
    data["look"] = look_cells(step)
    data["result_cells"] = sorted({c for c, _ in step.placements
                                   + step.eliminations})
    return data
