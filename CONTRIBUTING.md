# Contributing to Bajutsu

Bajutsu is a natural-language-driven E2E testing tool. AI helps author and investigate, and a
deterministic runner decides pass or fail. This page gets you from clone to a green gate. The
rules for each kind of work live in [`docs/contributing/`](docs/contributing/index.md).

## Set up

```bash
make worktree TOPIC=<topic>   # isolated worktree + branch off origin/main (PREFIX=<user> for humans)
cd ../bajutsu-<topic>
make check                    # the gate; `make setup` already ran inside the new worktree
```

`make setup` wires the Git commit scripts and runs `uv sync --group dev` (Python 3.13 via
[uv](https://docs.astral.sh/uv/)). It also installs `gitleaks`, `actionlint`, and the
`--no-verify` guard in your shell rc. Running it twice is safe.

## Before you push

Run `make check`. Never push red, and never use `git push --no-verify`. The pre-push script runs the
same gate.

## Where the rules live

| Page | Covers |
|---|---|
| [`docs/contributing/index.md`](docs/contributing/index.md) | The path from idea to merged change, and the agent skills for each step |
| [`docs/contributing/gate-and-ci.md`](docs/contributing/gate-and-ci.md) | `make check`, the coverage ratchet, CI workflows, required checks |
| [`docs/contributing/git-workflow.md`](docs/contributing/git-workflow.md) | Worktrees, branches, rebasing, secrets, parallel sessions |
| [`docs/contributing/pull-requests.md`](docs/contributing/pull-requests.md) | PR title and body, draft rules, review replies |
| [`docs/contributing/roadmap-items.md`](docs/contributing/roadmap-items.md) | Roadmap items, ids, status, tracking issues |
| [`docs/contributing/writing.md`](docs/contributing/writing.md) | Code comments, docstrings, commit messages |
| [`docs/AGENTS.md`](docs/AGENTS.md) | Rules for every `docs/` page |

AI agents start from [`AGENTS.md`](AGENTS.md).
