"""Unique, logic-solvable puzzle bank generation by difficulty.

- Each candidate: make_unique_puzzle, dug toward a per-level clue target
  -> rate.
- Kept only if it has exactly one solution (backtracking), logic
  finishes it without a last-resort technique (forcing chains,
  templates), and its rating is the level it's filed under.
- Fixed seed (2026 by default) -> the bank rebuilds exactly.

Run:
    python -m scripts.make_bank [per_level] [seed]
"""

from __future__ import annotations

import json
import random
import sys
import time

from nodoku.puzzles import (
    BANK_PATH,
    LAST_RESORT_NAMES,
    LEVELS,
    make_unique_puzzle,
    rate,
)


# fewer givens tend to need harder techniques; these just steer the search
_CLUES_FOR = {"easy": 36, "medium": 27, "hard": 23, "expert": 21}


def build(per_level: int = 30, seed: int = 2026) -> dict[str, list[dict]]:
    """Generate `per_level` rated puzzles for each level."""
    rng = random.Random(seed)
    bank: dict[str, list[dict]] = {level: [] for level in LEVELS}
    tried = 0
    for level in LEVELS:
        while len(bank[level]) < per_level:
            tried += 1
            puzzle, _ = make_unique_puzzle(rng, _CLUES_FOR[level])
            rating = rate(puzzle)
            if (rating.level != level
                    or rating.hardest_technique in LAST_RESORT_NAMES):
                continue
            bank[level].append({
                "id": f"{level[0]}{len(bank[level]) + 1:03d}",
                "puzzle": puzzle,
                "clues": sum(ch != "0" for ch in puzzle),
                "hardest": rating.hardest_technique,
                "steps": rating.steps,
            })
    print(f"generated {tried} candidates to keep {per_level * len(LEVELS)}")
    return bank


if __name__ == "__main__":
    per = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    seed = int(sys.argv[2]) if len(sys.argv) > 2 else 2026
    t0 = time.perf_counter()
    bank = build(per, seed)
    BANK_PATH.write_text(json.dumps(bank, indent=1) + "\n", encoding="utf-8")
    for level, items in bank.items():
        hardest = sorted({p["hardest"] for p in items})
        print(f"{level:6} {len(items)} puzzles, hardest techniques: {hardest}")
    print(f"wrote {BANK_PATH.name} in {time.perf_counter() - t0:.1f} s")
