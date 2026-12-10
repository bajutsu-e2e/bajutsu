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
| `.apm/skills/pr-followup/` | `skill:pr-followup` | `models.*` and `followup.*` settings |
| `.apm/skills/fix-issue/` | `skill:fix-issue` | `pr.*` settings, `.bagu/ext/fix-issue/` |
| `.apm/skills/record-issue/` | `skill:record-issue` | `issues.*` settings, `.bagu/ext/record-issue/` |
| `.apm/skills/task-select/` | `skill:task-select` | `.bagu/ext/task-select/sources.md` |
| `.apm/skills/git-sync/` | `skill:git-sync` | `branches.worktree_command`, `.bagu/ext/git-sync/worktree.md` |
| `.apm/skills/cleanup/` | `skill:cleanup` | `commands.cleanup` |
| `.apm/skills/investigate-ci-failure/` | `skill:investigate-ci-failure` | `.bagu/ext/investigate-ci-failure/extra-lanes.md`, `.bagu/ci/known-failures.md` |
| `.apm/skills/cloud-fit/`, `.apm/skills/local-fit/` | `skill:cloud-fit`, `skill:local-fit` | `.bagu/ext/<skill>/table.md` |
| `.apm/skills/document-writing/` | `skill:document-writing` | `docs.prose_lint_command`, `.bagu/ext/document-writing/` |
| `.apm/skills/english-document-writing/` | `skill:english-document-writing` | `.bagu/ext/english-document-writing/lint.md` |
| `.apm/skills/japanese-document-writing/` | `skill:japanese-document-writing` | `.bagu/ext/japanese-document-writing/style.md` and `lint.md` |
| `.apm/skills/bagu-setup/` | `skill:bagu-setup` | Settings |
| [`claude-review.yml`](../../.github/workflows/claude-review.yml) | `workflow:review` | `review.*` settings, `[workflow_files]` |
| [`pr-title.yml`](../../.github/workflows/pr-title.yml) | `workflow:pr-title` | `pr.*` settings, `[workflow_files]` |
| `.github/bagu/review/` | `review:core`, `review:lens-*` | `review.lenses`, `.bagu/invariants.md`, `.bagu/review/lenses.md` |
| [`.githooks/`](../../.githooks/) scripts | `githook:pre-commit`, `githook:commit-msg`, `githook:prepare-commit-msg`, `githook:pre-push` | Settings, and the scripts under `.bagu/hooks/` |
| [`.github/AGENTS.md`](../../.github/AGENTS.md) | `agents:github` | `pr.*` settings, `.bagu/ext/github-agents/` |
| [`docs/AGENTS.md`](../AGENTS.md) | `agents:docs` | `docs.*` settings, `.bagu/ext/docs-agents/` |
| `.github/ISSUE_TEMPLATE/feature_request.yml`, `config.yml` | `github:issue-feature`, `github:issue-config` | `.bagu/ext/issue-feature/`, `.bagu/ext/issue-config/` |
| The marked block at the end of `AGENTS.md` | `agents:root-block` | `.bagu/ext/agents/extra.md` |

The kit writes the pull request template and the bug report template once, when they are missing.
Bajutsu owns both files after that.

The settings carry the Bajutsu conventions the generated text states:

| Setting | Value | Effect |
|---|---|---|
| `bagu.python` | `uv run python` | Generated files run kit tools with the project interpreter |
| `pr.id_prefix`, `pr.id_digits` | `BE`, `4` | A `claude/be-NNNN-<slug>` branch needs a `[BE-NNNN] ` title prefix |
| `pr.ready_reviewers` | `bajutsu-e2e/steering-committee` | Requested on a documentation-only PR, which opens Ready for review |
| `branches.worktree_command` | `make worktree TOPIC={topic}` | Skills create worktrees with [`worktree.sh`](../../scripts/worktree.sh) ([git workflow](git-workflow.md)) |
| `commands.cleanup` | [`worktree_cleanup.sh`](../../scripts/worktree_cleanup.sh) | The script holds every guard of the `cleanup` skill |
| `docs.lint_command`, `docs.prose_lint_command` | `make lint-docs`, `make lint-prose` | The rules pages and writing skills name these commands |
| `hooks.require_gitleaks` | `true` | A commit without `gitleaks` fails instead of skipping the scan |
| `commit.msg_lint_command` | [`lint_pr.py`](../../scripts/lint_pr.py) `--commit-msg` | The commit-msg script applies the subject rule of `make lint-pr` |

The prepare-commit-msg script runs every script under `.bagu/hooks/prepare-commit-msg.d/`. There,
[`10-roadmap-refs.sh`](../../.bagu/hooks/prepare-commit-msg.d/10-roadmap-refs.sh) adds a
`Refs: BE-NNNN` trailer.

Where a generated skill hands work to a roadmap skill, an extension file names that skill. The
roadmap skills here are `ideation`, `propose-and-build`, `roadmap-filter`, and `implement-be`.

## The review contract

The `contract` command of `.bagu/lib/review_ledger.py` assembles the review contract. It joins the
generated core, the enabled lenses, and two project files:

- [`.bagu/invariants.md`](../../.bagu/invariants.md) holds the three prime directives, which every
  pass checks.
- [`.bagu/review/lenses.md`](../../.bagu/review/lenses.md) holds the lenses that are specific to
  Bajutsu. They cover the `Driver` seam, the `serve` surface, roadmap proposals, and the docs.

Before each review, the [review workflow](../../.github/workflows/claude-review.yml) writes the
contract into `.claude-review/` for the reviewer. The `claude-review` skill reads the same parts.
The same `review_ledger.py` plans each pass and keeps the status comment
([pull requests](pull-requests.md#the-automated-reviewer)).

With `review.provider = "auto"`, the workflow picks one provider per run:

- The Anthropic API, when the `claude-review` Environment holds `CLAUDE_CODE_OAUTH_TOKEN` or
  `ANTHROPIC_API_KEY`.
- Otherwise Amazon Bedrock. The workflow takes the Identity and Access Management (IAM) role from
  `AWS_BEDROCK_ROLE_ARN`. The `BEDROCK_MODEL_ID` variable names the model.

Without either, the job is a green no-op.

## What Bajutsu owns instead

The `bagu.exclude` setting names each id below, so the kit leaves the Bajutsu file in place.

| Manifest id | Bajutsu file | Why the generated file does not fit |
|---|---|---|
| `workflow:bagu` | `make lint-bagu` | `make check` in [`ci.yml`](../../.github/workflows/ci.yml) runs the same checks |

The roadmap skills and the `roadmap-*` workflows are Bajutsu's own files. The `bagu.packs` setting
leaves out the kit's `proposals` pack.

## Change a generated file

1. Edit the setting in `.bagu/config.toml`, or the extension file or script the table above names.
   Never edit the generated file: `make lint-bagu` fails on the difference.
2. Run `uv run python .bagu/sync.py sync`, then `make skills` when a skill changed.
3. Commit the setting or extension change together with every file the two commands rewrote.

Add a new CI pattern to [`.bagu/ci/known-failures.md`](../../.bagu/ci/known-failures.md). The kit
never rewrites that catalog.

## References

- [`.bagu/config.toml`](../../.bagu/config.toml)
- [`.bagu/sync.py`](../../.bagu/sync.py)
- [`.bagu/lib/review_ledger.py`](../../.bagu/lib/review_ledger.py)
- [`.bagu/lib/pr_lint.py`](../../.bagu/lib/pr_lint.py)
- [`.bagu/hooks/`](../../.bagu/hooks/)
- [`Makefile`](../../Makefile)
