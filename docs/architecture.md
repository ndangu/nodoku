# Architecture

Nodoku separates logical deduction, explanation generation and explanation
validation. The deterministic solver is the source of truth for every move;
the model receives a bounded representation of the deduction, and the guard
checks its output before presentation.

[README](../README.md) · [API reference](api.md) · [Solving techniques](techniques.md)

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
it, and a one-sentence reason. The interfaces and explanation layer consume this contract rather than
reimplementing deduction logic.

## Explaining a move

```
board -> solver (deterministic) -> verified Step: "Hidden Single, r3c5=4"
      -> facts: the Step, its pattern cells and their candidates, a definition
      -> cache, keyed by SHA-256(model, prompt version, facts)
           hit: guard re-checks it -> show it (no model call, no rate limit)
      -> LLM, shown only the facts -> {"technique", "text"}
      -> guard: technique, cells, houses, digits, claims, spoilers, length
           pass: cache and return the validated explanation
           fail: one repair round, with the exact problems
           fail: a solver-derived template
```

## Design decisions

| Decision | Why |
|---|---|
| Human techniques only, easiest first | Teach the simplest applicable deduction a player can find, rather than reveal a solution obtained by search |
| The model never picks the move | Keep placements and eliminations independent of model output |
| The guard checks recognized cell, house, digit and placement/elimination claims | Reject factual discrepancies before displaying an explanation |
| Hint mode cannot name the answer cell | Preserve the opportunity to solve the deduction independently |
| Two levels: beginner (up to 5 sentences) and experienced (up to 2, HoDoKu notation) | Adjust detail and notation to the selected skill level |
| The model sees only the move's facts, never the board or the solution | Minimize context, token use and exposure of unrelated puzzle information |
| No text a user typed reaches the model | Construct prompts from solver facts and allow-listed mode and skill values |
| The model's reply is untrusted input: exactly `{"technique", "text"}`, then the guard | Apply schema and semantic checks before presentation |
| One repair round, then the template | Provide validator feedback while bounding the number of model calls |
| 12 s timeout, no automatic retries, extended thinking off | Bound model-call latency and reserve the output budget for explanation text |
| Cache accepted explanations and revalidate every hit | Revalidate persisted text under the current guard; median hit latency was 0.22 ms |
| The prompt version is part of the cache key | Changing the prompt or definitions starts a fresh cache |
| Only real model calls count against the rate limit (20 a minute per client) | Cached explanations require no model request |
| Stateless game-state handling | Keep the client independent of a particular server instance; requests carry the state needed to compute the next move |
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
  requests can reuse cached explanations.
- **Generation:** median 39 ms easy, 0.6 s medium, 0.7 s hard; fall back to the stored bank when the 2.5 s generation search budget expires.

## Correctness and evaluation limits

- `scripts/check_soundness.py` runs every detector at every position of real
  solves and checks each move against the known solution: 1,510,322 moves on
  1,000 minimal puzzles, 0 wrong.
- `scripts/eval_explain.py guard` plants errors in correct explanations: 77,072
  of 77,072 broken texts caught, 0 of 9,660 correct ones rejected
  (`results/guard_eval.json`).
- [techniques.md](techniques.md) documents technique premises and deduction rationale.

The guard is a rule-based validator, not a general semantic verifier. The
reported corruption tests establish performance on their generated fixtures;
real-model faithfulness and pedagogical quality remain unevaluated.
