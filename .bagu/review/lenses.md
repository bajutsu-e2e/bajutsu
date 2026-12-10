### What this repository's gate already blocks

`make check` runs `ruff` with the `S` (Bandit-equivalent) family selected: hardcoded secrets,
unsafe `yaml.load`, `subprocess(shell=True)`, weak randomness, missing request timeouts, and
disabled certificate verification. It also runs `mypy --strict`, the docstring linter, and the
coverage floor. Do not re-flag anything in that set, and do not re-litigate a documented,
file-scoped `ruff` ignore in `pyproject.toml` (for example `S101` for `assert` or `S603` for bare
`subprocess` argv). Read the PR description and the linked roadmap (BE) item for intent before
judging a change.

### Design: the backend-agnostic `Driver` abstraction

Flag the deterministic core taking on knowledge of one backend (XCUITest, Playwright, or Android).
This seam is distinct from prime directive 3, which covers apps rather than backends; a leak here
makes every future backend harder to add.

### Security: this repository's surfaces

- **The `bajutsu serve` web surface.** Weigh missing authorization on a state-changing or
  file-reading endpoint, information disclosure (absolute paths, tokens, raw internal errors), and
  unvalidated request parameters. Trace values from an HTTP request, a scenario file, a selector, or
  a filename into a path, a subprocess argument, or a response. CodeQL covers some of this; do not
  re-flag a documented, dismissed false positive in `bajutsu/serve`.
- **`bajutsu/templates/serve.*.mjs`.** `make lint-js` runs `node --check` on these (syntax alone),
  so an id holding a `:` or `"` that is interpolated into YAML or JSON without escaping silently
  produces invalid output with nothing in the gate to stop it.

### Semantic bugs `mypy --strict` misses

A `Protocol` or `abc` method whose body is only a docstring (no `...`, no
`raise NotImplementedError`) while its return annotation is not `None`: it silently returns `None`
and the type checker accepts it.

### Roadmap proposals: the direction, not the detail

A proposal under `roadmaps/` describes work not yet built, and its specification can always be made
more precise. Post only a wrong direction, a contradiction within the item or with shipped behavior,
or a prime-directive violation. Leave edge cases, error handling, and naming the implementation will
settle to that implementation's own review.

### Documentation: what `make lint-docs` cannot check

`docs/AGENTS.md` binds every change to a `docs/` page, `README.md`, or `CONTRIBUTING.md`. Flag, each
with a concrete rewrite:

- **An appended edit:** a note, a second explanation, or an "also" paragraph beside text that states
  the same thing, where the rule is to rewrite the existing sentence.
- **A duplicated fact** another page already owns, where the rule is to link to it.
- **History, status, or a plan** worded so the gate's pattern check misses it.

### Prose lenses: where they apply here

The English prose lens also covers every roadmap item, `roadmaps/BE-NNNN-<slug>/BE-NNNN-<slug>.md`,
judged against the `document-writing` and `english-document-writing` skills. The Japanese prose
lens covers every roadmap mirror (`*-ja.md`) and Japanese in code comments, judged against the
`japanese-document-writing` skill.
