# AGENTS.md — working agreement for every AI session

Every agent (Claude Code, Codex, Cursor, and others) starts here. This file holds only what every
session needs. Task-specific rules live in the files listed under
[Load more only when the task needs it](#load-more-only-when-the-task-needs-it). Human contributors
start from [`CONTRIBUTING.md`](CONTRIBUTING.md).

**Bajutsu** (馬術) is a natural-language-driven E2E testing tool. A scenario (YAML) drives one
backend-agnostic driver interface, with iOS Simulator (XCUITest), web (Playwright), and Android
(adb) backends. AI helps author and investigate, and a deterministic runner decides pass/fail.
Python core: [`bajutsu/`](bajutsu/). Swift support: [`BajutsuKit/`](BajutsuKit/). Examples:
[`demos/`](demos/).

## Start every session the same way

Do these steps in order before the first edit, every session, with no step skipped.

1. **Work in a dedicated worktree on a topic branch.** Claude Code keeps its worktrees under
   `.claude/worktrees/` on a `claude/<topic>` branch. When the session is not already in one, ask
   for one instead of editing the checkout you landed in. Every other agent runs
   `make worktree TOPIC=<topic>` (add `PREFIX=<user>` for a human branch) and works in the
   `../bajutsu-<topic>` directory it prints. Never edit the shared main checkout.
2. **Bootstrap the worktree.** Run `make setup`. It wires the tracked git hooks and merge drivers,
   runs `uv sync --group dev` (Python 3.13 via [uv](https://docs.astral.sh/uv/)), and installs the
   `--no-verify` guard in your shell rc. It is idempotent. The Claude Code SessionStart hook runs
   the in-repo part (hooks and `uv sync`) for you, but never edits your shell rc, so run
   `make setup` yourself anyway.
3. **Start from the latest `main`.** Run `git fetch origin && git rebase origin/main`.
4. **Move to a cloud session when the task fits.** Run the
   [`cloud-fit`](.apm/skills/cloud-fit/SKILL.md) skill before the first edit and again when the
   scope grows. Its criteria decide the side: Python core, Playwright web, docs, roadmap, and PR
   work belong in a Claude cloud session. macOS, Simulator, device, and local-file work stays
   local. When this session is local and the criteria say the task fits the cloud, ask the user
   once, and on a yes commit, push, and move the session with `move_to_cloud`. Never move without a
   yes, and never ask again after a no.
5. **Find before you read.** Locate files with the commands in [Find it before you read
   it](#find-it-before-you-read-it), then read only the range you need.

Install nothing else unless the task needs it:

- `ANTHROPIC_API_KEY` is needed only by the AI paths (`record`, `crawl`, `triage --ai`). Copy
  [`.env.example`](.env.example) to `.env`, which is gitignored.
- On-device iOS E2E needs `make deps` and macOS. It is not part of the gate, so never block core
  work on it.
- `gitleaks` and `actionlint` are required. `make setup` and the Claude Code SessionStart hook run
  `make lint-tools`, which installs whichever is missing. Their gate steps and the commit hooks
  fail when a tool is absent instead of skipping.

## Prime directives (do not violate)

1. **AI is the author and the failure investigator, never the judge.** `run` is fully
   deterministic, and pass/fail comes only from machine-checkable assertions. Never add an LLM
   call to the run/CI gate.
2. **Determinism first.** Use condition waits only. The one fixed pause is the explicit `sleep`
   step, which is capped, needs a reason, and is listed by the determinism audit. An ambiguous
   selector fails immediately.
3. **App-agnostic.** Per-app differences live in config (`targets.<name>`). The tool, drivers, and
   runner stay unchanged across targets.

## Find it before you read it

- `make repo-map ARGS="--docs"` lists every `docs/` page with a one-line description.
  `ARGS="--code"` lists every `bajutsu/` module. Add `--grep <word>` to narrow either.
- `make repo-map ARGS="--headings <path>"` prints each heading with its line span. Read that range,
  not the whole file.
- `make repo-map ARGS="--methods <path>"` lists a file's or package's classes, methods, and
  signatures without opening it.
- `make roadmap-find ARGS="--grep <word>"` finds roadmap items on a topic.
- In `roadmaps/`, read the English `.md` only. The `-ja.md` mirror adds nothing.
- Don't read a file back after `Edit` or `Write`. Those tools fail loudly when a change does not
  apply.

## The gate

Run `make check` before you call a change done and again before you push. It mirrors CI
([`.github/workflows/ci.yml`](.github/workflows/ci.yml)) exactly and needs no Simulator. Its steps
are listed in the `check:` target of the [`Makefile`](Makefile), and each runs alone as
`make <step>`.

- **Never push red.** The tracked pre-push hook runs `make check`.
- **`git push --no-verify` is forbidden, with no exceptions.** When the hook fails on what looks
  like a false positive, fix the root cause or verify from a clean worktree.
- **Behavior changes come with a test change.** The test suite is the regression net.
- **Behavior changes come with a docs change.** Update the page that states the behavior in the
  same commit, following [`docs/AGENTS.md`](docs/AGENTS.md). After changing a scenario or config
  model, a CLI option, or a driver capability, run `make docs-reference`.
- **Coverage only ratchets up.** A file below its floor in
  [`coverage-floors.json`](coverage-floors.json) fails the gate, and so does a file with no floor
  or a floor set lower than at the branch point.
  After adding, renaming, or deleting a module, run `make coverage-floors-new`. After coverage
  rises, run `make coverage-floors`. Commit the result either way. Details:
  [`docs/contributing/gate-and-ci.md`](docs/contributing/gate-and-ci.md).
- `make format` rewrites files. `make preflight` runs fetch, rebase, and the gate in one step.

## Working alongside other sessions

- **One topic per branch, small changes.** Touch only the files your task needs. Prefer a new
  focused file over appending to a shared one, for example a new CLI command in
  `bajutsu/cli/commands/<name>.py` with tests in the matching `tests/<area>/`.
- **Fix every review comment, in scope or not.** A comment on your own PR is an exception to the
  one-topic rule above, and so is a small fix in code a comment passed by, as
  [`pr-followup`](.apm/skills/pr-followup/SKILL.md) directs. Nothing else widens the branch on
  your own initiative. Never decline a finding because it is outside the PR's scope. Ask the human before a large change or a
  design change, and leave that thread open. File a GitHub Issue with the
  [`record-issue`](.apm/skills/record-issue/SKILL.md) skill only for a finding nobody raised in
  review.
- **Push coherent units.** Each push to a PR triggers a review, and a newer push cancels the
  running one.
- **Never commit a secret.** gitleaks hooks and CI block it.
- **Never set `core.worktree` or `core.bare = true` in the shared `.git/config`.** Use
  `git config --worktree` when a single worktree needs one.
- **Right-size the model.** Implementation, refactoring, and design need a capable model at high
  effort. Mechanical chores downshift. Skills set a default `model:` in their frontmatter.
- **Move a cloud session local only when it must.** A cloud session (`CLAUDE_CODE_REMOTE=true`)
  stays in the cloud while the remaining work is `make check`, tests, docs, review, CI fixes, or
  headless web work. It moves when the remaining work needs the user's Mac: iOS Simulator or
  `xcodebuild`, an Android device, an absent `ANTHROPIC_API_KEY` for an AI path, or a step the
  user must watch or sign in to. Then push a clean branch and hand off with the
  [`local-fit`](.apm/skills/local-fit/SKILL.md) skill, which holds the full criteria.
  Only the user can run `claude --teleport`, so stop after the hand-off note.
- **Launch the web UI with `make serve`**, never `bajutsu serve` directly. Pass flags through
  `ARGS`, e.g. `make serve ARGS="--config demos/showcase/showcase.config.yaml --port 8766"`.

## Code conventions

- New tests go in `tests/<area>/`, mirroring `bajutsu/`'s packages, not at the `tests/` root. Shared
  fakes go in `tests/_fakes/`.
- `mypy` is strict and `ruff` is configured in [`pyproject.toml`](pyproject.toml). Fullwidth and
  Japanese characters in strings are intentional.
- Comments explain why, never what, and never the change that produced the code. When the
  reasoning lives in a roadmap item or a `docs/` page, cite it instead of repeating it. Full rule:
  [`docs/contributing/writing.md`](docs/contributing/writing.md).
- **Link every roadmap item you mention in Markdown.** Write `[BE-NNNN](<relative path>)`, never a
  bare `BE-NNNN`. `make lint-be-refs ARGS="--fix"` links the bare ones, and `make check` fails on any
  left. The rule excludes `docs/`, which cites no ids. Code comments cite `(BE-NNNN)` as plain text.
- The public API uses Google-style docstrings in English: a one-line summary, then `Args:` /
  `Returns:` / `Raises:` only where they add meaning. Never restate types. Internal helpers get one
  line of why. Full rule: [`docs/contributing/writing.md`](docs/contributing/writing.md).
- Commit messages are imperative and scoped: `feat(run): …`, `fix(record): …`, `docs: …`.

## Load more only when the task needs it

Read the matching file before you start that kind of work. Read it explicitly: don't count on a
tool loading a directory's `AGENTS.md` on its own.

| When you are about to | Read first |
|---|---|
| Open, update, or reply on a pull request | [`.github/AGENTS.md`](.github/AGENTS.md) |
| Write or change any documentation: `docs/`, README, CONTRIBUTING, this file | [`docs/AGENTS.md`](docs/AGENTS.md) |
| Create or change a roadmap (BE) item | [`roadmaps/AGENTS.md`](roadmaps/AGENTS.md) |
| Create or change an agent skill | [`.apm/AGENTS.md`](.apm/AGENTS.md) |
| Change a bagu-generated file, `.bagu/config.toml`, or `.bagu/ext/` | [`docs/contributing/agent-kit.md`](docs/contributing/agent-kit.md) |
| Implement a BE item or fix an issue end to end | the [`implement-proposal`](.apm/skills/implement-proposal/SKILL.md) or [`fix-issue`](.apm/skills/fix-issue/SKILL.md) skill |
| Change the code and need the layers, contracts, or where a change starts | [`docs/internals/architecture.md`](docs/internals/architecture.md) |
| Change the runner, a step, an assertion, or a wait | [`docs/internals/run-pipeline.md`](docs/internals/run-pipeline.md) |
| Change a driver or a backend | [`docs/internals/drivers.md`](docs/internals/drivers.md) |
| Change the scenario DSL or need its exact semantics | [`docs/reference/scenario/README.md`](docs/reference/scenario/README.md) |
| Change the config schema or the CLI | [`docs/reference/config.md`](docs/reference/config.md), [`docs/reference/cli.md`](docs/reference/cli.md) |

<!-- bagu:begin (generated: edit .bagu/config.toml or .bagu/ext/, then run sync) -->
## Development style (bagu)

This repository follows the bagu development style. The rules below are generated from
`.bagu/config.toml`; project-specific rules live outside this block.

- **Work on a topic branch in its own worktree.** Branch names start with `claude/`.
  Never edit the default branch (`main`) directly.
- **Bootstrap a fresh worktree** with `make setup`.
- **The gate is `make check`.** Run it before you call a change done and before every
  push. Never push red, and never use `git push --no-verify`.
- **Behavior changes come with a test change.**
- **One topic per branch, small changes.** Record an out-of-scope finding with the
  `record-issue` skill instead of fixing it in passing.
- **Commit subjects are conventional:** `type(scope): summary`, with `type` one of
  feat, fix, docs, refactor, test, chore, ci, perf.
- **Features that need a design start as a proposal** under `roadmaps/`, written with the
  `propose` skill and the placeholder id `BE-XXXX`. The real id is allocated
  when the proposal merges. Read `roadmaps/AGENTS.md` before you touch a proposal.
- **AI writes and investigates; it never decides pass or fail.** The gate and CI decide.

### Skills

| When you are about to | Use |
|---|---|
| Ship a plain issue (bug or small improvement) | `fix-issue` |
| Turn an idea into a proposal | `propose` |
| Implement a numbered proposal end to end | `implement-proposal` |
| Write a small proposal and build it in one PR | `propose-and-build` |
| Find proposals by status, topic, or keyword | `proposal-find` |
| Pick the next task | `task-select` |
| Follow up a PR until CI is green and review is quiet | `pr-followup` |
| Classify a failing CI check | `investigate-ci-failure` |
| Review a diff against the review contract | `claude-review` |
| File a finding as an issue | `record-issue` |
| Write or revise documentation | `document-writing` |
| Decide whether a task fits a cloud session | `cloud-fit` |
| Hand a cloud session off to a local one | `local-fit` |
| Fetch, rebase, or prepare a worktree | `git-sync` |
| Remove merged worktrees and branches | `cleanup` |
| Rank flaky scenarios in a run history | `investigate-scenario-flakiness` |
<!-- bagu:end -->
