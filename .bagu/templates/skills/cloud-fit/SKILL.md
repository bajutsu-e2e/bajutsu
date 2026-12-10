---
name: cloud-fit
model: sonnet
description: Decide whether a task can be developed and verified in a Claude cloud session (a Linux sandbox holding only the pushed repository). When the session runs locally and the task fits the cloud, ask the user whether to move it. Use before the first edit and again whenever the scope grows.
---

# Cloud fit

A cloud session is a Linux sandbox started from a pushed branch. It has the repository, the gate,
headless tooling, and GitHub access. It lacks the user's operating system and devices, a display
the user can watch, secrets the cloud environment does not hold, and uncommitted files. This skill
decides which side a task belongs on and offers to move a local session that fits the cloud. It
judges and asks; it never moves without a yes.

## 1. Where is this session running?

```bash
echo "${CLAUDE_CODE_REMOTE:-unset}"
```

- `true`: a cloud session. Skip to step 3 and report only the blockers; there is no move to offer.
- Anything else: probably local. An unset variable is absence of evidence, so say what you saw and
  confirm with the user that the session is local before step 4 offers a move.

## 2. Classify the task

Take the task from the user's words, the issue it names, and the files already changed
(`git diff --name-only origin/@@project.default_branch@@`). One blocker makes that part local-only.

| Signal | Where it can run |
|---|---|
| Needs a specific operating system, a device, an emulator, or hardware the sandbox lacks | Local |
| The user must watch, click, or sign in (a headed browser, a desktop app, an OS dialog) | Local |
| Needs files not in git: local config, scratch data, uncommitted work the user will not commit | Local |
| Needs a secret the cloud environment lacks | Cloud only once the user adds it to the cloud environment; otherwise local |
| Code, tests, and tooling that run headless on Linux | Cloud |
| Documentation, agent guidance, CI configuration | Cloud |
| PR follow-up: CI failures, review replies, rebases | Cloud |
@@ext table@@

Then check three side conditions: `git status --short` is clean or its changes can be committed;
the branch is pushed (`git rev-parse @{u}`) or can be; and `@@commands.gate@@` runs on Linux.

## 3. Verdict

State one, with the matched rows and file paths as evidence:

- **Cloud fits.** No row forces local.
- **Local only.** A row forces local, and it covers the core of the task.
- **Split.** Name which piece goes where, and propose the cloud piece as its own branch. A task
  whose only local part is a final on-device confirmation counts as a split.

## 4. Offer the move (local session; verdict Cloud fits or Split)

Ask once, in the user's language (with `AskUserQuestion` when the harness offers it), with the
verdict and its evidence in one or two lines, offering **Move to the cloud** (recommended for Cloud
fits) or **Stay here**. After a no, do not ask again for this task. Do not ask for Local only, or
when the user already said to keep the work here.

## 5. Move (only after a yes)

`mcp__ccd_session__move_to_cloud` continues this session in the cloud with the conversation carried
over, then archives the local one when the turn ends. It is often deferred: load it first with the
tool search (`select:mcp__ccd_session__move_to_cloud`).

1. **Commit everything** with a scoped message and confirm `git status --short` is empty; the tool
   refuses uncommitted changes. A change the user will not commit stays local: say so and stop.
2. **Rebase:** `git fetch origin && git rebase origin/@@project.default_branch@@`.
3. **Push the branch yourself.** The pre-push hook runs the gate, which can take minutes, and a
   long hook can drop an idle SSH connection (the push then exits with status 141). Keep the
   connection alive and redirect the output to a file:
   `GIT_SSH_COMMAND="ssh -o ServerAliveInterval=15" git push -u origin <branch> > <file> 2>&1`.
   When the rebase rewrote already-pushed commits, the push is rejected: first confirm
   `git log --oneline --cherry-pick --right-only HEAD...origin/<branch>` prints nothing (anything
   it prints is work on origin you would discard: report it and stay local), then repeat the same
   push with `--force-with-lease`. The fetch already refreshed the remote-tracking ref, so the lease
   alone no longer protects that branch. Never pass `--no-verify`. If the push still fails, report
   it and stay local: never move a session to a branch origin does not have.
4. **Call the tool with `skip_push: true`**, so it starts from what origin already has instead of
   pushing again. Leave `environment_id` out unless the user named one; when the tool refuses an
   unknown environment, ask the user instead of guessing.
5. **Write its `summary` for the cloud session**, in plain prose: the task and its issue, what is
   done and committed, what remains, and anything the conversation would not carry (a secret the
   cloud environment must hold, a check that needs a local follow-up). For a split, the summary
   covers only the cloud piece and names the piece that stays local.
6. **Report** in one line with the returned link, then end the turn. The local session is archived
   then, so start nothing else.

If the tool reports why nothing moved, fix that reason and call it again once. If it fails again,
or no cloud environment exists, say so and carry on locally. Do not retry in a loop.

## Rules

- Judge from the table and the diff, not from habit. Re-run step 2 when the scope grows.
- Never move on a guess: an uncommitted change, an unpushed branch, or a missing secret is a reason
  to ask.
- Steps 1 to 4 change nothing.

## Extension points

| Point | What belongs there |
|---|---|
| `table` | Extra rows for the step 2 table, in its `\| Signal \| Where it can run \|` format: this project's paths, tools, and devices that force local work or that the cloud handles. |
