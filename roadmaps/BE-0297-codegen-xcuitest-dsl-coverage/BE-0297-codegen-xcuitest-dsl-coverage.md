**English** · [日本語](BE-0297-codegen-xcuitest-dsl-coverage-ja.md)

# BE-0297 — Expand XCUITest codegen's real-compile coverage to the full DSL surface

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0297](BE-0297-codegen-xcuitest-dsl-coverage.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0297") |
| Implementing PR | [#1278](https://github.com/bajutsu-e2e/bajutsu/pull/1278), [#1315](https://github.com/bajutsu-e2e/bajutsu/pull/1315), [#1332](https://github.com/bajutsu-e2e/bajutsu/pull/1332) |
| Topic | codegen coverage |
<!-- /BE-METADATA -->

## Introduction

The XCUITest codegen target is the one real-compile success story among the three codegen emitters.
The `xcuitest (codegen)` job of `ios-e2e.yml` generates a Swift file from
`demos/showcase/scenarios/components.yaml`, builds it with `xcodegen`, and runs it with a real
`xcodebuild test`.

By its own header comment, however, that scenario deliberately covers a narrow slice: `tap` (by
label, by traits, by id), `wait`, `type`, and basic assertions. Most of what
`bajutsu/codegen/xcuitest.py` emits is unreachable by any compiler. This item expands the compiled
fixture so that the gate proves what the emitter implements, not merely its simplest corner.

## Motivation

`tests/test_codegen.py` exercises far more of the emitter than the CI compile step does. Four groups
of constructs are checked only as substrings of the generated Swift and are never compiled:

- the text-editing steps `clear` / `delete` / `select` / `copy`
  ([BE-0265](../BE-0265-text-editing-steps/BE-0265-text-editing-steps.md))
- the `longPress` / `swipe` / `drag` gestures
- coordinate swipes
- compound selectors with `traits` and `index`

`within` is a geometric frame-containment constraint and stays unsupported by design. `_query()`
returns `UNSUPPORTED_SELECTOR` for it rather than real Swift, so it has no compiled coverage to add
and sits outside the scope of this item.

Two gaps are sharper still. First, `pinch` / `rotate` multi-touch emits real `.pinch(withScale:)` /
`.rotate(...)` XCTest calls (`xcuitest.py:169-180`). Nothing in the repository compiles those calls or
runs them against a device. The on-device conformance suite exercises the calls of the driver itself,
not the version that the codegen emitter produces.

Second, `forEach` / `if` control flow and `extract` have no emitter handling at all. They fall through
to a generic `// TODO: unsupported step` comment (`xcuitest.py:284`). A scenario that uses them
produces a no-op stub, and neither a compiler nor a test flags the gap.

The risk is concrete. An emitter change to any of these paths can break the syntax of the generated
Swift or its use of the real XCTest API, and every existing test would still pass, because those tests
are string-based by construction.

## Detailed design

The work breaks down MECE into the units below.

- **Extend the compiled scenario.** Add the following steps to `components.yaml`, or to a sibling
  scenario that the same `xcuitest (codegen)` job compiles:
  - text-editing steps (`clear` / `delete` / `select` / `copy`)
  - gesture steps (`longPress`, both `swipe` forms with direction and with coordinate `from`/`to`,
    and `drag`)
  - compound-selector steps (`traits` + `index`)

  The generated Swift for each construct is then built and run.
- **Compile and run `pinch` / `rotate`.** Add a multi-touch scenario to the compiled set. It reuses
  the showcase gestures screen that the driver-level `xcuitest (multi-touch)` job already exercises.
  The *emitted* `.pinch(withScale:)` / `.rotate(...)` calls are then compiled and run, not merely the
  calls of the driver.
- **Decide `forEach` / `if` / `extract` codegen: implement or declare unsupported explicitly.** Today
  these constructs degrade to a TODO comment without any warning. One resolution is to emit real Swift
  control flow and compile and run it. The other is to make the emitter raise a clear "unsupported for
  codegen" error at generation time instead of a silent stub. Either resolution closes the gap, and
  leaving the degradation silent does not.
- **Land incrementally, non-gating first for the new slices.** The existing `components.yaml` slice
  stays required. Extend it, or add a sibling scenario, as a non-gating signal until the newly compiled
  constructs prove stable. Then fold them into the required job.

## Alternatives considered

- **Leave the current narrow scenario as-is and rely on the string-based unit tests for the rest.**
  This status quo is what the item addresses. A substring match cannot catch a real Swift compile
  error or a real XCTest API misuse, and catching those is what a compiled scenario exists for.
- **Write a second, fully separate compiled scenario per uncovered construct.** This is more granular,
  but each new on-device Simulator job is expensive on metered macOS runners. Grouping the additions
  into the existing `components.yaml`, or into one sibling file, keeps the added CI cost proportionate.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Extend the compiled scenario with text-editing, gesture, and compound-selector steps.
- [x] Compile and run `pinch` / `rotate` multi-touch codegen output.
- [x] Resolve `forEach` / `if` / `extract` codegen: implement and compile, or fail loudly at generation time.
- [x] Land new slices non-gating first, promote once stable.

**Log**

- Resolved `forEach` / `if` / `extract` codegen by failing loudly (the second option above): the shared
  scenario walk (`bajutsu/codegen/common.py`, [BE-0083](../BE-0083-codegen-emitter-unification/BE-0083-codegen-emitter-unification.md)) now raises `CodegenError` at generation time
  for these runtime-only constructs, so all three emitters (XCUITest / Playwright / UI Automator)
  refuse them uniformly instead of emitting a silent no-op `// TODO` stub. The `web` context step
  (the third control-flow action) is deliberately left on its pre-existing unsupported-`// TODO` path,
  outside this item's named scope.
- Landed the compiled coverage for the remaining constructs as a **non-gating** codegen step. A new
  `ui-test-coverage` target (`demos/showcase/Makefile`) generates native XCUITest from scenarios
  already proven on-device by `bajutsu run` — `text_editing.yaml` (`select` / `copy` / `clear` /
  `delete`), `gestures.yaml` (`longPress`, directional `swipe`, `drag`), `gestures_multitouch.yaml`
  (`pinch` / `rotate`) — plus a small `codegen_extra.yaml` for the three constructs no proven
  scenario reaches (a coordinate `swipe`, an element-anchored `drag`, and a compound `traits` +
  `index` selector), so the *emitted* Swift for each is compiled and run, not only string-matched.
  The `xcuitest (codegen)` job runs it after the required `components.yaml` step with
  `continue-on-error` (like `actuation` / `golden`), skipping the committed Components class so only
  the new slice runs there; the generated files are gitignored. `tests/test_codegen.py` pins the
  Linux-checkable half — every coverage fixture stays codegen-able and emits its construct's
  primitive. The last box — promoting the slice into the required gate once it proves stable on the
  metered Simulator lane — is the remaining follow-up, so the item stays `In progress`.
- Promoted the coverage slice into the required gate, completing the last unit: the `Codegen
  coverage` step in `.github/workflows/ios-e2e.yml` drops `continue-on-error` (and its warning-only
  flag step), so a compile or run failure of the extended DSL surface now fails the `xcuitest
  (codegen)` job and the `E2E` gate alongside the required `components.yaml` step. The slice ran
  green as a non-gating signal across every run it executed since it landed, so it earned the gate.
  The item is now `Implemented`.

## References

- [BE-0265 — Text-editing steps: select, clear, delete, copy](../BE-0265-text-editing-steps/BE-0265-text-editing-steps.md)
- [BE-0083 — Unify the codegen emitters behind a shared scenario walk](../BE-0083-codegen-emitter-unification/BE-0083-codegen-emitter-unification.md)
- [BE-0282 — Real-backend network capture, mock, and assertion coverage in CI](../BE-0282-real-backend-network-coverage/BE-0282-real-backend-network-coverage.md)
- `bajutsu/codegen/xcuitest.py`, `tests/test_codegen.py`, `tests/orchestrator/test_gestures.py`,
  `demos/showcase/scenarios/components.yaml`, `demos/showcase/scenarios/codegen_extra.yaml`,
  `demos/showcase/Makefile` (`ui-test-coverage`), `.github/workflows/ios-e2e.yml`
  (`xcuitest (codegen)` and `xcuitest (multi-touch)` jobs)
