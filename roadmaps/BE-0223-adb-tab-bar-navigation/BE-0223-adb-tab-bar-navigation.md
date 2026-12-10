**English** · [日本語](BE-0223-adb-tab-bar-navigation-ja.md)

# BE-0223 — Reach every Android tab by driving the tab bar over adb

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0223](BE-0223-adb-tab-bar-navigation.md) |
| Author | [@hirosassa](https://github.com/hirosassa) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0223") |
| Implementing PR | [#901](https://github.com/bajutsu-e2e/bajutsu/pull/901) |
| Topic | Platform support |
| Related | [BE-0007](../BE-0007-android-backend/BE-0007-android-backend.md), [BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci.md), [BE-0107](../BE-0107-showcase-tab-navigation-no-launch-shortcut/BE-0107-showcase-tab-navigation-no-launch-shortcut.md), [BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite.md) |
<!-- /BE-METADATA -->

## Introduction

[BE-0107](../BE-0107-showcase-tab-navigation-no-launch-shortcut/BE-0107-showcase-tab-navigation-no-launch-shortcut.md)
retired the `SHOWCASE_TAB` launch shortcut. Since then, the showcase's shared scenario set
([`demos/showcase/scenarios/`](../../demos/showcase/scenarios)) reaches every non-launch tab by
tapping the native tab bar. The scenarios use a single cross-backend selector,
`tap: { label: "Log", traits: [button] }`.

iOS satisfies that selector on the XCUITest backend, which enumerates each tab as a label-addressable
button. The Android adb backend ([BE-0007](../BE-0007-android-backend/BE-0007-android-backend.md)) does
not yet. The physical tap is available, but the shared selector does not *resolve* against the
`uiautomator dump` tree, so `bajutsu run` fails before it can tap.

As a direct consequence, the Android on-device e2e lane
([BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci.md)) shrank to the
Stable-tab scenarios.

This item gives the adb driver the ability to reach every tab by driving the tab bar with the same
selector that iOS uses. That restores the portability of the shared scenarios to Android and unblocks
the scenario growth of [BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci.md).

## Motivation

[BE-0107](../BE-0107-showcase-tab-navigation-no-launch-shortcut/BE-0107-showcase-tab-navigation-no-launch-shortcut.md) removed `SHOWCASE_TAB`. Reaching a non-Stable tab then became a tab-bar tap by
`{ label, traits: [button] }` on every backend. On the adb backend the tap *mechanism* works: the
driver resolves a selector to an element frame and taps its centre. The *resolution* fails, however.

`uiautomator dump` surfaces the Compose `NavigationBarItem` with its visible text as the `label`
channel, so "Log" matches. Compose renders the bar as a `NavigationBarItem`, not an
`android.widget.Button`. On that evidence, the widget `class` of the item is expected not to be one
that the driver's class-to-trait mapping ([`_norm_class`](../../bajutsu/common/drivers/adb)) renders as the
`button` trait the shared selector requires.

If so, the driver never emits the trait. It finds the element by label and then rejects it by trait.
Under determinism, the run then correctly fails rather than tapping something that only half-matched.
Work item 1 pins this against a real `uiautomator dump` before the fix is designed.

The cost is concrete. The Android e2e lane of [BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci.md) holds out `search`, `data_driven`, `relaunch`,
`system`, and the Log/Notices-tab flows (`components`, `modals`, `gestures`, `controls`, `notices`).
These scenarios are the majority of the shared set. Android on-device coverage is left at `smoke`,
`firstlook`, and `navigation`, all Stable-tab. Every held-out scenario begins by switching tabs, so
none can run until the tab bar is drivable.

This is a driver-layer portability gap, which is where prime directive 3 (app-agnostic) places it. A
scenario is authored once and must resolve on every backend. Which app-side attribute satisfies a
selector lives inside the Driver, never the scenario. A tab that iOS reaches by
`{ label, traits: [button] }` but Android cannot reach is a gap in the adb Driver, not in the shared
scenario.

The fix must keep the determinism contract intact. An ambiguous tab match fails rather than tapping
the first hit, and no fix reaches for a raw coordinate tap.

## Detailed design

The work first rests on device truth, then fixes the driver, and finally discharges the coverage that
the fix unblocks. It touches the adb Driver and the showcase e2e wiring. It changes no shared scenario,
which is the point, and adds no LLM to any path.

### Work breakdown (MECE)

1. **Diagnose the tab-bar tree on device.** Capture `uiautomator dump` over the Compose
   (`NavigationBarItem`) and Views showcase tab bars. The Views bar is a `LinearLayout` of
   `android.widget.Button`, per `MainActivity.kt`. Pin exactly which channels each tab item exposes:
   `class`, `text`, `content-desc`, `selected`, and `clickable`. The mapping decision then rests on the
   real tree, not on an assumption about how Compose flattens.
2. **Resolve the cross-backend tab selector in the adb driver.** Make `{ label, traits: [button] }`
   resolve to the correct tab item on the adb backend, mirroring how XCUITest exposes each tab as a
   label-addressable button. The fix lives in the driver's normalization (the trait/label mapping). It
   is app-agnostic and has no special case for the showcase. Ambiguity stays fail-fast: two tabs
   matching one selector raise rather than tap the first.
3. **Cover both Android toolkits, which are asymmetric.** The two toolkits render the bar differently.
   Views is a `LinearLayout` of plain `android.widget.Button`s, which `_norm_class` already maps to the
   `button` trait. Views therefore likely satisfies `{ label, traits: [button] }` today. The diagnosis
   in item 1 confirms that on device, and this item verifies that the Compose fix does not regress it.
   The fix actually targets the Compose `NavigationBarItem`. Any residual difference is documented and
   scoped out explicitly.
4. **Reintroduce the blocked scenarios into the e2e lane.** Once the bar is drivable, add the held-out
   shared scenarios back to the `E2E_SCENARIOS` of
   [`demos/showcase/android/Makefile`](../../demos/showcase/android/Makefile), as each passes on device.
   `search`, `data_driven`, `relaunch`, and `system` come first. The Log/Notices flows follow, subject
   to the software-render timing of the CI emulator. This step discharges Unit 5 of [BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci.md).
5. **Add tab navigation to the driver conformance suite.** Extend the driver conformance contract
   ([BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite.md)) with a
   tab-bar navigation case. The suite then checks the capability on every backend rather than leaving it
   implied by the showcase lane.

## Alternatives considered

- **Keep a launch-time tab shortcut for Android only.** Rejected, for two reasons. It reintroduces the
  exact fixture-fidelity gap that [BE-0107](../BE-0107-showcase-tab-navigation-no-launch-shortcut/BE-0107-showcase-tab-navigation-no-launch-shortcut.md) removed: a scenario for the Log tab that launches *onto* the
  Log tab and exercises none of the tab switching a user performs. It also makes Android diverge from
  iOS on the shared set, an app/backend-specific carve-out that prime directive 3 forbids.
- **Give the showcase tab items explicit ids and switch the shared scenarios to id-based tab taps.**
  Rejected. The shared scenarios reach tabs by `{ label, traits: [button] }` precisely so that one
  scenario drives both iOS and Android. Changing the selector to an id would fork the scenario per
  backend and weaken the cross-backend guarantee. The right layer to change is the Driver, not the
  scenario.
- **Coordinate-tap the tab bar by geometry.** Rejected. The run path resolves selectors alone (DESIGN,
  "determinism first"). A raw coordinate tap has no addressable target and breaks the "ambiguous
  selector fails" contract.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Diagnose the Compose / Views tab-bar tree via `uiautomator dump` on device.
- [x] Resolve `{ label, traits: [button] }` to the tab item in the adb driver (fail-fast on ambiguity).
- [x] Cover both toolkits: confirm Views (plain `android.widget.Button`s) already resolves, and the Compose fix does not regress it.
- [x] Reintroduce the held-out shared scenarios into the Android e2e lane ([BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci.md) Unit 5).
- [x] Add a tab-navigation case to the driver conformance suite ([BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite.md)).

### Log

- 2026-07-10 — Shipped (units 1-5) on a local arm64 emulator (API 34). **Diagnosis** (unit 1): a
  Compose `NavigationBarItem` dumps as a *clickable* `android.view.View` with **no own text** — the
  caption lives in a child `TextView` — so neither channel the shared selector needs is on the
  tappable node (its class is `view`, its own label empty); the Motivation's guess that the label
  was on the item node was wrong on the label channel, not only the trait. Views renders each tab as
  a plain clickable `android.widget.Button` carrying its own text, already resolving today. **Driver
  fix** (units 2-3, `bajutsu/drivers/adb.py`): a `clickable` node carries the `button` trait (guarded
  so a class-mapped `android.widget.Button` is not tagged twice), and a clickable node with no own
  `text`/`content-desc` derives its label from its descendants' text — so the Compose tab resolves
  `{ label, traits: [button] }` the way iOS does, Views stays unaffected, and non-interactive
  containers stay label-less. Ambiguity stays fail-fast (the child `TextView` shares the label but
  not the button trait, so the match is unique). **Scenarios** (unit 4, [BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci.md) Unit 5): `search`,
  `data_driven`, `relaunch`, `system` rejoin `demos/showcase/android/Makefile`'s `E2E_SCENARIOS`,
  all verified on device; `components` / `modals` pass on the local hardware emulator but their 5s
  sheet-open waits risk the CI x86_64 software renderer (shared scenarios can't be retuned per
  backend), and `gestures` (multi-touch, [BE-0210](../BE-0210-android-actuation-fidelity/BE-0210-android-actuation-fidelity.md)) / `controls` (segmented-control value) / `notices`
  (deep scroll) fail for reasons unrelated to the tab bar — all held for [BE-0007](../BE-0007-android-backend/BE-0007-android-backend.md) follow-ups.
  **Conformance** (unit 5, [BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite.md)): a `test_label_and_trait_selector_resolves_a_button` case pins
  the `{ label, traits: [button] }` resolution as a contract invariant across backends (the web
  harness now renders a `button`-trait seed as `<button>`). The Android golden baseline was
  re-recorded (`lists_android.json`): `stable.refresh` gains its accessible name "Refresh" and the
  button trait, the catalog rows gain the button trait — both consequences of the driver fix. Python
  gate green; the on-device adb lane and the golden run were verified on the local emulator.
- 2026-07-11 — Review follow-up (PR #901): documented a deliberate side effect of the `clickable` →
  `button` mapping. Because `crawl.TAP_TRAITS` and `doctor.ACTIONABLE_TRAITS` both key off `button`,
  every id-bearing `Modifier.clickable` wrapper on Android (a list row, card, dismiss overlay) now
  counts as a crawl tap-candidate and toward doctor's id-coverage denominator — not only tab items.
  This is intended (a clickable node *is* tappable, so it is a legitimate actionable), and improves
  Android crawl/doctor accuracy rather than regressing it; a future crawl-tuning session should
  expect the wider candidate set. Pinned by `test_android_clickable_trait_is_actionable`
  (an id-bearing clickable `FrameLayout` is actionable to both, a non-clickable one is not; `crawl`
  still requires an id, so idless generic wrappers stay out). Also noted in `_derived_label` that
  folding only `text` (not the `content-desc` value channel) into a derived label is a deliberate
  limit. Docs/tests only, no behavior change.

## References

[BE-0007 — Android backend](../BE-0007-android-backend/BE-0007-android-backend.md),
[BE-0208 — Android on-device e2e in CI](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci.md),
[BE-0107 — Reach every showcase tab by navigation](../BE-0107-showcase-tab-navigation-no-launch-shortcut/BE-0107-showcase-tab-navigation-no-launch-shortcut.md),
[BE-0114 — Driver conformance suite](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite.md),
[`bajutsu/drivers/adb.py`](../../bajutsu/common/drivers/adb),
[`demos/showcase/android/compose/.../RootScreen.kt`](../../demos/showcase/android/compose/src/main/java/com/bajutsu/showcase/compose/RootScreen.kt)
