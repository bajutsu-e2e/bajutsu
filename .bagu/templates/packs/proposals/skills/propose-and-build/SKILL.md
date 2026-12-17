---
name: propose-and-build
model: opus
description: Write a small, settled proposal and its implementation together in one pull request.
---

# Propose and build

Write a proposal and its implementation at once, and land them in one pull request that carries the
proposal, the code, and the tests. You are the author and the implementer; the gate
(`@@commands.gate@@`) is the judge, never a model. Converse in the user's language.

This skill composes the other two rather than restating them: `propose` writes a proposal and stops
there, and `implement-proposal` ships a proposal that already has a number.

Status names below are the defaults. This project's are @@proposals.statuses@@; map each by its
role in `@@proposals.dir@@/AGENTS.md`.

## When to use it

Use it only for a small, well-scoped proposal whose design the author does not expect review to
change. One pull request fuses the design checkpoint with code review: merging it accepts the
proposal and the implementation in one act. That is honest only when the design is settled.

- **Good fit**: a contained feature the author already holds fully formed, such as a small
  deterministic check, a self-contained skill, or a documentation restructure with a little code.
- **Use `propose`, then `implement-proposal`,** when the design is uncertain, wide-reaching, or
  likely to be reshaped by review. Reworking code against a proposal that review reshapes is not
  worth the saved latency.

When in doubt, take the serial path.

## How the id arrives

The placeholder `@@proposals.id_placeholder@@` stays for the whole run.
@@if app.id_bot@@
The id bot assigns the real id on `@@project.default_branch@@` when the pull request merges, by
renaming the proposal's directory and rewriting the placeholder inside the proposal's own files.
@@else@@
The pull request merges with the placeholder, and the id is assigned later, in merge order, by
rewriting the placeholder inside the proposal's own files.
@@endif@@
Two things follow:

- Nothing in this pull request needs the real number. The proposal reaches `Implemented`, with its
  `Implementing PR` row, while it still holds the placeholder; status and the pull request number do
  not depend on the id.
- **The placeholder appears nowhere but the proposal's own files.** Allocation rewrites only those
  files, so a placeholder in code, tests, comments, or other documentation would land stale on the
  default branch. Refer to the feature by name outside the proposal. No check catches a leak, so
  look before you push: `git grep -nF '@@proposals.id_placeholder@@' -- ':!@@proposals.dir@@/'` prints
  nothing.

## Workflow

Everything happens on one branch.

@@include procedures/worktree.md@@

### Phase A: write the proposal

Follow the `propose` skill's drafting and review sections against this branch, with two
differences: the idea is already settled, so ideation is brief, and the proposal reaches
`Implemented` in Phase B rather than waiting for acceptance. Its rule on the `Author` handle (ask;
never guess; the literal placeholder handle when no one can answer) applies unchanged.

### Phase B: implement against the placeholder

Treat the proposal you just wrote as the spec and follow `implement-proposal`'s sections from
grounding through review, on the same branch:

@@include procedures/ground.md@@

@@include procedures/plan-confirm.md@@

Then implement under `implement-proposal`'s implementation rules.
@@ext implement-extra@@

@@include procedures/self-review.md@@

If a real finding still stands after the review, escalate to the user and leave the branch unpushed.

Once the review is clear, record the proposal's state now rather than after allocation:

- Set `Status` to `Implemented` and tick every `Progress` box, keeping the placeholder.
- Add the `Implementing PR` row where `@@proposals.dir@@/AGENTS.md` places it. Its number does not
  exist until the pull request opens, so fill it in Phase C.
@@if languages.has_mirrors@@
- Make the same edits in the `@@languages.mirror_suffix@@` mirror.
@@endif@@

Two parts of `implement-proposal` do not apply:

- **No proposal id in the title or body.** The id does not exist until the pull request merges.
- **No claim.** The tracking issue is created only after the proposal exists on the default branch,
  so there is nothing to claim.

Run `@@bagu.python@@ @@bagu.kit_dir@@/lib/proposals.py check` and the placeholder search above, then:

@@include procedures/gate.md@@

@@ext verify-extra@@

Push the branch and let the human open the pull request. Like a proposal from `propose`, it is a
@@if pr.all_ready@@
human checkpoint, so this skill never opens it. The human opens it Ready for review; keep pushing
fixes until the gate and CI are green.
@@else@@
human checkpoint, so this skill never opens it. The human opens it as a draft, since it carries
code; keep pushing fixes until the gate and CI are green.
@@endif@@

### Phase C: fill the Implementing PR row once the pull request exists

Because this skill never opens the pull request, the row still holds placeholder text when the
session ends. The first time any session (this one resumed, a `pr-followup` run, a CI fix, a status
check) learns the pull request's number, it fills the row
@@if languages.has_mirrors@@
in every language file
@@endif@@
with a link to the pull request, runs `@@bagu.python@@ @@bagu.kit_dir@@/lib/proposals.py check`, and pushes. Treat
"the row is still the placeholder and the number is known" as always in scope, like the gate.

@@if app.id_bot@@
## Merge so that allocation runs

The id bot's workflow runs on a push to `@@project.default_branch@@`. A merge made with a workflow's
default token does not trigger push workflows, so the pull request would land unnumbered. Merge it
under a human account, never from a workflow that uses the default token.
@@endif@@

## Extension points

- `implement-extra`: project-specific implementation rules, as in `implement-proposal`.
- `verify-extra`: verification the gate does not cover, such as an on-device, emulator, or browser
  run.
