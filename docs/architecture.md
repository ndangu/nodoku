# Architecture

Nodoku separates **deciding** the next move from **explaining** it. A
deterministic solver finds and proves the move; a language model only puts it
into words; a guard checks those words against the solver's facts before
anyone sees them.

## Layers

| Layer | Modules | Responsibility |
|---|---|---|
| Engine | `board.py`, `models.py`, `techniques.py`, `advanced.py`, `fish.py`, `patterns.py`, `chains.py`, `als.py`, `last_resort.py`, `solver.py` | The board and its candidates; 48 detectors (73 named techniques), each returning a `Step` it can prove; the solver loop |
| Puzzles | `puzzles.py`, `generator.py`, `data/` | Parsing, the uniqueness check, difficulty rating, generation, the stored bank and drills |
| Session | `game.py` | One game: digits entered, applied moves, mistakes, the next hint |
| Explanation | `explain.py`, `cache.py` | Facts for the model, the guard, the repair round, templates, the cache of approved wording |
| Interfaces | `app.py` + `static/`, `cli.py`, `wsgi.py` | The REST API and web page, the terminal version, the production entry point |

`Step` (in `models.py`) is the contract between the engine and everything
above it: the technique, its placements and eliminations, the cells that prove
it, and a one-sentence reason. Each layer depends only on the ones below it.

## Explaining a move

```
board -> solver (deterministic) -> verified Step: "Hidden Single, r3c5=4"
      -> facts: the Step, its pattern cells and their candidates, a definition
      -> cache, keyed by SHA-256(model, prompt version, facts)
           hit: guard re-checks it -> show it (no model call, no rate limit)
      -> LLM, shown only the facts -> {"technique", "text"}
      -> guard: technique, cells, houses, digits, claims, spoilers, length
           pass: cache it, show the model's words
           fail: one repair round, with the exact problems
           fail: a template written from the Step (always true)
```

## Design decisions

| Decision | Why |
|---|---|
| Human techniques only, easiest first | A tutor has to teach moves a person can find, and the easiest one is the right next lesson |
| The model never picks the move | The move is already proven; the model only words it, so it can't invent one |
| The guard checks every cell, house, digit and `r3c5=4` claim | A plausible but wrong explanation is the worst failure a tutor can have |
| Hint mode can't name the answer cell | A hint that gives the answer away isn't a hint |
| Two levels: beginner (up to 5 sentences) and experienced (up to 2, HoDoKu notation) | Explanations meet the player where they are |
| The model sees only the move's facts, never the board or the solution | Less to leak, fewer tokens, and nothing to "solve" on its own |
| No text a user typed reaches the model | Prompts are built from the solver's facts plus two allow-listed choices, so there's nothing to inject |
| The model's reply is untrusted input: exactly `{"technique", "text"}`, then the guard | It's parsed and checked like any user input |
| One repair round, then the template | A second try with the exact problems usually fixes a slip; the player shouldn't wait for a third |
| 12 s timeout, no automatic retries, extended thinking off | A slow model can't stall a hint; thinking would count against the short output limit |
| Cache only what passed the guard, and re-check every hit | A hit takes 0.22 ms, and an edited cache file or a stricter guard can't put unchecked text on screen |
| The prompt version is part of the cache key | Changing the prompt or definitions starts a fresh cache |
| Only real model calls count against the rate limit (20 a minute per client) | Repeating a question costs nothing, so it shouldn't use up the limit |
| A stateless REST API | The solver is deterministic, so the server never has to remember a game |
| Generation proves uniqueness with logic | Every solver step is a sound deduction, so "logic can finish it" means exactly one solution |
| Colors with one meaning each, never the only signal | Yellow is where to look, aqua the pattern, pink what changes; levels also show 1 to 4 pips |

## Performance and caching

- **Moves:** a hint request, solver included, takes about 0.5 ms (p50 by level
  over 7,028 requests replaying every bank puzzle, `scripts/bench_api.py`). The
  slowest level's p95 is 37 ms, when the chain searches run.
- **Cache hits:** 0.22 ms p50 (0.26 ms p95), including the guard's re-check.
- **Stored positions repeat:** every hint and explanation for every bank puzzle
  and drill is 29,692 requests but only 17,516 different explanations
  (`scripts/warm_cache.py --dry-run`). Warming the cache once means those
  requests never wait on the model.
- **Generation:** median 39 ms easy, 0.6 s medium, 0.7 s hard; the bank answers
  when the 2.5 s budget runs out.

## Correctness

- `scripts/check_soundness.py` runs every detector at every position of real
  solves and checks each move against the known solution: 1,510,322 moves on
  1,000 minimal puzzles, 0 wrong.
- `scripts/eval_explain.py guard` plants errors in correct explanations: 77,072
  of 77,072 broken texts caught, 0 of 9,660 correct ones rejected
  (`results/guard_eval.json`).
- [techniques.md](techniques.md) states each technique and why its
  eliminations are always valid.
