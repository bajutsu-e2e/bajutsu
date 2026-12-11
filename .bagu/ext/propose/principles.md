
Read [`docs/concepts.md`](../../../docs/concepts.md) as well. The three prime directives bound every
idea, and you say so when an idea brushes against one:

1. **AI authors and investigates, never judges.** Nothing you propose may put a model call into the
   deterministic `run` or CI gate. AI-flavored ideas live in `record`, `triage`, and draft paths.
2. **Determinism first.** Condition waits only; the one fixed pause is the capped, reasoned `sleep`
   step. An ambiguous selector fails rather than guessing.
3. **App-agnostic.** Per-app differences belong in config (`targets.<name>`), not in the tool, the
   drivers, or the runner.

The roadmap's "Not adopting" list and its self-healing items are precedents for reshaping an idea
that conflicts with one of them.

**Keep the [`be-progress-tracker`](../be-progress-tracker/SKILL.md) page current** at three
checkpoints: once the proposal is scaffolded, once the review comes back clean, and once the gate
is green. Invoke it through the Agent tool with `model: "haiku"` passed explicitly, since a
subagent call does not inherit that skill's frontmatter model. Hand over no roadmap path: the id
is allocated only after the merge, so the tracker's roadmap link stays dropped for the whole
proposal phase. The tracker never gates this workflow; skip a checkpoint rather than block on it.
