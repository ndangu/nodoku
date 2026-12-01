"""Write the explanations for every stored position ahead of time.

- Bank puzzles and drills are the same for every player -> their hints
  and explanations (both levels, both modes) can be written once,
  offline, checked by the guard, and served from the cache.
- Walks every step of every bank solve and every drill's first move;
  asks the model only for keys the cache lacks -> rerunning is free.
- --dry-run counts requests and unique explanations with no model;
  --limit caps model requests.

Run:
    ANTHROPIC_API_KEY=... python -m scripts.warm_cache   # one model call each
    python -m scripts.warm_cache --dry-run               # just count
"""

from __future__ import annotations

import argparse
import time
from collections import Counter
from collections.abc import Iterator

from nodoku.board import Board
from nodoku.cache import ExplanationCache
from nodoku.explain import (
    LEVELS,
    MODES,
    PROMPT_VERSION,
    ClaudeClient,
    build_facts,
    default_model,
    explain,
)
from nodoku.game import Game
from nodoku.puzzles import load_bank, load_drills
from nodoku.solver import apply_step, find_next_step


def positions() -> Iterator[tuple[Board, object]]:
    """Yield each bank solve step and the first step of each drill.

    The yielded board is mutable and advances on the next iteration.
    """
    for items in load_bank().values():
        for item in items:
            board = Board.from_string(item["puzzle"])
            while (step := find_next_step(board)) is not None:
                yield board, step
                apply_step(board, step)
    for drills in load_drills()["drills"].values():
        for drill in drills:
            board = Game(drill["puzzle"], eliminated=drill["eliminated"]).board
            yield board, find_next_step(board)


def warm(cache: ExplanationCache, llm=None, limit: int | None = None) -> dict:
    """Populate missing explanation keys, or count them in a dry run.

    Args:
        cache: the cache to fill.
        llm: a model client, or None for a dry run.
        limit: stop after this many model requests (None for all).

    Returns:
        requests seen, unique explanations, how many were already cached,
        the sources of new ones, and the tokens and seconds they took.
    """
    seen: set[str] = set()
    requests = cached = asked = 0
    sources: Counter = Counter()
    start = time.perf_counter()
    tokens_before = sum(getattr(llm, "tokens", (0, 0)))
    for board, step in positions():
        for level in LEVELS:
            for mode in MODES:
                requests += 1
                key = cache.key(build_facts(board, step, level,
                                            mode).payload())
                if key in seen:
                    continue
                seen.add(key)
                if cache.get(key) is not None:
                    cached += 1
                    continue
                if llm is None or (limit is not None and asked >= limit):
                    continue
                asked += 1
                sources[explain(board, step, llm, level, mode,
                                cache=cache).source] += 1
    return {"requests": requests, "unique": len(seen),
            "already_cached": cached, "model_requests": asked,
            "sources": dict(sources),
            "tokens": sum(getattr(llm, "tokens", (0, 0))) - tokens_before,
            "seconds": round(time.perf_counter() - start, 1)}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache", default="cache/explanations.jsonl")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--limit", type=int)
    args = parser.parse_args()
    client = None if args.dry_run else ClaudeClient()
    model = client.model if client else default_model()
    result = warm(ExplanationCache(model, PROMPT_VERSION, args.cache),
                  client, args.limit)
    print(result)
