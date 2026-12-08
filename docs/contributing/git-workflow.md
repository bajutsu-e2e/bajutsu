# Git workflow

Guide to Git in this repository. It covers a worktree per agent, a topic per branch, rebasing, and secret handling. Humans and agents push in parallel. These
rules keep their branches independent.

## Start a topic

1. Work in a dedicated worktree on a topic branch. Never edit the shared main checkout.
2. Outside Claude Code, create it from the main checkout:

   ```bash
   make worktree TOPIC=<topic>                 # branch claude/<topic> at ../bajutsu-<topic>
   make worktree TOPIC=<topic> PREFIX=<user>   # branch <user>/<topic> for a human
   ```

   It fetches `origin`, adds the worktree off `origin/main` with `git worktree add`, then runs
   `make setup` in the new tree ([`worktree.sh`](../../scripts/worktree.sh)). Never call `git worktree add` with a hand-picked path.
3. Inside Claude Code, use its worktree tooling: trees live under `.claude/worktrees/` on a
   `claude/<topic>` branch.
4. Run `make setup` if `make worktree` did not create the tree. Running it twice is safe.

| Rule | Detail |
|---|---|
| Branch name | `claude/<topic>` for agents, `<user>/<topic>` for humans |
| `TOPIC` and `PREFIX` | Letters, digits, `.`, `_`, `-` only; no `..`, no leading `-` ([`worktree.sh`](../../scripts/worktree.sh)) |
| Roadmap work | A branch implementing a numbered item is `claude/be-NNNN-<slug>`; the PR title then needs the matching prefix ([pull requests](pull-requests.md)) |
| Roadmap proposal | A branch that creates an item uses a topic slug with no number |
| Scope | One topic per branch; touch only the files the task needs |

Remove a finished worktree with the `cleanup` skill. It calls [`scripts/worktree_cleanup.sh`](../../scripts/worktree_cleanup.sh).
That script refuses until the work landed on `origin/main`. Git ignores generated output
(`runs/`, `tmp/`, `.venv/`): keep it out of commits.

## Stay in sync

- Start from the latest main: `git fetch origin && git rebase origin/main`.
- Rebase often so conflicts stay a line or two. [`make preflight`](../../scripts/preflight.sh) fetches, rebases, runs
  `make check`, and prints a done checklist. The command is advisory; the pre-push script is the gate.
- [`make hooks`](../../Makefile) (run by `make setup` and `make check`) wires three local settings:
  - `core.hooksPath` set to `.githooks`.
  - Merge drivers for `uv.lock` and the generated skill output. They regenerate the file
    instead of line-merging it.
    - After a skill conflict, resolve `.apm/skills/`, run `make skills`, and commit its output.
    - If `pyproject.toml` itself conflicts, resolve it first, then re-merge.
  - `rerere`, which replays a conflict resolution you made once.

## Shared surfaces

Announce a change to one of these surfaces up front, so other sessions can wait or steer clear:

| Surface | Path |
|---|---|
| Driver API | [`bajutsu/common/drivers/base/`](../../bajutsu/common/drivers/base/) |
| Scenario schema | [`bajutsu/common/scenario/models/`](../../bajutsu/common/scenario/models/) |
| Config shape | [`bajutsu/common/config/`](../../bajutsu/common/config/) |

## Forbidden Git config keys

- Never set `core.worktree` or `core.bare = true` in the shared `.git/config`. They describe one
  working tree and misdirect every worktree at once.
- `make hooks` runs [`scripts/check_worktree_config.sh`](../../scripts/check_worktree_config.sh).
  The script stops with an error when either key sits in the shared config.
  That check applies with `extensions.worktreeConfig` on.
  It prints the remedy and repairs nothing.
- When a single worktree needs one of them, set it with `git config --worktree`.
- To clear a shared value, run this in the affected worktree:
  `GIT_WORK_TREE=. git config --unset-all core.worktree`.
  Do the same for `core.bare`.
  Keep the `GIT_WORK_TREE=.` prefix.
  Without it the command errors when the setting names a removed worktree.

## Secrets

- Never commit a secret. `gitleaks` with the tracked `.gitleaks.toml` blocks it in four places.
- The pre-commit script scans staged files ([`pre-commit`](../../.githooks/pre-commit)).
- The prepare-commit-msg script scans merges ([source](../../.githooks/prepare-commit-msg)).
- The commit-msg script scans the message body ([source](../../.githooks/commit-msg)).
- `make lint-secrets` runs in `make check` and CI ([`lint_secrets.sh`](../../scripts/lint_secrets.sh)).
- No commit script or gate skips when `gitleaks` is missing. Run `make lint-tools` to install it.
- Locally [`make lint-secrets`](../../scripts/lint_secrets.sh) scans each commit in `origin/main..HEAD`. CI scans every tracked
  file. `LINT_SECRETS_FULL=1` forces a full local sweep.
- A legitimate match, such as a fixture or placeholder, gets a scoped `[[allowlists]]` entry in
  `.gitleaks.toml`. Never loosen a pattern.
- Keys for the AI paths (`ANTHROPIC_API_KEY`) go in `.env`, which Git ignores.

## Commits and pushes

- Write scoped, imperative commit subjects. The commit-msg script enforces them.
  See [writing](writing.md#commit-messages) and [`lint_pr.py`](../../scripts/lint_pr.py).
- Push coherent units. Each push to a PR cancels the running review and starts a new one ([`claude-review.yml`](../../.github/workflows/claude-review.yml)).
- Never push red and never use `--no-verify` ([gate and CI](gate-and-ci.md#never-push-red)).

## References

- [`Makefile`](../../Makefile)
- [`scripts/worktree.sh`](../../scripts/worktree.sh)
- [`scripts/preflight.sh`](../../scripts/preflight.sh)
- [`scripts/check_worktree_config.sh`](../../scripts/check_worktree_config.sh)
- [`.githooks/`](../../.githooks/)
- [`scripts/lint_secrets.sh`](../../scripts/lint_secrets.sh)
- [`scripts/worktree_cleanup.sh`](../../scripts/worktree_cleanup.sh)
- [`.gitleaks.toml`](../../.gitleaks.toml)
