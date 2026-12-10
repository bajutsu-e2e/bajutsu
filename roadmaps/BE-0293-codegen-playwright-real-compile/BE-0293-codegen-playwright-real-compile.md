**English** · [日本語](BE-0293-codegen-playwright-real-compile-ja.md)

# BE-0293 — Real-compile verification for the Playwright (TypeScript) codegen target

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0293](BE-0293-codegen-playwright-real-compile.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0293") |
| Implementing PR | [#1277](https://github.com/bajutsu-e2e/bajutsu/pull/1277), [#1314](https://github.com/bajutsu-e2e/bajutsu/pull/1314) |
| Topic | codegen coverage |
<!-- /BE-METADATA -->

## Introduction

`bajutsu codegen --emit playwright` turns a scenario into a TypeScript Playwright test file. Nothing in
the repository ever compiles or runs that file, because every assertion in
`tests/test_codegen_playwright.py` checks the emitted source as a string.

This item adds the missing gate. The gate generates a scenario's Playwright test, executes it with
the real `@playwright/test` runner against a real browser, and asserts that it passes. It mirrors the
real-compile gate that the XCUITest codegen target already has: the `xcuitest (codegen)` job of
`ios-e2e.yml`.

## Motivation

The emitter's unit tests are thorough at the level they operate on. For a given step, they confirm
that the right TypeScript call comes out (`page.getByTestId(...)`, `expect(...).toBeVisible()`, and
so on). They cannot confirm the actual claim of codegen: that the emitted file is a real, runnable
native test.

A substring match proves that `import { test, expect } from '@playwright/test';` is present in the
text. It says nothing on three other questions:

- whether the file compiles under a real `tsconfig`
- whether a chained call resolves against the actual API surface of the installed `@playwright/test`
  version
- whether the emitted assertions pass against a live page

A wrong method name, a malformed template literal, or an emitter change that drifts from the real
Playwright API would pass all 453 lines of `tests/test_codegen_playwright.py`. The defect would surface
when a user tries to run the generated file.

No workflow or Makefile target closes this gap today. The `e2e` target of `demos/web` drives the
Playwright backend directly through Bajutsu's own driver layer at runtime. It never touches codegen
output, so it cannot stand in for this check.

The XCUITest codegen target already proves the model. The `ui-test` target of
`demos/showcase/Makefile` generates a Swift file, builds it with `xcodegen`, and runs it with a real
`xcodebuild test`. That job is a required CI check. Playwright has no analogous step, even though it
is the cheaper of the two targets to verify: it needs no Simulator and no macOS runner, merely the
Chromium install that `demos/web` already carries.

## Detailed design

Proposal altitude. The work is MECE along the units below.

- **Emit and land a fixture.** Generate a `demos/web` scenario's Playwright test via
  `bajutsu codegen --emit playwright`. Check the emitted `.spec.ts` in, the same way
  `ComponentsUITests.swift` is checked in for the XCUITest target.
- **Run it for real.** Execute the generated spec with the real `@playwright/test` runner against the
  Chromium that `demos/web` already installs, and assert that the run passes. A `tsc --noEmit` syntax
  check alone does not suffice (see *Alternatives considered*).
- **Wire it into CI.** Add a Makefile target that mirrors `ui-test`, and a `web-e2e.yml` job that
  mirrors `xcuitest (codegen)`. Land it non-gating first, per the signal-then-required precedent set
  by [BE-0282](../BE-0282-real-backend-network-coverage/BE-0282-real-backend-network-coverage.md),
  and promote it once it proves stable.
- **Match the XCUITest floor, not exceed it.** Scope the fixture scenario to the same DSL surface the
  current XCUITest codegen gate covers (`tap` / `wait` / `type` / basic assertions). Both targets then
  start from a comparable real-compile floor. Expanding the *compiled* DSL coverage of either
  emitter beyond that floor is a separate, following concern.

## Alternatives considered

- **Type-check with `tsc --noEmit` only, without executing `@playwright/test`.** This is cheaper and
  catches a syntax or type error. It proves that the file compiles, but not that the generated
  selectors, actions, and assertions pass against a live page. The same gap led the XCUITest gate to
  run a real `xcodebuild test` rather than a Swift-only syntax check, and that reasoning carries
  over unchanged.
- **Leave the string-only test suite as the sole gate.** The suite already covers the emitter's DSL
  surface broadly. The problem is the kind of coverage, not its breadth. No number of additional
  substring assertions would catch a real `@playwright/test` API drift.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Emit a `demos/web` scenario's Playwright test and check the generated `.spec.ts` in.
- [x] Run it with the real `@playwright/test` runner against a real browser, asserting it passes.
- [x] Wire a Makefile target + non-gating `web-e2e.yml` job; promote to required once stable.
- [x] Scope the fixture to the DSL surface the XCUITest codegen gate already covers.

Log:

- Generated `demos/web/codegen/smoke.spec.ts` from `scenarios/smoke.yaml` (the `tap` / `type` /
  `wait` / `exists` / `value` floor the XCUITest codegen gate covers) and checked it in, alongside a
  pinned `@playwright/test` runner (`codegen/package.json`, `codegen/playwright.config.ts`). Added the
  `codegen-e2e` Makefile target — re-generate, run the spec with the real runner against a real
  Chromium, then fail on drift — and the non-gating `codegen (playwright)` signal job in `web-e2e.yml`. The
  job is deliberately not yet in the required `E2E (web)` aggregator's `needs`; promote it once it
  proves stable in CI, as `network (playwright)` was.
- Promoted the `codegen (playwright)` job from signal to required: added `web-codegen` to the
  `E2E (web)` aggregator's `needs` and its failure-check loop, so a codegen real-compile failure now
  blocks a merge — the web twin of `ios-e2e.yml`'s already-gating `xcuitest (codegen)`. It had proven
  stable across every `web-e2e` run since it landed, following the same signal-then-required path
  `network (playwright)` took ([BE-0282](../BE-0282-real-backend-network-coverage/BE-0282-real-backend-network-coverage.md)). This closes the item.

## References

- [BE-0083 — Unify the codegen emitters behind a shared scenario walk](../BE-0083-codegen-emitter-unification/BE-0083-codegen-emitter-unification.md)
- [BE-0054 — Web backend completion (rich capabilities & parallel runs)](../BE-0054-web-backend-completion/BE-0054-web-backend-completion.md)
- [BE-0282 — Real-backend network capture, mock, and assertion coverage in CI](../BE-0282-real-backend-network-coverage/BE-0282-real-backend-network-coverage.md)
- `bajutsu/codegen/playwright.py`, `tests/test_codegen_playwright.py`,
  `demos/showcase/Makefile` (`ui-test` target, the XCUITest precedent), `.github/workflows/ios-e2e.yml`
  (`xcuitest (codegen)` job)
