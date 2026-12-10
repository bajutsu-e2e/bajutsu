**English** · [日本語](BE-0567-maestro-flow-run-ja.md)

# BE-0567 — Run Maestro flows directly through a deterministic translation

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0567](BE-0567-maestro-flow-run.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0567") |
| Implementing PR | [#2824](https://github.com/bajutsu-e2e/bajutsu/pull/2824) |
| Topic | Authoring experience |
<!-- /BE-METADATA -->

## Introduction

Bajutsu can run a Maestro flow file directly with `bajutsu run --maestro <flow.yaml>`.
A deterministic translator turns the flow into an ordinary Bajutsu scenario in memory.
The existing runner then runs that scenario.
The translation is idempotent.
The same flow and options always yield the same scenario, byte for byte.
A flow with no faithful translation stops the run before any device starts.
A team can move off Maestro one flow at a time.
The compatibility target is numeric and measured at the Domain Specific Language (DSL) level.

## Motivation

Teams that already own Maestro flows face a hard choice when they weigh Bajutsu.
They can rewrite every flow by hand before they see any value, or they can stay.
Neither path lets a team keep one suite green while it moves over.

This item removes that choice.
A flow that translates runs under Bajutsu's runner today.
It gets the same evidence, reports, and pass/fail judgment as a native scenario.
A flow that does not translate fails fast and lists the exact commands in the way.
The migration becomes a shrinking list of those commands.

One number tells a later reader whether the item worked.
The compatibility score is the share of documented Maestro command forms that translate.
A form translates when it maps onto the Bajutsu DSL.
A command form is one command with one parameter shape, such as `tapOn` with an `id`.
Eligible forms are the ones Bajutsu can accept without breaking a prime directive.
The first release targets 70 percent of all documented forms and 90 percent of the eligible forms.
A script prints both numbers, and the gate fails when the count of translating forms drops.

Maestro and Bajutsu disagree on determinism, and the translator must not hide that.
Maestro retries and waits implicitly.
Maestro picks the first match among ambiguous elements.
Maestro also runs JavaScript inside a flow.
Bajutsu waits on conditions alone and fails on an ambiguous selector.
Bajutsu keeps every language model and script off the run path.
[BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md) records that stance.
The design below keeps those rules and makes each divergence visible.

## Detailed design

### Entry point and the translator

`bajutsu run --maestro <flow.yaml>` loads the flow and translates it.
The resulting scenario goes to the same runner as `bajutsu run <scenario.yaml>`.
`--maestro-dump` prints the translated scenario as canonical YAML and exits.
The dump is the exit path from Maestro, and plain `bajutsu run` runs its output unchanged.

The translator is a pure function of three inputs.
The inputs are the flow bytes, the files it includes, and the options.
Its output is a scenario model plus a report.
It reads no clock, environment variable, network, or language model.
Files that `runFlow` includes resolve from the directory of the including file.
The translator reads them in the same call.

Idempotency is a tested property with two parts:

- Translating one flow twice with the same options yields byte-identical canonical YAML.
- Loading a dump and dumping it again yields the same bytes.

### Command mapping

The inventory below comes from the author's knowledge of Maestro.
Check it against the official command reference before fixing the score denominator.
Progress tracks that check.
The categories stay stable even if single commands move.

| Maestro commands | Disposition |
|---|---|
| `launchApp`, `stopApp`, `killApp`, `clearState` | Launch preconditions and `relaunch`, with `appId` matching the config target |
| `tapOn`, `doubleTapOn`, `longPressOn`, `inputText`, `eraseText` | The matching action steps |
| `scroll`, `swipe`, `back`, `pressKey` | The matching action steps |
| `assertVisible`, `assertNotVisible` | `assert: exists` and `wait` until gone |
| `extendedWaitUntil`, `scrollUntilVisible` | `wait` with a timeout, and `scroll` bounded by `maxScrolls` |
| `runFlow`, `when` conditions | Components (`use`) and `if` |
| `repeat` with `times` | The steps unrolled that many times |
| `openLink`, `setLocation`, `setOrientation`, `hideKeyboard`, `takeScreenshot` | The existing device and capture steps, where one exists |
| Flow header `env` and `tags` | The templating layer and scenario tags |
| `evalScript`, `runScript`, `assertTrue`, JavaScript in `${...}` | Not translatable, since a script cannot be made checkable |
| `assertWithAI` and other model-judged commands | Not translatable, since a model may not judge |
| `waitForAnimationToEnd` | `wait` until `settled`, narrowed as described below |
| `retry` | Not translatable, since it is implicit tolerance |
| `repeat` with `while` on a screen condition | The bounded `while` step, with the bound from `--maestro-while-max` |
| `repeat` with `while` on a script condition | Not translatable, since a script cannot be made checkable |

### Strict translation, never silent

The translator is all or nothing.
It collects every untranslatable command in the flow, then exits nonzero with a report.
Each report entry names the file, the line, the command, and the reason.
No device starts.
Skipping a command would change what the flow asserts, and a changed assertion is a changed verdict.

The report has three classes:

- **Unsupported:** the command has no deterministic Bajutsu form, so the run stops.
- **Strictness divergence:** the command translates, but Bajutsu is stricter than Maestro. An ambiguous selector fails instead of taking the first match. The run continues and the report says so.
- **Narrowed:** the command translates with a stated limit, such as a regular expression dialect gap.

### Selectors and waits

A Maestro `text` is a regular expression that matches the whole label.
The translator maps text without metacharacters to a literal `label` selector.
It maps other text to `labelMatches`, anchored as `^(?:<pattern>)$`.
The anchors matter because `labelMatches` searches instead of matching the whole label.
A construct that means something different in Python's `re` stays unsupported.

Maestro waits implicitly before `tapOn` and `assertVisible`.
The translator makes that wait explicit with a condition `wait` and a timeout before the action.
One constant sets the default timeout, and `--maestro-timeout` overrides it.
The implementation checks the official reference first.
It then sets that constant to Maestro's documented auto-wait.
The translator never emits a fixed sleep.

Maestro's `repeat` with `while` has no bound.
The bounded `while` step item (slug `bounded-while-step`) requires one.
The translator never invents that number.
The author passes it with `--maestro-while-max`, and the report lists the choice as narrowed.
Without the flag, or until that item lands, the translator refuses such a loop.

`waitForAnimationToEnd` maps to `wait: { until: settled }`.
That wait polls until the screen stops changing, then proceeds on timeout without failing.
Maestro's command also proceeds when the animation does not end.
The mapping carries the narrowed class.
Bajutsu reads the UI tree, and a tree can stay still while pixels animate.
The implementation checks whether `renderSettled` fits better, even though a timeout fails that wait.
Either way, the command stays a condition wait with a timeout, never a fixed pause.

### Compatibility corpus and score

A corpus of flows covers every command form.
We write the flows for this item from the public Maestro documentation.
They are original examples that copy neither documentation text nor Maestro source.
The translator reuses no Maestro code.

`make maestro-compat` translates the corpus and prints two scores:

- the share of all documented command forms that translate
- the share of eligible forms that translate

The report lists each ineligible form by name, with its reason.
The reasons are script evaluation, model judgment, and implicit tolerance.
Listing them keeps the second number honest.
Shrinking the eligible set cannot raise the score unnoticed.
A floors file records both scores and the count of forms that translate.
The gate ratchets on that count and fails when it falls.
A newly documented form then lowers a score without failing the gate.
The mechanism copies the coverage ratchet in `coverage-floors.json`.

The web subset of the corpus also runs end to end under Playwright in the gate.
Maestro supports web flows, and that lane needs no Simulator.
A Linux machine can verify translation and the run together.
Mobile forms get translation checks plus the existing iOS and Android lanes.

### Prime-directive check

- **AI judges nothing.** The translator and the run path contain no language model call.
- **Determinism first.** Waits are conditions, ambiguity fails, and unsupported commands stop the run.
- **App-agnostic.** The flow's `appId` resolves through `targets.<name>` in the config. The translator holds no per-app knowledge.

## Alternatives considered

- **A one-shot `bajutsu import maestro` that writes a scenario file.** It forks the source of truth. Maestro flows keep changing during a migration. Direct run keeps one source until the cutover. `--maestro-dump` still gives the one-shot exit.
- **Skip untranslatable commands and run the rest.** A skipped assertion changes the verdict. A green run would mean less.
- **Embed a JavaScript engine for `evalScript`.** Script results are not machine-checkable assertions. The engine adds a large dependency and reopens the determinism question that [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md) settled.
- **Translate with a language model.** Model output differs between runs, which breaks idempotency. Authoring help for unsupported commands belongs in a later `record`-side item.
- **Call the Maestro runtime as an external process.** That applies Maestro's judgment. Bajutsu's determinism guarantees and evidence do not apply.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Re-verify the command inventory against the official reference and fix the denominator.
- [x] Flow reader: the config header, the command list, and `runFlow` includes, into an intermediate model.
- [x] Translator: selectors and actions, waits and flow control, plus the report.
- [x] Entry points: `bajutsu run --maestro`, `--maestro-dump`, `--maestro-timeout`, and `--maestro-while-max`.
- [x] Idempotency tests: byte-identical double translation and dump round trip.
- [x] Compatibility corpus, `make maestro-compat`, the floors file, and the gate step.
- [x] Web corpus subset that runs end to end under Playwright in the gate.
- [x] Documentation in `docs/cli.md` and the `docs/ja/` mirror.

Log:

- 2026-12-07 — [#2824](https://github.com/bajutsu-e2e/bajutsu/pull/2824): all eight units landed in one change. Notes on where the build differs from, or settles,
  the design:
  - **Score.** 66 of 119 command forms translate: 55.5 percent of all forms and 61.7 percent of the
    eligible ones. Both are below the 70 and 90 percent targets in *Motivation*. Most of the rest need
    a Bajutsu step or driver feature that does not exist: a screen-wide swipe, orientation, airplane
    and dark mode, recording, keyboard dismissal, app termination, and positional or checked-state
    selectors.
  - **Inventory.** Checked against the official command reference, which documents a 7 second wait for
    `assertVisible` and `assertNotVisible`. That value is the default timeout.
  - **`waitForAnimationToEnd`** maps to `settled`, not `renderSettled`: Maestro proceeds on timeout,
    and `renderSettled` would fail.
  - **`env`** is substituted during translation, since a scenario has no file-level constants.
  - **`repeat` with `while`** is refused, as [BE-0566](../BE-0566-bounded-while-step/BE-0566-bounded-while-step.md) has not landed.
  - **Handover to the runner.** The runner loads the translated YAML under the flow file's own path,
    so baselines and refs resolve beside the flow.
  - **Web corpus.** The Playwright flows run in the required `E2E (web)` check. `make check` runs no
    browser, so it only checks that they translate.

## References

- [`DESIGN.md`](../../docs/concepts.md) and [`AGENTS.md`](../../AGENTS.md): the prime directives this item must respect.
- [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md): the determinism stance that rules out implicit retry.
- [BE-0083](../BE-0083-codegen-emitter-unification/BE-0083-codegen-emitter-unification.md): the shared scenario walk, the same idea in the opposite direction.
- [`docs/dsl-grammar.md`](../../docs/reference/scenario/README.md): the normative grammar the translator targets.
- [Maestro documentation](https://docs.maestro.dev): the source of the command inventory. We wrote the inventory without access to that site, so it needs re-verification.
