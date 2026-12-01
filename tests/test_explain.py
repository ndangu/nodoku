"""Faithfulness validation, corrective retry, and fallback tests.

- Offline: scripted fake models play faithful and sloppy writers.
- Templates on real solver steps pass the guard; injected mistakes fail;
  a model that's down falls back without hanging.
- No glossary definition names another technique, or a faithful template
  would fail the guard's "no other technique" rule.
"""
import json
from types import SimpleNamespace

import pytest

from nodoku import explain
from nodoku.board import Board
from nodoku.models import TIER_BASIC, TIER_INTERMEDIATE, Step
from nodoku.solver import find_next_step
from scripts import eval_explain


WIKI = "530070000600195000098000060800060003400803001700020006060000280000419005000080079"


def wiki_step():
    b = Board.from_string(WIKI)
    return b, find_next_step(b)


def facts(level="beginner", mode="explain"):
    b, s = wiki_step()
    return explain.build_facts(b, s, level, mode), s


class Scripted:
    def __init__(self, *replies, fail=False):
        self.replies, self.fail, self.calls = list(replies), fail, 0

    def complete(self, system, user, max_tokens=300):
        self.calls += 1
        if self.fail:
            raise explain.LLMUnavailableError("timeout")
        r = self.replies.pop(0)
        return r if isinstance(r, str) else json.dumps(r)


def test_faithful_text_passes():
    f, s = facts()
    c, d = s.placements[0]
    text = f"r{c // 9 + 1}c{c % 9 + 1} has only one candidate left, so r{c // 9 + 1}c{c % 9 + 1}={d}."
    assert explain.check({"technique": s.technique, "text": text}, f) == []


@pytest.mark.parametrize("text,needle", [
    ("r5c5=4.", "did not place"),                      # wrong digit
    ("r9c9=5 and r5c5=5.", "outside the move"),        # extra cell
    ("Look at row 1. r5c5=5.", "houses outside"),
    ("It is also an X-Wing. r5c5=5.", "different technique"),
    ("Keep 9 in mind. r5c5=5.", "digits that aren't candidates"),
])
def test_guard_catches(text, needle):
    f, s = facts()
    assert any(needle in p for p in explain.check({"technique": s.technique, "text": text}, f))


def test_wrong_technique_field_and_shape():
    f, s = facts()
    assert explain.check({"technique": "Hidden Single", "text": "r5c5=5."}, f)
    assert explain.check({"text": "r5c5=5."}, f)
    assert explain.check({"technique": s.technique, "text": "  "}, f) == ["text is empty"]


def test_hint_must_not_spoil_and_explain_must_state_result():
    f, s = facts(mode="hint")
    assert any("gives away" in p for p in explain.check({"technique": s.technique, "text": "Look at r5c5."}, f))
    assert explain.check({"technique": s.technique, "text": "Look for a cell with one candidate in box 5."}, f) == []
    f, s = facts(mode="explain")
    assert any("must state the result" in p
               for p in explain.check({"technique": s.technique, "text": "A cell has one candidate."}, f))


def test_length_by_level():
    f, s = facts(level="experienced")
    long = "r5c5=5. " * 3
    assert any("too long" in p for p in explain.check({"technique": s.technique, "text": long}, f))


def test_disjunction_is_not_a_claim():
    b = Board.from_string(WIKI)
    s = Step("Skyscraper", "advanced", "6 has strong links r1c7=r1c4 and r8c4=r8c8, joined because r1c4 "
             "sees r8c4. One of r1c7 / r8c8 must be 6, so 6 leaves cells seeing both.",
             eliminations=[(60, 6)], highlight_cells=[6, 3, 75, 79])
    b.candidates[60] = {6, 2}
    for c in (6, 3, 75, 79):
        b.candidates[c] = {6, 1}
    f = explain.build_facts(b, s, "beginner", "explain")
    text = "One of r1c7 / r8c8 must be 6, so r7c7 can't be 6."
    assert explain.check({"technique": s.technique, "text": text}, f) == []


def test_digits_inside_technique_names_are_ignored():
    b = Board.from_string(WIKI)
    s = Step("2-String Kite", "advanced", "7 has strong links r8c2=r1c2 and r2c3=r2c6.",
             eliminations=[(77, 7)], highlight_cells=[73, 1, 11, 14])
    for c in (73, 1, 11, 14, 77):
        b.candidates[c] = {7, 4}
    f = explain.build_facts(b, s, "experienced", "explain")
    assert explain.check({"technique": s.technique, "text": "2-String Kite: r9c6<>7."}, f) == []


def test_ai_text_used_when_faithful():
    b, s = wiki_step()
    f = explain.build_facts(b, s)
    good = {"technique": s.technique, "text": explain.template(f)}
    e = explain.explain(b, s, Scripted(good))
    assert e.source == "ai" and e.attempts == 1


def test_one_repair_round_then_template():
    b, s = wiki_step()
    f = explain.build_facts(b, s)
    bad = {"technique": s.technique, "text": "r9c9=1."}
    good = {"technique": s.technique, "text": explain.template(f)}
    e = explain.explain(b, s, Scripted(bad, good))
    assert e.source == "ai_repaired" and e.first_try_problems
    llm = Scripted(bad, "not json")
    e = explain.explain(b, s, llm)
    assert e.source == "template" and llm.calls == 2 and e.text == explain.template(f)


def test_model_down_falls_back_without_hanging():
    b, s = wiki_step()
    e = explain.explain(b, s, Scripted(fail=True), "experienced", "hint")
    assert e.source == "template"


def test_bad_level_rejected():
    b, s = wiki_step()
    with pytest.raises(ValueError):
        explain.build_facts(b, s, "expert", "explain")


def test_payload_contains_only_the_move():
    f, s = facts()
    p = f.payload()
    assert p["technique"] == s.technique and p["result"]["place"]
    assert set(p) == {"level", "mode", "technique", "tier", "definition", "house", "pattern_cells",
                      "result", "solver_reason"}


def test_templates_and_mutations_on_real_steps():
    """Small version of `eval_explain.py guard`: 0 false rejects, every mutation caught."""
    res = eval_explain.guard_eval(3)
    assert res["false_rejects"] == 0 and res["catch_rate"] == 1.0 and res["broken_texts"] > 1000


def test_glossary_covers_every_solver_technique():
    from nodoku import techniques
    names = set()
    b = Board.from_string(WIKI)
    for t in techniques.TECHNIQUES:
        s = t(b)
        if s:
            names.add(s.technique)
    for n in names | {"Naked Single", "Locked Candidates (Pointing)", "Simple Coloring (Color Trap)"}:
        assert explain._base_name(n) in explain.GLOSSARY
    assert TIER_BASIC and TIER_INTERMEDIATE


def test_no_definition_names_another_technique():
    """A template that quoted another technique's name would fail the guard."""
    for name, words in explain.GLOSSARY.items():
        for other in explain.GLOSSARY:
            if other != name and other.lower() not in name.lower():
                assert other.lower() not in words.lower(), (name, other)


def test_client_without_a_key_is_refused_up_front(monkeypatch):
    # newer SDKs build a keyless client and fail on every call instead
    pytest.importorskip("anthropic")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    with pytest.raises(explain.LLMUnavailableError, match="API key"):
        explain.ClaudeClient()


class _FakeMessages:
    """Records the keyword arguments of messages.create."""

    def __init__(self):
        self.sent = {}

    def create(self, **kwargs):
        self.sent = kwargs
        return SimpleNamespace(
            content=[SimpleNamespace(type="text", text='{"ok": 1}')],
            usage=SimpleNamespace(input_tokens=3, output_tokens=2),
        )


def test_request_turns_thinking_off_and_sends_no_sampling_settings():
    # thinking counts against max_tokens; current models reject temperature
    client = explain.ClaudeClient.__new__(explain.ClaudeClient)
    fake = _FakeMessages()
    client._client = SimpleNamespace(messages=fake)
    client.model, client.tokens = "m", [0, 0]
    assert client.complete("s", "u") == '{"ok": 1}'
    sent = fake.sent
    assert sent["thinking"] == {"type": "disabled"}
    assert not {"temperature", "top_p", "top_k"} & set(sent)
