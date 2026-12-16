---
name: pr-followup
model: sonnet
description: Fix CI failures and address review comments on an open PR, reply with grounds, and resolve conversations. One round of the follow-up loop, or run directly.
---

# PR follow-up

Fix CI failures and address review comments on an existing PR, scoped to the PR's branch. Run it
directly, or as one round of the *followup-loop* procedure, which hands these steps to a fresh
subagent each round and owns the conflict check, the stop conditions, and the cap.

Use `gh api` (REST) for every GitHub call except review threads. Threads are listed and resolved
through GraphQL with `@@bagu.python@@ @@bagu.kit_dir@@/lib/review_threads.py`, because REST has no route
that resolves one. Some sessions cannot reach GraphQL: when the tool exits with status 3, fall back
to REST for the rest of the round.

## Inputs

- A PR number, a branch name, or "the current PR" (find it with
  `gh api "repos/{owner}/{repo}/pulls?head=<owner>:<branch>&state=open" --jq '.[0].number'`).
- Whether a human is in the turn. A caller running unattended says so; an absent statement means
  attended. The statement matters only to the `record-issue` sub-step, which must never publish
  without approval.

## Steps

### 1. Assess the PR

```bash
gh api repos/{owner}/{repo}/pulls/<PR> --jq '{title, head: .head.ref, sha: .head.sha, mergeable_state}'
gh api "repos/{owner}/{repo}/commits/<sha>/check-runs?per_page=100" --jq '.check_runs[] | select(.conclusion == "failure") | {name, id, html_url}'
```

### 2. Fix CI failures

Classify before fixing: run the `investigate-ci-failure` skill on the PR. Guessing from a log costs
a CI cycle when a flake is read as a regression, and ships a defect when a regression is waved off.
Commit each fix here and push in step 5, so a round pushes once.

- **`gate-mechanical`**: run the fix command the report carries, then the gate, and commit.
- **`code-defect`**: find the root cause from the report's evidence, fix it on the branch, run the
  gate, and commit.
- **`known-flake`**: change no code. Re-run the failed jobs once
  (`gh api -X POST repos/{owner}/{repo}/actions/runs/<run-id>/rerun-failed-jobs`) and name the
  matched pattern in your summary, so a reader sees the re-run was reasoned, not reflexive. A second
  identical failure is no longer a flake: escalate it.
- **`unclassified`**: escalate, carrying what the investigation ruled out.

When the investigation appended a pattern to `.bagu/ci/known-failures.md`, fold that edit into this
round's commit.

### 3. Address review comments

List the review threads, then the inline comments and the conversation:

```bash
@@bagu.python@@ @@bagu.kit_dir@@/lib/review_threads.py list --pr <PR> --unresolved
gh api --paginate repos/{owner}/{repo}/pulls/<PR>/comments --jq '.[] | {id, in_reply_to_id, user: .user.login, path, line, body}'
gh api --paginate repos/{owner}/{repo}/issues/<PR>/comments --jq '.[] | {id, user: .user.login, body}'
```

The thread list gives each unresolved thread's node `id` and its first comment's `comment_id`, the
id replies go to. When it exits with status 3, GraphQL is unavailable: work from the REST comments
alone. A comment is open when its thread is unresolved and no reply after it states its outcome.
For each open comment:

1. Understand the request.
2. Fix every finding, in scope or not; answer a question instead of fixing it; decline a wrong
   finding with the reason. When you fix one, fix every instance of the same pattern in the diff:
   the next review pass reads only changed lines, so it never finds the copies you left.
   A large fix or a design change is not yours: escalate and leave the conversation open.
3. Run the gate.
4. Reply with the outcome and its grounds: the change (file, line, or commit), or the specific
   reason it does not apply. A bare "done" is not a reply.
   `gh api repos/{owner}/{repo}/pulls/<PR>/comments/<id>/replies -f body='<reply>'`
5. Resolve the thread once you addressed it, fixed or declined with grounds, so the open threads
   are exactly what still needs attention:
   `@@bagu.python@@ @@bagu.kit_dir@@/lib/review_threads.py resolve --thread <thread-id>`. Resolve only a
   thread you fixed or answered in this round. Never resolve one whose question is still open, one
   that asks for a human decision, or one you escalated. When the tool exits with status 3, list
   the thread in your summary, with its link, as answered and awaiting resolution by a human.

A finding you notice yourself is not left unanswered either: fix it when small, and hand it to
`record-issue` (below) when large or a design change.

### 4. Self-review

When step 2 or 3 changed anything, review before pushing. Skip this when nothing changed, such as a
round with green CI and no new comment.

@@include procedures/self-review.md@@

Four differences apply here: diff against the PR's remote branch (`git diff origin/<head-ref> --
<paths>`), after `git add -N` on any file this round created, so the review sees this round's
unpushed fixes wherever they landed; give the judge the PR's conversation too, so it does not
re-raise what a reply already settled; the pass is a verification pass, scoped to this round's
changes and to functional defects; and an escalation goes in this round's summary, since a
self-review finding has no PR thread. Run the gate after every fix.

### 5. Gate, push once, and report

@@include procedures/gate.md@@

Push the round's work as one `git push`: the AI review runs on every push and a new push cancels the
running one, so pushing commit by commit finishes no review. Separate commits within the one push
are fine. Do not post `@claude review` or any other request for a review: the push requests the
next pass. Never post `@claude review full` either: a review of the whole diff again is the
human's call.

Report: the pushed head commit, the fixes, the open work, any escalation, and any pending
`record-issue` draft in a field of its own.

## Record an out-of-scope finding

For each finding this PR should not carry, run the `record-issue` skill with the finding, its
context (file and line, a reproducing command), and, when the inputs said so, the statement that no
human is in the turn. Its confirmation step is not this skill's to waive. Attended, it files the
issue; report the URL. Unattended, it returns a draft; carry it as a **pending draft**, which is
deliberately not an escalation and never stops the loop: an incidental note must not hand an
otherwise healthy PR to the human.
A finding `record-issue` judged too large for an issue comes back marked as needing a design;
carry it the same way.

## Escalation

Stop and hand to the human, leaving the relevant conversation open, when:

- a review comment asks for a fundamental design change: summarize it, say why it needs the user's
  judgment, and ask how to proceed;
- a CI failure is `unclassified`, or a known flake fails again after one re-run: carry the patterns
  checked and the evidence read, so the human starts where the investigation stopped.

## What this skill does not do

- Rewrite large sections of code or make design decisions.
- Force-push or rebase. It pushes plain fix commits on top.
@@if pr.auto_merge_types@@
- Create PRs, or mark one ready for review. The loop or session that invoked this skill does that
  after the round returns, once every stop condition holds, by the auto-merge step of the skill that
  opened the PR.
@@else@@
- Create PRs, or mark one ready for review.
@@endif@@

## Extension points

None.
