---
name: git-sync
model: haiku
description: Fetch the default branch, rebase the current branch onto it, and optionally prepare a topic worktree. Use for repository synchronization and worktree setup only.
---

# Git sync and worktree preparation

Bring the checkout up to date and, when a topic is given, set up an isolated worktree for it. This
skill runs commands only: no design decisions, no code changes.

## Steps

1. **Fetch and rebase.**

   ```bash
   git fetch origin
   git rebase origin/@@project.default_branch@@
   ```

   On a conflict, report it and stop. Never resolve it automatically.
2. **Prepare a worktree (when a topic is given).**

@@include procedures/worktree.md@@
@@ext worktree@@

3. **Report** the current branch, the HEAD commit, and the worktree path when one was created.

## What this skill does not do

- Write code, run the gate or tests, or create commits or PRs.
- Resolve merge conflicts.

When the user wants to go on to implementation, point at the skill that fits (`fix-issue`, or
`task-select` to choose).

## Extension points

| Point | What belongs there |
|---|---|
| `worktree` | Bullets added to the worktree step: options of the project's worktree command (for example a branch prefix for a human's own branch) and when to pass them. |
