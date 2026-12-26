# Contributing to Bajutsu

Bajutsu is a natural-language-driven E2E testing tool. AI helps author and investigate, and a
deterministic runner decides pass or fail. This page gets you from clone to a green gate. The
rules for each kind of work live in [`docs/contributing/`](docs/contributing/README.md).

## Set up

```bash
make worktree TOPIC=<topic>   # isolated worktree + branch off origin/main (PREFIX=<user> for humans)
cd ../bajutsu-<topic>
make check                    # the gate; `make setup` already ran inside the new worktree
```

[`make setup`](Makefile) wires the Git commit scripts and runs `uv sync --group dev` (Python 3.13 via
[uv](https://docs.astral.sh/uv/)). It also installs `gitleaks` and `actionlint` ([`install-lint-tools.sh`](scripts/install-lint-tools.sh)). On macOS it installs SwiftLint too. It adds the
`--no-verify` guard to your shell rc ([`install-no-verify-guard.sh`](scripts/install-no-verify-guard.sh)). Running it twice is safe. [`make worktree`](scripts/worktree.sh) runs it inside the new worktree. `make lint-android` downloads its own `ktlint` and `detekt` and needs Java.

## Before you push

Run `make check` ([gate and CI](docs/contributing/gate-and-ci.md#the-gate-make-check)). Never push red, and never use `git push --no-verify`. The [pre-push script](.githooks/pre-push) runs the
same gate.

## Sign the CLA

Every contributor signs the Contributor License Agreement ([CLA](CLA.md)) once. That starts the day
a maintainer turns the `CLA` check on. The agreement is still a draft, so no pull request needs a
signature yet. When the check fails your pull request, post the signing comment the bot quotes.
The check then turns green with no new commit.
[`docs/contributing/cla.md`](docs/contributing/cla.md) lists who must sign and how to fix it.

## Where the rules live

| Page | Covers |
|---|---|
| [`docs/contributing/README.md`](docs/contributing/README.md) | The path from idea to merged change, and the agent skills for each step |
| [`docs/contributing/gate-and-ci.md`](docs/contributing/gate-and-ci.md) | `make check`, the coverage ratchet, CI workflows, required checks |
| [`docs/contributing/cla.md`](docs/contributing/cla.md) | The `CLA` check, signing, and fixing a failing check |
| [`docs/contributing/git-workflow.md`](docs/contributing/git-workflow.md) | Worktrees, branches, rebasing, secrets, parallel sessions |
| [`docs/contributing/pull-requests.md`](docs/contributing/pull-requests.md) | PR title and body, opening state, review replies |
| [`docs/contributing/roadmap-items.md`](docs/contributing/roadmap-items.md) | Roadmap items, ids, status, tracking issues |
| [`docs/contributing/writing.md`](docs/contributing/writing.md) | Code comments, docstrings, commit messages |
| [`docs/AGENTS.md`](docs/AGENTS.md) | Rules for every `docs/` page |

AI agents start from [`AGENTS.md`](AGENTS.md).

## References

- [`Makefile`](Makefile)
- [`scripts/worktree.sh`](scripts/worktree.sh)
- [`.githooks/pre-push`](.githooks/pre-push)
- [`docs/contributing/git-workflow.md`](docs/contributing/git-workflow.md)
- [`docs/contributing/gate-and-ci.md`](docs/contributing/gate-and-ci.md)
- [`scripts/install-lint-tools.sh`](scripts/install-lint-tools.sh)
- [`scripts/install-no-verify-guard.sh`](scripts/install-no-verify-guard.sh)
- [`AGENTS.md`](AGENTS.md)
