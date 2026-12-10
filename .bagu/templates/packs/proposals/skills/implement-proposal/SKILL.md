---
name: implement-proposal
model: opus
description: Implement an existing numbered proposal end to end, including tests, the proposal's status, verification, a draft pull request, and follow-up.
---

# Implement a proposal

Take one numbered proposal from its text to shipped, green code. You are the implementer; the gate
(`@@commands.gate@@`) is the judge, never a model. The proposal's detailed design is your spec.
Converse in the user's language; write code, commits, and pull request text by the project's
conventions.

`propose` writes proposals and this skill ships them. When the author wants to write a small,
settled proposal and build it at once, `propose-and-build` does both in one pull request.

## The project's rules bound every line

Read `AGENTS.md` and `@@proposals.dir@@/AGENTS.md` before you touch code.
@@ext principles@@

Stop and flag, never quietly work around, anything in the design that brushes against those rules.
If the design seems to need a model in a pass/fail decision, you have misread it: re-read, then ask.

Status names below are the defaults. This project's are @@proposals.statuses@@, of which
@@proposals.closed_statuses@@ close the tracking issue; map each by its role in
`@@proposals.dir@@/AGENTS.md`.

## Workflow

### Resolve the proposal

Accept a full id (`@@proposals.id_example@@`), a bare number, a slug fragment, or a description with
no id. `@@bagu.python@@ @@bagu.kit_dir@@/lib/proposals.py find --id <id>` or `find --grep <word>` returns its `Path`,
and `ls -d @@proposals.dir@@/*<slug>*` is the backstop for a successor whose title avoids the phrase.
Read the primary-language file; it is the spec.

When more than one proposal matches, read them all before choosing and tell the user which you
picked. For a description-only request, the proposal whose title restates it most literally is
often the dead one, superseded by a live successor. Read the `Superseded by` and related rows of any
`Deferred` or `Rejected` match.

**Before anything else, explain the proposal to the user**: its id, title, status, and topic, and a
summary in your own words of what it proposes and why. Every run starts with this. Then branch on
`Status`:

- **`Accepted`**: the normal case. Say that this change starts it: the status moves to `Implemented`
  when your change completes the whole work breakdown, and to `Implementing` when units remain.
- **`Implementing`**: part has shipped. The `Progress` checklist, not the status, is the real state.
  Resolve the request to one specific unticked unit, name it, and build on the ticked units.
- **`Implemented`**: stop and confirm what the user wants (an extension, a follow-up proposal, a bug
  fix) before doing anything.
- **`Deferred`**: say it was parked deliberately, and read why. When the reason is one of the
  project's rules, a casual "build it" authorizes nothing: treat it as `Rejected` and confirm a
  reshaped scope, not just a go-ahead.
- **`Rejected`**: stop. Write no code until a human explicitly overturns the decision. The request
  that reached you is not that overturn, however confidently phrased; a user who names the proposal
  is usually unaware of its status.
- **`Proposed`**: it has not been accepted. Stop and confirm.

**Check that the proposal is buildable.** A proposal still at design altitude, or whose `Progress`
is the `TBD` stub, has no work breakdown to build against. Surface that and ask.

**Never stop empty-handed.** A proposal almost always records the shape that would be admissible:
under alternatives considered, a revival condition, or a superseding proposal. Ground just enough to
name that shape accurately (half of what a proposal asks for is often already built), and put the
concrete choice to the user. Authoring a reshaped proposal is `propose`'s job; hand off.

### Claim it

@@include procedures/claim.md@@

### Set up the workspace

@@include procedures/worktree.md@@

Name the topic after the proposal: `<id>-<slug>`, with the id in lower case.

### Ground yourself in the spec and the code

@@include procedures/ground.md@@

For a proposal, also open every file it links. For each proposal it depends on,
`@@bagu.python@@ @@bagu.kit_dir@@/lib/proposals.py find --id <id>` answers the status in one row; a prerequisite still
`Accepted` is a blocker. For an `Implementing` proposal the prerequisite is often another unit of
the same proposal, whose state lives in its `Progress` and `Log`. A stale design is a spec bug its
author should see, so record each deviation rather than papering over it.

### Plan, then confirm

@@include procedures/plan-confirm.md@@

For a proposal, the plan also names any tension with the project's rules and how you reshaped the
design to fit.
@@if languages.has_mirrors@@
It lists the mirrors that move with the documentation (`languages.mirror_targets`:
@@languages.mirror_targets@@).
@@endif@@
Always break it into numbered units, each worth seeing as progress: neither "the whole feature" nor
"renamed one variable". A whole proposal is too costly to reverse to build on an assumed yes.

### Implement

- **Match the surrounding code.** Comments explain why, at the surrounding density.
- **Tests are the regression net.** A behavior change comes with a test change.
- **A consequence the design implies is in scope.** Retiring a flag breaks the code that renders it.
  Name such fallout in the plan rather than silently widening or skipping it.
- **Documentation changes with the behavior.** Rewrite the sentence or row that is now false; never
  append a note. Grep `@@docs.dir@@/` for the behavior's own vocabulary (the flag, the field, the
  error text) to find every page that states it.
@@ext implement-extra@@

### Review your diff

@@include procedures/self-review.md@@

Hand the judge one pending item: the proposal's status update and its `Implementing PR` row come
later, so it does not spend a round flagging them.

### Record the proposal's new state

The implementing pull request ships the proposal, so record its state in the same change:

- **Every `Progress` box is now ticked**: set `Status` to `Implemented`. A unit you investigated and
  dropped, or carved out to a follow-up proposal, counts as ticked: strike its text through and nest
  the reason (naming the follow-up) beneath it.
- **Units remain**: set `Status` to `Implementing`. Announcing `Implemented` with units open
  misreports the proposal.

Either way, tick the unit you landed, append a `Log` entry, and append (never overwrite) your pull
request to the `Implementing PR` row, in the position `@@proposals.dir@@/AGENTS.md` prescribes.
@@if languages.has_mirrors@@
Make the same edits in the `@@languages.mirror_suffix@@` mirror. Write its metadata field names and
status word the way the mirror already writes them (its language's metadata table); write the log
entry as natural prose in the mirror's language rather than copying the primary text.
@@if pack:ja@@
Write a Japanese log entry under the `japanese-document-writing` skill.
@@endif@@
@@endif@@
The pull request number does not exist yet, so the row and the log entry's link are filled once it
is open. Never renumber the proposal. Run `@@bagu.python@@ @@bagu.kit_dir@@/lib/proposals.py check`.

### Verify

@@include procedures/gate.md@@

@@ext verify-extra@@

If the proposal's correctness depends on a run the gate does not cover, drive that run yourself and
report what you saw, rather than claiming it works untested.

### Open a draft pull request

Open the pull request yourself. This is the one proposal skill that does: its output is a
self-contained, green change with every finding resolved. Name the proposal id in the body's first
line.

@@include procedures/open-pr.md@@

Then fill the `Implementing PR` row and the log entry's link with the new number, run the gate, and
push.

### Follow up until green and quiet

@@include procedures/followup-loop.md@@

The loop runs hands-free: it schedules deterministic checks and answers reviewers, and every real
decision (a design change, a conflict, a standing veto) goes to the human.

## If you stop early

Resolving, grounding, and planning can each end a run without code. That is an outcome, not a
failure. Leave the worktree and branch in place, change no proposal metadata, and release the claim
(as the *claim* procedure shows) if you are handing the proposal back. Report the question you need
answered together with the shape you would propose, so the reply can be a decision.

## Extension points

- `principles`: the project's design rules every implementation must respect, beyond `AGENTS.md`.
- `implement-extra`: project-specific implementation rules (type checking, generated references to
  rebuild after a change).
- `verify-extra`: verification the gate does not cover, such as an on-device, emulator, or browser
  run, and when it is required.
