"""Solver benchmark on puzzles with exactly one solution.

Puzzles (puzzles.make_unique_puzzle; 100 per clue target, 30 and 24;
seed 7):
1. Fill a full grid by backtracking.
2. Dig out givens while count_solutions still finds exactly one.

Per technique set (8, 16, 27 and 48 detectors), same puzzles:
- solved with logic alone, and how fast
- solved boards == known solution
- unsolved boards: every true digit still a candidate (no technique
  removes the right answer)
"""

import random
import statistics
import time

from nodoku.board import Board
from nodoku.puzzles import make_unique_puzzle
from nodoku.solver import hardest_tier, solve
from nodoku.techniques import (
    ORIGINAL_TECHNIQUES,
    TECHNIQUES_16,
    TECHNIQUES_27,
    TECHNIQUES,
)


def invariant_holds(board, solution):
    """Return whether every cell holds its true digit or still allows it."""
    return all((board.values[c] == solution[c]) if board.values[c]
               else (solution[c] in board.candidates[c])
               for c in range(81))


def evaluate(puzzles, techniques):
    """Solve each puzzle with one technique set and tally the results.

    Returns:
        solved count, median time in ms, hardest tiers, invariant
        violations, and how often each technique was used.
    """
    solved, times, tiers, violations, used = 0, [], {}, 0, {}
    for puzzle, solution in puzzles:
        board = Board.from_string(puzzle)
        start = time.perf_counter()
        ok, steps = solve(board, techniques=techniques)
        times.append((time.perf_counter() - start) * 1000)
        for s in steps:
            used[s.technique] = used.get(s.technique, 0) + 1
        if not invariant_holds(board, solution):
            violations += 1
        if ok:
            solved += 1
            tier = hardest_tier(steps)
            tiers[tier] = tiers.get(tier, 0) + 1
    return {"solved": solved, "n": len(puzzles),
            "median_ms": statistics.median(times), "tiers": tiers,
            "violations": violations, "used": used}


def run(n=100, levels=(30, 24), seed=7):
    """Print solve rates for the 8, 16, 27 and current detector sets."""
    rng = random.Random(seed)
    for min_clues in levels:
        puzzles = [make_unique_puzzle(rng, min_clues) for _ in range(n)]
        avg_clues = statistics.mean(sum(ch != "0" for ch in p)
                                    for p, _ in puzzles)
        print(f"\n=== {n} unique-solution puzzles, target {min_clues} "
              f"clues (avg {avg_clues:.1f}) ===")
        sets = (("original 8 detectors", ORIGINAL_TECHNIQUES),
                ("16 detectors", TECHNIQUES_16),
                (f"{len(TECHNIQUES_27)} detectors", TECHNIQUES_27),
                (f"now: {len(TECHNIQUES)} detectors", TECHNIQUES))
        for label, techniques in sets:
            r = evaluate(puzzles, techniques)
            percent = 100 * r["solved"] / r["n"]
            print(f"{label:24} solved {r['solved']:3}/{r['n']} "
                  f"({percent:.0f}%)  median {r['median_ms']:.1f} ms  "
                  f"invariant violations: {r['violations']}")
        advanced = {k: v for k, v in r["used"].items()
                    if k not in ("Naked Single", "Hidden Single")}
        print(f"  steps past the singles (current set): {advanced}")


if __name__ == "__main__":
    run()
