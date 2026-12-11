**Work on a topic branch in its own worktree.** Never edit the default branch
(`@@project.default_branch@@`) or a checkout another session may be using.

- When this session already sits in a worktree under `@@branches.worktree_dir@@/` on a
  `@@branches.prefix@@…` branch for this topic, stay there. Create a second worktree only when the
  user asks for one.
@@if branches.worktree_command@@
- Otherwise create one with the project's own command, replacing `{topic}` with the topic slug:

  ```bash
  @@branches.worktree_command@@
  ```

  It creates the `@@branches.prefix@@<topic>` branch from the latest default branch. Work in the
  directory it prints. Never invent an ad-hoc `git worktree add` path in its place: the command
  is where the project keeps its worktree layout.
@@else@@
- Otherwise create one from the latest default branch, naming the branch for the topic:

  ```bash
  git fetch origin
  git worktree add -b @@branches.prefix@@<topic> @@branches.worktree_dir@@/<topic> origin/@@project.default_branch@@
  cd @@branches.worktree_dir@@/<topic>
  ```

@@endif@@
@@if commands.setup@@
- Bootstrap the fresh worktree with `@@commands.setup@@`, unless the command that created it
  already did. It is safe to run again.
@@endif@@
- On a resumed branch, start from the latest default branch:
  `git fetch origin && git rebase origin/@@project.default_branch@@`. On a conflict, stop and
  report it; never resolve a conflict you do not understand, and never force-push a branch someone
  else may have pulled.
- Stay in your lane: touch only the files this topic needs. When the work forces a cross-cutting
  change, say so before you make it.
