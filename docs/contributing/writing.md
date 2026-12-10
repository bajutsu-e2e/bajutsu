# Writing code comments, docstrings, and commit messages

Reference for the text a contributor writes in code and history. It covers inline comments, docstrings,
and commit subjects. Write them in English. Rules for `docs/` pages, README files, and
`AGENTS.md` live in [`docs/AGENTS.md`](../AGENTS.md).

## Inline comments

Python `#` lines and Swift `//` lines. Review enforces these rules, apart from the suppression
checks below.

- **Explain why, never what.** A comment carries what the code cannot say. Examples are the
  rationale, an invariant, a constraint, or a surprising consequence.
- **Delete a comment** that a reader could write from the adjacent line.
- **Two useful levels.** Precision sharpens the line: units, bounds, what `None` means. Rationale says
  why this way and why not the usual way.
- **Describe the code as it is.** Never describe the change that produced it.
- Phrases like "changed X to Y" or "per review" belong in the commit message or PR.
- **Cite a long argument instead of repeating it.**
- Past a handful of lines, state the conclusion in one clause. Cite `(BE-NNNN)` or `(docs/<page>.md)`.
- The comment must still make sense without the citation.
- **Keep independent facts.** A list of unrelated fixed facts keeps every line.
- **Name a growing contract.**
- When a comment keeps growing to cover a contract, extract a class or function. Move the text
  into its docstring.
- **Put the contract in the docstring.**
- A leading `#` block that says what a function does is a docstring in the wrong syntax.
- **Cite a roadmap item by its plain id**, `(BE-NNNN)`, in a code comment. Never a bare "unit 1" or "phase 5". Cite a
  PR (`PR #NNNN`) when no item covers the fact.
- **No commented-out code.** Delete it.
- **Match the surrounding density.** Do not comment code you did not change. Carry existing
  why-comments through a refactor.

| Marker | Form |
|---|---|
| `TODO` | `# TODO(BE-NNNN): <what unblocks it>`. Never a person's name or a bare `TODO` |
| Temporary workaround | Name the event that retires it, not "someday" |
| Suppression | Names its code and, when the code alone does not explain it, the reason: `# noqa: S310  # scheme validated above` |
| Section divider | One line: `# --- label ---` in Python, `// MARK: -` in Swift. No banner boxes |
| Dash | An em dash (`—`), not `--` |

Do not reformat an existing file's dividers as a side effect of an unrelated change. `ruff`
(`RUF100`) and strict `mypy` flag unused suppressions ([`pyproject.toml`](../../pyproject.toml)).

## Docstrings

The public API uses Google-style docstrings.

- Open with a one-line summary.
- Add `Args:` / `Returns:` / `Raises:` / `Yields:` / `Examples:` sections where they add meaning.
- Never restate types. The annotations carry them. Describe units, constraints, and what `None`
  means.
- Cover rationale, invariants (including anything that protects determinism), and edge cases.
- A module-private `_helper` gets one line of why and no `Args:` block.
- A `TypedDict` or constant-holder keeps per-field inline comments instead of `Args:` sections.

```python
def _contains(outer: Frame, inner: Frame) -> bool:
    """Whether `inner`'s frame sits inside `outer`'s (edges inclusive)."""
```

### The enforced surface

`make lint-docstrings` (part of `make check`) runs `ruff check --select D --ignore D102,D105,D107`.
It covers the `DOCSTRING_PATHS` list in the [`Makefile`](../../Makefile). The convention is
`google`, set in `[tool.ruff.lint.pydocstyle]` of [`pyproject.toml`](../../pyproject.toml).

- The list covers the migrated public surface:
  - Drivers, runner, scenario models, and assertions.
  - The CLI and Model Context Protocol (MCP) tools.
  - Config, evidence, and report.
  - Codegen and agents.
- Code outside the list keeps prose docstrings.
- Ignored by design:
  - `D102` covers public methods, which would force docstrings onto `Protocol` stubs.
  - `D105` covers magic methods.
  - `D107` covers `__init__`.
- An entry that names a path with no Python file fails the step. A moved package cannot
  drop out of the check.
- Add a module to `DOCSTRING_PATHS` in the same change that migrates its docstrings. Do not
  rewrite a module's docstrings as a side effect of an unrelated change.

## Commit messages

- Subject: `type(scope): summary`, imperative, for example `feat(run): add retry budget` ([`lint_pr.py`](../../scripts/lint_pr.py)).
- Types that need a scope: `feat` / `fix` / `chore` / `ci` / `refactor` / `test` / `perf`.
- `docs` takes an optional scope.
- A scope is lower-case words, digits, or one of `,` `_` `-`. `feat(run,record): …` is valid.
- `.githooks/commit-msg` refuses a non-conforming subject through
  `scripts/lint_pr.py --commit-msg`, which `commit.msg_lint_command` in
  [`.bagu/config.toml`](../../.bagu/config.toml) names. Merge, revert, `fixup!`, `squash!`, and
  `amend!` commits pass.
- Without `uv`, `commit-msg` warns and skips the subject check.
- `commit-msg` first scans the message body with `gitleaks` ([git workflow](git-workflow.md#secrets)).
- A `claude/be-NNNN-<slug>` branch gets a `Refs: BE-NNNN` trailer
  ([`10-roadmap-refs.sh`](../../.bagu/hooks/prepare-commit-msg.d/10-roadmap-refs.sh)).
  Delete it in the editor for a one-off.
- End the message with the attribution lines the agent supplies, when it supplies any.
- `make lint-pr` checks every commit on the branch against `origin/main` ([`lint_pr.py`](../../scripts/lint_pr.py)).

## References

- [`Makefile`](../../Makefile)
- [`pyproject.toml`](../../pyproject.toml)
- [`scripts/lint_pr.py`](../../scripts/lint_pr.py)
- [`.githooks/commit-msg`](../../.githooks/commit-msg)
