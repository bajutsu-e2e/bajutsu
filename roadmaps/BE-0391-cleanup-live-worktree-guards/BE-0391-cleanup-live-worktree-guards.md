**English** · [日本語](BE-0391-cleanup-live-worktree-guards-ja.md)

# BE-0391 — Guard worktree cleanup against live sessions and undelivered branches

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0391](BE-0391-cleanup-live-worktree-guards.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0391") |
| Implementing PR | [#1730](https://github.com/bajutsu-e2e/bajutsu/pull/1730) · [#1758](https://github.com/bajutsu-e2e/bajutsu/pull/1758) |
| Topic | Contributor workflow |
<!-- /BE-METADATA -->

## Introduction

We propose replacing the safety predicate of the `cleanup` skill and moving the predicate out of
prose into a script, `scripts/worktree_cleanup.sh`. The skill must call the script for both the
audit and the removal.

The `cleanup` skill removes git worktrees and branches whose work has already merged into
`origin/main`, so that a machine running many parallel sessions does not accumulate dead checkouts.
On 2026-08-24 the skill removed the worktree of a session that was still running, and deleted that
session's branch. Every command it issued was the command the skill prescribed, and each behaved
exactly as git documents.

## Motivation

The skill decided what was safe to remove by listing `git branch --merged origin/main`. It treated
membership in that list as proof the work had finished.

A branch created off `origin/main` that has not committed anything yet points at `origin/main`
itself. Git lists it as merged, correctly, because the branch is an ancestor of `origin/main`. For a
branch in that state, "merged" means the work has not started, which is precisely the state of a
session that has just begun. The predicate thus inverted its own intent: it was most confident about
exactly the branches it should have protected.

Two further gaps let the mistake reach the filesystem:

- The skill derived nothing from the worktree's own contents, so it could not notice that a session
  was using the checkout.
- The skill presented each candidate to the human by path, while the path and the branch it holds
  routinely disagree.

In the incident the directory `.claude/worktrees/be-0369-implementation-8816c4` held the branch
`claude/implement-be-0390-65f926`, because an earlier session's directory had been reused. The human
approving the removal read a directory name that described work merged six days earlier. The branch
inside the directory belonged to a session that was running at that moment.

No part of git refused the operation, because no part of git had grounds to refuse. The working tree
was clean at that instant, which is ordinary for a session between edits, so `git worktree remove`
proceeded without `--force`. The branch held no commits of its own, so `git branch -d` deleted it
without the warning that `-d` exists to give. The skill's own rule, to use `-d` and never `-D`, held
throughout and prevented nothing.

A later reader can tell whether this change arrived by running the cleanup audit against a
repository that contains a freshly branched, actively used worktree. The audit must report that
worktree as one to keep, and name the reason. No cleanup run should remove a worktree whose branch
has no merged pull request.

## Detailed design

### The guard script

`scripts/worktree_cleanup.sh` audits by default and changes nothing. Given `--remove <path>`, it
removes exactly one worktree. It re-evaluates every guard immediately beforehand, so a stale audit
can never authorize a removal.

The script resolves each worktree's branch from `git worktree list --porcelain`, the sole output
where the path-to-branch mapping is authoritative. It reports both the path and the branch, so a
human reading a confirmation prompt sees the work that is actually at stake.

### The guards

A worktree is removable only when every guard below passes. Each guard fails closed: an answer the script
cannot obtain counts as a refusal, never as a pass.

1. The worktree is neither the main checkout nor the worktree the cleanup itself is running in.
2. The worktree carries no lock. Claude Code writes a lock naming the session and its process id,
   which makes an active session visible to any host that reads git's own metadata.
3. The worktree is present and not prunable.
4. `HEAD` is attached to a branch, since a detached `HEAD` offers no branch whose delivery could be
   checked.
5. The working tree holds no uncommitted or untracked changes.
6. No file under the worktree changed within the staleness window. The window defaults to 180
   minutes, and `BAJUTSU_CLEANUP_STALE_MINUTES` overrides it. A live session holds a clean tree
   between edits, so file modification time is the signal that the session is still there.

   The script also refuses a window that is not a whole number of minutes. `find` treats such a
   value as an error, and the error goes unseen. The empty answer left behind then reads as an idle
   worktree. A malformed window would thus delete this guard rather than widen it.
7. The branch has no commits absent from `origin/main`.
8. The branch has a merged pull request. This guard catches the branch that has never committed.
   Ancestry tests cannot distinguish work that finished from work that never started. A merged
   pull request alone shows that the work was delivered.

Guards 7 and 8 run together and stay independent. A repository that squash-merges would need guard 8
alone, because a squashed branch's commits never appear on `origin/main`. This repository
fast-forwards, so guard 7 remains strict.

The script never passes `--force` to `git worktree remove` and never passes `-D` to `git branch`.
Both refusals are the last line of defence behind the guards above. Both flags exist only to switch that
refusal off.

### The skill

The `cleanup` workflow no longer describes git commands. It runs the audit, shows the human the
audit's own output, and removes one worktree at a time through `--remove`. The script refuses rather
than reports, so a skill that misreads the audit still cannot remove a live worktree.

### Work breakdown

- The guard script and its registration in the shellcheck target.
- The regression tests, including the incident's exact shape.
- The rewritten workflow and its host adapters.

## Alternatives considered

**Tighten the workflow's prose.** Rejected. The prose was already correct, and the skill followed it.
Restating a rule that held cannot prevent a failure that occurred while the rule was obeyed.

**Add a commit-count check beside `git branch --merged`.** Rejected as insufficient on its own. The
check catches the branch with no commits. It still clears a branch whose commits have merged while a
session continues to work in the checkout.

**Rely on `git worktree remove` refusing a dirty tree.** Rejected. The incident's tree was clean. A
session's working tree is clean whenever the session is between edits, so the refusal git offers
here does not track whether anyone is using the checkout.

**Lock every session's worktree and check the lock alone.** Adopted in part, as guard 2, but not
relied on alone. A lock helps only with hosts that write one, and the guard must hold for a worktree
created by any host or by hand.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Guard script `scripts/worktree_cleanup.sh`, registered in the `lint-sh` target.
- [x] Regression tests in `tests/tooling/test_worktree_cleanup.py`, covering the incident's exact shape.
- [x] Rewritten `cleanup` workflow and its Claude and Codex adapters.

Log:

- 2026-08-24 — Investigated the incident from the session transcripts, established that every
  command the skill ran behaved as documented, and shipped the guard script, its tests, and the
  rewritten workflow ([#1730](https://github.com/bajutsu-e2e/bajutsu/pull/1730)).
- 2026-08-25 — Settled the id the earlier PR could not know: replaced the `BE-XXXX` placeholder in
  the script and its tests, pointed the reference at the single source [BE-0390](../BE-0390-apm-skill-management/BE-0390-apm-skill-management.md) had since moved the
  workflow to, and marked the item implemented.

## References

- [`.apm/skills/cleanup/SKILL.md`](../../.apm/skills/cleanup/SKILL.md) — the `cleanup` skill this
  item rewrites. It shipped as a workflow with one adapter per host, which [BE-0390](../BE-0390-apm-skill-management/BE-0390-apm-skill-management.md) below folded
  into this single source.
- [`docs/ai-development.md`](../../docs/contributing/README.md)
  — the worktree recipe that creates the checkouts this skill later removes.
- [BE-0390](../BE-0390-apm-skill-management/BE-0390-apm-skill-management.md) — moved the skill
  layout to `.apm/skills/`, which now carries the rewritten skill.
