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

@@if commands.cleanup@@
## Steps

**Decide nothing yourself.** `@@commands.cleanup@@` holds every guard listed under *What the guards
refuse*, refuses on its own, and is the only way this skill touches a worktree or a branch. Do not
run `git worktree remove` or `git branch -d` / `-D` directly, and do not reason from
`git worktree list` or `git branch --merged` about what is safe to delete.

1. **Audit.** `@@commands.cleanup@@` prints every worktree with its path, its branch, and a
   `REMOVABLE` or `KEEP` verdict with the reasons. It changes nothing.
2. **Show the audit as it stands and ask.** Quote the command's own path and branch lines for each
   `REMOVABLE` entry. Never describe a worktree by its directory name alone: the name often belongs
   to an older topic than the branch inside. Wait for an explicit yes in this conversation; an
   earlier yes never carries over.
3. **Remove each confirmed worktree, one at a time:** `@@commands.cleanup@@ --remove <path>`. It
   re-checks every guard first, so it refuses a worktree that became busy since the audit. A
   refusal is an answer: report it and move on. Never work around it by running git directly, by
   passing `--force`, or by widening the staleness window.
4. **Prune** stale metadata: `git worktree prune`.
5. **Report** what was removed, and what was kept and why.
@@else@@
## Steps

1. **Audit.** `git fetch origin --prune`, then for each entry of `git worktree list --porcelain`
   decide `REMOVABLE` or `KEEP` against every guard under *What the guards refuse*. Take the branch
   from the porcelain output, never from the directory name.
2. **Show the audit and ask.** Quote each `REMOVABLE` entry's path and branch. Never describe a
   worktree by its directory name alone: the name often belongs to an older topic than the branch
   inside. Wait for an explicit yes in this conversation; an earlier yes never carries over.
3. **Remove each confirmed worktree, one at a time**, re-running every guard first, so a worktree
   that became busy since the audit is kept: `git worktree remove <path>`, then
   `git branch -d <branch>`. When `-d` refuses because the PR was squash-merged, report it; delete
   with `-D` only after the user confirms that branch by name. A refusal is an answer: never pass
   `--force` (git's own refusal of a dirty tree is the last guard), and never widen the staleness
   window to get past one.
4. **Prune** stale metadata: `git worktree prune`.
5. **Report** what was removed, and what was kept and why.
@@endif@@

## What the guards refuse

A worktree is removable only when **every** check below passes. Each fails closed: a check you
cannot complete (no `gh`, no authentication, an answer you cannot parse) means `KEEP`.

- It is neither the main checkout nor the worktree this session runs in. Compare resolved paths
  (`pwd -P`), not the strings `git worktree list` prints.
- It carries no lock (`locked` in the porcelain output; a live agent session writes one).
- Its directory exists and is not `prunable` (a missing directory is for `git worktree prune`, not
  for removal), and its `HEAD` is on a branch, not detached.
- It has no uncommitted or untracked changes: `git -C <path> status --porcelain` prints nothing.
- Nothing under it changed within the staleness window, 180 minutes:
  `find <path> \( -name .git -o -name node_modules -o -name .venv \) -prune -o -type f -mmin -180 -print | head -1`
  prints nothing. Skip dependency and build directories like these, whose times reflect an install
  rather than a person. A live session's tree is clean between edits, so modification time is what
  shows it is still there.
- It has no unpushed or undelivered commits: its branch has a merged PR whose head is the branch
  tip, so every local commit is one the PR delivered.
  `gh api "repos/{owner}/{repo}/pulls?state=closed&head=<owner>:<branch>" --jq '.[] | select(.merged_at) | .head.sha'`
  prints the output of `git rev-parse <branch>`.

## What this skill does not do

- Remove a worktree any session may be using, or one with uncommitted or unpushed work.
- Delete a branch whose work has not landed in a merged PR.
- Write code, run tests, or create PRs.

## Extension points

None.
