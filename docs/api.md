# API reference

The Flask API accepts JSON and reconstructs game state from each request.
Deduction selection is deterministic for a given state; explanation wording,
random puzzle selection and generated puzzles may vary. No server-side game
session is required.

Base URL: `http://localhost:5000` locally, or the deployed host.

## Conventions

Examples containing `...` abbreviate puzzle strings or response fields; use
complete values in actual requests.

- **Cells** are numbered 0-80, row by row (`cell = row * 9 + column`). In text
  they are written `r1c1` to `r9c9`.
- **A puzzle** is an 81-character string, one character per cell: `1`-`9` for a
  given digit, `0` or `.` for an empty cell.
- **State** is what the page sends back each time:

  ```json
  {
    "puzzle": "530070000600195000...",
    "values": "534070000600195000...",
    "eliminated": [[9, 1], [11, 6]]
  }
  ```

  `values` adds your digits to the puzzle; `eliminated` lists `[cell, digit]`
  candidates already removed by applied moves. Other keys (such as the page's
  pencil marks) are ignored.
- **Levels:** `easy`, `medium`, `hard`, `expert`.
- **Errors** are always `{"error": {"code": "...", "message": "..."}}`:

  | Status | Code | When |
  |---|---|---|
  | 400 | `bad_request` | Not JSON, or a field is missing, malformed or not an allowed value |
  | 404 | `not_found`, `no_drill` | Wrong route, or no drill could be found for a known technique |
  | 405 | `method_not_allowed` | Wrong HTTP verb |
  | 413 | `request_entity_too_large` | Request body over 16 KB |
  | 422 | `unprocessable` | Puzzle or state fails domain validation (for example, no unique solution) |

## Endpoints

### `GET /api/health`

```json
{"ok": true, "ai": false, "cache": null}
```

`ai` indicates that the app has a configured model client. `cache` contains
cache statistics when a cache is configured, otherwise `null`.

### `GET /api/puzzles/random?level=easy`

Return a rated puzzle from the stored bank.

```json
{"id": "e004", "level": "easy", "clues": 36, "puzzle": "905480310001050760..."}
```

### `GET /api/puzzles/generate?level=medium`

Generate a puzzle on request, with a 2.5 s search budget (6 requests a minute per
client). If generation exceeds either limit, return a stored puzzle with
`"source": "bank"`. The `ms` field appears only for generated puzzles.

```json
{"id": "", "level": "medium", "clues": 26, "ms": 124, "source": "generated",
 "hardest_technique": "Locked Candidates (Pointing)", "puzzle": "006003008050020000..."}
```

### `POST /api/puzzles/check`

Validate puzzle uniqueness and return the difficulty rating.

Request: `{"puzzle": "530070000600195000..."}`

```json
{"puzzle": "530070000600195000...", "clues": 30, "level": "easy",
 "hardest_technique": "Naked Single"}
```

### `GET /api/techniques`

Return technique names, levels, definitions and practice-position counts.

```json
{"puzzles_scanned": 3000, "techniques": [
  {"name": "Full House", "level": "easy", "drills": 8, "appears_in": 3000,
   "definition": "a house with one empty cell gets its missing digit"}]}
```

### `GET /api/drills?technique=X-Wing`

Return a practice position for the requested technique. Use the stored bank
when available; otherwise attempt bounded generation. If no position is
found, return `404 no_drill`.

```json
{"technique": "X-Wing", "level": "hard", "source": "bank",
 "state": {"puzzle": "1830207940...", "values": "1830207940...", "eliminated": [[9, 1]]}}
```

### `POST /api/hint`

Compute the next deduction from the submitted state and return a hint or
full explanation.

Request:

| Field | Values | Default |
|---|---|---|
| `state` | the game state (required) | |
| `mode` | `hint` (technique and where to look) or `explain` (full reasoning) | `hint` |
| `skill` | `beginner` or `experienced` | `beginner` |

```json
{"status": "step", "source": "template", "rate_limited": false,
 "text": "This is a Naked Single: a cell with one candidate left takes that digit. r5c5 has only one candidate left: 5. Result: r5c5=5.",
 "step": {"technique": "Naked Single", "level": "easy", "kind": "placement",
          "placements": [{"cell": 40, "digit": 5}], "eliminations": [],
          "moves": ["r5c5=5"], "highlight_cells": [40], "result_cells": [40],
          "look": [30, 31, 32, 39, 40, 41, 48, 49, 50], "reason": "..."}}
```

- `status`: `step`, `solved`, `stuck` (no known technique applies) or
  `mistakes` (one of your digits is wrong; `count` says how many, and
  `/api/check` says where).
- `source`: `ai` (the model's wording passed the guard), `ai_repaired` (it
  passed after one repair round), `cache` (a stored, re-checked reply) or
  `template`. Without an API key, or when a model reply fails the guard twice,
  the template answers.
- `rate_limited`: true when the per-client model limit (20 a minute) was
  reached and the template answered instead. Cache hits do not count.

### `POST /api/check`

Identify incorrect entered digits and, optionally, pencil marks that omit
the solution digit.

Request: `{"state": {...}, "marks": {"2": "12"}}` (`marks` is optional: cell ->
the marks shown there)

```json
{"wrong": [], "solved": false, "marks_missing": [2]}
```

## Security

- Strict Content Security Policy (own files only, no inline script),
  `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, and
  `Cache-Control: no-store` on `/api/`.
- 16 KB request cap; every field is validated before use.
- No text a user types reaches the model: prompts are built from the solver's
  facts plus the allow-listed `mode` and `skill`.
- The production WSGI entry point assumes one trusted reverse-proxy hop.
  Deploy behind that proxy; do not expose the proxy-trusting entry point
  directly to untrusted clients.
