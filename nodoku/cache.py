"""Persistence and reuse of guard-approved model explanations.

- Key: SHA-256(model, prompt version, the facts JSON the model sees) ->
  the model's words depend only on that, so the same move reuses them.
- Prompt version: digest of the system prompt, glossary and limits ->
  editing any of them starts a fresh cache.
- Only guard-approved replies are stored; explain.py re-checks every hit
  -> a stale or edited file cannot put unchecked text on screen.
- Storage: memory with LRU eviction (20,000 entries by default), plus an
  optional append-only JSON Lines file; on load, later lines win and bad
  lines are skipped.
- A lock guards the map, the file and the counters (Flask serves
  requests on several threads).
- stats: hits, misses, tokens and model time saved (/api/health).
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections import OrderedDict
from pathlib import Path


class ExplanationCache:
    """Guard-approved explanations, keyed by what the model was shown.

    Attributes:
        model: the model whose words are cached; part of every key.
        version: digest of the prompt and glossary; part of every key.
        hits: lookups answered from the cache.
        misses: lookups that weren't.
        tokens_saved: input plus output tokens the hits would have cost,
            from what the API reported when each entry was made.
        ms_saved: model time the hits would have cost, in milliseconds.
    """

    def __init__(self, model: str, version: str,
                 path: str | Path | None = None,
                 max_entries: int = 20_000) -> None:
        """Start a cache, loading `path` if it exists.

        Args:
            model: model name, as sent to the API.
            version: prompt version (see `explain.PROMPT_VERSION`).
            path: JSON Lines file to load and append to; None keeps the
                cache in memory only.
            max_entries: entries kept in memory before the least recently
                used ones are dropped.
        """
        self.model = model
        self.version = version
        self.path = Path(path) if path else None
        self.max_entries = max_entries
        self.hits = self.misses = self.tokens_saved = 0
        self.ms_saved = 0.0
        self._entries: OrderedDict[str, dict] = OrderedDict()
        self._lock = threading.Lock()
        if self.path and self.path.exists():
            self._load()

    def key(self, payload: dict) -> str:
        """Return the cache key for the facts the model would see."""
        blob = json.dumps([self.model, self.version, payload],
                          sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(blob.encode()).hexdigest()

    def get(self, key: str) -> dict | None:
        """Return the entry for `key`, or None (and count the miss)."""
        with self._lock:
            entry = self._entries.get(key)
            if entry is None:
                self.misses += 1
                return None
            self._entries.move_to_end(key)
            self.hits += 1
            self.tokens_saved += entry.get("tokens", 0)
            self.ms_saved += entry.get("ms", 0.0)
            return entry

    def discard(self, key: str) -> None:
        """Drop an entry the guard no longer accepts; undo its hit."""
        with self._lock:
            entry = self._entries.pop(key, None)
            if entry is not None:
                self.hits -= 1
                self.misses += 1
                self.tokens_saved -= entry.get("tokens", 0)
                self.ms_saved -= entry.get("ms", 0.0)

    def put(self, key: str, text: str, source: str, tokens: int = 0,
            ms: float = 0.0) -> None:
        """Store a guard-approved explanation.

        Args:
            key: from `key()`.
            text: the words the guard accepted.
            source: "ai" or "ai_repaired".
            tokens: input plus output tokens it took, 0 if unknown.
            ms: model time it took, in milliseconds.
        """
        entry = {"key": key, "text": text, "source": source,
                 "tokens": tokens, "ms": round(ms, 1)}
        with self._lock:
            self._entries[key] = entry
            self._entries.move_to_end(key)
            while len(self._entries) > self.max_entries:
                self._entries.popitem(last=False)
            if self.path:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as f:
                    f.write(json.dumps(entry) + "\n")

    def __len__(self) -> int:
        """Return how many entries are in memory."""
        return len(self._entries)

    def stats(self) -> dict:
        """Return the counters, for /api/health and the warm-up script."""
        with self._lock:
            looked = self.hits + self.misses
            return {"entries": len(self._entries), "hits": self.hits,
                    "misses": self.misses,
                    "hit_rate": round(self.hits / looked, 4) if looked else 0,
                    "tokens_saved": self.tokens_saved,
                    "ms_saved": round(self.ms_saved)}

    def _load(self) -> None:
        """Read the file; later lines win, and bad lines are skipped."""
        with self.path.open(encoding="utf-8") as f:
            for line in f:
                try:
                    entry = json.loads(line)
                    key, text = entry["key"], entry["text"]
                except (json.JSONDecodeError, KeyError, TypeError):
                    continue
                if isinstance(key, str) and isinstance(text, str):
                    self._entries[key] = entry
                    self._entries.move_to_end(key)
        while len(self._entries) > self.max_entries:
            self._entries.popitem(last=False)
