---
name: cleanup
model: haiku
description: Remove worktrees and branches whose work has merged, after explicit confirmation. Use when the user asks to clean up stale worktrees or branches.
---

# Worktree and branch cleanup

Remove worktrees and branches whose work has already landed. The skill is destructive with
confirmation, and it never writes code.

`git branch --merged` and ancestry alone cannot tell finished work from work that never started: a
branch just created from the default branch, with nothing committed yet, *is* the default branch,
so it looks merged while a live session is using it. Only a merged PR shows the work was delivered.

## Steps

1. **Audit.** `git fetch origin --prune`, then for each entry of `git worktree list --porcelain`
   decide `REMOVABLE` or `KEEP`. A worktree is removable only when **every** check below passes;
   each fails closed, so a check you cannot complete means `KEEP`.
   - It is neither the main checkout nor the worktree this session runs in.
   - It carries no lock (`locked` in the porcelain output; a live agent session writes one).
   - It exists, is not `prunable`, and its `HEAD` is on a branch, not detached.
   - `git -C <path> status --porcelain` prints nothing.
   - Nothing under it changed in the last 180 minutes:
     `find <path> -path '*/.git' -prune -o -mmin -180 -print | head -1` prints nothing. A live
     session's tree is clean between edits, so modification time is what shows it is still there.
   - Its branch has a merged PR whose head is the branch tip:
     `gh api "repos/{owner}/{repo}/pulls?state=closed&head=<owner>:<branch>" --jq '.[] | select(.merged_at) | .head.sha'`
     prints the output of `git rev-parse <branch>`.
2. **Show the audit and ask.** Quote each `REMOVABLE` entry's path and branch. Never describe a
   worktree by its directory name alone: the name often belongs to an older topic than the branch
   inside. Wait for an explicit yes in this conversation; an earlier yes never carries over.
3. **Remove each confirmed worktree, one at a time**, re-running the checks first:
   `git worktree remove <path>`, then `git branch -d <branch>`. When `-d` refuses because the PR
   was squash-merged, report it; delete with `-D` only after the user confirms that branch by name.
   A refusal is an answer: never pass `--force`, and never widen the staleness window to get past
   one.
4. **Prune** stale metadata: `git worktree prune`.
5. **Report** what was removed, and what was kept and why.

## What this skill does not do

- Remove a worktree any session may be using, or one with uncommitted work.
- Delete a branch whose work has not landed in a merged PR.
- Write code, run tests, or create PRs.

## Extension points

None.
