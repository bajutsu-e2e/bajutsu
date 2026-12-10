
Then read the [`docs/internals/`](../../../docs/internals/) page that the table in `AGENTS.md`
names for your area. The three prime directives bind every line:

1. **AI authors and investigates, never judges.** Never add a model call to the deterministic `run`
   or CI gate. Pass or fail comes only from machine-checkable assertions; AI belongs in `record`,
   `triage`, and draft paths.
2. **Determinism first.** Condition waits only; the one fixed pause is the capped, reasoned `sleep`
   step. An ambiguous selector fails immediately rather than tapping the first match.
3. **App-agnostic.** Per-app differences live in config (`targets.<name>`); the tool, the drivers,
   and the runner stay unchanged across targets.

When the item is `Deferred` for a prime-directive reason (the shape it describes would put a model
in the verdict, break determinism, or bake in a per-app assumption), the deferral rejects that
shape: treat it as `Rejected`.

**Keep the [`be-progress-tracker`](../be-progress-tracker/SKILL.md) page current.** Invoke it
through the Agent tool with `model: "haiku"` passed explicitly, since a subagent call does not
inherit that skill's frontmatter model. Check in after the item is resolved, after the plan is
confirmed, once per plan unit as it lands, after the review comes back clean, after the gate is
green, after the pull request opens, and after each follow-up round. Hand over the item's
repository-relative path (`roadmaps/BE-NNNN-<slug>/BE-NNNN-<slug>.md`) once the id exists on
`main`; a placeholder item has none. At each unit checkpoint hand over the plan's full ordered list
of unit titles, the unit that just finished, and the unit starting next, so the page shows one
Progress line per unit. Without an Agent tool, invoke the tracker inline when the checkpoint is
cheap, or skip it and say so once in your report. The tracker never gates this workflow.
