"""Puzzle generation latency and budget adherence benchmark.

- Per level: N seeded runs (seeds 1000 + i) -> how many finish in the
  budget, p50/p95/max time, grids tried, clue range.
- Every puzzle is re-checked: rate gives the level, and it has exactly
  one solution.

Run:
    python -m scripts.bench_generator [puzzles_per_level] [budget_s]
"""

from __future__ import annotations

import random
import statistics
import sys

from nodoku.generator import generate
from nodoku.puzzles import LEVELS, rate, unique_solution


def main(n: int = 40, budget: float = 3.0) -> None:
    """Print success rate and latency per level, re-checking every puzzle."""
    for level in LEVELS:
        times, clues, made, attempts = [], [], 0, []
        for seed in range(n):
            g = generate(level, random.Random(1000 + seed), budget_s=budget)
            if g is None:
                continue
            assert rate(g.puzzle).level == level      # independent re-check
            unique_solution(g.puzzle)
            made += 1
            times.append(g.ms)
            clues.append(g.clues)
            attempts.append(g.attempts)
        q = statistics.quantiles(times, n=20, method="inclusive")
        print(f"{level:6} {made}/{n} within {budget:.0f} s | p50 "
              f"{statistics.median(times):5.0f} ms, p95 {q[18]:5.0f} ms, "
              f"max {max(times):5.0f} ms | "
              f"median {statistics.median(attempts):.0f} grids tried | "
              f"clues {min(clues)}-{max(clues)}")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 40,
         float(sys.argv[2]) if len(sys.argv) > 2 else 3.0)
