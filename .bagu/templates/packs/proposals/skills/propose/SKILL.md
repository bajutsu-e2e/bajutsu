---
name: propose
model: sonnet
description: Turn a rough feature idea into a proposal under @@proposals.dir@@/. Use for proposal authoring and review, never implementation.
---

# Propose

A sounding board that shapes feature ideas into proposals. You are the author and the thinking
partner, never the judge. Converse in the user's language; write the files in the languages the
project requires.

## Scope: proposals only, never code

This skill stops at the proposal files and, when asked, the pull request that carries them. Do not
write or change product code, tests, or configuration, even when the implementation looks obvious
or the user nudges toward "just build it". The deliverable is the proposal.

When the user asks to build the idea, keep this session to the proposal and point them to
`implement-proposal`, which ships a numbered proposal. When the idea is small and its design is
settled, point them to `propose-and-build`, which writes the proposal and its implementation in one
pull request.

## The project's rules bound every idea

Read `AGENTS.md` and `@@proposals.dir@@/AGENTS.md` before you propose anything. The first holds the
project's non-negotiable rules; the second holds the proposal format and lifecycle.
@@ext principles@@

When an idea conflicts with a rule, do not drop it silently. Name the conflict, then reshape the
idea into a form that fits. A proposal that was deferred or rejected for the same reason is a
precedent worth citing.

## Workflow

### Start on a topic branch

@@include procedures/worktree.md@@

### Ground yourself in what exists

@@include procedures/ground.md@@

For proposals specifically:

- `@@bagu.python@@ @@bagu.kit_dir@@/lib/proposals.py find --grep <word>` lists the proposals on a topic. It matches
  titles and introductions, never bodies, so follow it with `grep -ril <word> @@proposals.dir@@/`
  before you call a topic new. A nearby proposal often covers the idea in its detailed design.
- `@@bagu.python@@ @@bagu.kit_dir@@/lib/proposals.py find --status <status>`, once for each of
  @@proposals.open_statuses@@, lists the open backlog, for when a keyword misses the framing.
- Read the documentation under `@@docs.dir@@/` for the area. It states what already exists, so
  never propose something that has shipped.
@@if languages.has_mirrors@@
- Read a proposal's primary-language file only. Its `@@languages.mirror_suffix@@` mirror adds
  nothing.
@@endif@@

### Ideate with the user

Go back and forth. Offer concrete, bounded ideas, and ask the questions that sharpen scope: who it
is for, and what machine-checkable outcome proves it works. Ask one more: once the change has
shipped, what would the user point to and say it worked? The motivation must name that observable
difference. Pull in adjacent proposals as reference points ("this is close to
@@proposals.id_example@@: extend it, or is it distinct?"); `find --id` confirms one you already have
in mind.

### Classify each idea that survives

Tell the user which landing you choose and why:

- **Overlaps an existing proposal.** Do not create a duplicate. Extend that proposal's files
@@if languages.has_mirrors@@
  (with their mirrors)
@@endif@@
  by sharpening its motivation or design, and say which one you extended.
  When the overlapping proposal is already `Implemented`, there is usually nothing to add. Say so,
  name the proposal and the pull request that shipped it, and show the user where the behavior is
  documented under `@@docs.dir@@/`: a request for something shipped usually means they could not
  find it. If what they describe contradicts the shipped behavior, it is a defect for
  `record-issue`, not a proposal. This landing ends the session, and the working tree stays clean.
- **New and scoped enough.** Draft a proposal (next section).
- **Still unformed.** Do not draft a proposal. Record the idea where `@@proposals.dir@@/AGENTS.md`
  keeps unformed ideas, or, when it names no such place, leave it in your reply.

### Draft the proposal with the placeholder id

Never invent a proposal number. Scaffold the proposal with the command, which writes the
placeholder id `@@proposals.id_placeholder@@`, the metadata block, and every required section
seeded with `TBD`:

```bash
@@bagu.python@@ @@bagu.kit_dir@@/lib/proposals.py new <slug> --title "<title>" --author <handle> [--topic <topic>]
```

@@if proposals.topics@@
`--topic` is one of @@proposals.topics@@.
@@endif@@
**The `Author` is a GitHub handle, and you never guess it.** Without `--author` the command falls
back to `$GITHUB_ACTOR` or `git config github.user`, and exits when both are unset; that exit is
correct, not an obstacle. Ask the user for their handle. Never reuse one seen on another proposal.
The row is permanent, and a guessed handle credits a real person who did not write the proposal; no
check downstream catches that. When no user can answer (an unattended run), pass the literal
`--author handle` and say plainly in your reply that the `Author` row needs the real handle before
the proposal merges.

Before you fill the `TBD` sections, invoke the `document-writing` skill: it shapes the draft, so
read it before writing, not after. A proposal is argued prose. Its introduction states the
contribution up front, its motivation moves from the known problem to the verifiable outcome the
ideation produced, and its detailed design is concrete enough to build from.

@@if languages.has_mirrors@@
When `languages.mirror_targets` includes proposals (here: @@languages.mirror_targets@@), rewrite
each `@@languages.mirror_suffix@@` mirror, title and prose, into natural @@languages.mirrors@@. The
scaffolder seeds it from the same input, so it is a starting point, not a translation.
@@if pack:ja@@
Write Japanese under the `japanese-document-writing` skill.
@@endif@@
@@endif@@

Run `@@bagu.python@@ @@bagu.kit_dir@@/lib/proposals.py check` once the sections are filled.

**Why a placeholder.** Ids are permanent and increase monotonically, and several branches are in
flight at once, so a number picked by hand races with other pull requests.
@@if app.id_bot@@
The id bot assigns the next id on `@@project.default_branch@@` when the proposal merges: it renames
the proposal's directory and rewrites the placeholder inside the proposal's own files.
@@else@@
The proposal merges with the placeholder and is told apart by its slug. Ids are assigned later, in
merge order, when the project runs its allocation.
@@endif@@
Because only the proposal's own files are rewritten, a new proposal never refers to another new
proposal by its placeholder. Refer to a sibling by its slug.

### Review the draft

@@include procedures/self-review.md@@

Scope the paths to `@@proposals.dir@@/`: this skill touches nothing else, and a stray file from
parallel work should not be reviewed with it. There is no pull request yet, so the judge skips any
part of the review contract that reads or posts to one.

### Run the gate

@@include procedures/gate.md@@

### Open the pull request, only when the user asks

Commit on the topic branch with a scoped message (`docs(proposals): …`) and push. Open the pull
request only when the user asks for one:

@@include procedures/open-pr.md@@

State in the body that the proposal carries the placeholder `@@proposals.id_placeholder@@`
@@if app.id_bot@@
and that the id bot assigns the real id when it merges. Never edit the number by hand.
@@else@@
and that the id is assigned after merge. Never edit the number by hand.
@@endif@@

## Extension points

- `principles`: the project's design rules that every idea must respect, beyond `AGENTS.md`.
