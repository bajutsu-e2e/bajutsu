# Pull request rules

Read this before you open, update, or reply on a pull request. The full procedure is in
[`docs/contributing/pull-requests.md`](../docs/contributing/pull-requests.md).

## Before you open it

1. Rebase on `origin/main` and run `make check`. Both must pass.
2. Search the GitHub Issues for a match. Write `Closes #N` only when the PR resolves the Issue
   (for BE work, only when it also moves the item to `Implemented`). Write `Refs #N` otherwise.
   Never close an item's `roadmap-tracking` Issue while the item stays open.
3. Read [`PULL_REQUEST_TEMPLATE.md`](PULL_REQUEST_TEMPLATE.md) and fill it. Never write a
   free-form body.

## Title and body

- Titles and bodies are in English, whatever language the session uses.
- Title: a scoped imperative (`feat(run): …`). Prefix `[BE-NNNN]` when the PR implements a numbered
  item. CI enforces the prefix for a `claude/be-NNNN-<slug>` branch. A BE-creation PR carries no
  prefix.
- Body: lead with `## Summary`, follow the template, and close with the `make check` result.
- Link a PR and its BE item both ways. The item's `Implementing PR` row lists every delivering PR,
  updated in the same change.

## Who opens it, and in which state

| Work | Opened by | State |
|---|---|---|
| BE proposal (`ideation`, proposal phase of `propose-and-build`) | the human; you only push | Ready for review |
| Implementation (`implement-be`, `fix-issue`) | you, right after the gate passes | Draft |
| Documentation or prose only | you, when asked | Ready for review, with `--reviewer bajutsu-e2e/steering-committee` |
| Anything else | the human, unless asked | Draft |

- Never mark a Draft ready while a check is red or a review conversation is open. The human decides
  when it goes ready.

## After you open it

- **Claude Code desktop app:** call `mcp__ccd_pr__get_status`, bind with `mcp__ccd_pr__bind_pr`
  if needed, then `mcp__ccd_pr__set_monitor` with `auto_fix: true` and `address_comments: true`.
  Don't run a `/loop` as well.
- **Elsewhere:** follow the PR with a paced `/loop` that delegates each round to the
  [`pr-followup`](../.apm/skills/pr-followup/SKILL.md) skill.
- Either way, hand a design-change comment or a judgment-call merge conflict to the human.

## Review comments

- Every review pass after the first checks only what changed since the last one. Comment
  `@claude review full` to request the whole diff again.
- Fix every finding, even one outside the PR's scope. Answer a `question` rather than fixing it.
  Decline a finding that is wrong, and state why.
- Ask the human before a large change or a design change. Leave that thread open.
- Once a fix is pushed, reply on that comment's thread with the commit and then resolve it. Never
  leave a fixed comment unanswered, and never resolve one whose fix has not landed.
- Reply to each comment with its grounds, then resolve the thread. Ask the human when unsure.
  Details: [`docs/contributing/pull-requests.md`](../docs/contributing/pull-requests.md).
