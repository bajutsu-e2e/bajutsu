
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

**Keep the glossary current as the idea takes shape.** While you ideate, note every term the idea
coins or leans on: a new concept, a named component, a config block, a CLI command, a step or
assertion kind, an evidence kind, or a server or worker role. Check each against
[`docs/reference/glossary.md`](../../../docs/reference/glossary.md) and its category pages
(`docs/reference/glossary-*.md`) with `grep -ri '<term>' docs/reference/glossary*.md`, and reuse the
existing name and meaning instead of inventing a synonym. List every new term in the proposal's
detailed design under a short "Glossary" note: the term, a one-sentence definition, and the
glossary category page that should hold it. The glossary itself describes only what has shipped, so
the entry is written by the implementation pull request, in the same commit as the behavior and
the docs page that owns it ([`docs/AGENTS.md`](../../../docs/AGENTS.md)). When the proposal changes
the meaning of an existing entry, name that entry in the note too.
