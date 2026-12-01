# Nodoku

[![tests](https://github.com/ndangu/nodoku/actions/workflows/ci.yml/badge.svg)](https://github.com/ndangu/nodoku/actions/workflows/ci.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

A Sudoku tutor that finds your next logical move and teaches the technique
behind it. A deterministic solver decides the move, a language model only puts
it into words, and a guard checks those words against the solver before you
see them.

**Live demo:** https://nodoku-b4bo.onrender.com/
(free hosting: the first visit after a quiet spell takes about a minute to wake up)

![Nodoku's play view: the board, an explained locked pair, and progress](docs/images/play.png)

**Contents:** [Features](#features) · [Installation](#installation) ·
[Usage](#usage) · [How it works](#how-it-works) ·
[Project structure](#project-structure) · [Testing](#testing) ·
[Dependencies](#dependencies) · [Security](#security) ·
[Scalability](#scalability) · [Deployment](#deployment) ·
[Contributing](#contributing) · [Limitations](#limitations) · [License](#license)

## Features

- **73 named techniques** (HoDoKu's names), from singles through chains, almost
  locked sets and Franken fish, tried easiest first. It never guesses and
  finishes 100 of 100 hard ~25-clue puzzles.
- **0 wrong moves in 1,510,322**: every detector checked against the known
  answer at every position of 1,000 minimal puzzles.
- **77,072 of 77,072** deliberately broken explanations caught by the guard,
  with 0 of 9,660 correct ones rejected.
- **Hint, explain, apply**: a hint names the technique and where to look, an
  explanation shows the reasoning on the board, and apply makes the move.
- **Practice**: 395 drills across 55 techniques, each a real position where
  that technique is the next move.
- **Any puzzle**: paste one from a book or app; Nodoku checks it has exactly
  one solution and rates it.
- **New puzzles** at four levels: easy to hard generate in under a second
  (median); expert falls back to a stored bank when generation passes 2.5 s.
- **Pencil marks**: on shows the computer's candidates, which you can erase;
  off gives a blank pad for your own. *Check my digits* flags wrong digits and
  marks that leave out the answer.
- Works on phones, follows the system's dark mode, and has a terminal version
  on the same engine.

| Practice library | Drill on a phone | Dark mode |
|---|---|---|
| ![The practice library](docs/images/practice-library.png) | ![An X-Wing drill on a phone](docs/images/phone-practice.png) | ![The play view in dark mode](docs/images/dark-mode.png) |

## Installation

Requires Python 3.10+. Node 20+ is needed only to run the JavaScript tests.

```bash
git clone https://github.com/ndangu/nodoku.git
cd nodoku
python -m venv .venv
source .venv/bin/activate              # Windows: .venv\Scripts\activate
pip install -r requirements.txt
pip install -r requirements-dev.txt    # only to run tests and lint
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
| `ANTHROPIC_API_KEY` | unset | Enables AI wording. Without it, every explanation comes from the solver's template, which is always correct |
| `NODOKU_MODEL` | `claude-haiku-5-5` | Model used for explanations |
| `--cache PATH` | `cache/explanations.jsonl` | Where approved explanations are stored; `--cache ''` keeps them in memory |
| `--host`, `--port` | `127.0.0.1`, `5000` | Where the web app listens |

`python -m scripts.warm_cache` fills the explanation cache for every stored
puzzle and drill ahead of time.

## How it works

```
board -> solver -> proven Step -> facts -> model (or cache) -> guard -> player
                                                        fail -> one repair -> template
```

1. The page sends the current board to a stateless Flask API.
2. The solver tries 48 detectors in order of difficulty and returns the first
   `Step` it can prove: the technique, the cells involved, and the result.
3. The model sees only that step's facts, never the board, the solution or any
   user text.
4. The guard checks every cell, house, digit and claim in the reply. A rejected
   reply gets one repair round, then falls back to a template built from the
   step. Approved text is cached.

More detail:

- [docs/architecture.md](docs/architecture.md): layers, design decisions,
  performance and caching
- [docs/api.md](docs/api.md): the REST API
- [docs/techniques.md](docs/techniques.md): every technique and why its
  eliminations are always valid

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
python -m pytest -q      # 305 tests, including the JavaScript core through Node
flake8                   # style and docstrings
```

A passing run ends with `305 passed`; flake8 prints nothing when the code is
clean. Longer checks:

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
- No user text reaches the prompt, so there is nothing to inject.
- Requests are validated (16 KB body limit, strict JSON shapes), AI calls are
  rate-limited per client (20 a minute), and the app trusts exactly one proxy
  hop so clients can't spoof their address.
- The page runs under a strict Content Security Policy and builds the DOM with
  `textContent`, never HTML strings.
- The API key is read from the environment and never committed.

To report a vulnerability, please use GitHub's private reporting
(**Security → Report a vulnerability**) instead of a public issue.

## Scalability

- The API is stateless: every request carries the board, so more instances can
  run behind a load balancer.
- The solver is the main cost: a hint takes about 0.5 ms at p50 and 37 ms at
  p95 on the slowest level. Generation is the slowest request (up to 2.5 s for
  expert), so it is capped and falls back to the stored bank.
- The explanation cache (a JSON-lines file) and the rate limiter live in each
  process. With several instances, both would move to a shared store such as
  Redis so hits and limits are shared.
- Warming the cache ahead of time means stored puzzles and drills never wait
  on the model.

## Deployment

The live demo runs on Render's free plan from `render.yaml`: Render installs
`requirements.txt` and starts `gunicorn "nodoku.wsgi:app"` (1 worker,
4 threads), with `/api/health` as the health check. To deploy a fork, choose
**New → Blueprint** in Render and select the repository.

With no `ANTHROPIC_API_KEY` on the host, explanations come from templates and
the deployment costs nothing. To enable AI wording, add the key under the
service's **Environment** tab and set a monthly spend limit in the Anthropic
console first.

## Contributing

1. Create a branch from `main` (`git checkout -b fix/short-description`).
2. Make the change with a test that fails without it.
3. Run `flake8` and `python -m pytest`; both must pass. CI runs them on every
   pull request.
4. Write commit messages with a short imperative subject, such as
   "Fix sideways scrolling in the practice library".
5. Open a pull request that says what changed and how you tested it.

Code style is PEP 8 at 79 characters with Google-style docstrings, enforced by
the rules in [.flake8](.flake8).

## Limitations

- The public demo runs without an API key, so it shows template explanations.
  The real-model evaluation (`python -m scripts.eval_explain model`) is built
  but has not been run yet.
- The guard checks facts, not teaching quality: a model could still use only
  correct cells and digits but describe the pattern poorly.
- A few rare HoDoKu variants are not implemented (Franken and Mutant fish of
  size 4+, almost locked sets over four cells); [docs/techniques.md](docs/techniques.md)
  explains why.
- The free host sleeps after 15 minutes without visitors.

## Credits

- Technique names and difficulty tiers follow [HoDoKu](https://hodoku.sourceforge.net/en/techniques.php).
- [Nunito](https://fonts.google.com/specimen/Nunito) is self-hosted under the SIL Open Font License.
- Built with AI pair programming (Claude). Every reported number can be
  reproduced with the scripts above.

## License

[MIT](LICENSE)
