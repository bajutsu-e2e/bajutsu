**English** · [日本語](BE-0030-parameterized-shared-steps-ja.md)

# BE-0030 — Parameterized shared steps

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0030](BE-0030-parameterized-shared-steps.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0030") |
| Implementing PR | [#6](https://github.com/bajutsu-e2e/bajutsu/pull/6) |
| Topic | Scenario authoring features |
| Origin | MagicPod |
<!-- /BE-METADATA -->

## Introduction

Define and call reusable components with arguments via the `use` step, expanding `${params.*}` (`expand_components`). Components work alongside the `setup` prelude (no args). They remove duplication in common steps like login.

## Motivation

Most scenarios share a few common prefixes, such as logging in, accepting onboarding, or navigating to a screen. Copied into every scenario, that boilerplate repeats dozens of times. It drifts out of sync when the flow changes, and it bloats each file.

The existing `setup` prelude already covers the no-argument case: a fixed shared flow prepended to a scenario. It cannot vary by caller. A login flow that needs a different user per scenario has no way to take an argument, and neither does a navigation that targets a different tab.

Authors need a reusable unit of steps that accepts parameters. One definition then serves many call sites, with the value filled in per call.

## Detailed design

A [*component*](../../docs/reference/glossary.md) is a reusable, parameterized sequence of steps defined in its own file as a single mapping. The mapping holds a `params` list that names the arguments a caller must supply. It also holds the `steps` that reference them as `${params.<name>}` (`Component` in `bajutsu/scenario/`). A scenario invokes a component with the `use` step, `use: { component: <file>, with: { <name>: <value>, … } }`, and passes each declared param a value through `with`.

Expansion is a pure compile-time macro, not a runtime action. Before the run, `expand_components` walks every scenario and replaces each `use` step in place with the referenced component's steps. It substitutes the `with` values through the shared `${...}` interpolation primitive (`interp.interpolate`, keyed `params.<name>`).

A component may itself `use` another, so expansion recurses. These cases are hard errors:

- a reference cycle
- a missing or unknown param
- a residual `${params.*}` token that maps to no declared param
- nesting beyond `max_depth`

After expansion, no `use` steps remain. The deterministic runner only ever sees plain, fully expanded steps, so determinism is unaffected. `use` composes with the no-argument `setup` prelude. The load-time pass prepends the prelude (`apply_setups`) and expands components in that same pass.

## Alternatives considered

**Runtime call/return (treat a component as a subroutine the runner steps into).** Rejected. It adds a call stack and live frame state to the run loop for no behavioral gain, and it blurs the line between authoring sugar and execution. Compile-time expansion keeps the runner seeing only flat steps, so the executed scenario is exactly what the report shows.

**Inline-only reuse (YAML anchors / a templating engine over the file).** Rejected. Anchors duplicate text within one file, but they cannot cross files or take named arguments cleanly. A general templating engine invites arbitrary logic into scenario files. A named component with an explicit `params` contract is narrower, rejects unknown or missing params, and documents its own inputs.

## Progress

- [x] Shipped — see the *Implementing PR* above.

## References

`bajutsu/scenario/` (`use`/`expand_components`), [scenarios.md](../../docs/reference/scenario/README.md)
