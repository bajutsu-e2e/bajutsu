- **This repository's checks.** `mypy` is strict and `ruff` is configured in
  [`pyproject.toml`](../../../pyproject.toml); fullwidth and Japanese characters in strings are
  intentional. The Python core needs no Simulator, so cover the logic in the fast suite.
- **Regenerate the reference.** After changing a scenario or config model, a CLI option, or a
  driver capability, run `make docs-reference`. Docs follow
  [`docs/AGENTS.md`](../../../docs/AGENTS.md).
- **Honor the directives in the code itself:** condition waits, ambiguous selectors that fail, new
  knobs in `targets.<name>` config, and no model anywhere on the `run` or CI path.
