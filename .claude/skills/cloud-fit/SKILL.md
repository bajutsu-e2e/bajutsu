---
name: cloud-fit
model: sonnet
description: Decide whether a Bajutsu task can be developed and verified in a Claude cloud session (a Linux sandbox with no macOS, Simulator, or local devices). When the session runs locally and the task fits the cloud, ask the user whether to move it. Use at the start of a task, before the first edit, and again whenever the scope grows.
---

# Cloud fit

A cloud session is a Linux sandbox started from a pushed branch. It has the Python gate, Playwright
web, docs, roadmap, and PR work. It lacks macOS, the iOS Simulator, local devices, and your
uncommitted files. This skill decides which side a task belongs on, and offers to move a local
session that fits the cloud. It judges and asks. It never moves a session without a yes.

## 1. Where is this session running?

```bash
echo "${CLAUDE_CODE_REMOTE:-local}"
```

- `true` means a cloud session. Skip to step 3 and report only the blockers, because there is no
  move to offer.
- Any other value means local. `local` is also what the default supplies when the variable is
  unset, which is absence of evidence, not evidence of a local session. Say which of the two you
  saw, and confirm with the user that this session is local before step 4 offers any move. A wrong
  "local" costs a wasted prompt, but a wrong "cloud fits" costs a push. Continue.

## 2. Classify the task

Take the task from the user's words, the BE item or issue it names, and the files already changed
(`git diff --name-only origin/main`). Match against the table. One blocker makes the task local-only
for that part.

| Signal | Where it can run |
|---|---|
| Edits under `bajutsu/run/xcuitest/`, `bajutsu/run/xcuitest_live/`, `BajutsuKit/`, or `demos/showcase` iOS code, or asks to run on a Simulator or device | Local (needs macOS, Xcode, `simlock`) |
| Asks for Android emulator or `adb` runs against a device | Local (a cloud VM rarely has KVM). Pure `adb` parser or driver logic with fake backends is fine |
| Asks to look at the `make serve` UI in a browser, take screenshots, or tune layout by eye | Local (a cloud session cannot show you the page) |
| Needs files that are not in git: `.env`, local config, scratch data, uncommitted work the user will not commit | Local |
| Needs a secret the cloud environment lacks. `ANTHROPIC_API_KEY` for `record`, `crawl`, `triage --ai` | Cloud only after the user adds it to the cloud environment. Otherwise local |
| Python core under `bajutsu/` (except the paths above), `bajutsu/run/playwright/`, `bajutsu/run/fake/`, tests, `scripts/` | Cloud |
| `docs/`, `roadmaps/`, `README`, `AGENTS.md`, `.apm/skills/`, `.github/` | Cloud |
| PR follow-up: CI failures, review replies, rebases | Cloud |

Then settle three side conditions:

- `git status --short` is clean, or its changes can be committed. A cloud session starts from the
  pushed branch and sees none of the rest.
- The branch is pushed (`git rev-parse @{u}`) or can be pushed.
- `make check` needs no Simulator, so it runs in the cloud. `make lint-tools` installs gitleaks and
  actionlint there on its own.

## 3. Verdict

State one of three, with the matched rows as evidence. Quote file paths, not general reasoning.

- **Cloud fits.** Nothing in the table forces local.
- **Local only.** At least one row forces local, and it covers the core of the task.
- **Split.** Part of the task is cloud-friendly and part is local, for example a Python change
  plus an on-device check. Name which piece goes where, and propose the cloud piece as its own
  branch.

A task whose only local part is a final on-device confirmation counts as a split. Do the cloud
piece there, and keep the confirmation for a local session after merge.

## 4. Offer the move (local session, verdict is Cloud fits or Split)

Ask once with `AskUserQuestion`, in the user's language. Give the verdict and its evidence in one or
two lines, then these options:

- **Move to the cloud** (recommended when the verdict is Cloud fits).
- **Stay here.**

If the user declines, do not ask again for this task. Do not ask when the verdict is Local only, or
when the user already said to keep the work here.

## 5. Move (only after a yes)

`mcp__ccd_session__move_to_cloud` continues this very session in the cloud with the conversation
carried over, then archives the local one when the turn ends. Load it first with `ToolSearch`
(`select:mcp__ccd_session__move_to_cloud`).

1. **Commit everything.** The tool refuses uncommitted changes. Commit with a scoped message
   (`feat(run): …`), then confirm `git status --short` is empty. A change the user will not commit
   stays local, so say that and stop instead of moving without it.
2. **Rebase on the latest `origin/main`.** Run `git fetch origin && git rebase origin/main`, so the
   cloud session starts from the branch as pushed on top of current `main`.
3. **Push the branch yourself.** The pre-push hook runs `make check`, which can take minutes, and a
   long hook can drop an idle SSH connection (exit 141). Push with
   `GIT_SSH_COMMAND="ssh -o ServerAliveInterval=15" git push -u origin <branch> > <file> 2>&1`,
   redirecting the output to a file. When step 2 rewrote commits the branch had already pushed, that
   push is rejected as non-fast-forward. Before retrying, check that origin holds no commit the
   rebased branch lacks: `git log --oneline --cherry-pick --right-only HEAD...origin/<branch>` must
   print nothing. If it prints anything, origin has work this branch would discard: report those
   commits and stay local. Only when it is empty, repeat the same push command with
   `--force-with-lease`; step 2's `git fetch` already refreshed the remote-tracking ref, so the
   lease alone no longer protects that branch. Never pass `--no-verify`. If the push still fails,
   report it and stay local: never move a session to a branch origin does not have.
4. **Call the tool with `skip_push: true`** once the push succeeded, so the app starts from what
   origin already has instead of pushing again. Leave `environment_id` out unless the user named
   one. If the tool refuses an unknown environment, ask the user instead of guessing.
5. **Write `summary` for the cloud session**, in plain prose: the task and its BE item or issue, what
   is done and committed, what remains, and anything the conversation summary would not carry (a
   secret the cloud environment must hold, a check that needs a local follow-up). For a split, the
   summary covers only the cloud piece and names the piece that stays local.
6. **Report in one line** with the returned link, then end the turn. The local session is archived
   at that point, so start nothing else.

If the tool reports why nothing moved, fix that reason and call again once. If it fails again, or no
cloud environment exists, say so and carry on locally. Do not retry in a loop.

## Rules

- **Judge from the table and the diff, not from habit.** Re-run step 2 when the scope grows, for
  example when a Python task starts to need a Simulator check.
- **Never move on a guess.** An uncommitted change, an unpushed branch, or a missing secret is a
  reason to say so and ask, not to move.
- **Read-only until a yes.** Steps 1 to 4 change nothing.
