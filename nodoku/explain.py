"""Model-assisted deduction explanations and faithfulness validation.

- The LLM never picks the move: it words a verified Step as a hint (no
  spoiler) or a full explanation, for a beginner or experienced player.
- The model sees only the move's facts (the Step, its pattern cells'
  candidates, a definition), never the board or the solution.
- PROMPT_VERSION: digest of the system prompt, glossary and limits ->
  part of the cache key, so editing any of them starts a fresh cache.

Flow:
1. build_facts: every cell, house and digit the text may mention.
2. Cache hit (cache.py) -> the guard re-checks it -> shown, no model call;
   a hit the guard now rejects is dropped and asked again.
3. may_call (the web rate limiter) is asked only before a real model call.
4. Model (12 s timeout, no retries, thinking off, no sampling settings)
   -> JSON
   {"technique", "text"}.
5. Guard passes -> cache it, show it. Fails -> one repair round.
6. Fails again, model unavailable or rate limited -> template written from the
   Step (always true, never cached).

Guard (check):
- technique: the solver's name, and no other technique named.
- cells, houses, digits: only those in the move's pattern, its result or
  the solver's reason.
- claims: "r3c5=4" / "place 4 in r3c5" must be real placements, "r1c2<>5"
  / "remove 5 from r1c2" real eliminations; "one of A / B" is not a claim.
- complete: an explanation states the result; a hint names no result
  cell.
- length: beginner 5 sentences / 90 words; experienced 2 / 45.

Reference:
    https://hodoku.sourceforge.net/en/techniques.php
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field

from nodoku.board import HOUSES_OF, house_name
from nodoku.models import cell_name


# ----------------------------------------------------------------------
# LEVELS, MODES AND THE GLOSSARY
# ----------------------------------------------------------------------

LEVELS = ("beginner", "experienced")
MODES = ("hint", "explain")
LIMITS = {"beginner": (5, 90), "experienced": (2, 45)}  # sentences, words

# one plain definition per technique; none names another technique, so the
# guard's "no other technique" rule cannot reject a faithful template
GLOSSARY = {
    "Naked Single":
        "a cell with one candidate left takes that digit",
    "Hidden Single":
        "a digit with one possible cell in a house goes there",
    "Locked Candidates (Pointing)":
        "a digit confined to one line within a box is eliminated from the "
        "rest of that line",
    "Locked Candidates (Claiming)":
        "a digit confined to one box within a line is eliminated from the "
        "rest of that box",
    "Naked Pair":
        "two cells in a house with only the same two candidates lock them; "
        "they are eliminated from the rest of the house",
    "Hidden Pair":
        "two digits confined to the same two cells of a house lock those "
        "cells; their other candidates are eliminated",
    "Naked Triple":
        "three cells in a house with only three candidates between them lock "
        "them; they are eliminated from the rest of the house",
    "Hidden Triple":
        "three digits confined to the same three cells of a house lock those "
        "cells; their other candidates are eliminated",
    "X-Wing":
        "a digit confined to two columns (cover sets) in two rows (base sets) "
        "is eliminated from the rest of those columns, or vice versa",
    "Swordfish":
        "a digit confined to three columns (cover sets) in three rows (base "
        "sets) is eliminated from the rest of those columns, or vice versa",
    "Jellyfish":
        "a digit confined to four columns (cover sets) in four rows (base "
        "sets) is eliminated from the rest of those columns, or vice versa",
    "XY-Wing":
        "a bivalue pivot XY sees pincers XZ and YZ; one pincer is Z, so Z is "
        "eliminated from cells seeing both pincers",
    "XYZ-Wing":
        "a pivot XYZ sees pincers XZ and YZ; one of the three is Z, so Z is "
        "eliminated from cells seeing all three",
    "W-Wing":
        "two bivalue cells XY joined by a strong link on X; one is Y, so Y is "
        "eliminated from cells seeing both",
    "Skyscraper":
        "two strong links on a digit whose ends share a line (the base); one "
        "top holds the digit, so it is eliminated from cells seeing both tops",
    "2-String Kite":
        "a row and a column strong link on one digit, joined in a box; one "
        "outer end holds it, so it is eliminated from cells seeing both ends",
    "Turbot Fish":
        "two strong links on a digit joined by a weak link; one outer end "
        "holds it, so it is eliminated from cells seeing both ends",
    "Simple Coloring (Color Wrap)":
        "a digit's conjugate pairs colored in two alternating colors; two "
        "cells of one color in a house make that color false",
    "Simple Coloring (Color Trap)":
        "a digit's conjugate pairs colored in two alternating colors; one "
        "color is true, so the digit is eliminated from cells seeing both",
    "Full House":
        "a house with one empty cell gets its missing digit",
    "Naked Quadruple":
        "four cells in a house with only four candidates between them lock "
        "them; they are eliminated from the rest of the house",
    "Hidden Quadruple":
        "four digits confined to the same four cells of a house lock those "
        "cells; their other candidates are eliminated",
    "Empty Rectangle":
        "a digit confined to one row and one column of a box, plus a strong "
        "link outside it; a cell seeing the link's far end on the box's other "
        "line loses the digit",
    "Finned X-Wing":
        "an X-Wing plus extra candidates (fins) in one box; cover-set "
        "candidates seeing every fin are eliminated",
    "Sashimi X-Wing":
        "an X-Wing missing a corner, completed by fins; cover-set candidates "
        "seeing every fin are eliminated",
    "Finned Swordfish":
        "a Swordfish plus extra candidates (fins) in one box; cover-set "
        "candidates seeing every fin are eliminated",
    "Sashimi Swordfish":
        "a Swordfish missing a corner, completed by fins; cover-set "
        "candidates seeing every fin are eliminated",
    "Finned Jellyfish":
        "a Jellyfish plus extra candidates (fins) in one box; cover-set "
        "candidates seeing every fin are eliminated",
    "Sashimi Jellyfish":
        "a Jellyfish missing a corner, completed by fins; cover-set "
        "candidates seeing every fin are eliminated",
    "WXYZ-Wing":
        "four cells with four candidates, all restricted but Z; one cell "
        "holds Z, so Z is eliminated from cells seeing every Z there",
    "Unique Rectangle":
        "four cells in two rows, columns and boxes can't hold only the same "
        "two candidates (two solutions); candidates allowing it are "
        "eliminated",
    "Hidden Rectangle":
        "a rectangle where one digit is confined to it in the far corner's "
        "row and column; the other digit is eliminated from that corner",
    "BUG+1":
        "all unsolved cells bivalue means two solutions, so the one trivalue "
        "cell takes the candidate appearing three times in one of its houses",
    "Locked Pair":
        "two cells in a box-line intersection with only the same two "
        "candidates; they are eliminated from the rest of both houses",
    "Locked Triple":
        "three cells in a box-line intersection with only three candidates "
        "between them; they are eliminated from the rest of both houses",
    "Remote Pair":
        "a chain of bivalue cells with the same two digits alternates them; "
        "a cell seeing both ends loses both digits",
    "Multi-Colors":
        "two color pairs on one digit sharing a house; one of two opposite "
        "colors is true, so the digit is eliminated from cells seeing both",
    "Avoidable Rectangle":
        "a rectangle with solved, non-given corners that could still swap; "
        "the candidate completing the swap is eliminated",
    "Sue de Coq":
        "a box-line intersection whose candidates split with a bivalue cell "
        "in each house; each part is eliminated from the rest of its house",
    "X-Chain":
        "a single-digit chain of alternating strong and weak links, strong at "
        "both ends; one end holds the digit, so it is eliminated from cells "
        "seeing both ends",
    "XY-Chain":
        "a chain of bivalue cells starting and ending on one digit; one end "
        "holds it, so it is eliminated from cells seeing both ends",
    "AIC":
        "an alternating inference chain of strong and weak links; one end is "
        "true, so candidates seeing both ends are eliminated",
    "Grouped AIC":
        "an alternating inference chain with group nodes (cells in one box); "
        "one end is true, so candidates seeing both ends are eliminated",
    "Nice Loop":
        "a chain back to its start; a break proves the start true or false, "
        "and an unbroken loop makes every weak link strong",
    "Grouped Nice Loop":
        "a chain back to its start with group nodes (cells in one box); a "
        "break proves the start, and an unbroken loop makes weak links strong",
    "ALS-XZ":
        "two almost locked sets share restricted digit X; a common digit Z is "
        "eliminated from cells seeing every Z in both",
    "ALS-XY-Wing":
        "almost locked set C links to sets A and B by restricted digits X and "
        "Y; a digit Z in A and B is eliminated from cells seeing every Z in "
        "both",
    "ALS Chain":
        "almost locked sets chained by restricted digits; a digit in both "
        "ends is eliminated from cells seeing all its candidates there",
    "Death Blossom":
        "each candidate of a stem cell links to a petal almost locked set; a "
        "digit in every petal is eliminated from cells seeing all of them",
    "Franken X-Wing":
        "an X-Wing with a box among its sets; the digit is eliminated from "
        "cover cells outside the base",
    "Franken Swordfish":
        "a Swordfish with a box among its sets; the digit is eliminated from "
        "cover cells outside the base",
    "Finned Franken X-Wing":
        "an X-Wing with a box among its sets, plus fins; cover candidates "
        "seeing every fin are eliminated",
    "Finned Franken Swordfish":
        "a Swordfish with a box among its sets, plus fins; cover candidates "
        "seeing every fin are eliminated",
    "Mutant X-Wing":
        "an X-Wing whose sets mix rows, columns and boxes; the digit is "
        "eliminated from cover cells outside the base",
    "Mutant Swordfish":
        "a Swordfish whose sets mix rows, columns and boxes; the digit is "
        "eliminated from cover cells outside the base",
    "Finned Mutant X-Wing":
        "an X-Wing with mixed sets, plus fins; cover candidates seeing every "
        "fin are eliminated",
    "Finned Mutant Swordfish":
        "a Swordfish with mixed sets, plus fins; cover candidates seeing "
        "every fin are eliminated",
    "Kraken Fish":
        "a finned fish plus chains; a candidate is eliminated if a chain from "
        "every fin rules it out",
    "Forcing Chain":
        "a premise's implications: a contradiction makes it false, and a "
        "result reached from every premise of a cell or house is true",
    "Forcing Net":
        "a premise's implications followed as a branching net; a "
        "contradiction makes it false",
    "Template Set":
        "if every remaining layout (template) of a digit uses a cell, the "
        "digit goes there",
    "Template Delete":
        "if no remaining layout (template) of a digit uses a cell, the digit "
        "is eliminated from it",
}


# ----------------------------------------------------------------------
# CLAIM PATTERNS
# ----------------------------------------------------------------------

CELL = re.compile(r"\br([1-9])\s*c([1-9])\b", re.I)
HOUSE = re.compile(r"\b(row|column|col|box|block)\s+([1-9])\b", re.I)
DIGIT = re.compile(r"(?<![\w.])([1-9])(?!\w|\.\d)")
PLACE_CLAIMS = [
    re.compile(r"\b(r[1-9]c[1-9])\s*(?:=|is|must be|becomes|gets)\s*"
               r"(?:a\s+)?([1-9])\b", re.I),
    re.compile(r"\bplace\s+(?:a\s+)?([1-9])\s+(?:in|into|at)\s+"
               r"(r[1-9]c[1-9])\b", re.I),
]
ELIM_CLAIMS = [
    re.compile(r"\b(r[1-9]c[1-9])\s*(?:<>|≠|!=|can't be|cannot be|is not)"
               r"\s*(?:a\s+)?([1-9])\b", re.I),
    re.compile(r"\b(?:remove|eliminate|cross out|take out)\s+(?:the\s+)?"
               r"([1-9])s?\s+(?:from)\s+(r[1-9]c[1-9])\b", re.I),
]

SYSTEM = """You are a friendly Sudoku coach. A solver has already found and \
verified the next move; you only put it into words. Never change the move, \
never add another move, and never mention a cell, house or digit that is not \
in the facts. Use cell names exactly like r3c5, and houses like "row 3", \
"column 5", "box 7".

level "beginner": up to 5 short sentences, define the technique in plain \
words, then walk through why it works here.
level "experienced": up to 2 sentences, use the technique name and \
HoDoKu-style notation (r3c5=4 for a placement, r1c2<>5 for an elimination).
mode "hint": a nudge with NO spoiler. Name the technique and the house or \
pattern to look at, but do not name any result cell and do not say which \
digit goes where.
mode "explain": the full reason, ending with the result.

Reply with ONE JSON object and nothing else: \
{"technique": "<exact name>", "text": "<words>"}"""

# changes whenever the prompt, the definitions or the limits change, so a
# cache never serves words written for an older prompt
PROMPT_VERSION = hashlib.sha256(json.dumps(
    [SYSTEM, GLOSSARY, LIMITS], sort_keys=True).encode()).hexdigest()[:12]


def default_model() -> str:
    """Return the model to use: NODOKU_MODEL, or a small, fast one."""
    return os.environ.get("NODOKU_MODEL", "claude-haiku-5-5")


class LLMUnavailableError(RuntimeError):
    """The model cannot be reached, so the template answers instead."""


# ----------------------------------------------------------------------
# PERMITTED CLAIM FACTS
# ----------------------------------------------------------------------

@dataclass
class Facts:
    """The solver's move, plus every cell, house and digit it involves.

    Attributes:
        step: the solver's verified move.
        board: the board the move applies to.
        level: "beginner" or "experienced".
        mode: "hint" or "explain".
        allowed_cells: cell names the text may mention, like "r3c5".
        allowed_houses: house names the text may mention, like "row 3".
        allowed_digits: digits the text may mention.
        result_cells: cells the move changes; a hint must not name them.
    """

    step: object
    board: object
    level: str
    mode: str
    allowed_cells: set = field(default_factory=set)
    allowed_houses: set = field(default_factory=set)
    allowed_digits: set = field(default_factory=set)
    result_cells: set = field(default_factory=set)

    def payload(self) -> dict:
        """Build the JSON the model sees: the move and its definition."""
        s = self.step
        pattern = [{"cell": cell_name(c),
                    "candidates": sorted(self.board.candidates[c])}
                   for c in s.highlight_cells]
        result = {
            "place": [{"cell": cell_name(c), "digit": d}
                      for c, d in s.placements],
            "eliminate": [{"cell": cell_name(c), "digit": d}
                          for c, d in s.eliminations],
        }
        return {
            "level": self.level,
            "mode": self.mode,
            "technique": s.technique,
            "tier": s.tier,
            "definition": GLOSSARY.get(_base_name(s.technique), ""),
            "house": s.highlight_house or None,
            "pattern_cells": pattern,
            "result": result,
            "solver_reason": s.reason,
        }


def _base_name(technique: str) -> str:
    """Strip a variant like " (Type 2)" unless the full name is defined."""
    return technique if technique in GLOSSARY else technique.split(" (")[0]


def _norm_house(kind: str, n: str) -> str:
    """Name a house the way the board does: "col 3" becomes "column 3"."""
    kind = kind.lower()
    kind = {"col": "column", "block": "box"}.get(kind, kind)
    return f"{kind} {n}"


def build_facts(board, step, level="beginner", mode="explain") -> Facts:
    """Collect everything the model may mention about this move.

    The solver's own reason can name extra cells, houses and digits (the
    pincers of a wing, say), so those are allowed too.

    Raises:
        ValueError: If the level or mode is unknown.
    """
    if level not in LEVELS:
        raise ValueError(f"Invalid level: {level}")
    if mode not in MODES:
        raise ValueError(f"Invalid mode: {mode}")
    facts = Facts(step, board, level, mode)

    # cells: the pattern, the result, and any cell the reason names
    cells = (set(step.highlight_cells)
             | {c for c, _ in step.placements}
             | {c for c, _ in step.eliminations})
    cells |= {(int(r) - 1) * 9 + int(c) - 1
              for r, c in CELL.findall(step.reason)}
    facts.allowed_cells = {cell_name(c) for c in cells}

    # houses: every house those cells sit in
    houses = {house_name(h) for c in cells for h in HOUSES_OF[c]}
    if step.highlight_house:
        houses.add(step.highlight_house)
    houses |= {_norm_house(k, n) for k, n in HOUSE.findall(step.reason)}
    facts.allowed_houses = houses

    # digits: the result, the pattern's candidates, and the reason's digits
    digits = ({d for _, d in step.placements}
              | {d for _, d in step.eliminations})
    for c in step.highlight_cells:
        digits |= set(board.candidates[c])
    reason_text = CELL.sub(" ", HOUSE.sub(" ", step.reason))
    digits |= {int(d) for d in DIGIT.findall(reason_text)}
    facts.allowed_digits = digits

    facts.result_cells = ({cell_name(c) for c, _ in step.placements}
                          | {cell_name(c) for c, _ in step.eliminations})
    return facts


# ----------------------------------------------------------------------
# THE GUARD
# ----------------------------------------------------------------------

def check(reply: dict, facts: Facts) -> list[str]:
    """List every way the reply disagrees with the solver's move.

    Returns:
        one plain sentence per problem; empty when the reply is faithful.
    """
    s = facts.step
    if not isinstance(reply, dict) or set(reply) != {"technique", "text"}:
        return ['reply must be exactly {"technique": ..., "text": ...}']
    text, technique = reply["text"], reply["technique"]
    if not isinstance(text, str) or not text.strip():
        return ["text is empty"]

    problems = []

    # technique: the solver's, and no other
    if technique != s.technique:
        problems.append(
            f"technique must be {s.technique!r}, not {technique!r}")
    low = text.lower()
    for other in GLOSSARY:
        if (other != _base_name(s.technique) and other.lower() in low
                and other.lower() not in s.technique.lower()):
            problems.append(f"mentions a different technique: {other}")

    # cells and houses: only the ones the move involves
    cells = {f"r{r}c{c}" for r, c in CELL.findall(text)}
    bad = sorted(cells - facts.allowed_cells)
    if bad:
        problems.append(f"mentions cells outside the move: {bad}")
    houses = {_norm_house(k, n) for k, n in HOUSE.findall(text)}
    bad = sorted(houses - facts.allowed_houses)
    if bad:
        problems.append(f"mentions houses outside the move: {bad}")

    # digits: strip names first, since "(Type 3)" and "2-String Kite"
    # are not digits
    bare = CELL.sub(" ", HOUSE.sub(" ", text))
    bare = re.sub(re.escape(s.technique), " ", bare, flags=re.I)
    bare = re.sub(r"\btype\s+[1-6]\b", " ", bare, flags=re.I)
    for name in sorted(GLOSSARY, key=len, reverse=True):
        bare = re.sub(re.escape(name), " ", bare, flags=re.I)
    digits = {int(d) for d in DIGIT.findall(bare)}
    bad = sorted(digits - facts.allowed_digits)
    if bad:
        problems.append(
            f"mentions digits that aren't candidates in the pattern: {bad}")

    # claims: every stated placement or elimination must be the solver's
    problems += _check_claims(text, s)

    # hint: no spoilers; explanation: the whole result
    if facts.mode == "hint":
        leaked = sorted(cells & facts.result_cells)
        if leaked:
            problems.append(f"hint gives away the answer cell(s): {leaked}")
    else:
        problems += _check_complete(s, cells, houses, digits)

    # length
    max_sentences, max_words = LIMITS[facts.level]
    sentences = [x for x in re.split(r"(?<=[.!?])\s+", text.strip()) if x]
    if len(sentences) > max_sentences or len(text.split()) > max_words:
        problems.append(f"too long for {facts.level}: max {max_sentences} "
                        f"sentences / {max_words} words")
    return problems


def _claim_parts(match: re.Match) -> tuple[str, str]:
    """Return (cell, digit) from a claim, whichever order it was written."""
    if match.group(1).lower().startswith("r"):
        return match.group(1), match.group(2)
    return match.group(2), match.group(1)


def _check_claims(text: str, step) -> list[str]:
    """List placements and eliminations the text claims but the step lacks."""
    problems = []
    places = {(cell_name(c), d) for c, d in step.placements}
    elims = {(cell_name(c), d) for c, d in step.eliminations}
    for pattern in PLACE_CLAIMS:
        for m in pattern.finditer(text):
            if _hedged(text, m.start()):
                continue  # "one of r1c7 / r8c8 must be 6" is not a placement
            cell, d = _claim_parts(m)
            if (cell.lower(), int(d)) not in places:
                problems.append(
                    f"claims {cell}={d}, which the solver did not place")
    for pattern in ELIM_CLAIMS:
        for m in pattern.finditer(text):
            cell, d = _claim_parts(m)
            if (cell.lower(), int(d)) not in elims:
                problems.append(
                    f"claims {cell}<>{d}, which the solver did not eliminate")
    return problems


def _check_complete(step, cells: set, houses: set, digits: set) -> list[str]:
    """List the parts of the result an explanation leaves out."""
    problems = []
    for c, d in step.placements:
        if cell_name(c) not in cells or d not in digits:
            problems.append(
                f"explanation must state the result {cell_name(c)}={d}")
    if step.eliminations:
        removed_digits = {d for _, d in step.eliminations}
        removed_cells = {cell_name(c) for c, _ in step.eliminations}
        missing = sorted(removed_digits - digits)
        if missing:
            problems.append("explanation must say which digit(s) are "
                            f"removed: {missing}")
        # a few cells must be named; many may be summed up as a house
        if len(removed_cells) <= 3 and not removed_cells <= cells:
            problems.append("explanation must name the cells that lose a "
                            f"candidate: {sorted(removed_cells)}")
        elif len(removed_cells) > 3 and not (removed_cells & cells or houses):
            problems.append(
                "explanation must say where the candidates are removed")
    return problems


def _hedged(text: str, start: int) -> bool:
    """Return whether a claim sits inside "one of A / B", "A or B" or "either".

    Those are disjunctions, not claims.
    """
    before = text[max(0, start - 20):start].lower()
    return ("/" in before[-4:]
            or before.rstrip().endswith(("or", "either", "one of")))


# ----------------------------------------------------------------------
# TEMPLATE FALLBACK (always faithful; tested against the guard)
# ----------------------------------------------------------------------

def template(facts: Facts) -> str:
    """Write the explanation straight from the step, with no model.

    Returns:
        a hint or explanation that passes the guard for its level and mode.
    """
    s = facts.step
    base = _base_name(s.technique)
    definition = GLOSSARY.get(base, "a pattern")
    where = s.highlight_house or "the highlighted cells"
    if facts.mode == "hint":
        if facts.level == "beginner":
            return (f"Look for {_a(base)} in {where}. "
                    f"{definition[0].upper()}{definition[1:]}.")
        return f"{s.technique} in {where}."

    if s.placements:
        result = ", ".join(f"{cell_name(c)}={d}" for c, d in s.placements)
    elif len(s.eliminations) <= 6:
        result = ", ".join(f"{cell_name(c)}<>{d}"
                           for c, d in sorted(s.eliminations))
    else:
        # many eliminations read better grouped by digit: r1c2,r1c3<>5
        by_digit: dict[int, list[str]] = {}
        for c, d in sorted(s.eliminations):
            by_digit.setdefault(d, []).append(cell_name(c))
        result = "; ".join(f"{','.join(names)}<>{d}"
                           for d, names in by_digit.items())

    if facts.level == "experienced":
        return f"{s.technique}: {result}."
    return (f"This is {_a(base)}: {definition}. {s.reason} "
            f"Result: {result}.")


def _a(name: str) -> str:
    """Return the name with the article it takes when read aloud.

    "an X-Wing", "an AIC", "a Unique Rectangle"; plural names take none.
    """
    if name.startswith(("Locked Candidates", "Multi-Colors",
                        "Simple Coloring")):
        return name
    return ("an " if name[0] in "AEIOX" else "a ") + name


# ----------------------------------------------------------------------
# MODEL CLIENT AND ORCHESTRATION
# ----------------------------------------------------------------------

class ClaudeClient:
    """A thin wrapper around the Anthropic API that counts tokens."""

    def __init__(self, model=None, timeout=12.0):
        """Connect to the API.

        Args:
            model: model name; defaults to NODOKU_MODEL or a small model.
            timeout: seconds before a call gives up.

        Raises:
            LLMUnavailableError: If the client cannot be configured.
        """
        try:
            import anthropic
            self._client = anthropic.Anthropic(timeout=timeout, max_retries=0)
        except Exception as e:
            raise LLMUnavailableError(
                f"model client not configured: {e}") from e
        # newer SDKs may construct a client without credentials; reject
        # it here rather than fail on every model request
        if not (self._client.api_key or self._client.auth_token):
            raise LLMUnavailableError("no API key: set ANTHROPIC_API_KEY")
        self.model = model or default_model()
        self.tokens = [0, 0]  # input, output

    def complete(self, system: str, user: str, max_tokens: int = 300) -> str:
        """Send one prompt and return the reply's text.

        Raises:
            LLMUnavailableError: If the call fails or times out.
        """
        try:
            msg = self._client.messages.create(
                model=self.model, max_tokens=max_tokens,
                # adaptive thinking would spend max_tokens before the json
                thinking={"type": "disabled"},
                system=system,
                messages=[{"role": "user", "content": user}])
        except Exception as e:
            raise LLMUnavailableError(str(e)) from e
        self.tokens[0] += msg.usage.input_tokens
        self.tokens[1] += msg.usage.output_tokens
        return "".join(b.text for b in msg.content
                       if getattr(b, "type", "") == "text")


def _parse(text: str | None) -> dict | None:
    """Return the first JSON object in the text, or None if there isn't one."""
    m = re.search(r"\{.*\}", text or "", re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except json.JSONDecodeError:
        return None


@dataclass
class Explanation:
    """What the user sees, and how it was made.

    Attributes:
        text: the hint or explanation.
        source: "ai", "ai_repaired" or "template".
        attempts: model calls made, 0-2.
        first_try_problems: what the guard found in the first reply.
        ms: time taken, in milliseconds.
        rate_limited: True when a model was available but `may_call`
            said no, so the template answered.
    """

    text: str
    source: str
    attempts: int
    first_try_problems: list
    ms: float
    rate_limited: bool = False


def explain(board, step, llm, level="beginner", mode="explain", cache=None,
            may_call=None) -> Explanation:
    """Explain the move with the model, falling back to the template.

    Order: the cache (re-checked by the guard), then the model (one repair
    round), then the template.

    Args:
        board: the board before the move.
        step: the solver's verified move.
        llm: a client with `complete(system, user)`, or None for the
            template only.
        level: "beginner" or "experienced".
        mode: "hint" or "explain".
        cache: an `ExplanationCache`, or None.
        may_call: asked once, right before the model would be called (the
            web app's rate limiter); a cache hit never asks it.

    Returns:
        the text, where it came from ("cache", "ai", "ai_repaired" or
        "template"), and what the guard found.
    """
    facts = build_facts(board, step, level, mode)
    start = time.perf_counter()
    payload = facts.payload()

    key = cache.key(payload) if cache is not None else None
    if key is not None and (entry := cache.get(key)) is not None:
        reply = {"technique": step.technique, "text": entry["text"]}
        if not check(reply, facts):
            return Explanation(entry["text"], "cache", 0, [],
                               _ms_since(start))
        cache.discard(key)                  # the guard changed; ask again

    first: list[str] = []
    calling = llm is not None and (may_call is None or may_call())
    if calling:
        tokens_before = _tokens(llm)
        prompt = json.dumps(payload)
        for attempt in (1, 2):
            try:
                reply = _parse(llm.complete(SYSTEM, prompt))
            except LLMUnavailableError:
                break
            if reply is None:
                problems = ["reply is not a JSON object"]
            else:
                problems = check(reply, facts)
            if attempt == 1:
                first = problems
            if not problems:
                source = "ai" if attempt == 1 else "ai_repaired"
                text, ms = reply["text"].strip(), _ms_since(start)
                if key is not None:
                    cache.put(key, text, source,
                              _tokens(llm) - tokens_before, ms)
                return Explanation(text, source, attempt, first, ms)
            # one repair round, with the exact problems
            prompt = (json.dumps(payload)
                      + "\n\nYour previous reply was rejected: "
                      + "; ".join(problems[:6])
                      + ". Fix exactly these and reply with JSON only.")
    return Explanation(template(facts), "template", 2 if calling else 0,
                       first, _ms_since(start),
                       rate_limited=llm is not None and not calling)


def _tokens(llm) -> int:
    """Return the tokens a client has used so far, 0 if it does not say."""
    return sum(getattr(llm, "tokens", (0, 0)))


def _ms_since(start: float) -> float:
    """Return the milliseconds since a `time.perf_counter()` reading."""
    return (time.perf_counter() - start) * 1000


if __name__ == "__main__":
    import sys

    from nodoku.board import Board
    from nodoku.solver import find_next_step

    wiki = ("530070000600195000098000060800060003"
            "400803001700020006060000280000419005000080079")
    puzzle = sys.argv[1] if len(sys.argv) > 1 else wiki
    level = sys.argv[2] if len(sys.argv) > 2 else "beginner"
    board = Board.from_string(puzzle)
    step = find_next_step(board)
    try:
        llm = ClaudeClient()
    except LLMUnavailableError:
        llm = None
    for mode in MODES:
        e = explain(board, step, llm, level, mode)
        print(f"[{mode}, {e.source}] {e.text}")
