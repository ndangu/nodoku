# Nodoku

[![tests](https://github.com/ndangu/nodoku/actions/workflows/ci.yml/badge.svg)](https://github.com/ndangu/nodoku/actions/workflows/ci.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

Nodoku is a Sudoku tutor that shows the next logical move and explains why it
works.

Its deterministic solver implements techniques documented by
[HoDoKu](https://hodoku.sourceforge.net/en/techniques.php). A language model
explains solver-derived deductions, and a rule-based guard checks the
explanation against the available evidence before presentation. The same
engine serves the web interface and terminal client.

**Live demo:** https://nodoku-b4bo.onrender.com/
(free hosting; an idle instance may require a cold start)

![Nodoku's play view: the board, an explained locked pair, and progress](docs/images/play.png)

**Contents:** [Features](#features) · [Installation](#installation) ·
[Usage](#usage) · [How it works](#how-it-works) ·
[Project structure](#project-structure) · [Testing](#testing) ·
[Dependencies](#dependencies) · [Security](#security) ·
[Scalability](#scalability) · [Deployment](#deployment) ·
[Contributing](#contributing) · [Limitations](#limitations) · [License](#license)

## Features

- **Logical solving:** 48 detectors covering 73 named techniques, ordered by
  difficulty. The benchmark solved 100 of 100 hard puzzles with approximately
  25 clues; see [technique coverage](docs/techniques.md) for search limits and
  last-resort deductions.
- **Guided practice:** hints identify the technique and where to look;
  explanations identify the deduction and its result. Apply the move when ready.
  The practice library contains 395 drills across 55 techniques.
- **Puzzle management:** import a puzzle for uniqueness checking and difficulty
  rating, or generate puzzles at four levels. Generation uses a 2.5-second
  search budget checked between attempts, with a stored-bank fallback.
- **Board interaction:** automatic or manual pencil marks, digit validation,
  and identification of marks that omit the solution digit.
- **Interfaces:** responsive web client, system dark mode, and terminal client.

### Validation results

| Check | Recorded result |
|---|---|
| Detector soundness on 1,000 minimal puzzles | 0 incorrect moves among 1,510,322 detector results |
| Explanation guard, deliberately corrupted text | 77,072 of 77,072 rejected |
| Explanation guard, valid text | 0 false rejections among 9,660 explanations |
| Generation latency, easy through hard | Median below one second |

These are measured results for the documented workloads, not guarantees for
all possible puzzles or model outputs.

| Practice library | Mobile drill | Dark mode |
|---|---|---|
| ![Practice library](docs/images/practice-library.png) | ![X-Wing drill](docs/images/phone-practice.png) | ![Play view in dark mode](docs/images/dark-mode.png) |

## Installation

Requires Python 3.10 or later (CI uses 3.12). Node.js 20 or later is required
only for the JavaScript tests (CI uses 22).

```bash
git clone https://github.com/ndangu/nodoku.git
cd nodoku
python -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pip install -r requirements-dev.txt    # development dependencies
```

## Usage

```bash
python -m nodoku.app                         # web app at http://localhost:5000
python -m nodoku.app --host 0.0.0.0          # reachable from a phone on the same Wi-Fi
python -m nodoku.cli --level medium          # terminal version (type help)
python -m nodoku.solver "<81-char puzzle>"   # print the technique path for one puzzle
```

### Configuration

| Setting | Default | Purpose |
|---|---|---|
| `ANTHROPIC_API_KEY` | unset | Enables model-generated explanations; otherwise uses solver-derived templates |
| `NODOKU_MODEL` | `claude-haiku-5-5` | Explanation model |
| `--cache PATH` | `cache/explanations.jsonl` | Where guard-approved explanations are stored; `--cache ''` keeps them in memory |
| `--host`, `--port` | `127.0.0.1`, `5000` | Where the web app listens |

With an API key configured, `python -m scripts.warm_cache` precomputes
explanations for stored puzzles and drills. Use `--dry-run` to estimate the
workload without model calls.

## How it works

```text
board → deterministic solver → Step → explanation facts
                                    → cache / model → validation
                                                      → accepted explanation
                                                      → repair or template
```

1. The browser submits the current game state to a stateless Flask API.
2. The solver selects the first applicable deduction in difficulty order. A
   `Step` records the technique, supporting cells, placements or eliminations,
   and the reason for the deduction.
3. The explanation layer sends only the relevant facts to the model; it does
   not expose the complete board, solution, or arbitrary user text.
4. The guard checks the response schema, recognized references and claims,
   hint constraints, and completeness. A failed response receives one repair
   attempt before the solver-derived template is used. Accepted model text is
   cached and revalidated on retrieval.

See [architecture](docs/architecture.md) for layer responsibilities and
performance, [API reference](docs/api.md) for request and response contracts,
and [techniques](docs/techniques.md) for deduction rules and correctness checks.

## Project structure

```
nodoku/
├── nodoku/              application package
│   ├── data/            puzzle bank and technique drills (JSON)
│   ├── static/          web client: HTML, CSS, JavaScript, fonts
│   ├── app.py           Flask REST API and web server
│   ├── solver.py        solver loop over the technique detectors
│   ├── explain.py       model prompt, guard, repair round, templates
│   └── ...              board, detectors, generator, game session, CLI
├── scripts/             bank and drill builders, benchmarks, evaluations
├── tests/               pytest suite and fixtures
├── results/             saved evaluation results
├── docs/                architecture, API, techniques, images
├── render.yaml          Render deployment blueprint
├── requirements.txt     runtime dependencies
└── requirements-dev.txt test and lint tools
```

Run scripts as modules from the repository root: `python -m scripts.<name>`.

## Testing

```bash
python -m pytest -q      # includes the JavaScript core through Node
flake8                   # style and docstrings
```

The recorded passing run reports `305 passed`. Run the following extended
checks as needed:

| Command | What it checks | Expected result |
|---|---|---|
| `python -m scripts.check_soundness 1000 2026 2` | Every detector against the known answer (~1 h) | 0 wrong moves |
| `python -m scripts.eval_explain guard` | Guard catch rate and false rejects | 77,072 of 77,072 caught; 0 false rejects |
| `python -m scripts.benchmark` | Solve rate by detector set | 100 of 100 hard puzzles |
| `python -m scripts.e2e_check` | Drives the page in Chromium on desktop and phone sizes (needs Playwright) | `browser check passed` |

GitHub Actions runs flake8 and the test suite on every push and pull request.

## Dependencies

| Package | Version | Used for |
|---|---|---|
| [Flask](https://flask.palletsprojects.com/) | ≥ 3.1.3 | REST API and web server |
| [gunicorn](https://gunicorn.org/) | ≥ 23.0 | Production server (Linux hosts) |
| [anthropic](https://github.com/anthropics/anthropic-sdk-python) | ≥ 0.40 | Optional AI wording |

The web client is plain JavaScript with no build step or packages. Test and
lint tools are pinned in [requirements-dev.txt](requirements-dev.txt).

## Security

- The model's reply is untrusted input: it is parsed as exactly
  `{"technique", "text"}` and checked by the guard before anyone sees it.
- No arbitrary user text reaches the prompt, reducing prompt-injection exposure.
- Requests are validated (16 KB body limit, strict JSON shapes), AI calls are
  rate-limited per client (20 a minute), and the production entry point trusts one reverse-proxy hop. Deploy it behind
  that proxy, not directly on an untrusted network.
- The page runs under a strict Content Security Policy and builds the DOM with
  `textContent`, never HTML strings.
- The API key is read from the environment and never committed.

Report vulnerabilities privately through **Security → Report a vulnerability**
on GitHub. Do not include sensitive details in public issues.

## Scalability

- The API is stateless: every request carries the board, so more instances can
  run behind a load balancer.
- In the solver/API benchmark, hint latency was approximately 0.5 ms at p50
  and 37 ms at p95 on the slowest level, excluding live model latency.
  Puzzle generation uses a 2.5-second search budget and bank fallback.
- The local CLI/web configuration can persist explanations in JSON Lines.
  Production uses an in-memory cache and per-process rate limits. Multiple
  instances would need a shared cache and rate-limit store, such as Redis.
- Precomputing explanations reduces model calls for repeated stored positions.

## Deployment

The live demo runs on Render's free plan from `render.yaml`: Render installs
`requirements.txt` and starts `gunicorn "nodoku.wsgi:app"` (1 worker,
4 threads), with `/api/health` as the health check. To deploy a fork, choose
**New → Blueprint** in Render and select the repository.

With no `ANTHROPIC_API_KEY` on the host, explanations come from templates and
model calls are not required. To enable AI wording, add the key under the
service's **Environment** tab and set a monthly spend limit in the Anthropic
console first.

## Contributing

Use a branch for each change. Add a regression test for modified behavior,
including a counterexample when changing a detector or explanation guard.
Run `flake8` and `python -m pytest` before opening a pull request. Update the
relevant technique, API, or architecture documentation with the implementation.
Describe the change and verification in the pull request.

Follow the repository's [.flake8](.flake8) configuration (79-character line
limit, subject to configured exemptions) and Google-style docstrings.

## Limitations

- The public demo runs without an API key, so it shows template explanations.
  The real-model evaluation (`python -m scripts.eval_explain model`) is built
  but has not been run yet.
- The guard validates recognized factual claims and references, not arbitrary
  natural-language reasoning or pedagogical quality.
- A few rare HoDoKu variants are not implemented (Franken and Mutant fish of
  size 4+, almost locked sets over four cells); [docs/techniques.md](docs/techniques.md)
  explains why.
- The free hosting configuration is subject to idle-instance cold starts.

## Credits

- Technique names and difficulty tiers follow [HoDoKu](https://hodoku.sourceforge.net/en/techniques.php).
- [Nunito](https://fonts.google.com/specimen/Nunito) is self-hosted under the SIL Open Font License.
- Developed with AI-assisted pair programming (Claude). The scripts above reproduce the documented evaluation procedures.

## License

[MIT](LICENSE)
