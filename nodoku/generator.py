"""Difficulty-constrained puzzle generation and technique drills.

generate(level):
1. Fill a grid by backtracking.
2. Dig givens in 180-degree pairs (cell i with 80 - i); keep a removal
   only if fits: the solver still finishes using techniques up to level.
3. Keep the grid only if rate gives exactly that level; else a new grid.

Design:
- fits doubles as the uniqueness proof: every solver step is sound, so a
  puzzle logic can finish has exactly one solution -> no backtracking
  search per removal (about 3x faster on easy).
- The dig leaves out needs_unique detectors (it is proving uniqueness,
  so assuming it would be circular) and last-resort ones (so "expert"
  means pattern techniques).
- Uniqueness gate: quick techniques stuck -> a backtracking check runs
  before the slow SEARCHES; most stuck digs have lost uniqueness. An
  expert dig went from 5-9 s to about 0.25 s.
- find_drill(technique): dig a minimal puzzle, solve it step by step,
  stop just before the technique's first use. The solver takes the
  easiest move first -> nothing easier is available there.
- Drill replay: a position is kept only if, served as a new puzzle (every
  filled cell a given), it still asks for the same move.
- Both run under a time budget -> callers fall back to puzzles.json /
  drills.json, so a request never hangs.

Reference:
    https://hodoku.sourceforge.net/en/docs_play.php
"""

from __future__ import annotations

import random
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from nodoku.board import Board
from nodoku.puzzles import (
    LEVELS,
    TECHNIQUE_ORDER,
    count_solutions,
    full_grid,
    rate,
)
from nodoku.solver import apply_step, find_next_step, solve
from nodoku.techniques import TECHNIQUES


# ----------------------------------------------------------------------
# GENERATING A PUZZLE AT A LEVEL
# ----------------------------------------------------------------------


_RANK = {level: i for i, level in enumerate(LEVELS)}


# detector -> puzzle level (anything not listed is hard); the solver's list
# is ordered easiest level first
_TIERS = {
    "full_house": "easy", "naked_single": "easy", "hidden_single": "easy",
    "pointing": "medium", "claiming": "medium", "naked_pair": "medium",
    "hidden_pair": "medium", "naked_triple": "medium",
    "hidden_triple": "medium",
    "finned_x_wing": "expert", "wxyz_wing": "expert", "jellyfish": "expert",
    "finned_swordfish": "expert", "finned_jellyfish": "expert",
    "locked_pair": "medium", "locked_triple": "medium",
    "sue_de_coq": "expert", "x_chain": "expert", "xy_chain": "expert",
    "nice_loop": "expert", "grouped_nice_loop": "expert",
    "als_xz": "expert", "als_xy_wing": "expert", "als_chain": "expert",
    "death_blossom": "expert", "franken_fish": "expert",
    "mutant_fish": "expert", "kraken_fish": "expert",
    "forcing_chain": "expert", "forcing_net": "expert",
    "template_set": "expert", "template_delete": "expert",
}


def _techniques_up_to(level: str) -> list[Callable]:
    """Return the detectors up to `level`, minus uniqueness and last resort.

    Uniqueness techniques assume the puzzle has one solution. The dig uses
    "logic can finish it" to PROVE that, so it can't lean on them: that
    would be circular. Last-resort techniques (forcing chains, templates)
    can finish almost anything, so a puzzle that needs them is not one a
    person would call "expert"; the bank stays with pattern techniques.
    """
    return [t for t in TECHNIQUES
            if _RANK[_TIERS.get(t.__name__, "hard")] <= _RANK[level]
            and not getattr(t, "needs_unique", False)
            and not getattr(t, "last_resort", False)]


def fits(grid: list[int], level: str) -> bool:
    """Return whether logic finishes the puzzle using techniques up to `level`.

    Equivalent to "rated `level` or easier", but faster: the solver tries
    techniques easiest first, so if the easy ones can finish, its full path
    never reaches a harder one. Leaving the harder detectors out changes
    nothing except the time spent failing them.
    """
    techniques = _techniques_up_to(level)
    quick = [t for t in techniques if not getattr(t, "search", False)]
    board = Board(grid)
    solved, _ = solve(board, techniques=quick)
    if solved or len(quick) == len(techniques):
        return solved
    # stuck with the quick techniques. most stuck digs have lost
    # uniqueness, and then no logic can finish; a backtracking check is far
    # cheaper than letting the chain and ALS searches fail on an open board.
    if count_solutions(grid)[0] != 1:
        return False
    # the searches come after every quick technique in the solver's order,
    # so carrying on from here takes the same steps as one full solve.
    solved, _ = solve(board, techniques=techniques)
    return solved


@dataclass(frozen=True)
class Generated:
    """A puzzle made on request.

    Attributes:
        puzzle: 81 characters, '0' for empty.
        level: 'easy', 'medium' or 'hard' (always the level asked for).
        hardest_technique: the hardest step its logical solve needs.
        clues: number of givens.
        attempts: full grids tried before one reached the level.
        ms: time spent, in milliseconds.
    """

    puzzle: str
    level: str
    hardest_technique: str
    clues: int
    attempts: int
    ms: float


def symmetric_pairs() -> list[tuple[int, ...]]:
    """Return the 41 cell groups that 180-degree rotation maps to each other.

    Cell i pairs with 80 - i; the center cell, 40, pairs with itself.
    """
    return [(i, 80 - i) if i != 40 else (40,) for i in range(41)]


def dig(solution: list[int], level: str, rng: random.Random,
        symmetric: bool = True) -> list[int]:
    """Remove givens while the puzzle stays unique and no harder than `level`.

    Tries every group once, in random order. A removal is kept only if the
    logical solver can still finish the puzzle using techniques up to
    `level`, which also proves the solution is still unique.

    Returns:
        the dug grid (0 for empty). Its rating may be easier than `level`.
    """
    grid = list(solution)
    groups = (symmetric_pairs() if symmetric
              else [(i,) for i in range(81)])
    rng.shuffle(groups)
    for group in groups:
        saved = [grid[c] for c in group]
        for c in group:
            grid[c] = 0
        # no separate uniqueness search is needed here: every step the
        # solver takes is a sound deduction, so if logic alone fills the
        # grid, that filling is forced, and the puzzle has exactly one
        # solution. (Tests still re-check with the backtracking counter.)
        if not fits(grid, level):
            for c, v in zip(group, saved, strict=True):
                grid[c] = v                 # undo: too hard or not unique
    return grid


def generate(level: str, rng: random.Random | None = None,
             budget_s: float = 3.0, symmetric: bool = True,
             clock: Callable[[], float] = time.perf_counter
             ) -> Generated | None:
    """Make a new puzzle rated exactly `level`, or None if out of time.

    Args:
        level: 'easy', 'medium' or 'hard'.
        rng: random source; pass a seeded one for repeatable puzzles.
        budget_s: give up after this many seconds (checked between grids).
        symmetric: dig givens in rotation-symmetric pairs.
        clock: seconds source; tests pass a test double.

    Raises:
        ValueError: If the level is unknown.
    """
    if level not in LEVELS:
        raise ValueError(f"Invalid level: {level}")
    rng = rng or random.Random()
    start = clock()
    attempts = 0
    while attempts == 0 or clock() - start < budget_s:
        attempts += 1
        grid = dig(full_grid(rng), level, rng, symmetric)
        puzzle = "".join(map(str, grid))
        rating = rate(puzzle)
        if rating.level == level:
            return Generated(puzzle, level, rating.hardest_technique,
                             sum(1 for v in grid if v), attempts,
                             (clock() - start) * 1000)
    return None


# ----------------------------------------------------------------------
# TECHNIQUE DRILLS
# ----------------------------------------------------------------------


@dataclass(frozen=True)
class Drill:
    """A position whose next logical move is one chosen technique.

    Attributes:
        technique: the technique the next move uses.
        puzzle: the position's filled cells, served as givens.
        eliminated: candidates removed by the earlier steps, as [cell, digit]
            pairs, so the pencil marks match what the solver saw.
        step_number: how many logical steps came before this position.
    """

    technique: str
    puzzle: str
    eliminated: list[list[int]] = field(default_factory=list)
    step_number: int = 0


def _replays(board: Board, eliminated: set, step) -> bool:
    """Return whether a drill of this position would ask for this step.

    A drill is served as a new puzzle, so every filled cell counts as a
    given. Avoidable Rectangle needs to know which cells were solved
    rather than given, so its positions cannot become drills.
    """
    served = Board(board.values)
    for c, d in eliminated:
        if not board.values[c]:
            served.eliminate(c, d)
    again = find_next_step(served)
    return again is not None and again.technique == step.technique


def drills_in(puzzle: str,
              used: set[str] | None = None) -> dict[str, Drill]:
    """Return, per technique, the position just before its first use.

    Solves the puzzle step by step. Positions from puzzles that logic cannot
    finish are still valid: every step before the solver got stuck was
    proven.

    Args:
        puzzle: the puzzle to solve, 81 characters.
        used: if given, every technique the solve used is added to it,
            including ones whose positions cannot be served as drills.
    """
    board = Board.from_string(puzzle)
    eliminated: set[tuple[int, int]] = set()
    found: dict[str, Drill] = {}
    count = 0
    while (step := find_next_step(board)) is not None:
        if used is not None:
            used.add(step.technique)
        if step.technique not in found and _replays(board, eliminated, step):
            found[step.technique] = Drill(
                step.technique, board.to_string(),
                sorted([c, d] for c, d in eliminated if not board.values[c]),
                count)
        apply_step(board, step)
        eliminated.update(step.eliminations)
        count += 1
    return found


def find_drill(technique: str, rng: random.Random | None = None,
               budget_s: float = 3.0,
               clock: Callable[[], float] = time.perf_counter
               ) -> Drill | None:
    """Find a fresh position for one technique, or None if out of time.

    Digs grids to their minimum givens (the hardest puzzles, where advanced
    techniques show up) and scans each solve for the technique.

    Raises:
        ValueError: If Nodoku does not know the technique.
    """
    if technique not in TECHNIQUE_ORDER:
        raise ValueError(f"Invalid technique: {technique}")
    rng = rng or random.Random()
    start = clock()
    while clock() - start < budget_s:
        grid = full_grid(rng)
        order = list(range(81))
        rng.shuffle(order)
        for cell in order:                  # dig to a minimal puzzle
            saved, grid[cell] = grid[cell], 0
            if count_solutions(grid)[0] != 1:
                grid[cell] = saved
        drill = drills_in("".join(map(str, grid))).get(technique)
        if drill:
            return drill
    return None
