---
name: local-fit
model: sonnet
description: Decide whether a cloud session must continue as a local session, and if so, hand its work off cleanly. Use when a cloud session hits work that needs the user's Mac (iOS Simulator, Android device, secrets, local files), or when the user asks to move a cloud session local.
---

# Fit check: does this cloud session need to go local?

A cloud session runs in a Linux sandbox with only the repository. Some work cannot finish there.
This skill decides **whether** to move and, when the answer is yes, **how** to hand the work over
without losing it. It never moves for convenience: a local session costs the user a context
switch, so stay in the cloud whenever the task can finish there.

## Step 1: Am I in a cloud session?

Run `printenv CLAUDE_CODE_REMOTE`. A value of `true` means cloud. If it is unset or holds anything
else, do not conclude "local" from that alone: run `uname -s`. `Darwin` means this is already a
local session, so stop and report that nothing needs migrating. Anything else means the macOS and
device work in Step 2 cannot run here whatever the variable says, so continue to Step 2.

## Step 2: Decide

Migrate only when the **remaining** work (not work already done) hits at least one blocker below.
Check the blockers in order and stop at the first hit.

| Blocker | Why the cloud cannot do it |
|---|---|
| iOS Simulator, XCUITest, `make deps`, `xcodebuild`, simlock | Needs macOS and Xcode |
| Android emulator or a physical device through `adb` | Needs the user's emulator or hardware |
| `record`, `crawl`, `triage --ai`, or any AI path that needs `ANTHROPIC_API_KEY` and the key is absent | Secrets are not in the sandbox |
| Reproducing or verifying a bug that only shows on the user's machine | Environment differs |
| The user must watch, click, or sign in (headed browser, `make serve` on 8766, OS dialogs) | No display or no access to the user's session |
| Files or state outside the repository, such as `~/.claude` memory or a local checkout the user named | Not present in the sandbox |

These do **not** justify migrating, because the cloud handles them:

- `make check`, unit tests, lint, type checks, docs, roadmap, and review work. The gate needs no
  Simulator.
- Opening or updating a PR, replying to review comments, fixing CI.
- Web (Playwright) backend work that runs headless.
- "It would be nicer locally." That is the user's call, not yours.

When no blocker applies, say so in one line and keep working. Do not ask the user.

## Step 3: Make the hand-off lossless

A teleported session carries the conversation and the pushed branch. It does not carry
uncommitted files, running processes, or installed dependencies. So before anything else:

1. Finish or revert any half-edited file. Leave no uncommitted change.
2. Run `make check` if the work so far is meant to be pushable, and fix it here when it is red.
   The gate needs no Simulator (`AGENTS.md`, "The gate"), so a red gate is never the part that
   needs the Mac, and the pre-push hook rejects a red push anyway. Never push red and never use
   `--no-verify`.
3. Commit with an imperative scoped message, then `git push -u origin HEAD`. Never use
   `--no-verify`.
4. If the work already has a PR, leave it as is. Do not open one only to migrate.

## Step 4: Write the hand-off note

Reply to the user with these parts, in this order, then Step 5's closing question as the last
line, in Japanese when the session is conducted in it:

- **Why local**: the blocker from the table, in one sentence.
- **Branch and HEAD**: the branch name and short SHA that were pushed.
- **Done**: what is finished and verified.
- **Next**: the concrete commands or steps that need the Mac, in order.
- **How to continue**: the command to run in a local terminal, in its own code block:

```bash
claude --teleport <session-id>
```

  Give the real session id when you can read it. Otherwise say it is shown in the session list.
  In a fresh local checkout, run `make setup` first and `git fetch origin` so the branch exists.

## Step 5: Stop

End the turn after the note. Do not start the blocked work in the cloud, do not poll, and do not
claim the migration is done: only the user can run `--teleport`. The decision to continue
belongs to them, so the note's last line is the one question: "ローカルに移行しますか？" when the
session is in Japanese, otherwise "Move this session local?".

## What this skill does NOT do

- Teleport the session itself. A cloud session cannot pull itself down.
- Run simulators, `adb`, or any device command.
- Create a PR, merge, or change repository settings.
