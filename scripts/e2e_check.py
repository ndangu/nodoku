"""Chromium dashboard regression checks at desktop and phone sizes.

- Starts the app on a free port; phone (390 px, light) and desktop
  (1280 px, dark) runs.
- Play: the enter-a-puzzle checks, a rule-breaking digit, hint ->
  explain -> apply -> undo, a wrong digit, a medium elimination.
- Pencil marks: your own (notes mode, undo, a mark set that leaves out
  the answer gets outlined), the computer's (erase one, bring it back).
- Practice: library rows (definitions on phones too), level filter and
  search, an X-Wing drill (meaning + instruction, notes on only selects,
  wrong pick, then right), apply -> activity and "seen" list, undoable
  restart, first-try result in the library.
- Lowercase signature: rendered text (innerText) is all lowercase,
  typed input keeps its case.
- Board lines: measured widths (thin 1 px, box 2 px, none on the outer
  edge) in both directions -> a CSS rule cannot silently drop them.
- Fails on any console or page error, or sideways scrolling on a phone.
- Not part of pytest (needs Playwright and a browser).

Run:
    python -m scripts.e2e_check [out_dir]
"""

from __future__ import annotations

import socket
import sys
import threading
from pathlib import Path

from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

from nodoku.app import create_app
from nodoku.puzzles import TECHNIQUE_LEVEL, TECHNIQUE_ORDER


EXPERT = sum(level == "expert" for level in TECHNIQUE_LEVEL.values())


WIKI = ("530070000600195000098000060800060003"
        "400803001700020006060000280000419005000080079")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main(out: Path) -> None:
    """Run the walkthrough and write screenshots to `out`."""
    out.mkdir(parents=True, exist_ok=True)
    port = _free_port()
    server = make_server("127.0.0.1", port, create_app())
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    errors: list[str] = []
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            for name, viewport, scheme in (
                    ("phone", {"width": 390, "height": 844}, "light"),
                    ("desktop", {"width": 1280, "height": 860}, "dark")):
                page = browser.new_page(viewport=viewport, color_scheme=scheme)
                page.on("console", lambda m: m.type == "error"
                        and errors.append(m.text))
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.goto(base)
                expect(page.locator("#puzzleLabel")).to_contain_text("puzzle")
                shown = page.locator(".app").inner_text()
                assert shown == shown.lower(), "screen text isn't lowercase"

                # load a known puzzle through the dialog
                page.click("#enterBtn")
                page.fill("#enterText", "Typed")         # input keeps its case
                assert page.evaluate(
                    "getComputedStyle(document.getElementById('enterText'))"
                    ".textTransform") == "none"
                page.fill("#enterText", WIKI.replace("0", "."))
                page.click("#enterSubmit")                     # step 2: check
                expect(page.locator("#enterSubmit")).to_have_text(
                    "Start solving")
                assert page.locator("#enterChecks .pill.ok").count() == 5
                page.screenshot(path=out / f"{name}_enter.png")
                page.click("#enterSubmit")                     # step 3: start
                expect(page.locator("#status")).to_contain_text("easy")

                # board lines, as drawn: thin inside a box, thick between
                # boxes, none on the outer edge (the frame draws that)
                widths = page.evaluate("""() => [...document.querySelectorAll(
                    '.cell')].map((c) => {
                        const s = getComputedStyle(c);
                        return [s.borderRightWidth, s.borderBottomWidth];
                    })""")
                for cell, want in ((0, "1px"), (18, "2px"), (45, "2px"),
                                   (72, "0px")):
                    assert widths[cell][1] == want, (cell, widths[cell])
                for cell, want in ((0, "1px"), (2, "2px"), (5, "2px"),
                                   (8, "0px")):
                    assert widths[cell][0] == want, (cell, widths[cell])

                # a digit that breaks a rule is refused with the reason
                page.locator(".cell").nth(2).click()            # r1c3
                page.click(".pad button[data-digit='5']")
                expect(page.locator("#status")).to_contain_text("already in")

                # hint, then explain: highlights appear
                page.click("#hintBtn")
                expect(page.locator(".tutor-box .technique")).to_be_visible()
                assert page.locator(".cell.look").count() == 9
                page.screenshot(path=out / f"{name}_hint.png", full_page=True)
                page.click("#explainBtn")
                expect(page.locator(".tutor-box .moves")).to_be_visible()
                assert page.locator(".cell.result").count() >= 1

                # apply, then undo
                page.click("#applyBtn")
                expect(page.locator("#status")).to_contain_text("Applied")
                page.click("#undoBtn")
                expect(page.locator("#status")).to_contain_text("Undone")

                # an old save with auto-checking on cannot turn it back on
                page.evaluate("""() => {
                    const key = 'nodoku.v2';
                    const saved = JSON.parse(localStorage.getItem(key));
                    saved.settings.showWrong = true;
                    localStorage.setItem(key, JSON.stringify(saved));
                }""")
                page.reload()
                expect(page.locator("#puzzleLabel")).to_contain_text("puzzle")

                # a wrong but legal digit stays quiet until asked; hints wait
                page.locator(".cell").nth(2).click()
                page.click(".pad button[data-digit='1']")
                expect(page.locator("#status")).to_contain_text("r1c3 = 1")
                expect(page.locator(".digit.wrong")).to_have_count(0)
                page.click("#checkBtn")
                expect(page.locator(".digit.wrong")).to_have_count(1)
                expect(page.locator("#status")).to_contain_text(
                    "1 wrong digit")
                page.click("#hintBtn")
                expect(page.locator(".tutor-box")).to_contain_text(
                    "match the answer")
                page.keyboard.press("u")
                expect(page.locator(".digit.wrong")).to_have_count(0)

                # your own pencil marks: notes mode, undo, and the check
                # (the wiki puzzle's answer: r1c3 is 4, r1c4 is 6)
                page.click("#marksBtn")                        # off: yours
                expect(page.locator("#marksBtn")).to_contain_text("Off")
                page.locator(".cell").nth(2).click()           # r1c3
                page.keyboard.press("n")                       # notes on
                expect(page.locator("#notesBtn")).to_have_attribute(
                    "aria-pressed", "true")
                page.click(".pad button[data-digit='4']")
                page.click(".pad button[data-digit='6']")
                expect(page.locator("#status")).to_contain_text(
                    "Marked 6 in r1c3")
                assert page.evaluate("window.nodoku.state.values[2]") == "0"
                assert page.evaluate(
                    "window.nodoku.state.notes.mine[2]") == "46"
                page.click(".pad button[data-digit='6']")      # again: out
                assert page.evaluate(
                    "window.nodoku.state.notes.mine[2]") == "4"
                page.click("#undoBtn")                         # undo: back in
                assert page.evaluate(
                    "window.nodoku.state.notes.mine[2]") == "46"
                page.locator(".cell").nth(3).click()           # r1c4
                page.click(".pad button[data-digit='1']")      # not its answer
                page.click("#checkBtn")
                expect(page.locator(".cell.marks-wrong")).to_have_count(1)
                expect(page.locator("#status")).to_contain_text(
                    "marks leave out the answer")
                page.screenshot(path=out / f"{name}_marks.png",
                                full_page=True)

                # the computer's marks: erase one, see it flagged, bring back
                page.keyboard.press("n")                       # notes off
                page.click("#marksBtn")                        # on: computer's
                expect(page.locator("#marksBtn")).to_contain_text("On")
                page.locator(".cell").nth(2).click()
                page.keyboard.press("n")
                page.click(".pad button[data-digit='5']")      # 5 is in row 1
                expect(page.locator("#status")).to_contain_text(
                    "can't go in r1c3")
                page.click(".pad button[data-digit='4']")      # erase the 4
                assert "4" not in page.locator(".cell").nth(2).inner_text()
                page.click("#checkBtn")
                expect(page.locator(".cell.marks-wrong")).to_have_count(1)
                page.click(".pad button[data-digit='0']")      # all back
                assert "4" in page.locator(".cell").nth(2).inner_text()
                expect(page.locator(".cell.marks-wrong")).to_have_count(0)
                page.keyboard.press("n")                       # notes off

                # a medium puzzle with an elimination, shown with work
                page.select_option("#levelSelect", "medium")
                page.click("#newBtn")
                expect(page.locator("#puzzleLabel")).to_contain_text(
                    "Medium", timeout=15000)
                for _ in range(60):
                    page.click("#explainBtn")
                    expect(page.locator(".tutor-box .moves")).to_be_visible()
                    if "<>" in page.locator(".tutor-box .moves").inner_text():
                        break
                    page.click("#applyBtn")
                assert page.locator(".marks .struck").count() >= 1
                page.screenshot(path=out / f"{name}_elimination.png",
                                full_page=True)

                # a generated puzzle, then a technique drill
                page.select_option("#levelSelect", "hard")
                page.click("#newBtn")
                expect(page.locator("#puzzleLabel")).to_contain_text(
                    "Hard", timeout=15000)
                page.click(".nav-item[data-view='practice']")
                if viewport["width"] <= 720:        # definitions on phones too
                    expect(page.locator("#libraryRows .def-sm").first
                           ).to_be_visible()
                rows = page.locator("#libraryRows tr")
                expect(rows).to_have_count(len(TECHNIQUE_ORDER))
                page.click("#levelFilters button[data-level='expert']")
                expect(rows).to_have_count(EXPERT)
                page.click("#levelFilters button[data-level='']")
                page.fill("#librarySearch", "wing")
                assert page.locator("#libraryRows tr").count() >= 6
                page.fill("#librarySearch", "")
                page.click("button[aria-label='Practice X-Wing']")
                expect(page.locator("#puzzleLabel")).to_have_text(
                    "Practice: X-Wing")
                expect(page.locator(".tutor-box")).to_contain_text(
                    "The next move is an X-Wing")
                # the meaning first, then what to tap
                expect(page.locator(".tutor-box .definition")
                       ).to_contain_text("X-Wing:")
                expect(page.locator(".tutor-box")).to_contain_text(
                    "crosses out a pencil mark")
                expect(page.locator(".tutor-box")).to_contain_text(
                    "then press check my answer")
                step = page.evaluate(
                    "fetch('/api/hint', {method: 'POST', headers: "
                    "{'Content-Type': 'application/json'}, body: "
                    "JSON.stringify({state: window.nodoku.state})})"
                    ".then(r => r.json())")["step"]
                wrong_cell = next(c for c in range(81)
                                  if c not in step["result_cells"]
                                  and page.evaluate(
                                      f"window.nodoku.state.values[{c}]")
                                  == "0")
                # with notes on, tapping a cell only selects it
                page.keyboard.press("n")
                expect(page.locator(".tutor-box")).to_contain_text(
                    "Notes are on")
                page.locator(".cell").nth(wrong_cell).click()
                expect(page.locator(".cell.picked")).to_have_count(0)
                page.keyboard.press("n")
                page.locator(".cell").nth(wrong_cell).click()
                page.get_by_role("button", name="Check my answer").click()
                expect(page.locator(".tutor-box")).to_contain_text("Not yet")
                page.locator(".cell").nth(wrong_cell).click()  # unpick it
                for cell in step["result_cells"]:
                    page.locator(".cell").nth(cell).click()
                digits = {e["digit"] for e in step["eliminations"]}
                if len(digits) == 1:
                    page.click(f".pad button[data-digit='{digits.pop()}']")
                assert page.locator(".cell.picked").count() == len(
                    step["result_cells"])
                page.screenshot(path=out / f"{name}_practice.png",
                                full_page=True)
                page.get_by_role("button", name="Check my answer").click()
                expect(page.locator(".tutor-box")).to_contain_text(
                    "Yes, that's the X-Wing")
                page.click("text=Apply it")
                expect(page.locator("#status")).to_contain_text(
                    "Applied X-Wing")
                expect(page.locator("#activity")).to_contain_text(
                    "Applied X-Wing")
                expect(page.locator("#seenList")).to_contain_text("X-Wing")
                page.screenshot(path=out / f"{name}_dashboard.png",
                                full_page=True)

                # restart is undoable
                before = page.evaluate("window.nodoku.state.values")
                page.click("#restartBtn")
                expect(page.locator("#status")).to_contain_text(
                    "Back to the start")
                page.click("#undoBtn")
                assert page.evaluate("window.nodoku.state.values") == before

                # the library remembers the try (wrong first, so 0 of 1)
                page.click(".nav-item[data-view='practice']")
                expect(page.locator("#libraryRows")).to_contain_text("0 of 1")
                page.screenshot(path=out / f"{name}_library.png",
                                full_page=True)
                width = page.evaluate("document.documentElement.scrollWidth")
                assert width <= viewport["width"], ("library", width)
                page.click(".nav-item[data-view='guide']")
                expect(page.locator("#view-guide")).to_be_visible()
                page.click(".nav-item[data-view='play']")

                # no sideways scrolling on a phone
                width = page.evaluate("document.documentElement.scrollWidth")
                assert width <= viewport["width"], width
                page.close()
            browser.close()
    finally:
        server.shutdown()
    assert not errors, errors
    print(f"browser check passed; screenshots in {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1] if len(sys.argv) > 1 else "screenshots"))
