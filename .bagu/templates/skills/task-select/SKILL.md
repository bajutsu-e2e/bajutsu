---
name: task-select
model: sonnet
@@if pack:proposals@@
description: Rank candidate next tasks from open GitHub Issues and accepted proposals, checked against in-flight work. Use when the user asks what to work on next. Read-only; it never implements, branches, or opens PRs.
@@else@@
description: Rank candidate next tasks from open GitHub Issues, checked against in-flight work. Use when the user asks what to work on next. Read-only; it never implements, branches, or opens PRs.
@@endif@@
---

# Task selection

Survey the open work and recommend what to pick up next. This skill is read-only and advisory.

## Steps

1. **Gather candidates** through REST:

   ```bash
   gh api "repos/{owner}/{repo}/issues?state=open&per_page=50" \
     --jq '.[] | select(.pull_request | not) | {number, title, labels: [.labels[].name], assignees: [.assignees[].login], created_at}'
   gh api "repos/{owner}/{repo}/pulls?state=open&per_page=50" --jq '.[] | {number, title, head: .head.ref}'
   ```

@@if pack:proposals@@
   Then list proposals under `@@proposals.dir@@/` that are accepted or partly implemented, with the
   `proposal-find` skill (statuses: @@proposals.statuses@@). Treat an issue labeled
   `@@proposals.tracking_label@@` as its proposal, not as a separate candidate.
@@endif@@
2. **Drop what is taken.** An assigned issue, or one an open PR or branch already addresses, is
   someone else's.
3. **Filter** by the user's criteria when given (a label, an area, a size).
4. **Rank** by: what it unblocks; whether one session can finish it; how fresh its context is; and
   whether it shares an area with other candidates.
5. **Present** three to five candidates, each with its id and title, a one-line rationale, and any
   blocker or dependency.
6. **Wait for the user's choice**, then recommend the skill that ships it:
@@if pack:proposals@@
   - a numbered proposal: `implement-proposal <id>`;
@@endif@@
   - a plain issue: `fix-issue #<N>`.

## What this skill does not do

- Write code, create branches or worktrees, or open PRs.
- Assign issues or change any status.

## Extension points

None.
