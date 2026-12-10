# The agent kit (bagu)

Reference for the agent-workflow files that the bagu kit generates into this repository. It lists
the files the kit writes and the files Bajutsu owns instead. It also shows how to change either
kind. The kit lives in `.bagu/`, and [`.bagu/config.toml`](../../.bagu/config.toml) holds every
setting.

## How generation works

The `sync` command renders the kit's templates with the settings and the extension files. It
writes each result with a do-not-edit header and records its hash in `.bagu/lock.json` as well.
Commit every generated file.

| Command | Use |
|---|---|
| `uv run python .bagu/sync.py sync` | Regenerate every generated file after a settings or extension change |
| `uv run python .bagu/sync.py check` | List each generated file that differs from its template |
| `uv run python .bagu/sync.py doctor` | Report the configuration and the environment |
| `make lint-bagu` | Run `check` and the skill-source audit as one gate step ([gate and CI](gate-and-ci.md)) |

Skill sources land in `.apm/skills/` (`skills.dir`). `make skills` then deploys them to
`.claude/skills/` like any other skill ([`.apm/AGENTS.md`](../../.apm/AGENTS.md)).

## What the kit generates

| File | Manifest id | Change it through |
|---|---|---|
| `.apm/skills/claude-review/` | `skill:claude-review` | `review.*` settings |
| `.apm/skills/pr-followup/` | `skill:pr-followup` | `models.*` settings |
| `.apm/skills/investigate-ci-failure/` | `skill:investigate-ci-failure` | `.bagu/ext/investigate-ci-failure/extra-lanes.md`, `.bagu/ci/known-failures.md` |
| `.apm/skills/cloud-fit/`, `.apm/skills/local-fit/` | `skill:cloud-fit`, `skill:local-fit` | `.bagu/ext/<skill>/table.md` |
| `.apm/skills/english-document-writing/` | `skill:english-document-writing` | `.bagu/ext/english-document-writing/lint.md` |
| `.apm/skills/japanese-document-writing/` | `skill:japanese-document-writing` | `.bagu/ext/japanese-document-writing/style.md` and `lint.md` |
| `.apm/skills/bagu-setup/` | `skill:bagu-setup` | Settings |
| `.github/bagu/review/` | `review:core`, `review:lens-*` | `review.lenses`, `.bagu/invariants.md`, `.bagu/review/lenses.md` |
| `.githooks/pre-push` | `githook:pre-push` | `commands.gate` |
| The marked block at the end of `AGENTS.md` | `agents:root-block` | `.bagu/ext/agents/extra.md` |

The kit writes the pull request template and the bug report template once, when they are missing.
Bajutsu owns both files after that.

## The review contract

The `contract` command of `.bagu/lib/review_ledger.py` assembles the review contract. It joins the
generated core, the enabled lenses, and two project files:

- [`.bagu/invariants.md`](../../.bagu/invariants.md) holds the three prime directives, which every
  pass checks.
- [`.bagu/review/lenses.md`](../../.bagu/review/lenses.md) holds the lenses that are specific to
  Bajutsu. They cover the `Driver` seam, the `serve` surface, roadmap proposals, and the docs.

Before each review, the [review workflow](../../.github/workflows/claude-review.yml) writes the
contract into `.claude-review/` for the reviewer. The `claude-review` skill reads the same parts.

## What Bajutsu owns instead

The `bagu.exclude` setting names each id below, so the kit leaves the Bajutsu file in place.

| Manifest id | Bajutsu file | Why the generated file does not fit |
|---|---|---|
| `workflow:review` | [`claude-review.yml`](../../.github/workflows/claude-review.yml) | The review also runs through Amazon Bedrock, a provider the template lacks |
| `workflow:pr-title` | [`pr-title.yml`](../../.github/workflows/pr-title.yml) | It checks the roadmap-id title prefix ([`lint_pr.py`](../../scripts/lint_pr.py)) |
| `workflow:bagu` | `make lint-bagu` | The gate runs the kit's checks, and [`lint_docs.py`](../../scripts/lint_docs.py) checks the docs |
| `githook:pre-commit`, `githook:commit-msg` | [`.githooks/`](../../.githooks/) | The secret scan refuses to run without `gitleaks` |
| `githook:prepare-commit-msg` | [`.githooks/prepare-commit-msg`](../../.githooks/prepare-commit-msg) | It also adds the `Refs: BE-NNNN` trailer from the branch name |
| `agents:github` | [`.github/AGENTS.md`](../../.github/AGENTS.md) | It carries the roadmap-id rules and the review team for prose PRs |
| `agents:docs` | [`docs/AGENTS.md`](../AGENTS.md) | Its rules name `make lint-docs` and `make lint-prose` |
| `github:issue-feature`, `github:issue-config` | [`.github/ISSUE_TEMPLATE/`](../../.github/ISSUE_TEMPLATE/) | They point at the roadmap and check the prime directives |
| `skill:fix-issue`, `skill:record-issue`, `skill:task-select` | `.apm/skills/<name>/` | Each one works with roadmap items |
| `skill:document-writing` | [`.apm/skills/document-writing/`](../../.apm/skills/document-writing/) | Its main scope is roadmap items |
| `skill:git-sync` | [`.apm/skills/git-sync/`](../../.apm/skills/git-sync/) | It creates worktrees with `make worktree` ([git workflow](git-workflow.md)) |
| `skill:cleanup` | [`.apm/skills/cleanup/`](../../.apm/skills/cleanup/) | [`worktree_cleanup.sh`](../../scripts/worktree_cleanup.sh) enforces its safety rules |

## Change a generated file

1. Edit the setting in `.bagu/config.toml` or the extension file the table above names. Never edit
   the generated file: `make lint-bagu` fails on the difference.
2. Run `uv run python .bagu/sync.py sync`, then `make skills` when a skill changed.
3. Commit the setting or extension change together with every file the two commands rewrote.

Add a new CI pattern to [`.bagu/ci/known-failures.md`](../../.bagu/ci/known-failures.md). The kit
never rewrites that catalog.

## References

- [`.bagu/config.toml`](../../.bagu/config.toml)
- [`.bagu/sync.py`](../../.bagu/sync.py)
- [`.bagu/lib/review_ledger.py`](../../.bagu/lib/review_ledger.py)
- [`Makefile`](../../Makefile)
