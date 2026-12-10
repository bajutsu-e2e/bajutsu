**English** · [日本語](BE-0209-android-codegen-emitter-ja.md)

# BE-0209 — Android codegen emitter (Espresso / UI Automator)

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0209](BE-0209-android-codegen-emitter.md) |
| Author | [@hirosassa](https://github.com/hirosassa) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0209") |
| Implementing PR | [#854](https://github.com/bajutsu-e2e/bajutsu/pull/854) |
| Topic | codegen coverage |
| Related | [BE-0007](../BE-0007-android-backend/BE-0007-android-backend.md), [BE-0083](../BE-0083-codegen-emitter-unification/BE-0083-codegen-emitter-unification.md) |
<!-- /BE-METADATA -->

## Introduction

Bajutsu transpiles a scenario into a native test for two targets: XCUITest for iOS and Playwright
for the web (`EMIT_TARGETS = ("xcuitest", "playwright")` in `bajutsu/codegen_emit.py`). The Android
backend ([BE-0007](../BE-0007-android-backend/BE-0007-android-backend.md)) has no codegen target.
A scenario therefore cannot be emitted as a native Android test.

This item adds an Android emitter (Kotlin, Espresso or UI Automator) as the third target. It closes
the codegen half of the iOS-vs-Android parity gap.

## Motivation

[BE-0083](../BE-0083-codegen-emitter-unification/BE-0083-codegen-emitter-unification.md) already
extracted the shared scenario walk, so a new emitter supplies only its per-line target syntax. It
named "adding an Android codegen target" as the motivating third emitter. The unification work is
done. This item is the small, structural remainder: a per-line emitter over the existing walk, not a
new traversal.

Codegen is a deterministic, LLM-free path, a structural mapping from scenario to source. It stays
off the `run`/CI gate and within the prime directives.

## Detailed design

### The target dialect

Espresso (`onView(withId(...)).perform(...)`) and UI Automator
(`device.findObject(By.res(...)).click()`) are both candidates.

UI Automator maps more directly onto the adb driver's coordinate/id model. It also shares the
driver's cross-process, black-box view of the app, so it is the closer twin of what the backend
actually does. Espresso reads more idiomatically for instrumentation tests against a known app.

The dialect choice is the one design decision. It is made when the emitter lands.

### Work breakdown (MECE)

1. **Choose the dialect** (UI Automator vs Espresso) and record the rationale.
2. **Per-line emitter** (`bajutsu/codegen_espresso.py`, or a UI-Automator-named module) built on
   [BE-0083](../BE-0083-codegen-emitter-unification/BE-0083-codegen-emitter-unification.md)'s shared walk. It emits the launch line, each step (`tap` / `type` / `swipe` / system
   back / deeplink), and the `expect` block, in the chosen Kotlin dialect.
3. **Selector mapping** to `resource-id` / `text` / `content-desc`. It mirrors the adb driver's own
   mapping, so the generated test resolves elements the same way the driver does.
4. **Register the target** in `EMIT_TARGETS` and the `codegen_emit` dispatch, guarded to an Android
   target (as the Playwright target is guarded to a web target).
5. **Validation**. Golden-output tests over scenario fixtures, byte-for-byte, as the XCUITest and
   Playwright emitters are tested. This is a pure fast-gate check and needs no device.

## Alternatives considered

- **Espresso vs UI Automator** is captured above as the dialect decision, not a separate landing.
- **An Appium client codegen target (Python/Java).** Deferred: it pairs with the Appium actuator
  alternative that [BE-0007](../BE-0007-android-backend/BE-0007-android-backend.md) also defers. The first Android emitter matches the shipped adb backend's
  model, so UI Automator / Espresso is the natural first target.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Choose the dialect (UI Automator vs Espresso) with rationale.
- [x] Per-line emitter on [BE-0083](../BE-0083-codegen-emitter-unification/BE-0083-codegen-emitter-unification.md)'s shared walk (`bajutsu/codegen_uiautomator.py`).
- [x] Selector mapping to `resource-id` / `text` / `content-desc`.
- [x] Register the target in `EMIT_TARGETS` / `codegen_emit`, guarded to an Android target.
- [x] Validation — generated-output tests over scenario cases (the substring style the XCUITest and
  Playwright emitters use), no device.

**Dialect: UI Automator (Kotlin).** The adb backend reads the tree through `uiautomator dump` and
maps `resource-id` / `text` / `content-desc` directly (`drivers/adb.py`), so a UI Automator emitter
is the faithful *reverse* of what the driver already does — `By.res` / `By.text` / `By.desc` over
`UiDevice` / `UiObject2`. Espresso's `onView(withId(R.id.…))` would need `R` references the
string-keyed scenario does not carry, so it is the poorer twin of the shipped backend.

- 2026-07-09: Shipped the UI Automator emitter (`bajutsu/codegen_uiautomator.py`) on [BE-0083](../BE-0083-codegen-emitter-unification/BE-0083-codegen-emitter-unification.md)'s
  shared walk, registered `uiautomator` in `EMIT_TARGETS` / `generate_test` (guarded to an Android
  `package`), updated the `codegen` CLI `--emit` help and target hint, taught the serve Web UI to
  offer `uiautomator` for an Android target, and documented the target in `docs/codegen.md` (+ ja).
  Covered by `tests/test_codegen_uiautomator.py` and `tests/serve/test_http_codegen.py`
  ([#854](https://github.com/bajutsu-e2e/bajutsu/pull/854)).

## References

[BE-0007 — Android backend](../BE-0007-android-backend/BE-0007-android-backend.md),
[BE-0083 — Unify the codegen emitters behind a shared scenario walk](../BE-0083-codegen-emitter-unification/BE-0083-codegen-emitter-unification.md),
`bajutsu/codegen_emit.py`
