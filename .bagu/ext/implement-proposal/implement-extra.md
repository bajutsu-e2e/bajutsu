- **This repository's checks.** `mypy` is strict and `ruff` is configured in
  [`pyproject.toml`](../../../pyproject.toml); fullwidth and Japanese characters in strings are
  intentional. The Python core needs no Simulator, so cover the logic in the fast suite.
- **Regenerate the reference.** After changing a scenario or config model, a CLI option, or a
  driver capability, run `make docs-reference`. Docs follow
  [`docs/AGENTS.md`](../../../docs/AGENTS.md).
- **Honor the directives in the code itself:** condition waits, ambiguous selectors that fail, new
  knobs in `targets.<name>` config, and no model anywhere on the `run` or CI path.
- **Write the glossary entries.** Add every term the proposal's "Glossary" note lists to the
  matching category page `docs/reference/glossary-*.md` (or to
  [`docs/reference/glossary.md`](../../../docs/reference/glossary.md) for a core CLI, config, or
  scenario term), in the same commit as the behavior. After editing the hub page, re-copy it with
  `cp docs/reference/glossary.md bajutsu/scenario_author_skill/references/glossary.md`: the skill
  bundle's copy must stay byte-identical or `make check` fails. Write the entry for what the code does when
  it ships, link the page that owns the topic, and cite no proposal id. Also add a term the
  implementation introduced that the note missed.
