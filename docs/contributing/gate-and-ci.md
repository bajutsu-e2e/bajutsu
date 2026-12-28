# Gate and CI

Reference for the local gate `make check`, the coverage ratchet, and the GitHub Actions
workflows. The gate alone decides merges: no model runs in it, and the reviewer bot never
blocks.

## The gate: `make check`

Run `make check` before you call a change done and again before you push. It needs no Simulator
and runs on Linux. The `check:` target of the [`Makefile`](../../Makefile) is the one source for
the step list. Each step also runs alone as `make <step>`.

| Step | Verifies |
|---|---|
| `hooks` | Wires `core.hooksPath` and the merge drivers; refuses a shared `core.worktree` or `core.bare = true` ([`check_worktree_config.sh`](../../scripts/check_worktree_config.sh)) |
| `lint-tools` | Installs `gitleaks` and `actionlint` when missing, plus SwiftLint on macOS ([`install-lint-tools.sh`](../../scripts/install-lint-tools.sh)) |
| `format-check` | `ruff format --check .` (`make format` fixes it, plus the Kotlin sources, and on macOS the Swift sources) |
| `lint` | `ruff check .` |
| `lint-swift` | SwiftLint and `swift-format` over `BajutsuKit/` and `Package.swift`, zero findings; skips off macOS, where the Swift workflow runs it ([`lint_swift.sh`](../../scripts/lint_swift.sh)) |
| `lint-android` | `ktlint` and `detekt` over the Android Kotlin sources, every rule on, zero findings (`detekt` runs without a classpath, so it skips its type-resolution rules); skips without Java outside CI ([`lint_android.sh`](../../scripts/lint_android.sh)) |
| `lint-docstrings` | Google-style docstrings on the `DOCSTRING_PATHS` surface (see [writing](writing.md)) |
| `lint-imports` | The core, contract, and periphery import boundaries (`import-linter`, configured in [`pyproject.toml`](../../pyproject.toml)) |
| `lint-sh` | `shellcheck` over the scripts listed in `SHELL_SCRIPTS` |
| `lint-actions` | `actionlint` over the workflows; fails when the tool is absent |
| `lint-zizmor` | `zizmor` over the workflows and composite actions for unsafe patterns (credential persistence, excessive permissions, dangerous triggers, secrets inheritance); each exception sits in [`.github/zizmor.yml`](../../.github/zizmor.yml) with its reason |
| `lint-js` | `node --check` and `eslint` over `bajutsu/templates/serve.*.mjs`, with the `eslint` version pinned in `tools/eslint/`; skips when Node or npm is absent ([`eslint.config.mjs`](../../eslint.config.mjs)) |
| `lint-roadmap` | Roadmap item cross-links resolve and each `Author` is a handle link ([`lint_roadmap.py`](../../scripts/lint_roadmap.py)) |
| `lint-proposals` | Roadmap items match the bagu proposal format (`proposals.py check`); on a PR, also that no item was numbered by hand ([roadmap items](roadmap-items.md)) |
| `lint-be-refs` | Every roadmap id (`BE-NNNN`) in hand-written Markdown outside `docs/` is a link; `ARGS="--fix"` links the bare ones ([`lint_be_refs.py`](../../scripts/lint_be_refs.py)) |
| `lint-skills` | [`scripts/audit_skills.py`](../../scripts/audit_skills.py), Agent Package Manager (APM)'s `apm audit --ci` over the repository's own files: each deployed skill file matches its source |
| `lint-bagu` | Each file the bagu kit generates matches its template and settings, and each skill source is free of invisible Unicode with a well-formed frontmatter ([agent kit](agent-kit.md)) |
| `lint-docs` | The rules in [`docs/AGENTS.md`](../AGENTS.md) and no drift in `docs/reference/generated/` ([`lint_docs.py`](../../scripts/lint_docs.py), [`build_reference_docs.py`](../../scripts/build_reference_docs.py)) |
| `lint-prose` | `textlint` over the hand-written pages, excluding `docs/reference/generated/`, `docs/api/`, and `AGENTS.md`, with the runtime pinned in `tools/textlint/`; skips when Node is absent |
| `lint-maestro-compat` | The Maestro translation corpus meets `maestro-compat-floors.json` ([`maestro_compat.py`](../../scripts/maestro_compat.py)) |
| `lint-secrets` | `gitleaks` over the branch's commits; fails when the tool is absent ([`lint_secrets.sh`](../../scripts/lint_secrets.sh)) |
| `lock-check` | `uv lock --check`: `uv.lock` satisfies [`pyproject.toml`](../../pyproject.toml) |
| `typecheck` | Strict `mypy` over `bajutsu`, `demos`, `scripts`, and the post-evidence action; `tests/` with `--allow-untyped-defs`; then `ty check` over `bajutsu`, `demos`, and `scripts` (`make typecheck-ty`) |
| `test` | `pytest` with coverage, including the total floor `fail_under` in [`pyproject.toml`](../../pyproject.toml) |
| `lint-coverage-floors` | No file drops below its entry in [`coverage-floors.json`](../../coverage-floors.json), the entries name exactly the measured files, and no entry is lower than at the branch point ([`coverage_floors.py`](../../scripts/coverage_floors.py)) |

Steps outside `make check`:

| Command | Use |
|---|---|
| `make lint-pr` | Advisory: scoped commit subjects, PR-title prefix, behavior change without a test, coverage drift ([`lint_pr.py`](../../scripts/lint_pr.py), [`coverage_drift.py`](../../scripts/coverage_drift.py)) |
| `make preflight` | Fetch, rebase on `origin/main`, then the gate and a done checklist ([`preflight.sh`](../../scripts/preflight.sh)) |
| `make lint-swift-analyze` | SwiftLint's analyzer rules over clean macOS and iOS builds; macOS only ([`lint_swift.sh`](../../scripts/lint_swift.sh)) |
| `make lint-android-sdk` | Android Lint with every check on; needs the Android SDK ([`lint.xml`](../../lint.xml)) |
| `make docs-reference` | Regenerate `docs/reference/generated/` after a model, capability, or CLI change ([`build_reference_docs.py`](../../scripts/build_reference_docs.py)) |
| `make roadmap-find`, `make roadmap-status` | Find roadmap items ([`proposals.py`](../../.bagu/lib/proposals.py) `find`) |
| `make repo-map` | Index of docs pages and code modules ([`repo_map.py`](../../scripts/repo_map.py)) |

## Marker-gated tests need a lane

The default gate deselects some markers (see [Tests](../internals/architecture.md#tests)). A file carrying one runs where a workflow or Makefile names it, and nowhere else. [`tests/test_marker_lanes.py`](../../tests/test_marker_lanes.py) fails when no lane names such a file. Add the file to the matching lane. Or add it to that test's `MANUAL_ONLY` list with the reason it stays manual.

## Never push red

- The tracked [`.githooks/pre-push`](../../.githooks/pre-push) script runs `make check` and refuses the push on an error.
- Never run `git push --no-verify`, with no exception. When the script stops on a suspected false
  positive, fix the cause. Or reproduce the check in a clean worktree.
- `make setup` (or `make git-guard-install`) installs a shell `git()` wrapper that refuses
  `push --no-verify` in this repository ([source](../../scripts/install-no-verify-guard.sh)). The wrapper is a convenience: CI re-runs the gate before
  merge.
- A behavior change comes with a test change. `make lint-pr` reminds you when `bajutsu/*.py`
  changed and `tests/` did not.

## The coverage ratchet

Two floors ratchet up, and neither moves on its own.

| Floor | Where | Enforced by |
|---|---|---|
| Total | `fail_under` in `[tool.coverage.report]` of `pyproject.toml` | `make test` |
| Per file | [`coverage-floors.json`](../../coverage-floors.json) | `make lint-coverage-floors` |

- A file with fewer than 10 statements has no per-file floor (`MIN_STATEMENTS` in [`coverage_floors.py`](../../scripts/coverage_floors.py)).
- A rise passes without touching the snapshot. The check never rewrites it.
- A measured file with no entry fails the check, and so does an entry that names no measured file. After
  adding, renaming, or deleting a module, run `make coverage-floors-new` and commit the result. The
  command records the new files, removes the stale entries, and keeps every other floor.
- A write refuses to record a new file below `fail_under`. Add tests, or pass
  `ARGS=--allow-below-minimum` when the file is a rename of one that was already below it.
- After coverage rises, run `make coverage-floors` and commit the result. The same command records
  a deliberate drop and prints rises and drops separately.
- The check also compares the snapshot with the one at the branch point. Locally that is
  `git merge-base HEAD origin/main`. On a pull request, CI uses the base commit.
- That comparison fails an entry set lower than at the branch point. It also fails a new entry
  below `fail_under`. A removed entry that was no higher excuses one such new entry, as a rename.
- That comparison matches floors by path. A renamed file gets a new floor at its measured value.
  If that value is at or above `fail_under`, the check does not compare it with the old floor.
- Without `origin/main`, the check skips that comparison and says so.
- To accept a drop, label the pull request `accept-coverage-drop`. A label change re-runs CI, and
  the job reads the label when it runs. Removing the label turns `check` red again.
- The label also keeps the pull request out of the
  [automatic approval lane](pull-requests.md#the-automatic-approval-lane), so a person approves it.
- Locally, `ACCEPT_COVERAGE_DROP=1` reports the drop instead of failing. For example, run
  `ACCEPT_COVERAGE_DROP=1 git push`.
- Run `make coverage-floors` on a tree rebased onto current `main`, never on a stale one. It
  rewrites every floor it measures, so a stale tree records stale numbers.
- `make lint-pr` prints a drift reminder when measured coverage exceeds the total floor by two
  points. Raise `fail_under` then ([`coverage_drift.py`](../../scripts/coverage_drift.py)).

## CI workflows

Workflows live in [`.github/workflows/`](../../.github/workflows/). A required gate blocks merge. A signal reports without
blocking.

| Workflow | Trigger | Role |
|---|---|---|
| [`ci.yml`](../../.github/workflows/ci.yml) (`check`) | PR (including a label change), merge queue, push to `main` | Required gate; same steps as `make check` |
| [`codeql.yml`](../../.github/workflows/codeql.yml) (`CodeQL`) | PR, merge queue, push to `main`, weekly | Required gate |
| [`ios-e2e.yml`](../../.github/workflows/ios-e2e.yml) (`E2E (iOS)`) | PR, merge queue, push to `main`, dispatch | Required gate; heavy jobs path-gated and [tiered](#e2e-lane-selection) |
| [`android-e2e.yml`](../../.github/workflows/android-e2e.yml) (`E2E (android)`) | PR, merge queue, dispatch | Required gate; heavy jobs path-gated |
| [`web-e2e.yml`](../../.github/workflows/web-e2e.yml) (`E2E (web)`) | PR, merge queue, dispatch | Required gate; heavy jobs path-gated |
| [`serve-db.yml`](../../.github/workflows/serve-db.yml) (`serve db (postgres)`) | PR, merge queue, dispatch | Required gate |
| [`ios-e2e-signals.yml`](../../.github/workflows/ios-e2e-signals.yml) | Nightly, dispatch, PR touching its own scenarios or label `e2e-signals` | Signal |
| [`android-e2e-signals.yml`](../../.github/workflows/android-e2e-signals.yml) | Nightly, dispatch, PR touching its own scenarios or label `e2e-signals` | Signal |
| [`windows-e2e-signals.yml`](../../.github/workflows/windows-e2e-signals.yml) (`E2E (windows)`) | PR on Python core or web demo paths, nightly, dispatch | Signal; the Android, WSL2, and setup script lanes run on a PR that changes Windows-specific code |
| [`swift.yml`](../../.github/workflows/swift.yml) | PR and push on Swift paths, dispatch | Signal |
| [`android-lint.yml`](../../.github/workflows/android-lint.yml) | PR and push on Android paths, dispatch | Signal |
| [`mcp-wire.yml`](../../.github/workflows/mcp-wire.yml) | PR on Model Context Protocol (MCP) paths, dispatch | Signal |
| [`dependency-audit.yml`](../../.github/workflows/dependency-audit.yml) | PR and push on dependency paths, weekly | Signal |
| [`codeql-swift.yml`](../../.github/workflows/codeql-swift.yml) | Push on Swift paths, weekly | Signal |
| [`ai-smoke.yml`](../../.github/workflows/ai-smoke.yml) | Dispatch | Signal; calls a live model |
| [`ci-capacity-rerun.yml`](../../.github/workflows/ci-capacity-rerun.yml) | `iOS E2E (Simulator)` ends in `failure` | Re-runs a macOS job that never started for runner capacity |
| [`devicefarm.yml`](../../.github/workflows/devicefarm.yml) | Dispatch | Manual device-cloud submit |
| [`claude-review.yml`](../../.github/workflows/claude-review.yml) | PR open, reopen, push; `@claude review` comment | AI review (job `ai review`); red while a finding thread is unresolved |
| [`cla.yml`](../../.github/workflows/cla.yml) (`CLA`) | PR open, reopen, push; merge queue; signing comment | Signature check ([guide](cla.md)); inert until `CLA_ENABLED` is `true` |
| [`pr-title.yml`](../../.github/workflows/pr-title.yml) | PR open, edit, reopen, push | Title lint ([`pr_lint.py`](../../.bagu/lib/pr_lint.py) `--title-only`) |
| [`auto-approve.yml`](../../.github/workflows/auto-approve.yml) | PR open, edit, push, label, or draft change | Approves an eligible PR whose title type is not `ci` or `docs` ([the lane](pull-requests.md#the-automatic-approval-lane)) |
| [`roadmap-topic-labels.yml`](../../.github/workflows/roadmap-topic-labels.yml) | PR | Syncs topic labels |
| [`proposal-id.yml`](../../.github/workflows/proposal-id.yml) | Push to `main` on `roadmaps/**`, dispatch | Allocates ids ([roadmap items](roadmap-items.md)) |
| [`proposal-issues.yml`](../../.github/workflows/proposal-issues.yml) | Push to `main` on `roadmaps/**`, dispatch | Syncs tracking Issues and their topic labels |
| [`roadmap-drift-check.yml`](../../.github/workflows/roadmap-drift-check.yml), [`roadmap-refresh.yml`](../../.github/workflows/roadmap-refresh.yml), [`docs-refresh.yml`](../../.github/workflows/docs-refresh.yml), [`refresh.yml`](../../.github/workflows/refresh.yml) | Schedule, push on its scripts, dispatch, or `workflow_call` | Maintenance automation |
| [`docs.yml`](../../.github/workflows/docs.yml) | Push to `main` on docs paths, dispatch | Builds and deploys the docs site |
| [`runner-release.yml`](../../.github/workflows/runner-release.yml) | Push to `main` on runner paths, dispatch | Publishes the bundled runners |
| [`android-libraries.yml`](../../.github/workflows/android-libraries.yml) | PR on the Android library paths; a release tag | Signal on a PR; on a tag, [publishes to Maven Central](releasing-android-libraries.md) |

[`ci.yml`](../../.github/workflows/ci.yml) uses `concurrency` with `cancel-in-progress`, grouped per ref and, on `main`, per commit.
A newer push to a PR cancels the stale run. Each merge to `main` keeps its own result.
[`tests/test_ci_mirrors_gate.py`](../../tests/test_ci_mirrors_gate.py) fails when the `check` job misses a step of `make check`.

### Required checks

Six jobs act as required status checks, matched by job `name:`.

- `check` and `CodeQL`
- `E2E (android)`, `E2E (web)`, and `E2E (iOS)`
- `serve db (postgres)`

- Renaming a required job strands every open PR on a check that never reports. Keep these names.
- Require a check if it always reports. Each E2E lane and `serve-db.yml` triggers on every PR.
- An aggregator job reports even when path gating skips the heavy jobs.
- When a macOS job reports `cancelled`, the `E2E (iOS)` gate asks
  [`scripts/ci_capacity_cancel.py`](../../scripts/ci_capacity_cancel.py) whether GitHub never started it
  for lack of hosted-runner capacity. A job that has no step, no runner, and a "not acquired by Runner"
  annotation gets a `::error::` line saying it never started. The gate stays red whatever the script
  finds, because a required check must not pass while a job has not run.
- [`ci-capacity-rerun.yml`](../../.github/workflows/ci-capacity-rerun.yml) re-runs such a job on its own.
  When `iOS E2E (Simulator)` ends in `failure`, it runs
  [`scripts/ci_capacity_rerun.py`](../../scripts/ci_capacity_rerun.py), which re-runs the first job that
  never started. One job is re-run per event, and no re-run happens from the fifth attempt of a run, whoever started the earlier attempts.
  A run that a newer push superseded, whose head is not its branch's head, or that comes from a fork is never revived. A second starved job gets its turn when a re-run's completion starts the workflow again, which a `GITHUB_TOKEN` re-run may not do. Once a run hits the cap, re-run it by hand.
- A host-specific or upstream-fragile check stays a signal. Pixel comparison (`visual`) and
  element-tree `golden` jobs run in the signal tier on iOS and Android.
- A new on-device lane starts as a signal.
- A PR that promotes a job to the gate states the runner slot minutes it adds per push.
  `python3` [`scripts/ci_queue_report.py`](../../scripts/ci_queue_report.py) prints queue wait, run time, and pass streak per job.
- Name each workflow and job with a plain phrase plus a parenthetical for the tool, such as
  `Web E2E (Playwright)`. Never use a bare word like `build`. Quote a `name:` that holds a colon.

### Approval settings

`main` needs one approval and every review thread resolved. Under `require_last_push_approval`, each
push needs a new approval from someone other than the pusher. That rule alone stops a merge on a
stale approval: `dismiss_stale_reviews_on_push` is `false`.

Keep `AUTO_APPROVE_ENABLED` unset unless every setting below holds:

| Setting | Why |
|---|---|
| `require_code_owner_review` is `true` in the ruleset | Without it, [`CODEOWNERS`](../../.github/CODEOWNERS) blocks nothing |
| The steering-committee team has write access | GitHub ignores a code owner without it |
| The `auto-approve` environment admits `main` alone and holds the variable `APPROVER_CLIENT_ID` and the secret `APPROVER_PRIVATE_KEY` | A repository secret would be readable from a pull request's own workflow |
| An [Actions policy](https://docs.github.com/en/actions/concepts/about-actions-policies) allows `pull_request_target` for `auto-approve.yml` alone | GitHub [blocks that event](https://docs.github.com/en/actions/reference/security/securely-using-pull_request_target#default-policy-for-pull_request_target) on public repositories by default, so every run would fail at startup |
| The repository allows auto-merge, and the App holds the permissions that [the setup guide](auto-approve-setup.md) lists | The App turns auto-merge on as it approves, and GitHub refuses it otherwise |
| The `no-automerge` label exists | A pull request cannot opt out without it |
| The App's slug equals `APPROVER_SLUG` in [`auto-approve.yml`](../../.github/workflows/auto-approve.yml) | The workflow finds the approvals to withdraw by that name |

When the approval job fails, re-run all jobs: it refuses a decision from an earlier attempt.

The merge queue ruleset is off, so a pull request merges without a run against the latest `main`. Two
pull requests that pass apart can then break `main` together. `ci.yml` runs on each push to `main`
and shows that break. The required workflows still answer `merge_group`, so an administrator can turn
the queue back on.

Before you turn it back on, check both points:

- The required-checks ruleset must keep excluding `refs/heads/gh-readonly-queue/**/*`. Otherwise
  GitHub refuses to create the queue's own branches. It then drops each pull request at once.
- One red required check drops a pull request. Two lanes broke for outside reasons on the first day.
  A package server refused the Android build's downloads, and a macOS job got no runner. Keep
  the queue off until neither cause can recur. Do not skip a lane on `merge_group` instead. Its
  required check would pass although no job ran, which [Required checks](#required-checks) forbids.

Give the App write access to pull requests and contents, and no ruleset bypass. GitHub does not
count an approval from an App that cannot push. The workflow narrows its token to pull requests.

### E2E lane selection

Each lane's `changes` job runs [`scripts/e2e_changes.py`](../../scripts/e2e_changes.py). `E2E_LANE` selects `ios`, `android`, or
`web`, and `E2E_TIER` selects `gate` or `signals`. The script diffs the PR against its merge base
and writes `relevant=true|false`.

- The shared run and codegen surface under `bajutsu/` triggers every lane.
  Periphery paths no lane exercises trigger none. A path in neither list triggers all lanes.
- `bajutsu run` goes through part of `bajutsu/serve/`: the job wrapper, job state, and logging.
  That part triggers every lane too. The rest of the package triggers the web lane alone.
- The Playwright generator triggers the web lane, the UI Automator generator the Android lane, and
  `record` both of them.
- Each lane also triggers on its own driver, environment and app, scenarios and workflow.
- A Markdown file outside `bajutsu/` triggers no lane, even in a folder a lane claims.
  Markdown under `bajutsu/` is package data, so the rules above still apply to it.
- A manual dispatch has no base commit and always counts as relevant.
- The signal tier runs every signal job on a schedule or a dispatch, or with the `e2e-signals` label.
  Without those, it runs the signal jobs whose own scenarios the PR touched.
- The iOS gate runs in tiers, to spare hosted macOS runners:

| Tier | When | Jobs |
|---|---|---|
| `full` | A PR that reaches the iOS-specific surface, or any merge queue entry | All six |
| `core` | A PR whose iOS-relevant changes are all shared code | `build`, `run` |
| `post-merge` | A push to `main` that is relevant to iOS | All but `run` |

- On a PR or queue entry, a scenario edit still skips the jobs that do not run that scenario.
- The iOS-specific surface is the lane's own files plus the iOS modules and harnesses that
  `_IOS_SPECIFIC_SHARED` lists in the script.
- A post-merge run diffs from the last green one.
- A post-merge run with an error opens its own Issue, labelled `e2e-signal-failure`. The response
  bullets below cover it. Dispatch `ios-e2e.yml`, not the signal workflow, to check a fix.
- The Issue closes when every job of a later post-merge run passes. A revert with no other iOS change
  leaves it open until such a run.
- Add the `e2e-signals` label to run all signal jobs before merge. Use it when a change reaches
  network capture, secret masking, or abnormal-exit detection.
- A nightly signal run with an error opens one Issue per platform labelled `e2e-signal-failure`.
- Treat an open one like a red `main`. Find the change in the listed commits, then fix or revert it.
- Record flakiness on the Issue with evidence. Confirm a fix by dispatching the signal workflow on
  `main`. Never close the Issue by hand.

## References

- [`Makefile`](../../Makefile)
- [`.github/workflows/`](../../.github/workflows/)
- [`.github/CODEOWNERS`](../../.github/CODEOWNERS)
- [`.githooks/pre-push`](../../.githooks/pre-push)
- [`scripts/coverage_floors.py`](../../scripts/coverage_floors.py)
- [`scripts/e2e_changes.py`](../../scripts/e2e_changes.py)
- [`scripts/lint_pr.py`](../../scripts/lint_pr.py)
- [`scripts/lint_docs.py`](../../scripts/lint_docs.py)
