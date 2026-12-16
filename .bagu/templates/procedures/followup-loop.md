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
rather than drafting it again.

@@if pr.auto_merge_types@@
**Hand over to auto-merge.** Do this when every stop condition holds, no escalation is open, and the
PR is one you opened against `@@project.default_branch@@` whose title type is one of
@@pr.auto_merge_types@@. A missing approval does not hold this step back: auto-merge waits for it.

1. Read the live PR. Go on only when `base` is `@@project.default_branch@@`, its title type still
   qualifies, and `head` is the commit whose checks and review you evaluated. On any other base, the
   branch rules that hold the merge may not apply.

   ```bash
   gh api repos/{owner}/{repo}/pulls/<PR> --jq '{title, state, draft, base: .base.ref, head: .head.sha, node_id}'
   ```

@@if pr.all_ready@@
2. Confirm that step 1 reported `draft: false`. Stop on a draft: the human asked for it, so it stays
   one, without auto-merge.
@@else@@
2. Mark the PR ready, unless step 1 reported `draft: false`. REST cannot do this, so it goes through
   GraphQL.

   ```bash
   gh api graphql -f id='<node_id>' -f query='mutation($id: ID!) {
     markPullRequestReadyForReview(input: {pullRequestId: $id}) { pullRequest { isDraft } } }'
   ```
@@endif@@
@@if pr.ready_reviewers@@

   Then read who is already requested, whether the rules of the PR's base branch want a new approval
   after each push, and each reviewer's latest verdict with the commit it is for.

   ```bash
   gh api repos/{owner}/{repo}/pulls/<PR>/requested_reviewers --jq '[.users[].login, .teams[].slug]'
   gh api repos/{owner}/{repo}/rules/branches/<base> --jq \
     'any(.[]; .type == "pull_request" and .parameters.require_last_push_approval)'
   gh api --paginate 'repos/{owner}/{repo}/pulls/<PR>/reviews?per_page=100' --jq \
     '[.[] | select(.state != "COMMENTED")] | group_by(.user.login) | map(last)[]
      | select(.state == "APPROVED") | [.user.login, .commit_id] | @tsv'
   ```

   When the second command prints `true`, or you cannot read the rules, only an approval of `head`
   counts. When it prints `false`, an approval of an earlier commit counts too.

   Then request each of @@pr.ready_reviewers@@, except one that is already requested or whose
   approval counts: asking a reviewer again marks their review as pending. Judge each entry on its
   own. An approval from anyone else, a bot included, is no reason to skip, because the branch rules
   may need this reviewer's.

   - A user login is compared as it is, and goes in `reviewers[]`.
   - An `org/team` entry is compared by the part after the slash, and goes in `team_reviewers[]` by
     that part. The team has approved when one of its members has an approval that counts
     (`gh api --paginate orgs/<org>/teams/<team-slug>/members --jq '.[].login'`). When you cannot read
     the members, request the team.

   ```bash
   gh api repos/{owner}/{repo}/pulls/<PR>/requested_reviewers \
     -f 'reviewers[]=<login>' -f 'team_reviewers[]=<team-slug>'
   ```
@@endif@@

3. Enable auto-merge at once, without waiting for an approval. `expectedHeadOid` refuses a head you
   did not evaluate.

   ```bash
   gh api graphql -f id='<node_id>' -f head='<head>' -f query='mutation($id: ID!, $head: GitObjectID!) {
     enablePullRequestAutoMerge(input: {pullRequestId: $id, expectedHeadOid: $head, mergeMethod: MERGE}) {
       pullRequest { autoMergeRequest { enabledAt } } } }'
   ```

When a call fails, stop and report its error to the human. Never merge the PR directly in its
place: a direct merge can bypass the branch rules that auto-merge waits for. Report what the PR
still waits for.

@@if pr.all_ready@@
Never mark a draft ready for review, and never enable auto-merge on any other PR: both are the
human's.
@@else@@
Never mark any other PR ready for review, and never enable auto-merge on it: both are the human's.
@@endif@@
Any rebase stays with the human too.
@@else@@
Never mark the PR ready for review: that sign-off is the human's.
The loop covers the mechanical tail (CI fixes, replies); the merge decision and any rebase stay
with the human.
@@endif@@
