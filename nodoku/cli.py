"""Interactive terminal tutor and puzzle session commands.

- Tutor.handle(line) -> str runs every command, apart from input and
  printing -> tests drive whole sessions without a keyboard.
- Same engine as the web app: Game for state, explain for the words.
- hint: technique and where to look; explain: the full reasoning; apply:
  makes the move. A wrong digit blocks hints until it's fixed.
- new: generates a puzzle at the level (3 s budget) -> a bank puzzle if
  time runs out.
- practice [technique]: lists the drills, or loads a stored position whose
  next move is that technique.
- No model client -> every explanation is the solver's template.

Run:
    python -m nodoku.cli                 # random easy puzzle
    python -m nodoku.cli --level hard
    python -m nodoku.cli --puzzle <81 chars> --skill experienced
"""

from __future__ import annotations

import argparse
import random
import re
import sys

from nodoku.explain import ClaudeClient, LLMUnavailableError, explain
from nodoku.game import Game, step_view
from nodoku.generator import generate
from nodoku.models import cell_name
from nodoku.puzzles import (
    LEVELS,
    TECHNIQUE_LEVEL,
    TECHNIQUE_ORDER,
    PuzzleError,
    load_drills,
    pick,
    rate,
)


HELP = """\
commands
  r5c4=7  or  place r5c4 7   put 7 in row 5, column 4
  erase r5c4                 clear one of your digits
  hint                       a nudge: the technique and where to look
  explain                    the full reasoning for the next move
  apply                      make the next move for you
  marks                      show every cell's candidates (pencil marks)
  show                       show the board
  undo                       take back your last change
  check                      count wrong digits (asks before showing them)
  new [easy|medium|hard]     a new puzzle, made now (bank if it's slow)
  practice                   list the techniques you can drill
  practice <technique>       a position where the next move is that technique
  load <81 chars>            your own puzzle (0 or . for empty)
  skill beginner|experienced how much detail explanations give
  help, quit"""

_CELL = re.compile(r"r([1-9])\s*c([1-9])", re.I)
_PLACE = re.compile(r"^(?:place\s+)?r([1-9])\s*c([1-9])\s*(?:=|\s)\s*([1-9])$",
                    re.I)


def a_or_an(name: str) -> str:
    """Return the name with its article: "an X-Wing", "a Naked Pair"."""
    return ("an " if name[0] in "AEIOUX" else "a ") + name


def parse_cell(text: str) -> int | None:
    """Return the 0-80 index of a cell written like 'r5c4', or None."""
    m = _CELL.fullmatch(text.strip())
    return (int(m[1]) - 1) * 9 + int(m[2]) - 1 if m else None


# ----------------------------------------------------------------------
# RENDERING
# ----------------------------------------------------------------------


def render(game: Game, pattern: set[int] = frozenset(),
           result: set[int] = frozenset()) -> str:
    """Draw the board: givens plain, your digits in [ ], hint cells marked.

    Pattern cells (what the technique looks at) are drawn as {.}; result
    cells (where it places or eliminates) as (.).
    """
    lines = ["     c1 c2 c3   c4 c5 c6   c7 c8 c9"]
    for r in range(9):
        if r in (3, 6):
            lines.append("    " + "+".join(["-" * 10] * 3))
        row = []
        for c in range(9):
            cell = r * 9 + c
            v = game.values[cell]
            mark = str(v) if v else "."
            if cell in result:
                text = f"({mark})"
            elif cell in pattern:
                text = f"{{{mark}}}"
            elif v and not game.givens[cell]:
                text = f"[{mark}]"
            else:
                text = f" {mark} "
            row.append(text + ("|" if c in (2, 5) else ""))
        lines.append(f"r{r + 1}  " + "".join(row))
    return "\n".join(lines)


def render_marks(game: Game) -> str:
    """Draw every cell as a 3x3 block of its candidates (pencil marks)."""
    out = []
    for r in range(9):
        if r in (3, 6):
            out.append("+".join(["-" * 12] * 3))
        for sub in range(3):
            parts = []
            for c in range(9):
                cell = r * 9 + c
                v = game.values[cell]
                if v:
                    text = f" {v} " if sub == 1 else "   "
                else:
                    candidates = game.candidates(cell)
                    text = "".join(str(d) if d in candidates else "."
                                   for d in range(sub * 3 + 1, sub * 3 + 4))
                parts.append(text + (" |" if c in (2, 5) else " "))
            out.append("".join(parts).rstrip())
        if r not in (2, 5, 8):
            out.append("            |            |")
    return "\n".join(out)


# ----------------------------------------------------------------------
# THE TUTOR
# ----------------------------------------------------------------------


class Tutor:
    """A terminal session: one game, plus the tutor's settings."""

    def __init__(self, puzzle: str, skill: str = "beginner",
                 llm: object | None = None) -> None:
        """Start on a puzzle.

        Args:
            puzzle: 81-cell puzzle string.
            skill: 'beginner' or 'experienced' (explanation detail).
            llm: a model client with `complete()`; None uses the templates.
        """
        self.game = Game(puzzle)
        self.skill = skill
        self.llm = llm
        self.show_mistakes = False
        self.gen_budget_s = 3.0
        self.rng = random.Random()

    def handle(self, line: str) -> str:
        """Run one command and return what to print."""
        line = line.strip()
        if not line:
            return ""
        word, _, rest = line.partition(" ")
        word = word.lower()
        placing = _PLACE.match(line)
        if placing:
            return self._place(*map(int, placing.groups()))
        commands = {
            "help": lambda: HELP, "show": self._show, "marks": self._marks,
            "hint": lambda: self._tutor("hint"),
            "explain": lambda: self._tutor("explain"),
            "apply": self._apply, "undo": self._undo, "check": self._check,
            "erase": lambda: self._erase(rest), "new": lambda: self._new(rest),
            "load": lambda: self._load(rest),
            "practice": lambda: self._practice(rest),
            "skill": lambda: self._skill(rest),
            "yes": self._reveal,
        }
        if word in commands:
            return commands[word]()
        return f"I don't know '{word}'. Type help for commands."

    # ---- commands -----------------------------------------------------------

    def _show(self) -> str:
        return render(self.game)

    def _marks(self) -> str:
        return render_marks(self.game)

    def _place(self, row: int, col: int, digit: int) -> str:
        cell = (row - 1) * 9 + col - 1
        move = self.game.place(cell, digit)
        name = cell_name(cell)
        if move.status == "given":
            return f"{name} is a given; it can't change."
        if move.status == "conflict":
            clash = ", ".join(cell_name(c) for c in move.conflicts)
            return f"{digit} is already in {clash}, which {name} can see."
        done = "\n\nSolved! Nice work." if self.game.is_solved else ""
        return f"{name}={digit}{done}"

    def _erase(self, rest: str) -> str:
        cell = parse_cell(rest)
        if cell is None:
            return "Usage: erase r5c4"
        status = self.game.erase(cell).status
        return {"given": f"{cell_name(cell)} is a given; it can't change.",
                "empty": f"{cell_name(cell)} is already empty.",
                }.get(status, f"Erased {cell_name(cell)}.")

    def _tutor(self, mode: str) -> str:
        hint = self.game.hint()
        if hint.status == "solved":
            return "It's already solved."
        if hint.status == "mistakes":
            n = len(hint.mistakes)
            return (f"{n} of your digits {'is' if n == 1 else 'are'} wrong, "
                    "so any hint would build on a mistake. Type 'check' to "
                    "find them, or 'undo'.")
        if hint.status == "stuck":
            return ("No technique I know applies here. Nodoku never guesses, "
                    "so this needs a pattern I haven't learned yet.")
        step = hint.step
        view = step_view(step)
        result = {c for c, _ in step.placements + step.eliminations}
        if mode == "hint":
            words = explain(self.game.board, step, self.llm, self.skill,
                            "hint")
            return (f"Technique: {step.technique} ({view['level']})\n"
                    f"{words.text}\n\n"
                    + render(self.game, set(view["look"])))
        words = explain(self.game.board, step, self.llm, self.skill, "explain")
        source = "" if words.source == "template" else " (AI, fact-checked)"
        return (f"{step.technique}: {', '.join(view['moves'])}\n"
                f"{words.text}{source}\n\n"
                + render(self.game, set(step.highlight_cells), result))

    def _apply(self) -> str:
        hint = self.game.hint()
        if hint.status != "step":
            return self._tutor("explain")
        self.game.apply(hint.step)
        moves = ", ".join(step_view(hint.step)["moves"])
        done = "\n\nSolved!" if self.game.is_solved else ""
        return f"Applied {hint.step.technique}: {moves}{done}"

    def _undo(self) -> str:
        return "Undone." if self.game.undo() else "Nothing to undo."

    def _check(self) -> str:
        n = len(self.game.mistakes)
        if not n:
            return "No wrong digits so far."
        self.show_mistakes = True
        return (f"{n} wrong digit{'s' if n > 1 else ''}. Type 'yes' to see "
                "where.")

    def _reveal(self) -> str:
        if not self.show_mistakes:
            return "Nothing to show."
        self.show_mistakes = False
        cells = ", ".join(cell_name(c) for c in self.game.mistakes)
        return f"Wrong: {cells}. 'erase' them or 'undo'."

    def _new(self, rest: str) -> str:
        level = rest.strip().lower() or "easy"
        if level not in LEVELS:
            return f"Levels: {', '.join(LEVELS)}"
        made = generate(level, budget_s=self.gen_budget_s)
        if made:
            self.game = Game(made.puzzle)
            where = f"made just now in {made.ms / 1000:.1f} s"
        else:
            item = pick(level)
            self.game = Game(item["puzzle"])
            where = f"from the bank, {item['id']}"
        return f"New {level} puzzle, {where}.\n\n" + render(self.game)

    def _practice(self, rest: str) -> str:
        bank = load_drills()
        wanted = rest.strip().lower()
        if not wanted:
            lines = ["Techniques you can practice (drills stored):"]
            for name in TECHNIQUE_ORDER:
                count = len(bank["drills"].get(name, []))
                lines.append(f"  {name:30} {TECHNIQUE_LEVEL[name]:6} "
                             + (f"{count}" if count else "none yet (rare)"))
            return "\n".join(lines)
        matches = [n for n in TECHNIQUE_ORDER if wanted == n.lower()] or [
            n for n in TECHNIQUE_ORDER if wanted in n.lower()]
        if len(matches) != 1:
            options = ", ".join(matches) if matches else "type 'practice'"
            return f"Which one? {options}"
        name = matches[0]
        stored = bank["drills"].get(name, [])
        if not stored:
            seen = bank["appears_in"].get(name, 0)
            return (f"No {name} position stored yet: it appeared in "
                    f"{seen} of {bank['puzzles']:,} generated puzzles.")
        drill = self.rng.choice(stored)
        self.game = Game(drill["puzzle"], eliminated=drill["eliminated"])
        return (f"Practice: {name}. The next move is {a_or_an(name)}. Find it "
                "(type 'marks' to see the candidates), then 'explain' to "
                "check yourself.\n\n" + render(self.game))

    def _load(self, rest: str) -> str:
        try:
            game = Game(rest)
        except PuzzleError as e:
            return str(e)
        rating = rate(game.puzzle)
        self.game = game
        label = (f"Level: {rating.level} (hardest: {rating.hardest_technique})"
                 if rating.level else
                 "Logic alone gets stuck partway; hints will say where.")
        return f"Loaded. {label}\n\n" + render(self.game)

    def _skill(self, rest: str) -> str:
        skill = rest.strip().lower()
        if skill not in ("beginner", "experienced"):
            return "Usage: skill beginner  or  skill experienced"
        self.skill = skill
        return f"Explanations set to {skill}."


# ----------------------------------------------------------------------
# ENTRY POINT
# ----------------------------------------------------------------------


def _client() -> object | None:
    """Return a model client if an API key is set, else None (templates)."""
    try:
        return ClaudeClient()
    except LLMUnavailableError:
        return None


def main(argv: list[str] | None = None) -> None:
    """Run the interactive tutor."""
    parser = argparse.ArgumentParser(description="Nodoku Sudoku tutor")
    parser.add_argument("--level", choices=LEVELS, default="easy")
    parser.add_argument("--puzzle", help="81-char puzzle, 0 or . for empty")
    parser.add_argument("--skill", choices=("beginner", "experienced"),
                        default="beginner")
    args = parser.parse_args(argv)
    try:
        puzzle = args.puzzle or pick(args.level)["puzzle"]
        tutor = Tutor(puzzle, args.skill, _client())
    except PuzzleError as e:
        sys.exit(str(e))
    print("Nodoku. Type help for commands.\n")
    print(tutor.handle("show"))
    while True:
        try:
            line = input("\nnodoku> ")
        except (EOFError, KeyboardInterrupt):
            print()
            break
        if line.strip().lower() in ("quit", "exit", "q"):
            break
        print(tutor.handle(line))


if __name__ == "__main__":
    main()
