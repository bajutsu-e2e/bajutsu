**English** · [日本語](BE-0007-android-backend-ja.md)

# BE-0007 — Android backend

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0007](BE-0007-android-backend.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0007") |
| Implementing PR | [#658](https://github.com/bajutsu-e2e/bajutsu/pull/658), [#821](https://github.com/bajutsu-e2e/bajutsu/pull/821), [#870](https://github.com/bajutsu-e2e/bajutsu/pull/870) |
| Topic | Platform support |
| Related | [BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci.md), [BE-0209](../BE-0209-android-codegen-emitter/BE-0209-android-codegen-emitter.md), [BE-0210](../BE-0210-android-actuation-fidelity/BE-0210-android-actuation-fidelity.md), [BE-0211](../BE-0211-android-device-control/BE-0211-android-device-control.md), [BE-0212](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities.md) |
<!-- /BE-METADATA -->

## Introduction

This item adds a driver for the Android emulator. The driver operates the UI through `adb` and UI Automator, and it maps `resource-id` and `content-desc` selectors id-first.

Architecturally, the driver is the twin of the existing iOS `idb` backend. It is subprocess-driven and actuates by coordinates, with no semantic tap.

Adding it means adding a new triple of actuator, environment manager, and id convention. The deterministic core stays byte-for-byte the same.

## Motivation

Android is the **architectural twin of idb**. Both are subprocess-driven, both actuate by coordinates, and both return a transiently empty tree during transitions. Android can thus reuse idb's *resolve-with-retry, fail-ambiguity-fast* pattern almost unchanged (see [drivers](../../docs/internals/drivers.md)).

Building the backend validates that the iOS-specific parts were isolated to three seams: the actuator, the environment manager, and the stable-id convention. The "unchanged" core receives almost no new shape.

The backend also extends the product's reach to the second-most-common mobile target. It touches none of these parts:

- the scenario domain-specific language (DSL);
- the selector model;
- the machine assertions;
- the orchestrator loop;
- the reporter.

## Detailed design

### The seam table

| Seam | Choice |
|---|---|
| **Actuator** | **`adb` + `uiautomator dump`** — `uiautomator dump` yields an XML tree; actuation is `adb shell input tap x y` at the element's bounds center. **Coordinate-based, no semantic tap — a near-exact twin of idb.** (A richer Appium UiAutomator2 path could add semantic actions later) |
| **Environment** | `adb`: clean state = `pm clear <package>` (the `erase` equivalent); boot via emulator/AVD (Android Virtual Device); launch = `am start`; deeplink = `am start -a android.intent.action.VIEW -d <url>`; launch args = intent extras |
| **id convention** | `resource-id` (XML `android:id`; Jetpack Compose `Modifier.testTag` surfaced as `resource-id` via `testTagsAsResourceId`). `text` → `label` (`content-desc` fallback); `content-desc` → `value` (the state-value mirror, SPEC §2.1); widget class → `traits` |
| **Evidence providers** | screenshot = `adb exec-out screencap`; video = `adb shell screenrecord`; `deviceLog` = `adb logcat` (filtered by tag/pid); `network` = no native monitor → same mock story as iOS |
| **codegen target** | Espresso or UI Automator (Kotlin/Java) |

The **environment** row lands as an `AndroidEnvironment`. It implements the cross-platform `Environment` Protocol from [BE-0009](../BE-0009-cross-platform-abstractions/BE-0009-cross-platform-abstractions.md). Its `start` runs the adb sequence and returns the `adb` driver:

1. `pm clear` for a clean state.
2. `am start` to launch.
3. `am start -a android.intent.action.VIEW -d <url>` for a deeplink.

The actuator and the environment are the Android instances of the same two seams that iOS fills with idb and simctl. Android adds no new shape to the runner. It plugs into the seam that [BE-0009](../BE-0009-cross-platform-abstractions/BE-0009-cross-platform-abstractions.md) extracts.

### The architectural twin of idb

Android is the **architectural twin of idb**. Both are subprocess-driven, both actuate by coordinates, and both return a transiently empty tree during screen transitions. Android therefore reuses idb's *resolve-with-retry, fail-ambiguity-fast* pattern (see [drivers](../../docs/internals/drivers.md)). The pattern has three rules:

- Poll the tree.
- Retry on a transiently empty result.
- Fail at once if a selector resolves to more than one element, rather than "tapping whatever matched first".

The Android backend thus proves that the iOS-specific parts were confined to the three seams. The rest of the system needs almost no new shape.

### The selector mapping

The YAML selector (`{ id: settings.reindex }`) is already platform-neutral. Only *which app-side attribute the backend reads to satisfy it* differs. That difference lives entirely inside the new Driver. On Android, the `Selector` fields map as follows:

| `Selector` field | iOS | Android |
|---|---|---|
| `id` (primary) | `accessibilityIdentifier` | `resource-id` (Compose: `Modifier.testTag` + `testTagsAsResourceId`) |
| `label` (auxiliary) | `accessibilityLabel` | `text` (visible; `content-desc` fallback) |
| `traits` (role filter) | UI traits (`button`, `link`, …) | widget class (`android.widget.Button`) |
| `value` | accessibility value | `content-desc` (the state-value mirror, SPEC §2.1) |

### Where it sits in the capability matrix

The capability tokens already express the spread. Android slots in at the lean end without inventing concepts:

| Capability | idb (iOS) | adb (Android) | Playwright (Web) | fake |
|---|:--:|:--:|:--:|:--:|
| `query` / `elements` / `screenshot` | ✅ | ✅ | ✅ | ✅ |
| `semanticTap` | — | — | ✅ | ✅ |
| `conditionWait` (native) | — | — | ✅ | ✅ |
| `network` (native) | — | — | ✅ | — |
| `multiTouch` | — | — | ✅ (emulated) | ✅ |

idb and Android sit at the lean end, with coordinate actuation and mocked network. Playwright sits at the rich end, with semantic actions and native network. An unmodified capability model spans both extremes, which is evidence that the abstraction holds.

### The concrete tooling

Everything the backend needs is a subprocess call to `adb`, plus `emulator` for boot. This is why Android is idb's twin:

- **Tree** — `adb -s <serial> exec-out uiautomator dump /dev/tty` streams the window's XML. Each `<node>` carries `resource-id`, `content-desc`, `text`, `class`, and `bounds="[x1,y1][x2,y2]"`. The driver parses `bounds` into the `Frame` (x, y, w, h) and taps its centre, the same frame-centre round-trip that idb performs.
- **Actuation** — `adb shell input tap x y`, `input swipe x1 y1 x2 y2 <ms>`, and `input text <s>`. Actuation is coordinate-based and single-touch. Like idb, it has no semantic tap.
- **The transient-empty tree** — mid-transition, `uiautomator dump` intermittently fails with *"null root node returned by UiTestAutomationBridge"*, because the animation has not settled. This is the precise analogue of idb's near-empty tree during a SwiftUI transition. The driver reuses idb's *resolve-with-retry, fail-ambiguity-fast* discipline unchanged. It retries the dump a bounded number of times. It still fails at once on an ambiguous (2+) match, rather than tapping whatever matched first.
- **Compose ids** — `Modifier.testTag("…")` surfaces as `resource-id` once the subtree's root sets `Modifier.semantics { testTagsAsResourceId = true }` (Compose 1.2.0-alpha08 and later). Without that setting, the tag does not surface. The docs will state this as the id convention for Compose apps.
- **Boot readiness** — after an AVD boot, the driver runs `adb wait-for-device`. It then polls `getprop sys.boot_completed` for `1` before launching the app. The poll is a bounded condition wait with no fixed sleep.

### Work breakdown (MECE)

1. **Registry wiring** (`bajutsu/backends.py`). `PLATFORMS["android"] = ("adb",)` and `_EXECUTABLE["adb"]` already exist. The remaining edits turn the planned token on:
   - add `adb` to `IMPLEMENTED`;
   - add a `capabilities_for("adb")` branch that returns `AdbDriver.CAPABILITIES`, a class constant read with no device, for the [BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md) preflight;
   - add a `make_driver("adb", serial)` branch.
2. **`AdbDriver` actuator** (`bajutsu/drivers/adb.py`). The driver implements five things:
   - parsing `uiautomator dump` XML into normalized `Element`s (the selector mapping above);
   - coordinate actuation via `input tap/swipe/text`;
   - `screenshot` via `screencap`;
   - the transient-empty retry;
   - `CAPABILITIES = {QUERY, ELEMENTS, SCREENSHOT}`.

   `pinch` and `rotate` raise `UnsupportedAction`, because the actuator is single-touch, as on idb.
3. **`AndroidEnvironment`** (`bajutsu/environment.py`, `environment_for`). `start` runs the adb sequence and returns the `adb` driver:
   1. `pm clear <package>` for a clean state (the `erase` equivalent).
   2. An optional AVD boot and a boot-readiness wait.
   3. `am start -n <pkg>/<activity>` to launch.
   4. `am start -a android.intent.action.VIEW -d <url>` for a deeplink.

   The lease-shaping methods are filled as `_DeviceEnvironment` fills them: a device catalog from `adb devices` and `getprop`, a relauncher (`am force-stop`, then `am start`), and a teardown (`am force-stop`). The crawl-lane methods use `has_devices() = True` and a `plan_lanes` over serials.
4. **Evidence and device control**.
   - `deviceLog` comes from `adb logcat`, filtered by tag and pid.
   - Video comes from `adb shell screenrecord`, which records on the device and is pulled on stop.
   - `network` has no native monitor, so it reuses iOS's mocked story (no `NETWORK` capability).
   - The device-state steps that the emulator supports are mapped: `setLocation` via `emu geo fix`, and clipboard. The remaining steps raise `UnsupportedAction`.
5. **doctor and disclosure**. `doctor --target` reports `adb` and emulator availability beside idb's. The run manifest records `backend: "adb"`, which discloses the selected actuator.
6. **codegen target**. A `to_espresso` (or UI Automator) generator (`bajutsu/codegen_espresso.py`) is registered alongside the Playwright and XCUITest generators. The mapping is structural, with no LLM, so it does not touch the run gate. It can land as a follow-up slice after the driver.
7. **Validation**. The work has a fast gate and an on-device lane.
   - Fast gate (no device): `select_actuator` and `capabilities_for` exercise the registry flip. The driver runs against an **injected fake `run`** over captured `uiautomator dump` XML fixtures. The fixtures assert the selector mapping, the frame-centre taps, the transient-empty retry, and ambiguous-fails-fast. The environment sequence runs with an injected runner.
   - On-device (e2e): an Android emulator on Linux CI via KVM (the `android-emulator-runner` action) runs a scenario over `--backend android`. Like the idb e2e path, this lane stays off the fast `make check` gate.

### Phasing — Phase 2, after Web

Android is **Phase 2**, taken up *after* the Web (Playwright) backend ([BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md)). Web goes first because it needs no macOS and no device emulator. It fits the existing Linux `make check` / CI gate from day one, and it proves at the lowest cost that the core is platform-neutral.

Android then confirms the *lean / coordinate* path on top of an already-generalized core. Its coordinate model mirrors idb closely, so it introduces little new shape. The emulator runs on Linux CI via the Linux Kernel Virtual Machine (KVM), which exercises the **lean** end of `capabilities()`.

## Alternatives considered

- **Appium UiAutomator2 as the primary actuator.** This richer path could add semantic actions: select and act by resource-id without computing bounds-center coordinates. Deferred, for two reasons:
  - The `adb` + `uiautomator dump` path is the closest twin of idb, so it proves the abstraction with the least new shape.
  - A semantic Android actuator can be added later as a second backend, as XCUITest is envisaged alongside idb on iOS.
- **Building Android before Web.** Rejected for phasing reasons. Android is the closer architectural twin, but Web needs no macOS and no emulator, so it fits the current Linux gate at the lowest cost. See [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md).

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Registry wiring — `adb` in `IMPLEMENTED`, `capabilities_for`/`make_driver` branches (`bajutsu/backends.py`).
- [x] `AdbDriver` actuator — `uiautomator dump` parsing, coordinate actuation, transient-empty retry, capabilities (`bajutsu/drivers/adb.py`).
- [x] `AndroidEnvironment` — the boot-readiness wait → `pm clear` → `am start` → deeplink sequence and the lease-shaping methods (`bajutsu/platform_lifecycle.py`, over the new `bajutsu/adb.py` command layer).
- [x] Evidence and device control — `logcat` deviceLog, `screenrecord` video, and mocked network
  **(done, 2026-07-08, #821)**; the supported device-state steps (`setLocation` + clipboard, the
  subset the emulator honours) landed as [BE-0211](../BE-0211-android-device-control/BE-0211-android-device-control.md)
  **(#858)** — the remaining operations (`deviceControl.push`, `.clearKeychain`, `.statusBar`) stay
  honestly gated by their per-operation tokens, per
  [BE-0212](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities.md).
- [x] doctor and disclosure — `doctor --target` availability beside idb; manifest records `backend: "adb"`.
- [x] codegen target — UI Automator (Kotlin) generator, the target the breakdown offered as the
  alternative to Espresso, landed as [BE-0209](../BE-0209-android-codegen-emitter/BE-0209-android-codegen-emitter.md) **(#854)**.
- [x] Validation — fast-gate driver/registry tests over dump fixtures **(done)**; core scenarios
  driven on a local arm64 emulator **(done, 2026-07-07)**; the on-device e2e wired into KVM CI as
  [BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci.md) **(#851)**. This
  unit is done once the CI lane exists and the core scenarios run — it does not wait for [BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci.md) to
  close its own remaining boxes (visual/golden-baseline parity, scenario growth as later slices
  land). Residual on-device actuation tuning (double-tap timing, scroll-into-view, the held-back
  scenarios) belongs to [BE-0210](../BE-0210-android-actuation-fidelity/BE-0210-android-actuation-fidelity.md)
  (Implemented, [#857](https://github.com/bajutsu-e2e/bajutsu/pull/857)), not to [BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci.md) (the CI-wiring item).

Log:

- 2026-07-10 — Reconciled the checklist with what shipped. The three slices left open on 2026-07-08
  each landed as their own follow-up item: the supported device-control subset (`setLocation` +
  clipboard) as [BE-0211](../BE-0211-android-device-control/BE-0211-android-device-control.md)
  ([#858](https://github.com/bajutsu-e2e/bajutsu/pull/858)), the UI Automator (Kotlin) codegen
  target — the alternative the breakdown offered to Espresso — as
  [BE-0209](../BE-0209-android-codegen-emitter/BE-0209-android-codegen-emitter.md)
  ([#854](https://github.com/bajutsu-e2e/bajutsu/pull/854)), and the on-device e2e wired into KVM CI
  as [BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci.md)
  ([#851](https://github.com/bajutsu-e2e/bajutsu/pull/851)). With every unit of the MECE breakdown
  delivered, the item moves to **Implemented**. The residual on-device actuation tuning (the
  double-tap timing window, scroll-into-view, and the held-back `components` / `modals` scenarios)
  is beyond this item's breakdown; it is owned by
  [BE-0210](../BE-0210-android-actuation-fidelity/BE-0210-android-actuation-fidelity.md)
  (Implemented, [#857](https://github.com/bajutsu-e2e/bajutsu/pull/857)), not to [BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci.md) (the CI-wiring item).
- 2026-07-08 ([#821](https://github.com/bajutsu-e2e/bajutsu/pull/821)) — Interval evidence slice
  (Unit 4, the evidence half). `video` now records via `adb
  shell screenrecord` and `deviceLog` via `adb logcat`, the twins of the simctl providers
  (`bajutsu/adb.py` command builders + `start_screenrecord` / `start_logcat` in `bajutsu/intervals.py`).
  `screenrecord` records device-side, so its `Interval` finalizes on SIGINT then pulls the mp4 off
  the device and removes the device copy; `logcat` streams to the file and stops on SIGTERM. Android
  routes through the driver-supplied interval seam (`AdbDriver.driver_interval`), which the FileSink
  now dispatches to for any non-simctl backend — the `web_interval` field was generalized to
  `driver_interval`, shared by the Playwright and adb drivers. Mocked network needed no new code:
  the app-side collector URL already reaches the app through the launch env as an intent extra (a
  test now pins this). A failed `screenrecord` pull now drops just that artifact with a warning
  instead of aborting the finalize loop (which would orphan the logcat subprocess) or failing an
  otherwise-passing scenario over evidence I/O. Fast-gate unit tests cover the command builders, both
  interval starters (injected spawn / run, incl. the pull-surfaces / cleanup-suppressed asymmetry),
  the `driver_interval` routing, the FileSink↔`AdbDriver` end-to-end dispatch, the drop-on-failed-stop
  resilience, and the collector-env forwarding. Docs updated (`docs/drivers.md`, `docs/evidence.md`,
  `docs/architecture.md`, all ja mirrors). Two on-device caveats are deferred to the e2e slice: `adb
  screenrecord` caps a single recording at ~180s (documented), and the SIGINT-to-device finalization
  is the standard idiom but is device/adb-version dependent, so it is validated/tuned there. Device
  control (setLocation / clipboard / …) and codegen remain follow-ups, so the item stays
  **In progress**.
- 2026-07-07 — First on-device validation on an arm64 API 34 emulator. Two fixes fell out of it:
  (1) the Android showcase did not build — each module's Gradle `namespace` used the `.android.`
  applicationId instead of the Kotlin source package, so the unqualified `BuildConfig` references
  and the manifest's relative `.MainActivity` failed to resolve; aligning `namespace` to the source
  package (applicationId unchanged) fixes both. (2) the driver's selector mapping read `value` from
  `text` (the visible string), so a `value` assertion saw "Matches: 5" / "Not favorited" instead of
  the mirrored "5" / "off"; the showcase mirrors state into `content-desc` (SPEC §2.1), so `value`
  now reads `content-desc` and `label` reads `text`. With both fixed, the core id/tap/type/value
  scenarios pass on device (smoke, firstlook, search, components, data_driven, modals, relaunch,
  system, evidence-capture). The remaining scenarios exercise the deferred slices — device control
  (honestly capability-gated), multi-touch (`UnsupportedAction`), by-scheme deeplink / system back
  (`BackButton`), mocked network, runtime-permission alerts, and visual/golden baselines — plus
  three borderline cases now diagnosed for the follow-up: `gestures`' long-press passes, but
  double-tap does not register because the gap between two `adb shell input tap` invocations exceeds
  the platform double-tap window (the `input` binary's own startup dominates, so batching them into
  one shell round-trip is not enough); `controls` reaches `log.segment.one` but its `log.segment.value`
  sits just past the scrolled viewport; `notices` needs system back plus a list scroll. All three are
  on-device actuation/scroll tuning. Still **In progress**.
- 2026-07-04 — Core driver slice landed: the `adb` command layer (`bajutsu/adb.py`, the twin of
  `simctl.py`), the `AdbDriver` coordinate actuator (`bajutsu/drivers/adb.py` — `uiautomator dump`
  XML → `Element` selector mapping, frame-centre taps, the transient-empty retry, ambiguity
  fails-fast, `CAPABILITIES = {query, elements, screenshot}`), the `AndroidEnvironment` launch
  sequence (`platform_lifecycle.py`), the registry flip (`backends.py`), and `doctor`/preflight
  reporting (`preflight.py`, `cli/commands/doctor.py`). Fast-gate unit tests over captured dump XML
  fixtures cover the selector mapping, frame-centre taps, the transient-empty retry, and
  ambiguous-fails-fast. Docs updated (`docs/drivers.md`, `docs/architecture.md`, `DESIGN.md`, both
  ja mirrors). Interval evidence (`screenrecord`/`logcat`), device control, codegen, and the
  on-device emulator e2e remain follow-up slices, so the item stays **In progress**.
- 2026-07-03 — Started. The Android showcase fixture the driver will drive landed first
  ([#552](https://github.com/bajutsu-e2e/bajutsu/pull/552)): the Compose + Views twins of
  `demos/showcase` (a11y/noax flavors), exercising the `testTag`/`android:id` → `resource-id`
  conventions and the selector mapping above from the app side, with four `backend: [android]`
  targets wired into `showcase.config.yaml`. This is preparation — it ticks no work-breakdown box
  above; the driver slices (registry wiring onward) are next.

## References

[DESIGN](../../docs/concepts.md), `bajutsu/drivers/`, `bajutsu/backends.py`,
[drivers.md](../../docs/internals/drivers.md),
[BE-0041 — Web (Playwright) backend](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md),
[BE-0008 — Flutter support](../BE-0008-flutter-support/BE-0008-flutter-support.md)
