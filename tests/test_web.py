"""REST contracts, error handling, security headers, and rate limits.

- Hint then explain agree with no server memory; a full game over HTTP
  reaches solved.
- Every error is JSON; security headers on every response; the page has
  no inline script and never uses innerHTML.
- Over the AI limit -> the template, not an error; a repeat question
  comes from the cache without touching the limiter.
- The page's JavaScript core (run under Node) matches the Python engine.
- Generation (and its bank fallback), the technique list and drills.
"""

import json
import shutil
import subprocess
from pathlib import Path

import pytest

from nodoku.app import TokenBucket, create_app
from nodoku.board import BOXES, COLS, PEERS, ROWS, Board
from nodoku.game import Game
from nodoku.puzzles import load_bank
from nodoku.solver import apply_step, find_next_step


WIKI = ("530070000600195000098000060800060003"
        "400803001700020006060000280000419005000080079")
STATIC = Path(__file__).parents[1] / "nodoku" / "static"


def state(game=None):
    return (game or Game(WIKI)).to_state()


@pytest.fixture
def client():
    return create_app().test_client()


class FakeModel:
    def __init__(self):
        self.calls = 0

    def complete(self, system, user, max_tokens=300):
        self.calls += 1
        facts = json.loads(user.split("\n\n")[0])
        place = facts["result"]["place"]
        text = (f"{place[0]['cell']}={place[0]['digit']}." if place and
                facts["mode"] == "explain" else
                f"Look for a {facts['technique']}.")
        return json.dumps({"technique": facts["technique"], "text": text})


# ---- happy paths ------------------------------------------------------------

def test_index_and_health(client):
    assert b"Nodoku" in client.get("/").data
    assert client.get("/api/health").get_json() == {"ok": True, "ai": False,
                                                    "cache": None}


@pytest.mark.parametrize("level", ["easy", "medium", "hard"])
def test_random_puzzle_by_level(client, level):
    body = client.get(f"/api/puzzles/random?level={level}").get_json()
    assert body["level"] == level and len(body["puzzle"]) == 81
    assert body["puzzle"] in {p["puzzle"] for p in load_bank()[level]}


def test_check_puzzle_rates_it(client):
    pretty = "\n".join(WIKI[r * 9:r * 9 + 9].replace("0", ".") for r in range(9))
    body = client.post("/api/puzzles/check", json={"puzzle": pretty}).get_json()
    assert body == {"puzzle": WIKI, "level": "easy",
                    "hardest_technique": body["hardest_technique"],
                    "clues": 30}


def test_hint_then_explain_agree_without_server_memory(client):
    a = client.post("/api/hint", json={"state": state(), "mode": "hint"}).get_json()
    b = client.post("/api/hint", json={"state": state(), "mode": "explain"}).get_json()
    assert a["status"] == b["status"] == "step"
    assert a["step"] == b["step"]
    assert a["source"] == "template" and a["rate_limited"] is False
    cell = a["step"]["result_cells"][0]
    assert f"r{cell // 9 + 1}c{cell % 9 + 1}" not in a["text"]     # no spoiler
    assert b["step"]["moves"][0] in b["text"]


def test_full_game_over_http_reaches_solved(client):
    g = Game(load_bank()["medium"][0]["puzzle"])
    for _ in range(120):
        body = client.post("/api/hint", json={"state": g.to_state()}).get_json()
        if body["status"] != "step":
            break
        step = g.hint().step
        assert step.to_dict()["placements"] == body["step"]["placements"]
        g.apply(step)
    assert body["status"] == "solved"
    assert client.post("/api/check", json={"state": g.to_state()}).get_json() \
        == {"wrong": [], "solved": True}


def test_mistakes_block_hints_and_check_finds_them(client):
    g = Game(WIKI)
    g.place(2, 1)
    body = client.post("/api/hint", json={"state": g.to_state()}).get_json()
    assert body == {"status": "mistakes", "count": 1}
    assert client.post("/api/check", json={"state": g.to_state()}).get_json() \
        == {"wrong": [2], "solved": False}


def test_check_flags_pencil_marks_that_leave_out_the_answer(client):
    g = Game(WIKI)
    state = g.to_state()
    empty = [c for c, v in enumerate(state["values"]) if v == "0"]
    keeps, drops = empty[0], empty[1]
    other = next(d for d in range(1, 10) if d != g.solution[drops])
    marks = {str(keeps): f"{g.solution[keeps]}", str(drops): str(other),
             "0": "1"}                       # r1c1 is a given -> skipped
    body = client.post("/api/check",
                       json={"state": state, "marks": marks}).get_json()
    assert body["marks_missing"] == [drops]
    # your marks ride along in the state; hints ignore them
    state["notes"] = {"mine": {str(drops): str(other)}, "erased": {}}
    hint = client.post("/api/hint", json={"state": state}).get_json()
    assert hint["status"] == "step"


@pytest.mark.parametrize("marks", [[1, 2], {"81": "1"}, {"x": "1"},
                                   {"3": "0"}, {"3": 5}, {"3": "1234567891"}])
def test_check_rejects_bad_marks(client, marks):
    resp = client.post("/api/check",
                       json={"state": Game(WIKI).to_state(), "marks": marks})
    assert resp.status_code == 400
    assert resp.get_json()["error"]["code"] == "bad_request"


# ---- errors: right status, JSON body ------------------------------------------

@pytest.mark.parametrize("payload,status,code", [
    (None, 400, "bad_request"),
    ({"state": "nope"}, 400, "bad_request"),
    ({"state": {"puzzle": WIKI}}, 400, "bad_request"),
    ({"state": {"puzzle": WIKI, "values": "x" * 81}}, 400, "bad_request"),
    ({"state": {"puzzle": WIKI, "values": WIKI, "eliminated": "1,2"}}, 400,
     "bad_request"),
    ({"state": state(), "mode": "solve-it-all"}, 400, "bad_request"),
    ({"state": state(), "skill": "wizard"}, 400, "bad_request"),
    ({"state": {"puzzle": WIKI, "values": "1" + WIKI[1:]}}, 422,
     "unprocessable"),
    ({"state": {"puzzle": WIKI, "values": WIKI, "eliminated": [[2, 4]]}},
     422, "unprocessable"),
    ({"state": {"puzzle": "0" * 81, "values": "0" * 81}}, 422,
     "unprocessable"),
])
def test_hint_errors(client, payload, status, code):
    resp = (client.post("/api/hint", data="not json",
                        content_type="application/json")
            if payload is None else client.post("/api/hint", json=payload))
    assert resp.status_code == status
    assert resp.get_json()["error"]["code"] == code
    assert resp.get_json()["error"]["message"]


def test_other_errors_are_json_too(client):
    assert client.get("/api/puzzles/random?level=x").status_code == 400
    assert client.post("/api/puzzles/check", json={"puzzle": "12"}).status_code == 422
    assert client.post("/api/puzzles/check", json={"puzzle": 5}).status_code == 400
    r = client.get("/api/nothing")
    assert r.status_code == 404 and r.get_json()["error"]["code"] == "not_found"
    r = client.get("/api/hint")
    assert r.status_code == 405
    r = client.post("/api/hint", data="x" * 20000, content_type="application/json")
    assert r.status_code == 413


# ---- security ---------------------------------------------------------------------

def test_security_headers(client):
    for path in ("/", "/api/health"):
        h = client.get(path).headers
        assert "script-src 'self'" in h["Content-Security-Policy"]
        assert "frame-ancestors 'none'" in h["Content-Security-Policy"]
        assert h["X-Content-Type-Options"] == "nosniff"
    assert client.get("/api/health").headers["Cache-Control"] == "no-store"


def test_page_has_no_inline_script_and_never_uses_innerhtml():
    html = (STATIC / "index.html").read_text()
    assert "<script>" not in html and "onclick" not in html
    for js in STATIC.glob("*.js"):
        assert "innerHTML" not in js.read_text(), js.name


# ---- AI path and rate limit ---------------------------------------------------------

def test_ai_wording_is_used_and_labelled():
    model = FakeModel()
    c = create_app(llm=model).test_client()
    body = c.post("/api/hint", json={"state": state(), "mode": "explain"}).get_json()
    assert body["source"] == "ai" and model.calls == 1
    assert c.get("/api/health").get_json()["ai"] is True


def test_over_the_limit_falls_back_to_template_not_an_error():
    now = [0.0]
    model = FakeModel()
    c = create_app(llm=model, limiter=TokenBucket(2, clock=lambda: now[0])).test_client()
    asks = [{"mode": "explain"}, {"mode": "hint"},          # three different
            {"mode": "explain", "skill": "experienced"}]   # requests: no cache hits
    bodies = [c.post("/api/hint", json={"state": state(), **a}).get_json()
              for a in asks]
    assert [b["source"] for b in bodies] == ["ai", "ai", "template"]
    assert bodies[2]["rate_limited"] is True and model.calls == 2
    now[0] += 30                                        # half a minute: 1 token back
    body = c.post("/api/hint", json={"state": state(), "skill": "experienced"}).get_json()
    assert body["source"] == "ai" and body["rate_limited"] is False


def test_repeat_question_comes_from_the_cache_and_skips_the_limiter():
    model = FakeModel()
    c = create_app(llm=model, limiter=TokenBucket(1, clock=lambda: 0.0)).test_client()
    ask = {"state": state(), "mode": "explain"}
    sources = [c.post("/api/hint", json=ask).get_json()["source"] for _ in range(3)]
    assert sources == ["ai", "cache", "cache"] and model.calls == 1
    stats = c.get("/api/health").get_json()["cache"]
    assert stats["entries"] == 1 and stats["hits"] == 2 and stats["misses"] == 1


def test_token_bucket_is_per_client():
    bucket = TokenBucket(1, clock=lambda: 0.0)
    assert bucket.allow("a") and not bucket.allow("a")
    assert bucket.allow("b")


# ---- the page's JavaScript agrees with the Python engine -------------------------------

def test_derived_candidates_match_the_incremental_engine():
    """Game rebuilds candidates from state; the solver updates them in place."""
    for level in ("medium", "hard"):
        for item in load_bank()[level][:5]:
            g, board = Game(item["puzzle"]), Board.from_string(item["puzzle"])
            while (step := find_next_step(board)) is not None:
                apply_step(board, step)
                g.apply(step)
                assert g.board.candidates == board.candidates


def _write_core_fixture():
    runs = []
    for level in ("easy", "medium", "hard"):
        for item in load_bank()[level][:3]:
            board, frames = Board.from_string(item["puzzle"]), []
            while (step := find_next_step(board)) is not None:
                apply_step(board, step)
                frames.append({"step": step.to_dict(),
                               "candidates": [sorted(c) for c in board.candidates]})
            runs.append({"puzzle": item["puzzle"], "frames": frames})
    fixture = {"rows": ROWS, "cols": COLS, "boxes": BOXES,
               "peers": [sorted(p) for p in PEERS], "runs": runs}
    (STATIC / "core_fixture.json").write_text(json.dumps(fixture))


@pytest.mark.skipif(shutil.which("node") is None, reason="Node not installed")
def test_javascript_core_matches_python():
    _write_core_fixture()
    try:
        out = subprocess.run(["node", "--test", str(STATIC / "test_core.mjs")],
                             capture_output=True, text=True, timeout=60)
    finally:
        (STATIC / "core_fixture.json").unlink(missing_ok=True)
    assert out.returncode == 0, out.stdout + out.stderr
    assert "# skipped 0" in out.stdout and "# fail 0" in out.stdout


def test_static_js_is_marked_as_es_modules():
    # core.js uses export -> without "type": "module", node before 22.7 reads it as commonjs
    marker = json.loads((STATIC / "package.json").read_text())
    assert marker["type"] == "module"


# ---- generation, techniques, drills ---------------------------------------------

def test_generate_returns_a_fresh_puzzle_at_the_level(client):
    body = client.get("/api/puzzles/generate?level=medium").get_json()
    assert body["source"] in ("generated", "bank") and body["level"] == "medium"
    from nodoku.puzzles import rate
    assert rate(body["puzzle"]).level == "medium"


def test_generate_falls_back_to_the_bank_when_busy():
    busy = TokenBucket(0, clock=lambda: 0.0)              # never allows
    c = create_app(gen_limiter=busy).test_client()
    body = c.get("/api/puzzles/generate?level=hard").get_json()
    assert body["source"] == "bank"
    assert body["puzzle"] in {p["puzzle"] for p in load_bank()["hard"]}
    assert c.get("/api/puzzles/generate?level=nope").status_code == 400


def test_techniques_lists_every_technique_with_level_and_drills(client):
    body = client.get("/api/techniques").get_json()
    from nodoku.puzzles import TECHNIQUE_ORDER
    assert [t["name"] for t in body["techniques"]] == TECHNIQUE_ORDER
    xw = next(t for t in body["techniques"] if t["name"] == "X-Wing")
    assert xw["level"] == "hard" and xw["drills"] > 0 and xw["definition"]


def test_drill_position_asks_for_its_technique(client):
    for name in ("Hidden Single", "Naked Pair", "X-Wing", "XY-Wing"):
        body = client.get(f"/api/drills?technique={name}").get_json()
        assert body["technique"] == name
        hint = client.post("/api/hint", json={"state": body["state"]}).get_json()
        assert hint["step"]["technique"] == name


def test_drill_errors(client):
    assert client.get("/api/drills?technique=Guessing").status_code == 400
    from nodoku.puzzles import load_drills
    rare = [t for t, d in load_drills()["drills"].items() if not d]
    if rare:                                              # none stored, none made
        busy = TokenBucket(0, clock=lambda: 0.0)
        c = create_app(gen_limiter=busy).test_client()
        r = c.get(f"/api/drills?technique={rare[0]}")
        assert r.status_code == 404
        assert r.get_json()["error"]["code"] == "no_drill"
        assert "rare" in r.get_json()["error"]["message"]
