**English** · [日本語](BE-0380-fix-issue-skill-ja.md)

# BE-0380 — A fix-issue skill ships small GitHub issues without a roadmap item

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0380](BE-0380-fix-issue-skill.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0380") |
| Implementing PR | [#1679](https://github.com/bajutsu-e2e/bajutsu/pull/1679) |
| Topic | Contributor workflow |
<!-- /BE-METADATA -->

## Introduction

This item adds `fix-issue`, a skill that ships a plain GitHub issue end to end. The skill covers
implementation, review, the gate, and a Draft pull request (PR). A plain issue is a small bug, a
papercut, or a scoped improvement that never warranted a roadmap (Bajutsu Evolution, BE) item. The
skill touches no roadmap file and needs no new label.

`fix-issue` plays the same role for a bare issue that
[`implement-be`](https://github.com/bajutsu-e2e/bajutsu/blob/501ccdb7fa7bd92cdc32835918ce4c5ab2e1041c/.apm/skills/implement-be/SKILL.md) plays for a numbered BE item. It reuses the
implementation, review, and follow-up steps of `implement-be` directly. It diverges in two places
where a plain issue differs from a BE item: how the skill claims ownership, and what closes the loop
once the fix merges.

## Motivation

A contributor can already file a lightweight bug or improvement without writing a BE proposal. The
`bug` and `enhancement` issue templates
([`bug_report.yml`](../../.github/ISSUE_TEMPLATE/bug_report.yml),
[`feature_request.yml`](../../.github/ISSUE_TEMPLATE/feature_request.yml)) exist for that case. Their
`config.yml` already tells a filer to reach for the roadmap when an idea is large. The
[`task-select`](../../.apm/skills/task-select/SKILL.md) skill already surveys these open issues
alongside the roadmap and ranks them as candidates for the next task.

Nothing ships a candidate once someone picks it, though. `implement-be` turns a plan into a merged
fix, but every one of its steps assumes a BE file exists. It reads a `Status` field and claims a
bot-managed tracking issue ([BE-0109](../BE-0109-roadmap-tracking-issues/BE-0109-roadmap-tracking-issues.md)). It flips that `Status` to `Implemented` and prefixes the PR
title with `[BE-NNNN]`. A one-line bug fix has none of that scaffolding.

A session that picks up a plain issue today faces two bad options:

- Inflate the issue into a BE proposal it does not need.
- Reproduce the branch, review, and gate discipline of `implement-be` from memory. Two sessions doing
  so have no guarantee they do it the same way.

A natural first fix is a new label. A maintainer would apply it after judging an issue small enough
to skip a BE item, the way
[BE-0109](../BE-0109-roadmap-tracking-issues/BE-0109-roadmap-tracking-issues.md) already labels
roadmap-tracking issues. This item skips that label on purpose. The boundary between "ship it as a
plain fix" and "this needs a proposal" is a judgment call. The call can surface mid-fix, not only at
filing time, so the skill itself makes it.
[`ideation`](https://github.com/bajutsu-e2e/bajutsu/blob/501ccdb7fa7bd92cdc32835918ce4c5ab2e1041c/.apm/skills/ideation/SKILL.md) already judges the opposite boundary this way. It
redirects a user who wants to build, not propose, without leaning on a label to draw that line.

## Detailed design

1. **No new label: the skill judges scope fit and escalates when a fix does not fit.** Before
   planning a fix, `fix-issue` checks the issue's scope against a short bar:
   - one clear cause
   - a localized change
   - no user-facing behavior or configuration surface beyond what the issue already specifies
   - no tension with the [three prime directives](../../AGENTS.md#prime-directives-do-not-violate)

   When a fix turns out to need a design decision, a cross-cutting change, or a reshaping of an idea
   that brushes a directive, the skill stops and tells the user why. It points at
   [`ideation`](https://github.com/bajutsu-e2e/bajutsu/blob/501ccdb7fa7bd92cdc32835918ce4c5ab2e1041c/.apm/skills/ideation/SKILL.md) or
   [`propose-and-build`](../../.apm/skills/propose-and-build/SKILL.md) instead of continuing. It
   also releases the claim that design point 2 made (`gh issue edit <N> --remove-assignee @me`), so
   an escalated issue does not stay marked as in flight. This valve can trigger at any point through
   the planning stage of step 3, because the true shape of a fix does not always show in the issue
   body alone.
2. **Ownership through the issue's own assignee field, not a bot-managed tracking issue.** [BE-0109](../BE-0109-roadmap-tracking-issues/BE-0109-roadmap-tracking-issues.md)
   never syncs a plain issue, so `fix-issue` checks and claims ownership on the issue directly. It
   runs `gh issue view <N> --json state,assignees` first. It then runs
   `gh issue edit <N> --add-assignee @me` when the issue is open and carries no assignee, or already
   carries the current user. A closed issue stops the skill, and so does an issue assigned to someone
   else. `implement-be` applies the same assignee rule to a BE tracking issue. Its step 1 `Status`
   read is the guard that the state check replaces here.
3. **The ship-the-code steps reuse `implement-be` almost word for word.** The skill grounds itself in
   the linked code and tests. It opens a one-topic branch (`claude/fix-issue-<N>-<slug>`) and drafts
   a short plan: the files it will touch, the machine-checkable outcome, and the tests to add. It
   confirms the plan with the user before writing code. Implementation matches the grain of the
   codebase. A two-role self-review then checks the diff against
   [`.github/claude-review-prompt.md`](https://github.com/bajutsu-e2e/bajutsu/blob/501ccdb7fa7bd92cdc32835918ce4c5ab2e1041c/.github/claude-review-prompt.md)
   ([BE-0347](../BE-0347-bounded-ci-review-cycle/BE-0347-bounded-ci-review-cycle.md)). `make check`,
   never an AI call, is the sole verdict on the [Tier-2 gate](../../docs/reference/glossary.md).
   These steps need no re-specification here. `fix-issue` points straight at the steps of
   `implement-be`.
4. **What differs from a BE-item PR.**
   - There is no `Status` field to flip, so the roadmap-promotion step of `implement-be` has no
     counterpart here.
   - The PR title keeps the plain scoped subject with no `[BE-NNNN]` prefix. This matches the shape
     that [`docs/ai-development.md`](../../docs/contributing/README.md) documents for a PR with no roadmap
     item.
   - The PR body adds `Closes #<N>`, so merging the PR closes the source issue.
   - The Draft PR opens on its own once the self-review and the gate both come back clean
     ([BE-0230](../BE-0230-hands-free-implement-review-loop/BE-0230-hands-free-implement-review-loop.md)).
   - The exception in step 10 of `implement-be` carries over unchanged. A fix whose diff is
     documentation-only opens **Ready for review** with `--reviewer bajutsu-e2e/steering-committee`,
     not as a Draft.
   - The same bounded `pr-followup` loop then drives the PR to quiet-and-green. It uses the stop
     conditions, escalation rules, and iteration caps that `implement-be` already uses.
5. **New skill files.**
   - A host-neutral `.agent-workflows/fix-issue/workflow.md` carries the steps above.
   - A Claude Code adapter, `.claude/skills/fix-issue/SKILL.md`, declares `model: opus` in its
     frontmatter. That is the same Heavy tier as `implement-be`, since both ship product code.
   - A Codex adapter, `.agent-hosts/codex/skills/fix-issue/SKILL.md`, keeps the host parity that
     every existing skill has today ([`CLAUDE.md`](../../.apm/AGENTS.md)).
   - [BE-0390](../BE-0390-apm-skill-management/BE-0390-apm-skill-management.md) later folded the three files into the single source `.apm/skills/fix-issue/SKILL.md`.
6. **Documentation and hand-off wiring.**
   - [`docs/ai-development.md`](../../docs/contributing/README.md) (and its `docs/ja/` mirror) gains a
     `fix-issue` → `opus` (Heavy) line in the per-skill model list. The line sits next to the entry
     for `propose-and-build`, for the same reason. The page also gains a short note beside "Authoring
     and shipping roadmap items: the three skills". The note points at `fix-issue` as the sibling
     path for work that never receives a BE id.
   - The bullet "Who opens the PR depends on the work ([BE-0230](../BE-0230-hands-free-implement-review-loop/BE-0230-hands-free-implement-review-loop.md))" in [`CLAUDE.md`](../../AGENTS.md)
     names `fix-issue` alongside `implement-be` under "Implementation work." A `fix-issue` PR is the
     same self-contained, gate-green change. That bullet already auto-opens such a PR as a Draft and
     drives it with the paced follow-up loop.
   - Step 5 of [`task-select`](../../.apm/skills/task-select/SKILL.md) recommends
     `fix-issue #<N>` as the next command when the chosen candidate is a bare GitHub issue with no BE
     id. Its existing `implement-be BE-NNNN` recommendation stays for a roadmap item.

## Alternatives considered

- **A new `quick-fix` label, applied once a maintainer judges an issue small enough to skip a BE
  item.** Rejected.
  - The label would need its own maintained taxonomy: who applies it, whether it needs a sync
    workflow like the `roadmap-tracking` label of [BE-0109](../BE-0109-roadmap-tracking-issues/BE-0109-roadmap-tracking-issues.md), and what happens when someone applies it
    to the wrong issue.
  - The skill can already draw this distinction by reading the issue itself.
  - A static label fixed at filing time cannot see a fix turn out to need a design call
    mid-investigation. The escalation valve of design point 1 can.
- **Repurposing the existing `good first issue` label.** Rejected. That label already carries an
  established, human-facing meaning: approachable for a newcomer. Overloading it with an "AI-ready"
  sense would make the two meanings hard to tell apart on sight.
- **Extending `implement-be` to accept a bare issue number.** Rejected. Every step of that skill
  assumes a BE file exists: the `Status` metadata, the `Implementing PR` row, the `[BE-NNNN]` prefix.
  Accepting an issue would mean branching around each of those, not reusing them. That adds
  conditional complexity to a skill whose contract is otherwise unconditional. A smaller sibling
  skill keeps both contracts easy to follow.
- **Leaving the work to ad hoc sessions, as today.** Rejected.
  - Each session reproduces the branch, review, and gate discipline of `implement-be` from memory,
    with no guaranteed consistency.
  - The work does not compose with `task-select`. That skill already surfaces plain issues as
    candidates but has nothing to hand off to once someone picks one.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] 1. Scope-fit judgment in place of a label, including the escalation valve to `ideation` /
  `propose-and-build` and the claim release that keeps an escalated issue from reading as in flight.
- [x] 2. Open-state and ownership check, and the claim, through the issue's native `state` and
  assignee fields.
- [x] 3. Ship-the-code steps reused from `implement-be` (branch, plan confirmation, implementation,
  two-role self-review, the gate).
- [x] 4. The differences from a BE-item PR: no `Status` flip, no `[BE-NNNN]` prefix, `Closes #<N>`
  in the body, the same auto-opened Draft PR (with `implement-be`'s documentation-only Ready-for-review
  exception carried over) and bounded `pr-followup` loop.
- [x] 5. New skill files: the host-neutral workflow, the Claude Code adapter, and the Codex adapter.
- [x] 6. Documentation wiring: `docs/ai-development.md` (+ ja), `CLAUDE.md`, and `task-select`.

## References

- [`implement-be`](https://github.com/bajutsu-e2e/bajutsu/blob/501ccdb7fa7bd92cdc32835918ce4c5ab2e1041c/.apm/skills/implement-be/SKILL.md) — the BE-item counterpart this
  skill mirrors for a plain issue, and the source of the steps it reuses unmodified.
- [`ideation`](https://github.com/bajutsu-e2e/bajutsu/blob/501ccdb7fa7bd92cdc32835918ce4c5ab2e1041c/.apm/skills/ideation/SKILL.md) — the skill this one's escalation valve
  points to, and the precedent for judging a scope boundary inside a skill rather than with a label.
- [`propose-and-build`](../../.apm/skills/propose-and-build/SKILL.md) — the other escalation
  target, for a small idea whose design is already settled enough to author and build in one PR.
- [`task-select`](../../.apm/skills/task-select/SKILL.md) — the read-only skill that already
  ranks plain GitHub issues as candidates, and gains the hand-off to `fix-issue` in design point 6.
- [BE-0109](../BE-0109-roadmap-tracking-issues/BE-0109-roadmap-tracking-issues.md) — GitHub Issues as
  the ownership tracker for open roadmap items, and the bot-managed mechanism this item's issues stay
  outside, since they are never tied to a BE id.
- [BE-0230](../BE-0230-hands-free-implement-review-loop/BE-0230-hands-free-implement-review-loop.md) —
  the auto-opened Draft PR and bounded `pr-followup` loop this item reuses for a plain-issue fix.
- [BE-0347](../BE-0347-bounded-ci-review-cycle/BE-0347-bounded-ci-review-cycle.md) — the two-role,
  two-model local self-review this item's implementation step runs before opening the PR.
- [`.github/ISSUE_TEMPLATE/bug_report.yml`](../../.github/ISSUE_TEMPLATE/bug_report.yml) and
  [`feature_request.yml`](../../.github/ISSUE_TEMPLATE/feature_request.yml) — the existing intake
  templates this item ships fixes for, unchanged.
- [`docs/glossary.md`](../../docs/reference/glossary.md) — the Tier-2 gate this item's
  implementation step defers to as the sole pass/fail authority.
