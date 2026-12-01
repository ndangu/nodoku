"""Puzzle validation, uniqueness checking, rating, and bank access.

- unique_solution: backtracking counter (fewest-candidates cell first)
  that stops at a second solution; cached per puzzle, since the stateless
  API re-checks on every request. The test oracle; it never gives hints.
- Fewer than 17 givens -> refused before any search (the proven minimum
  for one solution).
- rate: logical solve -> hardest technique -> level; None if logic gets
  stuck.
- make_unique_puzzle: fill a grid by backtracking, dig while unique.
- rate(use_uniqueness=False): leaves out needs_unique detectors, to match
  the generator's dig. With them on, the puzzle must already be known
  unique (every caller checks first).
- LEVEL_OF_TIER: technique tier -> puzzle level (basic -> easy,
  intermediate -> medium, advanced -> hard, expert -> expert; expert
  covers HoDoKu's "unfair" and "extreme").
- TECHNIQUE_ORDER / TECHNIQUE_LEVEL: all 73 technique names, easiest
  first, with their puzzle level (the practice library).
- LAST_RESORT_NAMES: Kraken Fish, forcing chains and nets, templates ->
  they can still rate a puzzle solvable, but the bank and the generator
  skip them, so "expert" means pattern techniques.
- load_bank / pick: puzzles.json; a random puzzle at a level.
- load_drills: drills.json; stored practice positions per technique.

Reference:
    https://hodoku.sourceforge.net/en/docs_play.php
"""

from __future__ import annotations

import json
import random
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from nodoku.board import PEERS, Board
from nodoku.solver import hardest_tier, solve
from nodoku.techniques import TECHNIQUES


# ----------------------------------------------------------------------
# DIFFICULTY LEVELS
# ----------------------------------------------------------------------


# solver tier -> puzzle level shown to the user (HoDoKu's names)
LEVEL_OF_TIER = {"basic": "easy", "intermediate": "medium", "advanced": "hard",
                 "expert": "expert"}
LEVELS = ("easy", "medium", "hard", "expert")
BANK_PATH = Path(__file__).parent / "data" / "puzzles.json"
DRILLS_PATH = Path(__file__).parent / "data" / "drills.json"


class PuzzleError(ValueError):
    """A puzzle Nodoku cannot teach on: malformed, broken, or not unique."""


# ----------------------------------------------------------------------
# PARSING AND THE BACKTRACKING ORACLE
# ----------------------------------------------------------------------


def parse(puzzle: str) -> tuple[int, ...]:
    """Parse an 81-cell puzzle string into digits, 0 for empty.

    Args:
        puzzle: 81 cells; '1'-'9' are givens, '0', '.' or '_' are empty.
            Whitespace and grid characters such as '|' and '-' are ignored.

    Raises:
        PuzzleError: If there are not exactly 81 cells.
    """
    cells = [ch for ch in puzzle if ch in "0123456789._"]
    if len(cells) != 81:
        raise PuzzleError(
            f"Invalid puzzle: expected 81 cells, got {len(cells)}")
    return tuple(0 if ch in "0._" else int(ch) for ch in cells)


def conflicts(values: tuple[int, ...] | list[int]) -> list[int]:
    """Return every filled cell that shares its digit with a peer."""
    return sorted(
        cell for cell, digit in enumerate(values)
        if digit and any(values[p] == digit for p in PEERS[cell])
    )


def count_solutions(values: tuple[int, ...] | list[int],
                    limit: int = 2) -> tuple[int, list[int] | None]:
    """Count solutions by backtracking, stopping once `limit` are found.

    Picks the empty cell with the fewest legal digits first (the MRV
    heuristic), which keeps the search tree small on real puzzles.

    Returns:
        (count, first solution found), count capped at `limit`; the
        solution is None when there is none.
    """
    grid = list(values)
    found: list[list[int]] = []

    def search() -> None:
        best_cell, best_digits = -1, None
        for cell in range(81):
            if grid[cell] == 0:
                used = {grid[p] for p in PEERS[cell]}
                digits = [d for d in range(1, 10) if d not in used]
                if best_digits is None or len(digits) < len(best_digits):
                    best_cell, best_digits = cell, digits
                    if not digits:
                        return              # dead end: backtrack
        if best_cell == -1:
            found.append(list(grid))        # no empty cell left: a solution
            return
        for digit in best_digits:
            grid[best_cell] = digit
            search()
            grid[best_cell] = 0
            if len(found) >= limit:
                return

    if not conflicts(values):
        search()
    return len(found), (found[0] if found else None)


@lru_cache(maxsize=512)
def unique_solution(puzzle: str) -> tuple[int, ...]:
    """Return the one solution of a puzzle, or raise if it does not have one.

    Cached by puzzle string (a hash map lookup), so the web API, which is
    stateless and re-checks the puzzle on every request, solves each puzzle
    once.

    Raises:
        PuzzleError: If the puzzle is malformed, breaks a rule, has no
            solution, or has more than one.
    """
    values = parse(puzzle)
    if conflicts(values):
        raise PuzzleError("This puzzle repeats a digit in a row, column, or "
                          "box.")
    if sum(1 for v in values if v) < 17:
        # 17 is the proven minimum for a unique Sudoku (McGuire et al., 2012)
        raise PuzzleError("A Sudoku needs at least 17 givens to have one "
                          "answer.")
    count, solution = count_solutions(values)
    if count == 0:
        raise PuzzleError("This puzzle has no solution.")
    if count > 1:
        raise PuzzleError("This puzzle has more than one solution. Nodoku "
                          "teaches logic, so it needs a puzzle with exactly "
                          "one answer.")
    return tuple(solution)


# ----------------------------------------------------------------------
# RATING
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class Rating:
    """How hard a puzzle is for Nodoku's logical solver.

    Attributes:
        level: 'easy', 'medium' or 'hard'; None when logic alone gets stuck.
        hardest_technique: name of the hardest technique the solve used.
        steps: number of logical steps in the full solve.
    """

    level: str | None
    hardest_technique: str | None
    steps: int


_TIER_ORDER = {"basic": 0, "intermediate": 1, "advanced": 2, "expert": 3}

# technique -> puzzle level, in the solver's easiest-first order (also used
# to break ties inside a level). levels follow HoDoKu: singles easy; locked
# candidates and pairs/triples medium; basic fish, single-digit patterns,
# quadruples, wings, uniqueness and coloring hard; finned fish, Jellyfish and
# WXYZ-Wing expert (HoDoKu calls that level "unfair").
TECHNIQUE_LEVEL = {
    "Full House": "easy", "Naked Single": "easy", "Hidden Single": "easy",
    "Locked Pair": "medium", "Locked Triple": "medium",
    "Locked Candidates (Pointing)": "medium",
    "Locked Candidates (Claiming)": "medium",
    "Naked Pair": "medium", "Hidden Pair": "medium",
    "Naked Triple": "medium", "Hidden Triple": "medium",
    "X-Wing": "hard", "Skyscraper": "hard", "2-String Kite": "hard",
    "Turbot Fish": "hard", "Empty Rectangle": "hard", "Remote Pair": "hard",
    "Naked Quadruple": "hard", "Hidden Quadruple": "hard",
    **{f"Unique Rectangle (Type {n})": "hard" for n in range(1, 7)},
    "Hidden Rectangle": "hard",
    "Avoidable Rectangle (Type 1)": "hard",
    "Avoidable Rectangle (Type 2)": "hard",
    "BUG+1": "hard",
    "Swordfish": "hard", "XY-Wing": "hard", "XYZ-Wing": "hard",
    "W-Wing": "hard",
    "Simple Coloring (Color Trap)": "hard",
    "Simple Coloring (Color Wrap)": "hard",
    "Multi-Colors (Type 1)": "hard", "Multi-Colors (Type 2)": "hard",
    "Finned X-Wing": "expert", "Sashimi X-Wing": "expert",
    "WXYZ-Wing": "expert", "Jellyfish": "expert",
    "Finned Swordfish": "expert", "Sashimi Swordfish": "expert",
    "Finned Jellyfish": "expert", "Sashimi Jellyfish": "expert",
    "Sue de Coq": "expert",
    "X-Chain": "expert", "XY-Chain": "expert",
    "AIC": "expert", "Grouped AIC": "expert",
    "Nice Loop (Discontinuous)": "expert", "Nice Loop (Continuous)": "expert",
    "Grouped Nice Loop (Discontinuous)": "expert",
    "Grouped Nice Loop (Continuous)": "expert",
    "ALS-XZ": "expert", "ALS-XY-Wing": "expert", "ALS Chain": "expert",
    "Death Blossom": "expert",
    **{f"{fin}{family} {fish}": "expert"
       for family in ("Franken", "Mutant")
       for fish in ("X-Wing", "Swordfish")
       for fin in ("", "Finned ")},
    # last resort: trial in disguise, used only when nothing above applies
    "Kraken Fish": "expert",
    "Forcing Chain (Contradiction)": "expert",
    "Forcing Chain (Verity)": "expert",
    "Forcing Net (Contradiction)": "expert",
    "Forcing Net (Verity)": "expert",
    "Template Set": "expert", "Template Delete": "expert",
}
TECHNIQUE_ORDER = list(TECHNIQUE_LEVEL)
# trial in disguise: they rate a puzzle "solvable", but the bank and the
# generator do not use them, so "expert" means pattern techniques
LAST_RESORT_NAMES = frozenset(TECHNIQUE_ORDER[TECHNIQUE_ORDER.index(
    "Kraken Fish"):])


def _difficulty(technique: str, tier: str) -> tuple[int, int]:
    """Return a sort key: tier first, then position in the solver's order."""
    order = (TECHNIQUE_ORDER.index(technique)
             if technique in TECHNIQUE_ORDER else len(TECHNIQUE_ORDER))
    return _TIER_ORDER[tier], order


def rate(puzzle: str, use_uniqueness: bool = True) -> Rating:
    """Rate a puzzle by the hardest technique a logical solve needs.

    The puzzle must already be known to have one solution when
    `use_uniqueness` is on (every caller checks that first): uniqueness
    techniques are only sound on such puzzles.
    """
    board = Board(parse(puzzle))
    solved, steps = solve(board, techniques=[
        t for t in TECHNIQUES
        if use_uniqueness or not getattr(t, "needs_unique", False)])
    hardest = max(steps, key=lambda s: _difficulty(s.technique, s.tier),
                  default=None)
    return Rating(
        level=LEVEL_OF_TIER[hardest_tier(steps)] if solved else None,
        hardest_technique=hardest.technique if hardest else None,
        steps=len(steps),
    )


# ----------------------------------------------------------------------
# GENERATION (used offline to build the bank)
# ----------------------------------------------------------------------


def full_grid(rng: random.Random) -> list[int]:
    """Fill a complete, valid grid by randomized backtracking."""
    grid = [0] * 81

    def fill(cell: int = 0) -> bool:
        if cell == 81:
            return True
        digits = list(range(1, 10))
        rng.shuffle(digits)
        for digit in digits:
            if all(grid[p] != digit for p in PEERS[cell]):
                grid[cell] = digit
                if fill(cell + 1):
                    return True
                grid[cell] = 0
        return False

    fill()
    return grid


def make_unique_puzzle(rng: random.Random,
                       min_clues: int) -> tuple[str, list[int]]:
    """Dig givens out of a full grid while the solution stays unique.

    Returns:
        (81-char puzzle with '0' for empty, its solution).
    """
    solution = full_grid(rng)
    grid = list(solution)
    order = list(range(81))
    rng.shuffle(order)
    clues = 81
    for cell in order:
        if clues <= min_clues:
            break
        saved, grid[cell] = grid[cell], 0
        if count_solutions(grid)[0] != 1:
            grid[cell] = saved              # removing it broke uniqueness
        else:
            clues -= 1
    return "".join(map(str, grid)), solution


# ----------------------------------------------------------------------
# THE BANK
# ----------------------------------------------------------------------


@lru_cache(maxsize=1)
def load_bank(path: Path = BANK_PATH) -> dict[str, list[dict]]:
    """Load the rated bank: level -> list of {id, puzzle, clues, hardest}."""
    with path.open(encoding="utf-8") as f:
        return json.load(f)


def pick(level: str, rng: random.Random | None = None) -> dict:
    """Return a random bank puzzle at the given level.

    Raises:
        PuzzleError: If the level is not easy, medium or hard.
    """
    if level not in LEVELS:
        raise PuzzleError(f"Invalid level: {level}")
    return (rng or random).choice(load_bank()[level])


@lru_cache(maxsize=1)
def load_drills(path: Path = DRILLS_PATH) -> dict:
    """Load the drill bank: {"puzzles", "appears_in", "drills"}.

    `drills` maps each technique to stored positions, each
    {technique, puzzle, eliminated, step_number}; `appears_in` counts how
    many of the generated puzzles used the technique at all.
    """
    with path.open(encoding="utf-8") as f:
        return json.load(f)
