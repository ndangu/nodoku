"""Detector soundness checks against independently solved puzzles.

- Seeded minimal puzzles (unique by the backtracking counter) -> walk the
  solver's path; at every position run every detector, not just the one
  the solver picks.
- A placement must match the solution; an elimination must never remove
  it -> the "true digit is never removed" invariant, tested where easier
  techniques also apply.
- Also reports how often each technique fires and each detector's time
  per call.
- jobs: splits the puzzles across processes; the puzzles come from one
  seeded generator, so only the speed changes.

Run:
    python -m scripts.check_soundness [puzzles] [seed] [jobs]
"""

from __future__ import annotations

import random
import sys
import time
from collections import Counter, defaultdict
from multiprocessing import Pool

from nodoku.board import Board
from nodoku.puzzles import count_solutions, parse
from nodoku.solver import apply_step, find_next_step
from nodoku.techniques import TECHNIQUES
from scripts.make_drills import minimal_puzzle


def _check_one(puzzle: str) -> tuple[Counter, int, list[str], dict]:
    """Run every detector at every position of one puzzle's solve."""
    fires: Counter = Counter()
    checked = 0
    failures: list[str] = []
    timing: dict[str, list[float]] = defaultdict(list)
    count, solution = count_solutions(parse(puzzle))
    assert count == 1
    board = Board.from_string(puzzle)
    while True:
        for detector in TECHNIQUES:
            t0 = time.perf_counter()
            step = detector(board)
            timing[detector.__name__].append(time.perf_counter() - t0)
            if step is None:
                continue
            fires[step.technique] += 1
            checked += 1
            for c, d in step.placements:
                if solution[c] != d:
                    failures.append(f"{step.technique} placed {d} at {c}"
                                    f" in {puzzle}")
            for c, d in step.eliminations:
                if solution[c] == d:
                    failures.append(f"{step.technique} removed the "
                                    f"answer {d} at {c} in {puzzle}")
        step = find_next_step(board)
        if step is None:
            break
        apply_step(board, step)
    return fires, checked, failures, dict(timing)


def check(n: int = 200, seed: int = 7, jobs: int = 1) -> dict:
    """Return counts of steps checked, failures, fires and timings.

    The puzzles come from one seeded generator, so `jobs` only changes
    how fast the same check runs.
    """
    rng = random.Random(seed)
    puzzles = [minimal_puzzle(rng) for _ in range(n)]
    if jobs > 1:
        with Pool(jobs) as pool:
            results = pool.map(_check_one, puzzles, chunksize=1)
    else:
        results = [_check_one(p) for p in puzzles]
    fires: Counter = Counter()
    checked = 0
    failures: list[str] = []
    timing: dict[str, list[float]] = defaultdict(list)
    for f, k, fails, t in results:
        fires.update(f)
        checked += k
        failures += fails
        for name, times in t.items():
            timing[name] += times
    return {"puzzles": n, "steps_checked": checked, "failures": failures,
            "fires": fires, "timing": timing}


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 200
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 7
    jobs = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    t0 = time.perf_counter()
    r = check(n, seed, jobs)
    print(f"{r['puzzles']} minimal puzzles, {r['steps_checked']:,} detector "
          f"steps checked against the solution in "
          f"{time.perf_counter() - t0:.0f} s: {len(r['failures'])} failures")
    for f in r["failures"][:10]:
        print("  FAIL", f)
    print("fires (positions where the technique applies):")
    for name, k in sorted(r["fires"].items(), key=lambda kv: -kv[1]):
        print(f"  {name:32} {k:7,}")
    print("slowest detectors (mean / max ms per call):")
    stats = sorted(((sum(v) / len(v), max(v), k)
                    for k, v in r["timing"].items()), reverse=True)
    for mean, worst, name in stats[:8]:
        print(f"  {name:20} {mean * 1000:6.2f} / {worst * 1000:6.1f}")
