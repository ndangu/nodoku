"""Local game API latency benchmark using template explanations.

- Replays every bank puzzle's full solve through Flask's test client,
  timing POST /api/hint and POST /api/check at every step.
- The first hint per puzzle runs the backtracking uniqueness check (its
  cache cleared) -> reported apart, as the cold start.

Run:
    python -m scripts.bench_api
"""

from __future__ import annotations

import statistics
import time

from nodoku.app import create_app
from nodoku.game import Game
from nodoku.puzzles import load_bank, unique_solution


def main() -> None:
    """Print p50 / p95 latency per level."""
    client = create_app().test_client()
    for level, items in load_bank().items():
        cold, warm, check = [], [], []
        for item in items:
            replay = Game(item["puzzle"])
            state = replay.to_state()
            unique_solution.cache_clear()      # so the first hint is cold
            first = True
            while True:
                t0 = time.perf_counter()
                body = client.post("/api/hint", json={"state": state,
                                                      "mode": "explain"}
                                   ).get_json()
                ms = (time.perf_counter() - t0) * 1000
                (cold if first else warm).append(ms)
                first = False
                if body["status"] != "step":
                    break
                t0 = time.perf_counter()
                client.post("/api/check", json={"state": state})
                check.append((time.perf_counter() - t0) * 1000)
                replay.apply(replay.hint().step)
                state = replay.to_state()
        q = statistics.quantiles
        print(f"{level:6} hint p50 {statistics.median(warm):5.1f} ms  "
              f"p95 {q(warm, n=20)[18]:5.1f} ms  ({len(warm)} requests) | "
              f"check p50 {statistics.median(check):4.1f} ms | "
              f"cold first hint p50 {statistics.median(cold):5.1f} ms, "
              f"max {max(cold):5.1f} ms")


if __name__ == "__main__":
    main()
