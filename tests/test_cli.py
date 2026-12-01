"""Terminal tutor session and command handling tests.

- Placing, refusals with their reason, hint (no answer), explain, apply,
  undo, and a full solve by apply.
- A fake model: AI words are labelled when the guard passes, replaced by
  the template when not.
- practice lists and loads a drill; new generates or falls back.
"""

import json

from nodoku import cli
from nodoku.cli import Tutor, parse_cell
from nodoku.puzzles import load_bank


WIKI = ("530070000600195000098000060800060003"
        "400803001700020006060000280000419005000080079")


class FakeModel:
    """Answers with whatever text a test gives it, as the JSON the guard wants."""

    def __init__(self, text_for):
        self.text_for, self.calls = text_for, 0

    def complete(self, system, user, max_tokens=300):
        self.calls += 1
        facts = json.loads(user.split("\n\n")[0])
        return json.dumps({"technique": facts["technique"],
                           "text": self.text_for(facts)})


def tutor(**kw):
    return Tutor(WIKI, **kw)


def test_parse_cell():
    assert parse_cell("r1c1") == 0 and parse_cell("R9C9") == 80
    assert parse_cell("r0c1") is None and parse_cell("x") is None


def test_place_accepts_both_spellings():
    t = tutor()
    assert t.handle("r1c3=4") == "r1c3=4"
    t.handle("undo")
    assert t.handle("place r1c3 4") == "r1c3=4"


def test_place_refusals_explain_why():
    t = tutor()
    assert "can see" in t.handle("r1c3=5") and "r1c1" in t.handle("r1c3=5")
    assert "given" in t.handle("r1c1=1")


def test_hint_names_the_technique_but_not_the_answer():
    t = tutor()
    out = t.handle("hint")
    step = t.game.hint().step
    (cell, digit), = step.placements
    name = f"r{cell // 9 + 1}c{cell % 9 + 1}"
    assert step.technique in out
    assert name not in out.split("\n\n")[0]             # text has no spoiler
    assert "{" in out                                   # a region is marked


def test_explain_states_the_move():
    t = tutor()
    move = t.game.hint().step.placements[0]
    out = t.handle("explain")
    assert f"r{move[0] // 9 + 1}c{move[0] % 9 + 1}={move[1]}" in out


def test_apply_then_undo():
    t = tutor()
    before = t.game.to_state()
    assert t.handle("apply").startswith("Applied Naked Single")
    assert t.handle("undo") == "Undone."
    assert t.game.to_state() == before
    assert t.handle("undo") == "Nothing to undo."


def test_mistake_flow_asks_before_revealing():
    t = tutor()
    t.handle("r1c3=1")                                  # legal but wrong
    assert "wrong" in t.handle("hint")
    assert "Type 'yes'" in t.handle("check")
    assert "r1c3" in t.handle("yes")
    assert t.handle("yes") == "Nothing to show."


def test_full_solve_by_apply_ends_solved():
    t = tutor()
    out = ""
    for _ in range(100):
        out = t.handle("apply")
        if "Solved" in out:
            break
    assert "Solved" in out and t.game.is_solved
    assert t.handle("hint") == "It's already solved."


def test_load_new_and_bad_input():
    t = tutor()
    assert "81 cells" in t.handle("load 123")
    assert "more than one solution" in t.handle("load " + "1" * 9 + "0" * 72) \
        or "repeats" in t.handle("load " + "1" * 9 + "0" * 72)
    hard = load_bank()["hard"][0]["puzzle"]
    assert "Level: hard" in t.handle("load " + hard)
    assert t.handle("new extreme").startswith("Levels")
    assert t.handle("new medium").startswith("New medium puzzle")
    assert "don't know" in t.handle("dance")
    assert t.handle("") == ""


def test_marks_shows_candidates():
    out = tutor().handle("marks")
    assert "+" in out and "4.." in out


def test_skill_setting():
    t = tutor()
    assert t.handle("skill experienced").endswith("experienced.")
    assert t.handle("skill wizard").startswith("Usage")
    assert t.handle("explain").splitlines()[1].startswith("Naked Single:")


def test_ai_words_are_labelled_when_the_guard_passes():
    def faithful(facts):
        (p,) = facts["result"]["place"]
        return f"{p['cell']} has one candidate left, so {p['cell']}={p['digit']}."
    model = FakeModel(faithful)
    out = tutor(llm=model).handle("explain")
    assert "(AI, fact-checked)" in out and model.calls == 1


def test_bad_ai_words_fall_back_to_the_template():
    model = FakeModel(lambda facts: "Put a 9 in r9c9, trust me.")
    out = tutor(llm=model).handle("explain")
    assert "fact-checked" not in out and "This is a Naked Single" in out
    assert model.calls == 2                             # one repair round


def test_main_runs_a_session(monkeypatch, capsys):
    lines = iter(["hint", "quit"])
    monkeypatch.setattr("builtins.input", lambda _: next(lines))
    monkeypatch.setattr(cli, "_client", lambda: None)
    cli.main(["--puzzle", WIKI])
    out = capsys.readouterr().out
    assert "Nodoku" in out and "Naked Single" in out


# ---- generation and drills ----------------------------------------------------

def test_practice_lists_and_loads_a_drill():
    t = tutor()
    listing = t.handle("practice")
    assert "X-Wing" in listing and "hard" in listing
    out = t.handle("practice x-wing")
    assert out.startswith("Practice: X-Wing. The next move is an X-Wing.")
    assert t.game.hint().step.technique == "X-Wing"
    assert t.handle("practice wing").startswith("Which one?")
    assert "Which one?" in t.handle("practice dragon")


def test_new_generates_or_falls_back(monkeypatch):
    t = tutor()
    assert t.handle("new easy").startswith("New easy puzzle, made just now")
    monkeypatch.setattr(cli, "generate", lambda *a, **k: None)   # out of time
    assert "from the bank" in t.handle("new hard")
