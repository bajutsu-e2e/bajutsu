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
   git fetch origin --prune && git branch -r --list 'origin/@@branches.prefix@@*'
   ```

@@if pack:proposals@@
   Then list proposals under `@@proposals.dir@@/` that are accepted or partly implemented, with the
   `proposal-find` skill (statuses: @@proposals.statuses@@). Treat an issue labeled
   `@@proposals.tracking_label@@` as its proposal, not as a separate candidate.
@@endif@@
@@ext sources@@
2. **Drop what is taken.** An assigned issue, or one an open PR or branch already addresses, is
   someone else's.
3. **Filter** by the user's criteria when given (a label, an area, a size).
4. **Rank** by: what it unblocks; whether one session can finish it; how fresh its context is; and
   whether it shares an area with other candidates.
@@ext rank@@
5. **Present** three to five candidates, each with its id and title, a one-line rationale, and any
   blocker or dependency.
6. **Wait for the user's choice**, then recommend the skill that ships it:
@@if pack:proposals@@
   - a numbered proposal: `implement-proposal <id>`;
@@endif@@
   - a plain issue: `fix-issue #<N>`.

   That skill prepares its own topic worktree; when the user wants only the workspace first, point
   at `git-sync` with the topic.

## What this skill does not do

- Write code, create branches or worktrees, or open PRs.
- Assign issues or change any status.

## Extension points

| Point | What belongs there |
|---|---|
| `sources` | Other places candidates come from, each with the command that lists them and how a candidate from there is shipped: a roadmap kept outside the `proposals` pack, a backlog file, another tracker. |
| `rank` | Extra ranking criteria, as bullets: the project's current focus, or work it defers. |
