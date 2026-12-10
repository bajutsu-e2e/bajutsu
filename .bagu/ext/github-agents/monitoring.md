- **Claude Code desktop app:** call `mcp__ccd_pr__get_status`, bind with `mcp__ccd_pr__bind_pr`
  if needed, then `mcp__ccd_pr__set_monitor` with `auto_fix: true` and `address_comments: true`.
  Do not run a `/loop` as well.
- **Elsewhere:** follow the PR with a paced `/loop` that delegates each round to the
  [`pr-followup`](../.apm/skills/pr-followup/SKILL.md) skill.
