"""Practice position generation for supported Sudoku techniques.

- Minimal puzzles (dug until no given can go without losing uniqueness)
  -> solve step by step -> the position just before each technique's
  first use; up to per_technique kept for each.
- A position is kept only if it replays as served (generator.drills_in).
- appears_in: how many puzzles used each technique, drillable or not ->
  which patterns a player will actually meet, and which are rare.

Run:
    python -m scripts.make_drills [puzzles] [per_technique] [seed]
"""

from __future__ import annotations

import json
import random
import sys
import time
from dataclasses import asdict

from nodoku.generator import drills_in
from nodoku.puzzles import (
    DRILLS_PATH,
    TECHNIQUE_ORDER,
    count_solutions,
    full_grid,
)


def minimal_puzzle(rng: random.Random) -> str:
    """Dig a full grid until no given can go without losing uniqueness."""
    grid = full_grid(rng)
    order = list(range(81))
    rng.shuffle(order)
    for cell in order:
        saved, grid[cell] = grid[cell], 0
        if count_solutions(grid)[0] != 1:
            grid[cell] = saved
    return "".join(map(str, grid))


def build(n: int = 400, per: int = 8, seed: int = 2026) -> tuple[dict, dict]:
    """Return (drills per technique, puzzles each technique appeared in)."""
    rng = random.Random(seed)
    drills: dict[str, list[dict]] = {t: [] for t in TECHNIQUE_ORDER}
    seen = dict.fromkeys(TECHNIQUE_ORDER, 0)
    for _ in range(n):
        used: set[str] = set()
        for technique, drill in drills_in(minimal_puzzle(rng), used).items():
            if len(drills[technique]) < per:
                drills[technique].append(asdict(drill))
        for technique in used:
            seen[technique] += 1
    return drills, seen


if __name__ == "__main__":
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 400
    per = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 2026
    t0 = time.perf_counter()
    drills, seen = build(n, per, seed)
    DRILLS_PATH.write_text(json.dumps(
        {"puzzles": n, "seed": seed, "appears_in": seen, "drills": drills},
        indent=1) + "\n",
        encoding="utf-8")
    print(f"{n} minimal puzzles in {time.perf_counter() - t0:.0f} s")
    for technique in TECHNIQUE_ORDER:
        print(f"  {technique:30} in {100 * seen[technique] / n:5.1f}% of "
              f"puzzles, {len(drills[technique])} drills kept")
