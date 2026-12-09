**English** · [日本語](BE-0566-bounded-while-step-ja.md)

# BE-0566 — Add a while step with a mandatory iteration bound

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0566](BE-0566-bounded-while-step.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0566") |
| Implementing PR | [#2823](https://github.com/bajutsu-e2e/bajutsu/pull/2823) |
| Topic | Scenario authoring features |
<!-- /BE-METADATA -->

## Introduction

The Domain Specific Language (DSL) gains a `while` step.
It repeats a list of steps for as long as an assertion holds.
Every `while` must declare `maxIterations`.
When the bound runs out and the condition still holds, the step fails.
The loop cannot run away, and it cannot give up without stopping the run.
A scenario stays a reviewable list of steps and never becomes a general program.

## Motivation

Authors sometimes must repeat an action until the screen changes.
One case is closing stacked dialogs until the screen shows none.
Another is tapping "Load more" until it disappears.
Today neither case has a direct form.
`if` runs its steps once.
`forEach` visits the elements that matched when the loop began, and it never reads the screen again.

Authors copy the same steps again and again behind `if`.
The copies hide the intent, and they break when the real count changes.

[BE-0033](../BE-0033-scenario-variables-control-flow/BE-0033-scenario-variables-control-flow.md) rejected unbounded loops and shipped bounded ones, and this item keeps that line.
The loop here takes its bound from the author, not from a match set.
Because the bound is mandatory, a reviewer can read the worst case in the diff.

A later reader can check that the item arrived in three ways:

- A scenario that closes stacked dialogs fits in one `while` step.
- A `while` without `maxIterations` fails at load time, before any device starts.
- A loop that reaches its bound fails with a message naming the condition and the bound.

The Maestro flow run item (slug `maestro-flow-run`) gains a second payoff.
Maestro's `repeat` with a `while` condition on the screen can translate once this step exists.

## Detailed design

### Grammar

The production sits beside `If` and `ForEach`:

```ebnf
While ::= { condition: <Assertion>, maxIterations: integer, steps: list(<Step>) }
```

A scenario writes it like this:

```yaml
- while:
    condition: { exists: { id: dialog.close } }
    maxIterations: 5
    steps:
      - tap: { id: dialog.close }
      - wait: { until: settled, timeout: 2 }
```

Three rules apply, and load-time validation enforces each one:

- `maxIterations` is mandatory: an integer from 1 to a grammar-stated ceiling, proposed as 100.
- `condition` takes the same `Assertion` as `If`. The language has no expressions and no scripts.
- `steps` is a non-empty list of steps.

### Semantics

`maxIterations` counts runs of the body.
The runner repeats this cycle:

1. Check the condition against a fresh read of the element tree, the same single read that `if` uses.
2. If the condition is false, the step ends and the scenario goes on.
3. If the condition is true and the body has already run `maxIterations` times, the step fails.
4. Otherwise run the body once and go back to the first point.

The body runs from zero to `maxIterations` times.
After the last allowed run, the runner checks the condition once more.
A true condition at that point fails the step.
The error message names the condition, the bound, and the number of runs.
An exhausted bound never passes. `scroll` behaves the same at `maxScrolls`.

### Waits and evidence

The loop adds no pause between iterations.
Steps in the body keep their own condition waits.
No fixed sleep appears anywhere in the design.
The condition read does not wait for the screen to settle.
A body whose last action leaves stale state needs its own condition `wait`.

The manifest records the number of body runs and the result of every condition check.
The manifest records body steps in the same form as `forEach` body steps.

### Scope

This item covers the grammar and model, load-time validation, and the runner.
It also covers the published schema and the documentation.
Component expansion also descends into the `while` body, as it does for `if` and `forEach`.
So do the nested-step validators: target stamping and the `setPrimaryTarget` placement rule.
Four items stay out of scope:

- A do-while or `until` form, because a condition-first loop covers the known need.
- `break` and `continue`, since they add paths that a reviewer must trace.
- Native code generation. Like `if` and `forEach`, generators refuse the step with a `CodegenError`.
- Authoring support in `record`.

### Prime-directive check

- **AI judges nothing.** The loop contains no language model call.
- **Determinism first.** The bound is mandatory and the condition is an assertion. No sleep exists.
- **App-agnostic.** The step names no app. Selectors in the condition stay in the scenario.

## Alternatives considered

- **An unbounded `while`.** [BE-0033](../BE-0033-scenario-variables-control-flow/BE-0033-scenario-variables-control-flow.md) rejected it. A scenario could diverge, and pass/fail would depend on logic the runner cannot bound.
- **A default bound when `maxIterations` is omitted.** The default would be a hidden number. A required field puts the worst case in front of the reviewer.
- **Proceed when the bound runs out.** `settled` works that way for a stabilization hint. A loop that gave up would look like success, so the step fails instead.
- **Unroll with nested `if` steps.** The copies hide intent and grow with the bound. They also stop at the cap without any error.
- **Expression conditions.** An expression language reopens the determinism question that [BE-0033](../BE-0033-scenario-variables-control-flow/BE-0033-scenario-variables-control-flow.md) settled.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Grammar and model: the `While` production, `maxIterations`, validation, and body expansion.
- [x] Runner: the check-and-run cycle, the error at the bound, and per-check evidence.
- [x] Published schema and the DSL grammar and scenario references, with the `docs/ja/` mirrors.
- [x] Tests: zero runs, two kinds of exit, an exhausted bound, and load-time rejection.
- [x] Code generators: refuse the step with a `CodegenError`, as for `if` and `forEach`.

Log:

- [#2823](https://github.com/bajutsu-e2e/bajutsu/pull/2823) — adds the `while` step: model, walkers, runner cycle, per-check evidence (manifest schema v28),
  `CodegenError` refusal, tests, and the English and Japanese docs. Completes every unit.

## References

- [BE-0033](../BE-0033-scenario-variables-control-flow/BE-0033-scenario-variables-control-flow.md): the bounded conditionals and loops that this item extends.
- [`docs/dsl-grammar.md`](../../docs/reference/scenario/README.md): the grammar that gains the `While` production.
- [`docs/scenarios.md`](../../docs/reference/scenario/README.md): the authoring reference for steps such as `if` and `forEach`.
- The Maestro flow run item (slug `maestro-flow-run`): the first consumer of the bounded loop.
