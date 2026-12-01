"""Faithfulness guard and model explanation evaluation.

- Corpus: every step of seeded ~24-clue puzzle solves (seed 11; 40
  puzzles for guard, 60 for model) -> the same steps on every run.
- guard: the template for every step, level and mode must pass (false
  rejects); 10 kinds of injected mistakes must fail (catch rate).
- model: up to N steps per technique, both levels and modes -> first-try
  pass, pass after repair, template fallback, problems found, latency
  p50/p95, tokens (total and per explanation).
- --fake: a stand-in model that checks the wiring; not a real model.
- No model call succeeded (0 tokens) -> stops, saves nothing and prints
  the API's own error from one probe call (key, credit, model name).
- Results: results/*.json (rows as JSON Lines).

Run:
    python -m scripts.eval_explain guard  # no API key needed
    python -m scripts.eval_explain model --per-technique 4   # real model
    python -m scripts.eval_explain model --fake sloppy       # wiring check
"""

from __future__ import annotations

import argparse
import json
import random
import re
import statistics
from collections import Counter, defaultdict
from pathlib import Path

from nodoku import explain
from nodoku.board import HOUSES, Board, house_name
from nodoku.models import cell_name
from nodoku.solver import apply_step, find_next_step
from scripts import benchmark


# ----------------------------------------------------------------------
# CORPUS
# ----------------------------------------------------------------------

def corpus(n_puzzles=40, seed=11, clues=24):
    """Collect (board snapshot, step) for every step of every solve path."""
    rng = random.Random(seed)
    out = []
    for _ in range(n_puzzles):
        puzzle, _ = benchmark.make_unique_puzzle(rng, clues)
        board = Board.from_string(puzzle)
        while True:
            step = find_next_step(board)
            if not step:
                break
            snapshot = Board(board.values)
            snapshot.candidates = [set(c) for c in board.candidates]
            out.append((snapshot, step))
            apply_step(board, step)
    return out


# ----------------------------------------------------------------------
# MUTATIONS (broken explanations, wrong by construction)
# ----------------------------------------------------------------------

def _outside_cell(facts):
    """Return a cell the move does not involve, or None."""
    for c in range(81):
        if cell_name(c) not in facts.allowed_cells:
            return cell_name(c)
    return None


def _outside_house(facts):
    """Return a house the move does not involve, or None."""
    for house in HOUSES:
        if house_name(house) not in facts.allowed_houses:
            return house_name(house)
    return None


def _outside_digit(facts):
    """Return a digit the move does not involve, or None."""
    return next((d for d in range(1, 10) if d not in facts.allowed_digits),
                None)


def mutations(facts, text):
    """Break a faithful text in every way the guard must catch.

    Returns:
        (kind, reply) pairs; every reply is wrong under the guard's spec.
    """
    s, out = facts.step, []

    def reply(words, technique=None):
        return {"technique": technique or s.technique, "text": words}

    others = [t for t in explain.GLOSSARY
              if t != explain._base_name(s.technique)]
    wrong_name = others[0] if others[0] != s.technique else others[1]
    out.append(("wrong technique field", reply(text, wrong_name)))
    other = next(t for t in others if t.lower() not in s.technique.lower())
    out.append(("names another technique",
                reply(f"{text} It is also a {other}.")))

    if (c := _outside_cell(facts)):
        out.append(("cell outside the move", reply(f"{text} Check {c} too.")))
        d = s.placements[0][1] if s.placements else s.eliminations[0][1]
        out.append(("invented elimination", reply(f"{text} Also {c}<>{d}.")))
    if (h := _outside_house(facts)):
        out.append(("house outside the move",
                    reply(f"{text} Look at {h} as well.")))
    if (d := _outside_digit(facts)) is not None:
        out.append(("digit outside the pattern",
                    reply(f"{text} Keep {d} in mind.")))

    if s.placements and facts.mode == "explain":
        c, d = s.placements[0]
        wrong = next(x for x in range(1, 10) if x != d)
        bad = text.replace(f"{cell_name(c)}={d}", f"{cell_name(c)}={wrong}")
        if bad != text:
            out.append(("wrong digit placed", reply(bad)))

    if facts.mode == "explain":
        result = {cell_name(c) for c, _ in s.placements + s.eliminations}
        if "Result:" in text:
            stripped = re.split(r"\s*Result:", text)[0]
        else:
            stripped = ""
        named = {f"r{a}c{b}" for a, b in explain.CELL.findall(stripped)}
        many = len(s.eliminations) > 3
        # wrong under the spec: no result cell named, and for a big
        # elimination no house either
        if (stripped and not (named & result)
                and not (many and explain.HOUSE.search(stripped))):
            out.append(("missing result", reply(stripped)))

    if facts.mode == "hint":
        c, _ = (s.placements or s.eliminations)[0]
        out.append(("spoiler in hint",
                    reply(f"{text} The answer is {cell_name(c)}.")))

    max_sentences, _ = explain.LIMITS[facts.level]
    out.append(("too long", reply(" ".join([text] * (max_sentences + 1)))))
    return out


# ----------------------------------------------------------------------
# GUARD EVALUATION
# ----------------------------------------------------------------------

def guard_eval(n_puzzles):
    """Run every faithful and broken text through the guard.

    Returns:
        counts of false rejects and catches, overall and per kind, plus up
        to 10 misses to debug.
    """
    steps = corpus(n_puzzles)
    faithful = rejects = 0
    caught, total = Counter(), Counter()
    misses = []
    for board, s in steps:
        for level in explain.LEVELS:
            for mode in explain.MODES:
                facts = explain.build_facts(board, s, level, mode)
                text = explain.template(facts)
                faithful += 1
                if explain.check({"technique": s.technique, "text": text},
                                 facts):
                    rejects += 1
                for kind, reply in mutations(facts, text):
                    total[kind] += 1
                    if explain.check(reply, facts):
                        caught[kind] += 1
                    elif len(misses) < 10:
                        misses.append((kind, s.technique, level, mode,
                                       reply["text"]))
    n_broken, n_caught = sum(total.values()), sum(caught.values())
    return {
        "steps": len(steps),
        "techniques": dict(Counter(s.technique for _, s in steps)),
        "faithful_texts": faithful,
        "false_rejects": rejects,
        "broken_texts": n_broken,
        "caught": n_caught,
        "catch_rate": round(n_caught / max(1, n_broken), 4),
        "by_kind": {k: {"caught": caught[k], "of": total[k]}
                    for k in sorted(total)},
        "misses": misses,
    }


# ----------------------------------------------------------------------
# MODEL EVALUATION
# ----------------------------------------------------------------------

class FakeModel:
    """A stand-in model for wiring checks; its numbers mean nothing.

    "faithful" replies with the template. "sloppy" breaks its first reply
    with a random mutation, then repairs it with the template.
    """

    def __init__(self, kind, seed=0):
        """Pick the behavior ("faithful" or "sloppy") and seed it."""
        self.kind, self.rng = kind, random.Random(seed)

    def complete(self, system, user, max_tokens=300):
        """Reply like the model would, from the template."""
        payload = json.loads(user.split("\n\nYour previous reply")[0])
        facts = self._facts(payload)
        text = explain.template(facts)
        if self.kind == "sloppy" and "previous reply was rejected" not in user:
            _, reply = self.rng.choice(mutations(facts, text))
            return json.dumps(reply)
        return json.dumps({"technique": facts.step.technique, "text": text})

    def bind(self, board, step):
        """Set the board and step the next prompts are about."""
        self.board, self.step = board, step

    def _facts(self, payload):
        """Rebuild the facts for the prompt's level and mode."""
        return explain.build_facts(self.board, self.step, payload["level"],
                                   payload["mode"])


def _kind(problem):
    """Group guard messages by kind, dropping the cell and names in them."""
    p = re.sub(r"r[1-9]c[1-9]\S*", "<cell>", problem)
    p = re.sub(r"'[^']*'", "<name>", p)
    return re.split(r":|\(", p)[0].strip()


def model_eval(per_technique, fake=None):
    """Explain a sample of steps with the model and summarize the results.

    Args:
        per_technique: steps to sample per technique.
        fake: "faithful" or "sloppy" for a fake model; None for the real
            one.

    Returns:
        (summary, rows), one row per explanation.
    """
    steps = corpus(60)
    by_technique = defaultdict(list)
    for board, s in steps:
        if len(by_technique[s.technique]) < per_technique:
            by_technique[s.technique].append((board, s))
    sample = [x for pairs in by_technique.values() for x in pairs]
    llm = FakeModel(fake) if fake else explain.ClaudeClient()

    rows = []
    for board, s in sample:
        if fake:
            llm.bind(board, s)
        for level in explain.LEVELS:
            for mode in explain.MODES:
                e = explain.explain(board, s, llm, level, mode)
                rows.append({"technique": s.technique, "level": level,
                             "mode": mode, "source": e.source,
                             "first_try_problems": e.first_try_problems,
                             "ms": e.ms, "text": e.text})

    n = len(rows)
    sources = Counter(r["source"] for r in rows)
    problems = Counter(_kind(p) for r in rows for p in r["first_try_problems"])
    ms = sorted(r["ms"] for r in rows)
    summary = {
        "mode": f"fake:{fake}" if fake else llm.model,
        "steps": len(sample),
        "techniques": len(by_technique),
        "explanations": n,
        "first_try_pass": round(sources["ai"] / n, 3),
        "pass_after_repair": round(
            (sources["ai"] + sources["ai_repaired"]) / n, 3),
        "fallback_to_template": round(sources["template"] / n, 3),
        "first_try_problems": dict(problems.most_common()),
        "latency_ms": {"p50": round(statistics.median(ms), 1),
                       "p95": round(ms[int(0.95 * (n - 1))], 1)},
    }
    if not fake:
        summary["tokens"] = {"input": llm.tokens[0], "output": llm.tokens[1],
                             "per_explanation": round(sum(llm.tokens) / n)}
    return summary, rows


def probe_error() -> str:
    """Make one tiny call and return why it fails (or "no error")."""
    try:
        explain.ClaudeClient().complete("Reply with OK.", "ping", 5)
    except explain.LLMUnavailableError as e:
        return str(e)
    return "no error on a retry (a passing outage?)"


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("what", choices=["guard", "model"])
    parser.add_argument("--puzzles", type=int, default=40)
    parser.add_argument("--per-technique", type=int, default=4)
    parser.add_argument("--fake", choices=["faithful", "sloppy"])
    args = parser.parse_args()
    Path("results").mkdir(exist_ok=True)
    if args.what == "guard":
        result = guard_eval(args.puzzles)
        Path("results/guard_eval.json").write_text(json.dumps(result,
                                                              indent=1))
    else:
        result, rows = model_eval(args.per_technique, args.fake)
        if not args.fake and result["tokens"]["input"] == 0:
            # every call failed (bad key, no credit, wrong model): the
            # numbers would describe the template, not the model
            raise SystemExit("no model call succeeded, nothing saved\n"
                             f"the API says: {probe_error()}")
        name = "results/model_eval" + (f"_fake_{args.fake}" if args.fake
                                       else "")
        Path(name + ".json").write_text(json.dumps(result, indent=1))
        Path(name + "_rows.jsonl").write_text(
            "\n".join(json.dumps(r) for r in rows))
    print(json.dumps(result, indent=1))
