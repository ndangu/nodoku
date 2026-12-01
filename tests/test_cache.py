"""Explanation cache, guard revalidation, and warm-up tests.

- A second ask is a hit: no model call, no rate-limiter use. Only
  guard-approved model replies are stored, never templates.
- A cached reply the guard now rejects is dropped and asked again; LRU
  order; the file survives a restart and skips bad lines.
- warm_cache: a dry run counts without calling; a second warm-up costs
  nothing.
"""
import json

import pytest

from nodoku import explain
from nodoku.board import Board
from nodoku.cache import ExplanationCache
from nodoku.solver import apply_step, find_next_step
from scripts import warm_cache


WIKI = "530070000600195000098000060800060003400803001700020006060000280000419005000080079"


class Model:
    """Replies with the template (always faithful) and reports fake tokens."""

    model = "fake-model"

    def __init__(self, broken=False):
        self.calls, self.tokens, self.broken = 0, [0, 0], broken

    def complete(self, system, user, max_tokens=300):
        self.calls += 1
        self.tokens[0] += 100
        self.tokens[1] += 20
        facts = json.loads(user.split("\n\nYour previous reply")[0])
        if self.broken:
            return json.dumps({"technique": facts["technique"], "text": "r9c9=1."})
        return json.dumps({"technique": facts["technique"], "text": self.text})


def first_move():
    b = Board.from_string(WIKI)
    return b, find_next_step(b)


def model_for(board, step, level="beginner", mode="explain", **kw):
    m = Model(**kw)
    m.text = explain.template(explain.build_facts(board, step, level, mode))
    return m


def new_cache(path=None):
    return ExplanationCache("fake-model", explain.PROMPT_VERSION, path)


# ---- keys ---------------------------------------------------------------------------

def test_key_changes_with_model_prompt_version_and_facts():
    b, s = first_move()
    payload = explain.build_facts(b, s).payload()
    base = new_cache().key(payload)
    assert ExplanationCache("other", explain.PROMPT_VERSION).key(payload) != base
    assert ExplanationCache("fake-model", "v0").key(payload) != base
    hint = explain.build_facts(b, s, mode="hint").payload()
    assert new_cache().key(hint) != base
    assert new_cache().key(dict(payload)) == base    # same facts, same key


# ---- the cache inside explain() -------------------------------------------------------

def test_second_ask_is_a_cache_hit_with_no_model_call():
    b, s = first_move()
    m, c = model_for(b, s), new_cache()
    first = explain.explain(b, s, m, cache=c)
    again = explain.explain(b, s, m, cache=c)
    assert first.source == "ai" and again.source == "cache"
    assert again.text == first.text and m.calls == 1
    stats = c.stats()
    assert stats["hits"] == 1 and stats["tokens_saved"] == 120


def test_hit_does_not_touch_the_rate_limiter():
    b, s = first_move()
    m, c = model_for(b, s), new_cache()
    explain.explain(b, s, m, cache=c)
    asked = []
    e = explain.explain(b, s, m, cache=c, may_call=lambda: asked.append(1))
    assert e.source == "cache" and asked == []


def test_limiter_saying_no_gives_the_template():
    b, s = first_move()
    e = explain.explain(b, s, model_for(b, s), cache=new_cache(),
                        may_call=lambda: False)
    assert e.source == "template" and e.rate_limited and e.attempts == 0


def test_only_guard_approved_replies_are_stored():
    b, s = first_move()
    m, c = model_for(b, s, broken=True), new_cache()
    e = explain.explain(b, s, m, cache=c)
    assert e.source == "template" and len(c) == 0 and m.calls == 2


def test_a_cached_reply_the_guard_rejects_is_dropped_and_asked_again():
    b, s = first_move()
    m, c = model_for(b, s), new_cache()
    key = c.key(explain.build_facts(b, s).payload())
    c.put(key, "r9c9=1.", "ai")                      # an edited cache file
    e = explain.explain(b, s, m, cache=c)
    assert e.source == "ai" and m.calls == 1
    assert c.get(key)["text"] == e.text


def test_template_answers_are_not_cached():
    b, s = first_move()
    c = new_cache()
    assert explain.explain(b, s, None, cache=c).source == "template"
    assert len(c) == 0


# ---- storage ------------------------------------------------------------------------

def test_least_recently_used_entry_leaves_first():
    c = ExplanationCache("m", "v", max_entries=2)
    c.put("a", "A", "ai")
    c.put("b", "B", "ai")
    c.get("a")                                       # a is now the newest
    c.put("c", "C", "ai")
    assert c.get("b") is None and c.get("a") and c.get("c")


def test_file_survives_a_restart_and_bad_lines_are_skipped(tmp_path):
    path = tmp_path / "cache.jsonl"
    c = new_cache(path)
    c.put("k1", "first", "ai", tokens=50, ms=800)
    c.put("k1", "newer", "ai_repaired")
    with path.open("a") as f:
        f.write("not json\n{\"key\": 3}\n{\"text\": \"no key\"}\n")
    again = new_cache(path)
    assert len(again) == 1 and again.get("k1")["text"] == "newer"


def test_missing_file_starts_empty(tmp_path):
    assert len(new_cache(tmp_path / "none.jsonl")) == 0


# ---- warming the cache ahead of time ----------------------------------------------------

@pytest.fixture
def two_positions(monkeypatch):
    def positions():
        b = Board.from_string(WIKI)
        for _ in range(2):
            s = find_next_step(b)
            yield b, s
            apply_step(b, s)
    monkeypatch.setattr(warm_cache, "positions", positions)


class TemplateModel(Model):
    """Rebuilds the facts from the prompt, so every reply is faithful."""

    def complete(self, system, user, max_tokens=300):
        self.text = "Look at the highlighted cells."
        facts = json.loads(user.split("\n\nYour previous reply")[0])
        if facts["mode"] == "explain":
            place = facts["result"]["place"][0]
            self.text = f"{place['cell']}={place['digit']}."
        return super().complete(system, user, max_tokens)


def test_dry_run_counts_without_calling(two_positions):
    result = warm_cache.warm(new_cache(), None)
    assert result["requests"] == 8 and result["unique"] == 8
    assert result["model_requests"] == 0


def test_second_warm_up_costs_nothing(two_positions, tmp_path):
    path = tmp_path / "c.jsonl"
    m = TemplateModel()
    first = warm_cache.warm(new_cache(path), m)
    assert first["model_requests"] == 8 and first["sources"] == {"ai": 8}
    assert first["tokens"] == 8 * 120
    again = warm_cache.warm(new_cache(path), m)
    assert again["already_cached"] == 8 and again["model_requests"] == 0
    assert m.calls == 8
