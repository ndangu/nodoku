"""Stateless REST API and browser interface for Sudoku tutoring.

- Stateless: the browser sends the game state with every request -> the
  server rebuilds the Game, answers, forgets it. Works because the solver
  is deterministic: hint, then explain, agree with no server memory.

Routes:
- GET /api/health: up, and is the AI layer on?
- GET /api/puzzles/random?level=: a rated bank puzzle.
- GET /api/puzzles/generate?level=: a puzzle made now.
- POST /api/puzzles/check: exactly one solution? which level?
- GET /api/techniques: every technique, its level and drill count.
- GET /api/drills?technique=: a position whose next move uses it.
- POST /api/hint: the next verified move, worded as a hint or explanation.
- POST /api/check: which of my digits are wrong? With "marks", also
  which cells' pencil marks leave out the answer.

Limits:
- Errors: JSON {"error": {"code", "message"}}; 400 malformed, 422 a
  puzzle or state it cannot teach on, 413 too large, 404/405 wrong route
  or verb.
- Security: strict CSP (own files only, no inline script), 16 KB request
  cap, nosniff, no-referrer, no-store on /api/.
- Explanations: guard-approved replies are cached (cache.py); a hit costs
  nothing, so only real model calls count against the 20 a minute per
  client. Over the limit the template answers, never an error.
- Cache: cache/explanations.jsonl by default, --cache '' for memory only;
  /api/health reports its hits and savings.
- Generation: 6 a minute per client, 2.5 s budget -> past either, a bank
  puzzle ("source": "bank"), never a stall. No stored drill -> one is
  searched for; none found -> 404 no_drill.

Run:
    python -m nodoku.app                  # http://localhost:5000
    python -m nodoku.app --host 0.0.0.0   # reachable from a phone on the Wi-Fi
"""

from __future__ import annotations

import argparse
import random
import threading
import time
from collections.abc import Callable

from flask import Flask, jsonify, request
from werkzeug.exceptions import HTTPException

from nodoku.cache import ExplanationCache
from nodoku.explain import (
    GLOSSARY,
    MODES,
    PROMPT_VERSION,
    ClaudeClient,
    LLMUnavailableError,
    explain,
)
from nodoku.explain import LEVELS as SKILLS
from nodoku.game import Game, step_view
from nodoku.generator import find_drill, generate
from nodoku.puzzles import (
    LEVELS,
    TECHNIQUE_LEVEL,
    TECHNIQUE_ORDER,
    PuzzleError,
    load_drills,
    pick,
    rate,
)


# ----------------------------------------------------------------------
# RATE LIMITING (only the paid AI calls are limited)
# ----------------------------------------------------------------------


class TokenBucket:
    """Allow `rate` AI calls per minute per client, with short bursts.

    Over the limit the tutor still answers, from the deterministic template,
    so a busy client never sees an error, only plainer wording.
    """

    def __init__(self, per_minute: int = 20,
                 clock: Callable[[], float] = time.monotonic) -> None:
        """Create a limiter.

        Args:
            per_minute: steady AI calls allowed per client.
            clock: seconds source; tests pass a test double.
        """
        self.capacity = float(per_minute)
        self.refill = per_minute / 60.0
        self.clock = clock
        self._buckets: dict[str, tuple[float, float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        """Spend one token for `key`; return False if none are left."""
        now = self.clock()
        with self._lock:
            tokens, last = self._buckets.get(key, (self.capacity, now))
            tokens = min(self.capacity, tokens + (now - last) * self.refill)
            allowed = tokens >= 1
            self._buckets[key] = (tokens - 1 if allowed else tokens, now)
            return allowed


# ----------------------------------------------------------------------
# REQUEST VALIDATION
# ----------------------------------------------------------------------


class RequestError(Exception):
    """A request the API cannot read (400)."""


def _json() -> dict:
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise RequestError("Send a JSON object.")
    return data


def _game(data: dict) -> Game:
    """Rebuild the game from the state the client sent."""
    state = data.get("state")
    if not isinstance(state, dict):
        raise RequestError("Missing 'state'.")
    puzzle, values = state.get("puzzle"), state.get("values")
    eliminated = state.get("eliminated", [])
    if not isinstance(puzzle, str) or not isinstance(values, str):
        raise RequestError(
            "'state.puzzle' and 'state.values' must be strings.")
    if len(values) != 81 or not set(values) <= set("0123456789"):
        raise RequestError("'state.values' must be 81 digits, 0 for empty.")
    if (not isinstance(eliminated, list) or len(eliminated) > 729
            or not all(isinstance(e, list) for e in eliminated)):
        raise RequestError(
            "'state.eliminated' must be a list of [cell, digit].")
    return Game(puzzle, values, eliminated)


def _marks(data: dict) -> dict[int, set[int]] | None:
    """Read the optional pencil marks: {"40": "135"}, cell -> digits."""
    marks = data.get("marks")
    if marks is None:
        return None
    message = "'marks' must map cells 0-80 to digits, like {\"40\": \"135\"}."
    if not isinstance(marks, dict) or len(marks) > 81:
        raise RequestError(message)
    out = {}
    for key, digits in marks.items():
        if (not key.isdigit() or int(key) > 80
                or not isinstance(digits, str) or len(digits) > 9
                or not set(digits) <= set("123456789")):
            raise RequestError(message)
        out[int(key)] = {int(d) for d in digits}
    return out


def _choice(data: dict, key: str, options: tuple[str, ...],
            default: str) -> str:
    value = data.get(key, default)
    if value not in options:
        raise RequestError(f"'{key}' must be one of {list(options)}.")
    return value


# ----------------------------------------------------------------------
# THE APP
# ----------------------------------------------------------------------


def create_app(llm: object | None = None,
               limiter: TokenBucket | None = None,
               gen_limiter: TokenBucket | None = None,
               gen_budget_s: float = 2.5,
               cache: ExplanationCache | None = None) -> Flask:
    """Build the app (the factory pattern, so tests get a fresh one).

    Args:
        llm: a model client with `complete()`; None means templates only.
        cache: guard-approved explanations to reuse; by default an
            in-memory one whenever there's a model.
        limiter: AI rate limiter; defaults to 20 calls a minute per client.
        gen_limiter: limits CPU-heavy generation; defaults to 6 a minute
            per client. Over the limit, puzzles come from the bank.
        gen_budget_s: seconds generation may take before falling back.
    """
    app = Flask(__name__, static_folder="static", static_url_path="/static")
    app.config["MAX_CONTENT_LENGTH"] = 16 * 1024    # a board is ~2 KB of JSON
    limiter = limiter or TokenBucket()
    gen_limiter = gen_limiter or TokenBucket(6)
    if cache is None and llm is not None:
        cache = ExplanationCache(getattr(llm, "model", "model"),
                                 PROMPT_VERSION)

    def client_key() -> str:
        return request.remote_addr or ""

    def error(code: str, message: str, status: int):
        return jsonify({"error": {"code": code, "message": message}}), status

    @app.errorhandler(RequestError)
    def bad_request(e: RequestError):
        return error("bad_request", str(e), 400)

    @app.errorhandler(PuzzleError)
    def unteachable(e: PuzzleError):
        return error("unprocessable", str(e), 422)

    @app.errorhandler(HTTPException)
    def http_error(e: HTTPException):
        return error(e.name.lower().replace(" ", "_"), e.description, e.code)

    @app.after_request
    def security_headers(resp):
        # the page loads only its own files; no inline script can run
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; script-src 'self'; style-src 'self'; "
            "img-src 'self' data:; connect-src 'self'; base-uri 'none'; "
            "form-action 'self'; frame-ancestors 'none'")
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["Referrer-Policy"] = "no-referrer"
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.get("/")
    def index():
        return app.send_static_file("index.html")

    @app.get("/api/health")
    def health():
        return jsonify({"ok": True, "ai": llm is not None,
                        "cache": cache.stats() if cache else None})

    @app.get("/api/puzzles/random")
    def random_puzzle():
        level = request.args.get("level", "easy")
        if level not in LEVELS:
            raise RequestError(f"'level' must be one of {list(LEVELS)}.")
        item = pick(level)
        return jsonify({"id": item["id"], "level": level,
                        "puzzle": item["puzzle"], "clues": item["clues"]})

    @app.get("/api/puzzles/generate")
    def generate_puzzle():
        level = request.args.get("level", "easy")
        if level not in LEVELS:
            raise RequestError(f"'level' must be one of {list(LEVELS)}.")
        made = (generate(level, budget_s=gen_budget_s)
                if gen_limiter.allow(client_key()) else None)
        if made:
            return jsonify({"id": "", "level": level, "puzzle": made.puzzle,
                            "clues": made.clues, "source": "generated",
                            "hardest_technique": made.hardest_technique,
                            "ms": round(made.ms)})
        item = pick(level)                  # busy or out of time: the bank
        return jsonify({"id": item["id"], "level": level,
                        "puzzle": item["puzzle"], "clues": item["clues"],
                        "source": "bank",
                        "hardest_technique": item["hardest"]})

    @app.get("/api/techniques")
    def techniques():
        bank = load_drills()
        return jsonify({"puzzles_scanned": bank["puzzles"], "techniques": [
            {"name": name, "level": TECHNIQUE_LEVEL[name],
             "definition": GLOSSARY.get(name.split(" (")[0]
                                        if name not in GLOSSARY else name,
                                        ""),
             "drills": len(bank["drills"].get(name, [])),
             "appears_in": bank["appears_in"].get(name, 0)}
            for name in TECHNIQUE_ORDER]})

    @app.get("/api/drills")
    def drill():
        technique = request.args.get("technique", "")
        if technique not in TECHNIQUE_ORDER:
            raise RequestError("'technique' must be one of "
                               "/api/techniques.")
        bank = load_drills()
        stored = bank["drills"].get(technique, [])
        if stored:
            found, source = random.choice(stored), "bank"
        else:
            made = (find_drill(technique, budget_s=gen_budget_s)
                    if gen_limiter.allow(client_key()) else None)
            if made is None:
                seen, n = bank["appears_in"].get(technique, 0), bank["puzzles"]
                return error(
                    "no_drill",
                    f"No practice position for {technique} yet. It's rare: "
                    f"Nodoku's solver needed it in {seen} of {n:,} "
                    "generated puzzles.", 404)
            found = {"puzzle": made.puzzle, "eliminated": made.eliminated}
            source = "generated"
        game = Game(found["puzzle"], eliminated=found["eliminated"])
        return jsonify({"technique": technique,
                        "level": TECHNIQUE_LEVEL[technique],
                        "source": source, "state": game.to_state()})

    @app.post("/api/puzzles/check")
    def check_puzzle():
        puzzle = _json().get("puzzle")
        if not isinstance(puzzle, str) or len(puzzle) > 400:
            raise RequestError("'puzzle' must be a string of 81 cells.")
        game = Game(puzzle)                         # raises 422 if unusable
        rating = rate(game.puzzle)
        return jsonify({"puzzle": game.puzzle, "level": rating.level,
                        "hardest_technique": rating.hardest_technique,
                        "clues": sum(1 for v in game.givens if v)})

    @app.post("/api/hint")
    def hint():
        data = _json()
        game = _game(data)
        skill = _choice(data, "skill", SKILLS, "beginner")
        mode = _choice(data, "mode", MODES, "hint")
        result = game.hint()
        body: dict = {"status": result.status}
        if result.status == "mistakes":
            body["count"] = len(result.mistakes)    # where: ask /api/check
        if result.status != "step":
            return jsonify(body)
        # a cache hit costs nothing, so only a real model call is metered
        words = explain(game.board, result.step, llm, skill, mode,
                        cache=cache,
                        may_call=lambda: limiter.allow(client_key()))
        body.update(step=step_view(result.step), text=words.text,
                    source=words.source, rate_limited=words.rate_limited)
        return jsonify(body)

    @app.post("/api/check")
    def check_values():
        data = _json()
        game = _game(data)
        body = {"wrong": game.mistakes, "solved": game.is_solved}
        marks = _marks(data)
        if marks is not None:
            body["marks_missing"] = game.marks_missing(marks)
        return jsonify(body)

    return app


def _client() -> object | None:
    try:
        return ClaudeClient()
    except LLMUnavailableError:
        return None


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Nodoku web app")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=5000)
    parser.add_argument("--cache", default="cache/explanations.jsonl",
                        help="explanation cache file ('' for memory only)")
    args = parser.parse_args()
    llm = _client()
    cache = (ExplanationCache(llm.model, PROMPT_VERSION, args.cache or None)
             if llm else None)
    create_app(llm, cache=cache).run(host=args.host, port=args.port)
