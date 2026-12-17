**English** · [日本語](BE-XXXX-coverage-floor-base-check-ja.md)

# BE-XXXX — Fail the gate on a lowered coverage floor

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-coverage-floor-base-check.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-XXXX%22) |
| Implementing PR | [#3148](https://github.com/bajutsu-e2e/bajutsu/pull/3148) |
| Topic | CI / build infrastructure |
| Related | [BE-0385](../BE-0385-coverage-floor-continuous-ratchet/BE-0385-coverage-floor-continuous-ratchet.md), [BE-0593](../BE-0593-bot-approved-automerge-feat-fix/BE-0593-bot-approved-automerge-feat-fix.md) |
<!-- /BE-METADATA -->

## Introduction

The per-file coverage check compares the measured coverage with the floors in the branch's own
`coverage-floors.json`. A branch that lowers a file's coverage and lowers its floor in the same
change passes. Today only the code-owner review on `coverage-floors.json` stops that.

We propose that the gate compare the snapshot with the one at the branch point and fail a lowered
floor. A label excuses a deliberate drop and keeps the pull request for a person to approve. With the
gate guarding the floors, `coverage-floors.json` leaves `CODEOWNERS`.

## Motivation

[BE-0593](../BE-0593-bot-approved-automerge-feat-fix/BE-0593-bot-approved-automerge-feat-fix.md)
put `coverage-floors.json` behind a steering-committee review, because a lowered floor lets coverage
fall with the gate still green. The review covers every change to the file, but most changes are
routine. Every pull request that adds a module runs `make coverage-floors-new`, which adds floors and
leaves the existing ones alone. Such a `feat` pull request leaves the automatic approval lane and
waits for the steering committee, with nothing for a person to judge.

Only one kind of change needs judgment: an existing floor set lower. A machine can tell that kind
apart, so the gate can enforce it and the review can go.

## Detailed design

### Unit 1 — Compare the snapshot with the base

`scripts/coverage_floors.py` gains `--base <rev>` in check mode. It reads the snapshot at `<rev>`
with `git show` and fails on either of these:

- An entry present at `<rev>` and set lower now.
- A new entry below `fail_under`, unless the same change removed an entry that was no higher. That
  exception is a rename of a file already below the minimum, which `--allow-below-minimum` lets a
  write record. Each removed entry excuses one new entry.

An unknown revision fails the check. It never yields an empty base that would pass every floor. A
snapshot absent at `<rev>` counts every entry as new.

`--accept-drop` prints the findings and passes. It never excuses a measurement below the branch's
own snapshot, which the existing check still fails.

`make lint-coverage-floors` passes `git merge-base HEAD origin/main`. When `origin/main` is absent,
it skips the comparison and says so. `ACCEPT_COVERAGE_DROP=1` adds `--accept-drop`, so a branch
with a deliberate drop can pass the pre-push hook.

On a pull request, CI fetches the base commit and passes it. The checkout is the merge result, so
the base tip is the right side to compare. CI reads the `accept-coverage-drop` label from the API
when the step runs, not from the event payload, so a manual re-run of the `check` job sees it
too. On a push to `main` there is no base, and the comparison does not run.

CI also runs on `labeled` and `unlabeled`. Otherwise a green run under the label would survive the
label's removal, and the approver App would approve the lowered floor once the label is gone.
A label event queues behind a gate run already in flight instead of cancelling it, while a push
still cancels the run before it.

### Unit 2 — Keep an accepted drop for a person

`auto-approve.yml` treats the `accept-coverage-drop` label as an unmet condition. The approver App
withdraws its approval and says why in its note. A person then approves the drop. Any member
qualifies, not only the steering committee.

### Unit 3 — Leave the floors to the gate

`/coverage-floors.json` leaves `CODEOWNERS`. The steering committee still owns
`scripts/coverage_floors.py`, the `Makefile`, `ci.yml`, `auto-approve.yml`, and `fail_under` in
`pyproject.toml`, so the rule itself cannot change without it.

One gap stays open. The comparison matches floors by path, so a rename re-records the floor at the
new path's measured value. When that value is at or above `fail_under`, nothing compares it with the
old path's floor. A file at 99% renamed and measured at 94% then falls five points with a green gate,
and no review covers that case any more. Pairing a new path with a removed one by value would fail
an unrelated addition and deletion, and git's rename detection is not part of the snapshot, so this
proposal leaves the gap documented rather than guessed at.

### Unit 4 — Documentation

The coverage ratchet in `docs/contributing/gate-and-ci.md`, the automatic approval lane in
`docs/contributing/pull-requests.md`, the glossary entry for a coverage floor, `AGENTS.md`, and the
gate note in the `implement-proposal` and `propose-and-build` skills describe the comparison and the
label.

## Alternatives considered

- **Keep the code-owner review.** It is the safest option, but every new module costs a
  steering-committee approval for a change nobody needs to read.
- **No way to accept a drop.** A drop would then need an administrator to merge past the ruleset.
  Some drops are deliberate, such as a rewrite of hard-to-test code, so the gate needs a sanctioned
  path.
- **List the accepted drops in a separate code-owned file.** It keeps the steering committee as the
  approver, but adds a second file and a second format to maintain. A label plus any member's
  approval matches how the lane already treats `no-automerge`.
- **Have the approver App compare the floors itself.** It would close the same gap without
  re-running CI on a label change, but the rule would then live in a script and a workflow at once.
- **Compare with the base tip locally.** A branch behind `main` would see floors that `main` raised
  since the branch point as lowered. The branch point compares only the branch's own change.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — Compare the snapshot with the base
- [x] Unit 2 — Keep an accepted drop for a person
- [x] Unit 3 — Leave the floors to the gate
- [x] Unit 4 — Documentation

Log:

- [#3148](https://github.com/bajutsu-e2e/bajutsu/pull/3148) — delivers all four units. An administrator creates the
  `accept-coverage-drop` label.

## References

- [BE-0385](../BE-0385-coverage-floor-continuous-ratchet/BE-0385-coverage-floor-continuous-ratchet.md)
  — the per-file floors and the check this extends.
- [BE-0593](../BE-0593-bot-approved-automerge-feat-fix/BE-0593-bot-approved-automerge-feat-fix.md)
  — the automatic approval lane and the code-owned paths.
