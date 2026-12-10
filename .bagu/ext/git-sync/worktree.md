- `make worktree` creates `../bajutsu-<topic>` on branch `claude/<topic>` and runs `make setup`
  inside it. When the user names a `PREFIX` (for example their username, for a human's own
  branch), pass it through: `make worktree TOPIC=<topic> PREFIX=<user>`.
- To go on to a numbered roadmap item after the sync, point at `implement-proposal`.
