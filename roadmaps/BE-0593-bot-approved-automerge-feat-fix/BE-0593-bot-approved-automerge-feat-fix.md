**English** · [日本語](BE-0593-bot-approved-automerge-feat-fix-ja.md)

# BE-0593 — Bot-approved auto-merge for feat and fix pull requests

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0593](BE-0593-bot-approved-automerge-feat-fix.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0593%22) |
| Implementing PR | [#3126](https://github.com/bajutsu-e2e/bajutsu/pull/3126), [#3129](https://github.com/bajutsu-e2e/bajutsu/pull/3129) |
| Topic | Contributor workflow |
| Related | [BE-0144](../BE-0144-automerge-stale-approval-race/BE-0144-automerge-stale-approval-race.md), [BE-0230](../BE-0230-hands-free-implement-review-loop/BE-0230-hands-free-implement-review-loop.md) |
<!-- /BE-METADATA -->

## Introduction

Every pull request to `main` waits for a human approval, even after the gate turns green and the
author resolves every review thread. For feature and bug-fix work, that approval adds latency but no verdict:
the gate already decides whether the change is correct.

We propose that a dedicated, least-privilege GitHub App approve every eligible `feat` and `fix` pull
request, and that the agent enable GitHub's native auto-merge once the pull request is green and
quiet. The pull request then merges with no human action. Three guards bound the change:

- **The approval is a formality.** A deterministic rule grants the approval, never a model. The
  required checks are the verdict, and merging also needs every review thread resolved.
- **Human-owned paths stay human.** A `CODEOWNERS` file and the ruleset's code-owner review keep
  every change to the gate, the workflows, and the agent rules behind a human approval. GitHub
  enforces this rule, not our workflow.
- **The App key cannot leak to a pull request.** The key lives in an environment that `main` alone
  can read. The App bypasses no ruleset, so even a leaked key could not push to `main` or skip a
  required check.

## Motivation

The ruleset "Needs all resolved" requires one approving review on `main`, with
`require_last_push_approval: true`. Every new push needs a fresh approval from someone other
than the pusher. The ruleset cannot condition that rule on the kind of pull request.

Agents already carry feature and fix work to the end. `implement-proposal` and `fix-issue` open the
pull request, and `pr-followup` drives it until CI is green and review is quiet
([BE-0230](../BE-0230-hands-free-implement-review-loop/BE-0230-hands-free-implement-review-loop.md)).
The last step stays manual: a human marks the draft ready, approves it, and merges it.
[BE-0230](../BE-0230-hands-free-implement-review-loop/BE-0230-hands-free-implement-review-loop.md)
kept that step on purpose, as a final sign-off before the merge queue. This proposal reverses that
decision for `feat` and `fix` pull requests alone, because their verdict already comes from the
gate. The project's first prime directive says pass or fail comes from machine-checkable
assertions. A human glance at a green pull request adds no assertion.

We accept one consequence of that reasoning. Once the human sign-off goes, the required checks
alone deliver a verdict from outside the agent. The follow-up loop replies to AI review findings
and resolves those threads itself, and the `ai review` job does not run on `merge_group`, so it
cannot be a required check. An AI finding the agent judged addressed can reach `main` unread. Thread resolution stays a mechanical tail, and the gate alone decides.

Dropping the approval rule outright does not fit either. Pull requests that change docs alone,
proposals, and CI still need a human reader, and the ruleset treats every kind of pull request alike.

**The observable outcome.** Consider a `feat` or `fix` pull request that touches no human-owned
path. Once its required checks pass and its author resolves the threads, it merges with no human
click. Its history shows the approver App's approval on the head commit, and GitHub records the
agent's user as the merger. A pull request that also edits a workflow or an `AGENTS.md` still waits for a
steering-committee approval.

## Detailed design

The work splits into six units. Units 1, 2, and 5 change repository settings, which need an
administrator; the others land in pull requests.

### Unit 1 — A dedicated approver App

An administrator creates a GitHub App, for example `bajutsu-approver`, with these settings:

| Setting | Value | Why |
|---|---|---|
| Repository permissions | Pull requests: write; Metadata: read | Posting a review needs these |
| Contents permission | write | GitHub does not count an approval from an App that cannot push |
| Installation | this repository alone | A leaked key reaches nothing else |
| Ruleset bypass | none | An approval never skips a required check |

We do not reuse `bajutsu-automation-bot` (Integration 4178537). That App bypasses both the "Needs
all green" and the "Needs all resolved" rulesets, and its key is a repository secret.

With the Contents permission, a leaked key could push to a branch other than `main`, or merge a pull
request that already meets every rule. The rulesets still guard `main`, because the App bypasses
none of them. The workflow also narrows its token to the Pull requests permission.

The App's private key belongs in an environment named `auto-approve`, never in repository secrets.
Its client ID is no secret, and is a variable in the same environment. The environment's deployment branches allow `main` alone. A `pull_request` run from a
same-repository branch receives repository secrets, so a pull request could add a workflow that
reads such a secret. That run's ref is `refs/pull/<N>/merge`, which the environment refuses. A
`pull_request_target` run's ref is `main`, which the environment accepts.

### Unit 2 — Code-owner review for human-owned paths

A new `.github/CODEOWNERS` assigns these paths to `@bajutsu-e2e/steering-committee`:

| Path | Why a human must read it |
|---|---|
| `.github/` (including `CODEOWNERS`) | Workflows, the approver itself, and the PR rules |
| `.bagu/`, `.apm/`, `.claude/`, `apm.yml`, `apm.lock.yaml`, `**/AGENTS.md` | Agent rules and the generators that write them |
| `Makefile`, `scripts/`, `tools/`, `.githooks/`, `coverage-floors.json`, `maestro-compat-floors.json`, `.gitleaks.toml`, `eslint.config.mjs`, `pyproject.toml` | The gate's steps and the scripts behind them, its floors, and its lint, secret-scan, and type-check settings |
| `**/CLAUDE.md`, `.mcp.json`, `**/ruff.toml`, `mypy.ini`, `GNUmakefile`, and the other files a tool reads before the ones above | None exists today, and adding one would override an owned rule |
| `uv.lock` | The gate cannot tell a swapped dependency from a routine upgrade |

GitHub ignores a code owner without write access, and the team holds only the read role. An
administrator therefore grants the team the write role first, then sets
`require_code_owner_review: true` on "Needs all resolved". A GitHub App
cannot be a code owner, so the approver's review never satisfies those paths. A `feat` pull request
that also touches `Makefile` waits for a human, whatever the approver workflow decides.

`roadmaps/` stays outside `CODEOWNERS`. An implementation pull request edits its proposal's status
and progress in the same change, and that edit must not block the automatic lane.

### Unit 3 — The approval workflow

A new `.github/workflows/auto-approve.yml` runs on these `pull_request_target` events:

- `opened` and `reopened`
- `synchronize` and `edited`
- `labeled` and `unlabeled`
- `ready_for_review` and `converted_to_draft`

The workflow checks out no code and reads the pull request through the API alone, so a pull request
cannot change the rule that judges it.

A pull request is eligible when every condition below holds:

1. The pull request is no draft, and its base is `main`.
2. Its head branch lives in this repository, not a fork.
3. Its author association is `OWNER`, `MEMBER`, or `COLLABORATOR`.
4. Its title matches `^(\[BE-\d{4}\] )?(feat|fix)\(`. The PR title lint already enforces the
   conventional form.
5. It carries no `no-automerge` label.
6. The repository variable `AUTO_APPROVE_ENABLED` is `true`. Clearing the variable turns the lane
   off without a commit. The variable stays unset until Unit 2's `require_code_owner_review` is
   live, so the lane never runs ahead of its guard.

For an eligible pull request, the job runs in the `auto-approve` environment, mints an installation
token, and posts an `APPROVE` review pinned to the head SHA it judged. A push that lands while
the job runs leaves that approval on an older commit, and `require_last_push_approval` ignores it.
The next `synchronize` event approves the new head.

For an ineligible pull request that already holds an approval from the approver App, the job
dismisses that approval. For example, a retitle from `feat` to `docs` withdraws the approval
instead of leaving a stale one.

The rule is deterministic and runs no model, so the change keeps the first prime directive.

### Unit 4 — The agents mark ready and enable auto-merge

Today two generated rules forbid this step:

- `.bagu/templates/procedures/followup-loop.md` says "Never mark the PR ready for review: that
  sign-off is the human's." and "the merge decision and any rebase stay with the human". The switch
  gates both clauses. `implement-proposal` and `fix-issue` include this shared procedure, which also
  holds the green-and-quiet stop condition.
- `.bagu/templates/agents/github-AGENTS.md` says "The human decides when it goes ready."

No `.bagu/ext/` extension point reaches either rule, and `pr-followup` declares none. The change
starts upstream, in bagu itself (`bajutsu-e2e/bagu`), as a configuration switch:

```toml
[pr]
auto_merge_types = ["feat", "fix"]   # default: [] keeps today's behavior
```

When the follow-up loop reaches its stop condition on a pull request whose title type is in
`pr.auto_merge_types`, it takes two steps instead of reporting to the human:

1. Marks the draft ready (the GraphQL `markPullRequestReadyForReview` mutation, which `gh pr ready`
   runs).
2. Enables auto-merge with the merge method (the GraphQL `enablePullRequestAutoMerge` mutation,
   which `gh pr merge --auto` runs).

The loop does not wait for the approval between the two steps. Marking the draft ready emits the
`ready_for_review` event, Unit 3 approves on that event, and auto-merge waits for the approval as
for any other merge rule. The generated `github-AGENTS.md` row for implementation work reads from the
same switch, so the written rule and the loop agree.

The agent acts with the user's identity. GitHub performs an auto-merge as the account that enabled
it, so the merge push to `main` triggers `push` workflows such as the proposal-id allocator. A merge
by `GITHUB_TOKEN` would not trigger them. For every type outside the list, the stop condition stays
a report to the human, as in
[BE-0230](../BE-0230-hands-free-implement-review-loop/BE-0230-hands-free-implement-review-loop.md).

The unit lands in two steps:

1. A bagu release adds `pr.auto_merge_types` with an empty default, so other projects see no change.
2. This repository runs `uv run python .bagu/sync.py upgrade --to <tag>`, sets
   `auto_merge_types = ["feat", "fix"]` in `.bagu/config.toml`, and runs
   `uv run python .bagu/sync.py sync`. Unit 2 makes that pull request wait for a human approval,
   which is the intended path for a rule change.

### Unit 5 — Turn on the merge queue

**Withdrawn.** The queue ran for part of one day and is off again. It first dropped
[#3132](https://github.com/bajutsu-e2e/bajutsu/pull/3132) twice because the required-checks ruleset
covered the queue's own branches. Excluding those branches fixed that. The second cause stays. One red required check drops a pull
request from it, and the on-device lanes can go red for reasons outside the change. In the one run
that reached the checks, a package server answered the Android build with "Too Many Requests", and a
macOS job got no runner. A pull request recovers from such a failure through a re-run, but the queue
drops its entry first. Auto-merge needs
no queue: it merges once the requirements hold. The risk below stays open, and `ci.yml` on `main`
shows such a break after the fact. The original plan follows.

The required-checks rule sets `strict_required_status_checks_policy: false`, so a pull request can
merge without testing against the latest `main`. Two auto-merged pull requests that pass apart can
break `main` together. An administrator turns on the existing "Use merge queue" ruleset,
which is off today. The workflows behind all six required checks already run on `merge_group`. With the queue
on, enabling auto-merge enqueues the pull request once its requirements hold.

### Unit 6 — Documentation

- `docs/contributing/pull-requests.md` describes the automatic lane: which pull requests qualify,
  the code-owner paths, the `no-automerge` label, and the `AUTO_APPROVE_ENABLED` switch.
- `docs/contributing/gate-and-ci.md` lists the approver workflow and states that the merge queue is off.
- [BE-0144](../BE-0144-automerge-stale-approval-race/BE-0144-automerge-stale-approval-race.md)'s
  confirmation log recorded `dismiss_stale_reviews_on_push: true`; the live ruleset now reads
  `false`. `docs/contributing/gate-and-ci.md` states that `require_last_push_approval` alone closes the race, since each
  push needs a fresh approval.

**Glossary.** One new term goes into `docs/reference/glossary-tooling.md` once Unit 3 ships:
*approver App*, the least-privilege GitHub App that approves eligible `feat` and `fix` pull requests,
letting auto-merge land them on a green gate.

## Alternatives considered

| Alternative | Verdict |
|---|---|
| Drop the approval rule and add a required "merge policy" check that passes for `feat` and `fix` and asks for a human approval otherwise | Rejected. It reimplements review rules in a workflow, while `CODEOWNERS` lets GitHub enforce the human-owned paths |
| Approve with `GITHUB_TOKEN` | Rejected. It needs the "Allow GitHub Actions to approve pull requests" setting, which lets any workflow approve, and a merge by `GITHUB_TOKEN` triggers no `push` workflow |
| Reuse `bajutsu-automation-bot` | Rejected. It bypasses the rulesets, and its key is a repository secret that a pull request can read |
| Merge directly with an identity that bypasses the rulesets | Rejected. A bypass skips the required checks, the one verdict this proposal relies on |
| Keep the human sign-off of [BE-0230](../BE-0230-hands-free-implement-review-loop/BE-0230-hands-free-implement-review-loop.md) | The status quo. Rejected for `feat` and `fix`, because the sign-off adds latency and no verdict |
| Write a project-local skill outside bagu for Unit 4 | Rejected. The generated rules would keep forbidding the step the skill takes, and two contradicting rules confuse every agent |
| Add `roadmaps/` or dependency files to `CODEOWNERS` | Rejected for `roadmaps/`, which every implementation edits. `pyproject.toml` stays human-owned for its lint settings, at the cost of human review for new dependencies |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — Create the approver App and the `auto-approve` environment (administrator)
- [x] Unit 2 — Add `CODEOWNERS` and require code-owner review (pull request, then administrator)
- [x] Unit 3 — Add the `auto-approve.yml` workflow
- [x] Unit 4 — Add `pr.auto_merge_types` to bagu, then upgrade and set it to `feat` and `fix`
- [x] ~~Unit 5 — Enable the "Use merge queue" ruleset (administrator)~~
  - Tried, then withdrawn: the queue drops a pull request when a check fails for an outside reason.
- [x] Unit 6 — Update the contributor docs and the glossary

Log:

- [#3126](https://github.com/bajutsu-e2e/bajutsu/pull/3126) — Units 3 and 6 landed, with the `CODEOWNERS` file of Unit 2. Unit 2 stays open until an
  administrator grants the team the write role and requires code-owner review. Two points differ
  from the first design: `CODEOWNERS` also names `uv.lock` and the files that would override an owned
  setting, and the approval is pinned to the head the run judged instead of the head in the event.
- [#3129](https://github.com/bajutsu-e2e/bajutsu/pull/3129) — Unit 4 landed: the kit has `pr.auto_merge_types`
  ([#3127](https://github.com/bajutsu-e2e/bajutsu/pull/3127) brought the release that knows it), and it is set to
  `feat` and `fix`. The administrator steps are done too: the App and its environment (Unit 1), the
  team's write role and the code-owner review (Unit 2), and the merge queue (Unit 5). Auto-merge
  turned on by an administrator's account waited for the missing approval
  ([#3130](https://github.com/bajutsu-e2e/bajutsu/pull/3130)). The lane starts when an administrator sets
  `AUTO_APPROVE_ENABLED`.
- [#3133](https://github.com/bajutsu-e2e/bajutsu/pull/3133) — Corrected Unit 1 after the first live runs. The design
  withheld the Contents permission, and GitHub then left the App's approval out of the required
  count. The App now has Contents: write, and the approval on
  [#3132](https://github.com/bajutsu-e2e/bajutsu/pull/3132) counted at once. Two more settings turned out to
  be needed: an Actions policy that allows `pull_request_target` for `auto-approve.yml`, and the
  App's client ID in place of its App ID ([#3131](https://github.com/bajutsu-e2e/bajutsu/pull/3131)).
- [#3134](https://github.com/bajutsu-e2e/bajutsu/pull/3134) — Made the approver App fold its five most recent
  earlier reviews as outdated once it posts a new approval, since each push needs its own approval and
  GitHub cannot delete a submitted review. Added one comment that states why a person must approve — an
  ineligible title, or a change to a path `CODEOWNERS` covers — which the App edits in place and
  removes once no reason applies.
- [#3140](https://github.com/bajutsu-e2e/bajutsu/pull/3140) — Withdrew Unit 5 and turned the merge queue off. The queue
  dropped [#3132](https://github.com/bajutsu-e2e/bajutsu/pull/3132) twice because the required-checks ruleset
  covered the queue's own branches, and once because an Android build could not download its packages.
- [#3170](https://github.com/bajutsu-e2e/bajutsu/pull/3170) — Widened the approver App's title match from `feat`
  and `fix` alone to `chore`, `refactor`, `test`, and `perf` too, so only `ci` and `docs` still wait for a
  person; `pr.auto_merge_types` grew to the same six types. The App's comment now lists the `CODEOWNERS`
  files a code-owner review request covers, up to 30 names.
- [#3176](https://github.com/bajutsu-e2e/bajutsu/pull/3176) — Stopped the approver App from contradicting itself
  on a pull request that touches a `CODEOWNERS` path: it used to approve while a second comment said a
  steering-committee approval was still needed. The App now withholds its approval, and dismisses one it
  already gave, while GitHub's code-owner review request stays open, and keeps one comment that states
  either answer. A changed answer replaces that comment instead of editing it, so a push adds no second
  copy.
- [#3193](https://github.com/bajutsu-e2e/bajutsu/pull/3193) — Had the approver App turn on GitHub's native
  auto-merge itself, ahead of posting its approval, since GitHub refuses auto-merge on a pull request
  that can already merge. A failure to enable it only warns and never blocks the approval. The App
  disarms auto-merge again only when it withdraws an approval for the `no-automerge` label.

## References

- GitHub Docs, "About code owners": a GitHub App cannot be a code owner.
- GitHub Docs, "Automatically merging a pull request": the merge runs as the account that enabled
  auto-merge.
- GitHub Docs, "Managing environments for deployment": deployment branch rules limit which refs can
  read an environment's secrets.
- [BE-0144](../BE-0144-automerge-stale-approval-race/BE-0144-automerge-stale-approval-race.md) —
  the stale-approval race and the last-push rule.
- [BE-0230](../BE-0230-hands-free-implement-review-loop/BE-0230-hands-free-implement-review-loop.md)
  — the green-and-quiet stop condition this proposal extends.
