---
name: pr-followup
model: sonnet
description: Fix CI failures, address review comments, reply with grounds, and resolve conversations after a PR is opened.
---

# PR follow-up

Fix CI failures and address review comments on an existing PR.
This is a **focused fix-and-reply** skill — scoped to the PR's branch.

Invoke it directly or as one iteration of the bounded follow-up described by
[`implement-be`](../../../.apm/skills/implement-be/SKILL.md). That workflow hands these steps to a fresh Agent-tool
subagent on each `/loop` iteration and drives the PR to quiet and green. Conflict checks, the `CHANGES_REQUESTED` stop
condition, and iteration backstops live in the outer workflow. These steps behave identically
whether run in a subagent or called directly.

## Inputs

The user provides one of:
- A PR number (`#NNN`)
- A branch name
- "the current PR" (use the current branch's PR)

A caller running these steps unattended also states that **no human is in the turn** —
[`implement-be`](../../../.apm/skills/implement-be/SKILL.md) step 12 states it when handing these steps to a
subagent. The statement changes nothing about the fix-and-reply work below; it reaches only the
[`record-issue`](../../../.apm/skills/record-issue/SKILL.md) sub-step, which cannot observe a human's presence itself
and must never publish an issue without approval. An absent statement means the turn is attended.

## Steps

### 1. Assess the PR state

```bash
gh pr view <PR> --json number,title,headRefName,statusCheckRollup,reviewDecision
gh pr checks <PR>
```

### 2. Fix CI failures (if any)

**Classify before fixing.** Run [`investigate-ci-failure`](../../../.apm/skills/investigate-ci-failure/SKILL.md) as a
sub-step, handing it this PR's number. It returns each failing check with a classification and the
evidence behind it. Reading `--log-failed` and fixing straight from it — what this step used to
do — works for a failure whose reason is printed in the log, and misleads on the on-device lanes,
where the diagnostics that explain a failure are uploaded as artifacts and never appear in that
output at all. Guessing there costs a full CI cycle when a host flake is read as a regression, and
ships a defect when a regression is waved off as the usual flake.

Then act on each classification. Commit each fix here, and leave the push to step 5, so one
iteration pushes once:

- **`gate-mechanical`** — run the fix command the report carries (`uv lock`, `make format`, or
  `make skills`), then `make check` and commit.
- **`code-defect`** — the original procedure: identify the root cause from the report's log excerpt,
  make the targeted fix on the PR's branch, run `make check` locally, commit.
- **`e2e-known-flake`** — do **not** change code. Ask for a re-run:
  ```bash
  gh run rerun --failed <run-id>
  ```
  Say in this iteration's summary which pattern matched, so a human reading the loop's output can
  see the re-run was reasoned rather than reflexive. A check that fails the same way after a re-run
  is no longer a flake — treat the second failure as `e2e-unclassified` and escalate.
- **`e2e-unclassified`** — escalate (see the Escalation section). Carry what the report ruled out,
  so the human starts where the investigation stopped.

If the sub-step recorded a newly confirmed pattern (its step 5), it edited
`.apm/skills/investigate-ci-failure/references/known-ci-failure-patterns.md` and re-ran
`make skills`. Fold **both** the source edit and the regenerated `.claude/skills/…` deployment into
the commit this iteration is already making — staging only one of the two leaves the trees
disagreeing, which `make lint-skills` fails on. The sub-step deliberately does not commit them
itself.

### 3. Address review comments

- List unresolved review comments:
  ```bash
  gh api repos/{owner}/{repo}/pulls/<PR>/comments --jq '.[] | select(.position != null) | {id, path, line: .original_line, body}'
  ```
- For each comment:
  1. Read the comment and understand the request.
  2. Fix every finding, a real defect or not, and even when it is outside this PR's scope. Answer a
     `question` finding rather than fixing it. Decline a finding that is wrong, with the reason. When the fix is large or changes a design, ask
     the human, leave the conversation open, and escalate. When you fix one, fix every instance of
     the same pattern in the diff, because the verification pass will not search unchanged lines.
  3. Run `make check` to verify.
  4. Reply to the comment stating the outcome and its grounds — the change you made (cite the
     file/line or commit), or, when you decline, the specific reason it does not apply. A bare
     "done" or 👍 is not a reply.
  5. **Resolve the conversation** — whether you fixed the comment or consciously declined it. Every
     answered comment gets both a reply and a resolved conversation, so the open conversations
     always reflect exactly what still needs attention. The only conversations left open are the
     undecided ones you escalate (see below); never resolve a comment whose question is still
     unanswered.
- A finding a review comment raised is fixed here, even outside this PR's scope. A finding **you
  notice yourself** — a defect or an improvement in code a comment merely passed by — is not a
  comment to leave unanswered either. Fix it when it is small. Hand it to the
  [`record-issue` sub-step](#record-an-out-of-scope-finding) below when it is large or a design change.

### 4. Self-review against the CI review contract

If step 2 or 3 made a change this iteration, mirror the CI "Claude review" workflow locally before
pushing, following [`ideation`](../../../.apm/skills/ideation/SKILL.md) step 5's
two-role procedure exactly — a review/plan pass that classifies findings and never edits, then an
implement pass that applies its instructions ([BE-0347](../../../roadmaps/BE-0347-bounded-ci-review-cycle/BE-0347-bounded-ci-review-cycle.md)) — as separate, freshly-spawned Agent-tool
subagents with non-overlapping instructions, judge-only and apply-only.
A follow-up fix takes verification passes under the contract: scoped to this iteration's changes,
posting functional defects and no prose-quality finding, repeated until one returns nothing to fix. Use `opus` for the
review/plan pass, and for the implement pass `sonnet` when the fix stays within `roadmaps/` or
`docs/`, `opus` when it touches product code. For a product-code fix the two land on the same
model, so it is the separate cold spawn, not a model difference, that keeps the judge from
patching its own finding. There are three differences from that procedure. First, give the
review/plan pass a local `git diff` against the
PR's remote branch instead of a fresh diff against `origin/main` — unlike `gh pr diff <PR>`, which
only shows what GitHub's remote head already has, a local diff sees this iteration's not-yet-pushed
fixes — and stage whatever step 2 or 3 touched first (`git add <paths>`), the same guard `ideation`
applies to its own new files, so a file this iteration newly introduced doesn't stay untracked and
skip the diff entirely. Second, don't scope that diff to `roadmaps/` — unlike `ideation`, whose
fixes only ever land there, this skill's fixes can land anywhere the CI failure or review comment
points to. Third, give the review/plan pass `gh pr view <PR> --comments` for the discussion (there
is a live PR here, unlike `ideation`'s pre-PR case), and route a review/plan escalation to this
skill's own Escalation section instead of `ideation`'s, reporting it directly in this iteration's
summary rather than leaving a review thread open, since there is no PR conversation to leave
unresolved for a self-review-only finding. Run `make check` after every fix, the same as steps 2
and 3.

This step catches a defect before the push. A defect the live review finds costs another push
([BE-0203](../../../roadmaps/BE-0203-claude-code-pr-review/BE-0203-claude-code-pr-review.md)). Skip the step when nothing changed this iteration. An example is a poll with green CI and
no new comment.

### 5. Push once and report

- **Push the iteration's work as one unit.** Collect the CI fixes and the review fixes, then run
  `git push` once. The "Claude review" workflow reviews every push, and a push cancels the review
  still running, so pushing commit by commit spends a run on each and finishes none. Separate commits
  are fine within the one push.
- Do not post `@claude review`. The push already requests the verification pass. That pass reads
  what changed since the last completed one. Never post `@claude review full` either; that override is the
  human's.
- Report the pushed head commit, the fixes, and the open work. Carry any **pending draft** the
  `record-issue` sub-step returned in a field of its own, kept separate from an escalation.

## Record an out-of-scope finding

Steps 2 through 4 regularly surface something worth fixing that this PR should not carry. Run
[`record-issue`](../../../.apm/skills/record-issue/SKILL.md) as a sub-step for each such finding, handing it the
finding, whatever supporting context exists (the file and line, a reproducing command, the
environment), and — when the Inputs above said so — the statement that no human is in the turn.
Follow that skill's steps unchanged: its step 4 confirmation is not this skill's to waive.

What comes back depends on whether a human is in the turn:

- **Attended** — the sub-step confirms with the invoker and files the issue. Report the resulting
  issue URL alongside what was fixed inline.
- **Unattended** — the sub-step files nothing. It returns a finished draft — or, for a finding its
  step 1 escalated, the finding marked as needing a roadmap item rather than an issue — which step 5
  carries in the summary's **pending-draft** field. A pending draft is deliberately **not** an escalation: the
  escalations below stop the loop and hand the pull request to the human, and an incidental
  out-of-scope note should never do that to an otherwise-healthy follow-up loop. The human sees the
  draft when the loop reports, and approves it on a later turn.

## Escalation

Escalate, rather than pressing on, when step 2's classification comes back **`e2e-unclassified`**: the failure matched no
known pattern and the run history could not call the scenario flaky either. Guessing from there is
the failure mode the classification exists to prevent, and a re-run of a genuine regression only
spends another CI cycle to fail the same way. Carry what the investigation ruled out — the patterns
checked, the artifacts read, and whether the history was merely too thin (`unproven`) rather than
contradicting the flake reading — so the human continues the investigation instead of restarting it.

If a review comment asks for a **fundamental design change** (new approach,
architectural rethink, or trade-off the user should weigh), do NOT attempt the
fix. Instead:
- Summarize the request
- Explain why it needs the user's judgment
- Ask the user how to proceed with the redesign
- Leave the review conversation unresolved until the user decides — this is the one exception to
  the resolve-every-answered-comment rule in step 3.

## What this skill does NOT do

- Rewrite large sections of code
- Make design decisions on behalf of the user
- Force-push or rebase (push incremental fix commits)
- Create new PRs
