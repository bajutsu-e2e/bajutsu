- **This repository's checks.** `mypy` is strict and `ruff` is configured in
  [`pyproject.toml`](../../../pyproject.toml); fullwidth and Japanese characters in strings are
  intentional. The Python core needs no Simulator, so cover the logic in the fast suite.
- **Regenerate the reference.** After changing a scenario or config model, a CLI option, or a
  driver capability, run `make docs-reference`. Docs follow
  [`docs/AGENTS.md`](../../../docs/AGENTS.md).
- **Honor the directives in the code itself:** condition waits, ambiguous selectors that fail, new
  knobs in `targets.<name>` config, and no model anywhere on the `run` or CI path.
- **The prime directives bind Phase B** exactly as `implement-proposal` states them: no model on the
  `run` or CI gate, condition waits only, and per-app differences in config.
- **The progress tracker.** Keep the [`be-progress-tracker`](../be-progress-tracker/SKILL.md)
  checkpoints that `propose` and `implement-proposal` define, on the `BE-XXXX` placeholder
  throughout. Hand over no roadmap path in either phase: the id exists only after this PR merges.
  Dispatch each with `model: "haiku"` passed explicitly; a skipped checkpoint is advisory only.
- **Write the glossary entries.** List each term the idea coins in the proposal's "Glossary" note,
  and add its entry to the matching `docs/reference/glossary-*.md` page in this same PR, with no
  proposal id in the entry.
