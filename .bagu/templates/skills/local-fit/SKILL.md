---
name: local-fit
model: sonnet
description: Decide whether a cloud session must continue as a local session, and if so, hand its work off cleanly. Use when a cloud session hits work that needs the user's machine (a device, a display, a secret, local files), or when the user asks to move a cloud session local.
---

# Local fit: does this cloud session need to go local?

A cloud session runs in a Linux sandbox holding only the repository. This skill decides whether the
remaining work needs the user's machine and, when it does, hands the work over without losing any.
It never moves for convenience: a local session costs the user a context switch.

## 1. Am I in a cloud session?

`printenv CLAUDE_CODE_REMOTE` printing `true` means cloud. Otherwise run `uname -s`: when it names
the platform the remaining work needs, this is already a local session, so report that nothing needs
moving and stop. Anything else means that work cannot run here, so continue.

## 2. Decide

Move only when the **remaining** work hits a blocker. Check in order; stop at the first hit.

| Blocker | Why the cloud cannot do it |
|---|---|
| A specific operating system, a device, an emulator, or local hardware | Not in the sandbox |
| A secret the cloud environment lacks | Secrets are not in the sandbox unless configured |
| Reproducing a bug that shows only on the user's machine | The environment differs |
| The user must watch, click, or sign in | No display, no access to the user's session |
| Files or state outside the repository | Not present in the sandbox |
@@ext table@@

These never justify a move, because the cloud handles them:

- the gate, tests, lint, type checks, docs, and review work;
- opening or updating a PR, replying to review comments, and fixing CI;
- headless tooling, including a headless browser;
- "it would be nicer locally", which is the user's call, not yours.
@@ext no-move@@

When nothing applies, say so in one line and keep working; do not ask the user.

## 3. Make the hand-off lossless

A moved session carries the conversation and the pushed branch, not uncommitted files, running
processes, or installed dependencies.

1. Finish or revert every half-edited file.
2. Run `@@commands.gate@@` when the work is meant to be pushable, and fix it here when red: the gate
   runs on Linux, so it is never the part that needs the user's machine.
3. Commit with a scoped message and `git push -u origin HEAD`. Never push red; never `--no-verify`.
   The pre-push hook runs the gate again, so redirect the push's output to a file; over SSH, keep
   the connection alive through a long hook with
   `GIT_SSH_COMMAND="ssh -o ServerAliveInterval=15"` (a dropped connection exits with status 141).
4. Leave an existing PR as it is; do not open one only to move.

## 4. Write the hand-off note

In the user's language:

- **Why local:** the blocker, in one sentence.
- **Branch and HEAD:** the pushed branch and short SHA.
- **Done:** what is finished and verified.
- **Next:** the steps that need the user's machine, in order.
- **How to continue:** in a local terminal, `claude --teleport <session-id>` (the real id when you
  can read it; otherwise say it is in the session list). In a fresh checkout, run
  `git fetch origin` first.
@@if commands.setup@@
  Then `@@commands.setup@@`.
@@endif@@

End the note with one question: "Move this session local?"

## 5. Stop

End the turn after the note. Do not start the blocked work, do not poll, and do not claim the move is
done: only the user can run `--teleport`.

## What this skill does not do

- Move the session itself; a cloud session cannot pull itself down.
- Run device commands, create a PR, merge, or change repository settings.

## Extension points

| Point | What belongs there |
|---|---|
| `table` | Extra rows for the step 2 table, in its `\| Blocker \| Why the cloud cannot do it \|` format: this project's devices, tools, and secrets. |
| `no-move` | Extra bullets for the list of work that never justifies a move: this project's commands and backends that run in the cloud (its gate's steps, a headless backend). |
