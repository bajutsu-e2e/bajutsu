**Follow the PR up until CI is green and review is quiet.** The implementation transcript is dead
weight here, so each round's work runs in a fresh subagent and only its short summary comes back.
Use `gh api` (REST) throughout, never `gh pr` porcelain, except for review threads: those go
through GraphQL with `@@bagu.python@@ @@bagu.kit_dir@@/lib/review_threads.py`, and fall back to REST when it
exits with status 3 (GraphQL unavailable or refused).

**Pacing.** When the harness offers a subscription to PR activity (comments, reviews, CI results),
subscribe to the PR and run one round per delivered event; also schedule one fallback check per
expected wait, so a PR that goes silent still ends. Otherwise pace rounds with `/loop`: a short
interval while CI runs, a longer one while waiting on review.

**One round:**

1. **Check for a merge conflict.**
   `gh api repos/{owner}/{repo}/pulls/<PR> --jq '{mergeable, mergeable_state, head: .head.sha}'`.
   `mergeable: false` with state `dirty` means a conflict: stop and escalate. Never rebase or
   force-push from the loop. `null` means GitHub is still computing; treat it as no conflict yet.
2. **Run the `pr-followup` skill in a fresh subagent**, stating that no human is in the turn. It
   fixes CI and review findings, runs the gate, pushes once, replies to and resolves threads, and
   returns: what it changed, the head commit it pushed, the CI and review state, any pending
   `record-issue` draft (in a field of its own), and any escalation.
3. **Evaluate the stop conditions** from that summary and from REST:
   - CI: `gh api "repos/{owner}/{repo}/commits/<head-sha>/check-runs?per_page=100" --jq '.check_runs[] | {name, status, conclusion}'`.
   - Reviews: `gh api --paginate repos/{owner}/{repo}/pulls/<PR>/reviews --jq '.[] | {user: .user.login, state, commit_id}'`;
     a reviewer's latest `CHANGES_REQUESTED` is a standing veto.
   - Threads: `@@bagu.python@@ @@bagu.kit_dir@@/lib/review_threads.py list --pr <PR> --unresolved`; on
     status 3, judge from the comments alone.
   - Comments: `gh api --paginate repos/{owner}/{repo}/pulls/<PR>/comments` (inline) and
     `gh api --paginate repos/{owner}/{repo}/issues/<PR>/comments` (conversation). The AI review
     workflow's status comment starts with `<!-- @@review.ledger_namespace@@:`; its `sha=` names the
     head it covered and `running=` marks a review in progress.

**Stop when all of these hold:**

- every required check is green (when the only red check is one a human must satisfy, such as a
  required approval, report it as awaiting the human and stop);
- no reviewer's latest review is `CHANGES_REQUESTED` (when you answered every thread and the veto
  still stands, post one comment asking that reviewer to re-review, once per episode, and not again
  while your request is still the latest comment: GitHub clears the veto only when the same
  reviewer reviews again);
- no unresolved finding: every review comment has a reply stating its outcome, every thread the
  agent addressed is resolved (or, without GraphQL, listed for a human), the AI review has finished
  on the current head, and two consecutive rounds brought no new comment (one quiet round can race
  a reviewer in mid-comment).

**A head the AI review missed.** When the status comment's `sha=` does not name the head and no
`running=` appears, no review of the head landed: re-run the head's review workflow run once with
`gh api -X POST repos/{owner}/{repo}/actions/runs/<run-id>/rerun`. Do not re-run only the failed
jobs: a run the concurrency group cancelled has none. Never post a comment to request a review:
the push requests it, and `@claude review full` is the human's call.

**Resolving threads.** Replies go through REST
(`gh api repos/{owner}/{repo}/pulls/<PR>/comments/<comment-id>/replies -f body='…'`); resolving goes
through GraphQL, which REST cannot do:
`@@bagu.python@@ @@bagu.kit_dir@@/lib/review_threads.py resolve --thread <thread-id>`. Resolve only a thread
the agent addressed, fixed or answered with grounds, and never one that asks for a human decision.
When the tool exits with status 3, GraphQL is unavailable: the reply that states the outcome is the
record, and the final report lists the remaining threads, with links, for a human to resolve.

**Escalate (stop and hand to the human) on:** a merge conflict; a review comment that needs a
design or spec change; `CHANGES_REQUESTED` with no inline thread to act on; a failure
`investigate-ci-failure` leaves unclassified, or a known flake that fails again after one re-run; a
head the AI review has not covered after one re-run of its workflow.

**Cap.** Count idle rounds, rounds that change nothing and bring nothing to act on, in two kinds:
a round is *CI-wait* while any required check is not yet green, and *review-wait* otherwise. A
round that changes something or brings something to act on resets both counts. After
@@followup.ci_wait_limit@@ consecutive idle CI-wait rounds (CI stuck for a reason no round can fix)
or @@followup.review_wait_limit@@ consecutive idle review-wait rounds (a reviewer who has not
answered), stop and report the current state (CI, open threads, what awaits whom).

**Report.** Whether the PR is green and quiet, what each round changed, every escalation, and every
pending `record-issue` draft, deduplicated across rounds (each fresh subagent re-notices the same
finding). An approved draft resumes `record-issue` at filing, against the draft the human saw,
rather than drafting it again. Never mark the PR ready for review: that sign-off is the human's.
The loop covers the mechanical tail (CI fixes, replies); the merge decision and any rebase stay
with the human.
