# Drivers

The `Driver` Protocol is the single seam between the deterministic runner and a device. This page lists its methods and types and the optional provider protocols. It also shows how backends register capabilities. It covers the lifecycle seam, each backend's transport, and a checklist for a new backend.

## The Driver Protocol

`Driver` is in [`bajutsu/common/drivers/base/driver.py`](../../bajutsu/common/drivers/base/driver.py). The runner, the assertions, and the evidence code call these methods alone. A method a backend cannot honor raises `UnsupportedAction`. The runner reads the declared capabilities first, so it seldom gets that far ([`UnsupportedAction`](../../bajutsu/common/drivers/base/unsupported_action.py)).

A driver inherits those refusals from [`UnsupportedOperations`](../../bajutsu/common/drivers/base/unsupported_operations.py). It overrides what its backend supports and words each refusal in `UNSUPPORTED`.

| Purpose | Methods |
|---|---|
| Read | `query`, `is_tappable`, `wait_for` (single shot), `screenshot`, `capabilities`, attribute `name` |
| Tap and gesture | `tap(sel, *, timeout)`, `tap_point`, `double_tap`, `long_press`, `swipe`, `scroll` (non-inertial), `pinch`, `rotate` |
| Navigation | `back`, `goto`, `open_url`, `set_viewport` |
| Text input | `type_text`, `delete_text`, `select_all`, `copy_selection`, `paste`, `press_key` |
| Web only | `select_option`, `choose_files`, `read_attributes`, `query_css` |
| Mobile only | `set_picker_value`, `select_photos` |
| Alerts and overlays | `handle_system_alert`, `system_alert_labels`, `dismiss_blocking_tip`, `notification_banner_frame` |
| App presence | `enter_app`, `leave_app` |

- `query` returns the current `list[Element]`. The selector algorithm needs no other read.
- `wait_for` is one check. The polling loop and its deadline live in the orchestrator, never in a driver.
- `scroll` must not coast. The [conformance contract](../../tests/driver_conformance.py) fails a backend whose scroll is inertial. The iOS runner picks the drag speed from the drag length ([`ScrollVelocity.swift`](../../BajutsuKit/Sources/BajutsuRunner/ScrollVelocity.swift)).
- An ambiguous selector raises [`AmbiguousSelector`](../../bajutsu/common/drivers/base/ambiguous_selector.py) from `tap` and every selector-taking method. See [selector resolution](selector-resolution.md).

## Element and Selector

`Element` ([`base/element.py`](../../bajutsu/common/drivers/base/element.py)) is a `TypedDict` that every backend produces from its native tree.

| Key | Meaning |
|---|---|
| `identifier` | Stable id (accessibility id, `resource-id`, `data-testid`). Empty when none. |
| `label` | Visible or accessibility text. |
| `traits` | List of [`Trait`](../../bajutsu/common/drivers/base/trait.py) names (for example `button`, `other`). |
| `value` | Current value text. |
| `frame` | Tuple `(x, y, w, h)` in the backend's point space. |
| `nativeZ` | Backend paint order, used only to break overlap ties. |
| `crossOriginFrame` | Optional. Set on an element inside a cross-origin frame. |
| `tag`, `tagOnly` | Optional. Set on the web backend's tagged layer: the lowercase element name, and the mark that hides the record from a selector without `tag`. |

`Selector` ([`base/selector.py`](../../bajutsu/common/drivers/base/selector.py)) holds these fields:

- `id` and `idMatches` (a string or an OR list)
- `label` and `labelMatches`
- `traits`, `value`, and `within`
- `index`, `tag`, and `css`

Its meaning is in the [scenario selectors reference](../reference/scenario/selectors.md).

## Optional provider protocols

A backend implements a provider protocol when it has the capability. The runner tests with `isinstance` on a runtime-checkable Protocol. It skips the feature when the check does not pass. All live in [`bajutsu/common/drivers/base/`](../../bajutsu/common/drivers/base/).

| Group | Protocols |
|---|---|
| Evidence and capture | `EvidenceProvider`, `BackgroundScreenshotProvider`, `FullPageCaptureProvider`, `RawSourceProvider`, `RenderGridProvider`, `DisplayScaleProvider`, `ViewportProvider` |
| Read timing | `SettledReadProvider`, `SettledCacheInvalidator`, `ReadLagProvider`, `ReadOrderProvider`, `Queryable`, `TaggedReadProvider` |
| Interruptions | `AlertResolvingTarget`, `InterruptionPolicyTarget`, `BannerDismissalReporter` |
| Health and abnormal exit | `BackendLifecycle`, `AppCrashPollResettable`, `AppCrashSignal`, `ChannelHealthReporter` |

Backend errors use `BackendCrashError`, `AppCrashedError`, `TouchNotDelivered`, and `AppNotInFront`. They come from the same package. [`BackendCrashError`](../../bajutsu/common/drivers/base/backend_crash_error.py) alone triggers scenario re-runs (see [run pipeline](run-pipeline.md#crash-recovery)).

## Capability declaration

Each driver class carries two constants.

| Constant | Meaning |
|---|---|
| `CAPABILITIES` | Frozen set of capability tokens the backend supports. |
| `HOST_OS` | Operating systems that can run the backend (`xcuitest` is `{"darwin"}`, see [`xcuitest_driver.py`](../../bajutsu/common/drivers/xcuitest/xcuitest_driver.py)). |

- Preflight compares what a scenario needs against `CAPABILITIES`. It reads [`capability_preflight.py`](../../bajutsu/common/capability/capability_preflight.py) and `KIND_CAPABILITY` in [`backends.py`](../../bajutsu/common/backends.py). A gap stops the scenario before the runner leases any device.
- [`capabilities_for(actuator)`](../../bajutsu/common/backends.py) returns the static set.
- [`capabilities_for_run`](../../bajutsu/common/backends.py) narrows it by route:
  - a live WebDriver endpoint
  - a real device (`runsOn.ios.kind: device`)
  - a `devicefarm-host` simulator
  - a web device preset, which drops `viewportResize`
  - a browser kind outside `PlaywrightDriver.MULTI_TOUCH_KINDS` (WebKit, Firefox), which drops `multiTouch`
  - a browser kind outside [`PlaywrightDriver.FULL_PAGE_SCREENSHOT_KINDS`](../../bajutsu/common/drivers/playwright/playwright_driver.py), which drops `fullPageScreenshot`
- [`capabilities_for_route`](../../bajutsu/common/backends.py) serves the worker token `cap:<route>:<capability>` (see [`route_tokens.py`](../../bajutsu/common/capability/route_tokens.py)).
- `make docs-reference` generates the per-backend table of tokens. See [capabilities](../reference/generated/capabilities.md).
- `Driver.capabilities()` is the runtime answer. The [conformance contract](../../tests/driver_conformance.py) fails a backend whose runtime answer differs from its behavior.

## Backend registry

[`bajutsu/common/backends.py`](../../bajutsu/common/backends.py) maps platforms to actuators and builds drivers.

| Name | Role |
|---|---|
| `PLATFORMS` | `ios: (xcuitest,)`, `android: (adb,)`, `web: (playwright,)`, `fake: (fake,)`. |
| `IMPLEMENTED` | Actuators with a driver: `fake`, `playwright`, `xcuitest`, `adb`. |
| `default_available` | Availability check per actuator: `xcodebuild` for `xcuitest`, the `adb` executable for `adb`, the package for `playwright`. |
| `resolve_actuators`, `select_actuator`, `select_actuator_for_scenario`, `backend_override` | Choose the actuator from target config, scenario, and `--backend`. |
| `ensure_web_runtime` | Imports Playwright on demand so non-web runs never load it. |
| `make_driver` | Constructs the driver for an actuator. |
| `capabilities_for`, `capabilities_for_run`, `capabilities_for_route`, `host_os_for` | Capability and operating-system lookups. |
| `evidence_backends`, `resolve_evidence_providers` | Which evidence providers a backend offers. |

## Lifecycle seam

A driver talks to a screen alone. An `Environment` installs, launches, and tears down the app. It lives in [`platform_lifecycle/protocols/environment.py`](../../bajutsu/common/platform_lifecycle/protocols/environment.py). It combines [`RunEnvironment`](../../bajutsu/common/platform_lifecycle/protocols/run_environment.py) and [`CrawlEnvironment`](../../bajutsu/common/platform_lifecycle/protocols/crawl_environment.py).

- [`factories.environment_for(actuator, udid, ...)`](../../bajutsu/common/platform_lifecycle/factories.py) selects one of these environments:
  - `WebEnvironment` and `AndroidEnvironment`
  - `FakeEnvironment` and `XcuitestEnvironment`
  - `XcuitestLiveEnvironment`, which the factory picks when the udid is an http(s) endpoint
- `RunEnvironment` includes these methods:
  - `start`, `start_member`, `install_member`, `end_member`
  - `resolve_device`, `relauncher`, `controller`, `teardown`
  - `bridge_collector`, `collector_host`, `reach_device_port`
  - `webview_source`, `app_crash_artifacts`
- The runner uses these methods alone. A new platform adds an environment and no runner branch.
- Implementations live in [`bajutsu/common/platform_lifecycle/environments/`](../../bajutsu/common/platform_lifecycle/environments/). Device-control commands (`simctl`, `adb`) live in [`bajutsu/common/backend_cli/`](../../bajutsu/common/backend_cli/).

## Backends

### xcuitest (iOS Simulator and device)

- **Transport.** HTTP over loopback to a resident XCUITest runner ([`xcuitest/`](../../bajutsu/common/drivers/xcuitest/)). `xcodebuild test-without-building` starts it. Each spawn mints a secret and passes it to the runner as `BAJUTSU_RUNNER_TOKEN`. Without that secret, the runner refuses every route but `/health` ([`RunnerAuth.swift`](../../BajutsuKit/Sources/BajutsuRunner/RunnerAuth.swift)). A usbmuxd tunnel reaches a real device ([`_usbmux.py`](../../bajutsu/common/platform_lifecycle/environments/xcuitest/_usbmux.py)).
- **On-device part.** Every route is a handler generated from [`openapi.yaml`](../../BajutsuKit/Sources/BajutsuRunner/openapi.yaml). The handlers are `APIHandler`, over `LegacyBackedTransport`. The routes:
  - `/health`, `/elements`, `/screen`, `/tap`
  - `/isHittable`, `/gesture`, `/swipe`, `/scroll`
  - `/type`, `/deleteText`, `/pressKey`, `/setPickerValue`
  - `/screenshot`, `/render-grid`, `/clock`
  - `/interruptionPolicy`, `/interruptionPolicy/drain`
  - `/systemAlert/query`, `/systemAlert/tap`, `/systemAlert/resolve`, `/notificationBanner/query`
  - `/app/state`, `/app/enter`, `/app/leave`: the routes for a stack of apps the runner addresses.
  - `/app/openUrl`, `/app/target`: open a URL in the top app, or replace the base of the stack.
    `/app/target` does not activate the app. Members of a device group that share one runner can each target their own app.
  - `/location`: `POST` simulates the device's location and `DELETE` stops simulating it.
  - `/scenario`: runs a bundled sequence of steps in one call, under [`stepExecution: device`](../reference/config-step-execution.md). The runner resolves every selector.
  - `/orientation`: `POST` rotates the device and `GET` reads it, with the app window's size.
  - `/posture`: `POST` sets the hinge angle and `GET` reads it. It answers `unsupported` without a hinge
    or below the iOS 27.3 runtime.
  - `/posture/hid`: the same pair for the `runner-hid` strategy. It sends the Human Interface Device (HID)
    event of Device Hub from inside the Simulator. The angle comes back through CoreMotion. It answers
    `unsupported` when the runtime lacks a symbol it needs.
- **Rotation.** `setOrientation` goes through `XCUIDevice.orientation` ([`orientation_settle.py`](../../bajutsu/common/orchestrator/waits/orientation_settle.py)).
  - The runner and the driver drop their cached screen size on every `/orientation` reply.
  - An app can turn itself with no `/orientation` request. The driver then drops its size on a changed tree read. It also drops it after any request that is not a `GET`. `scroll` reads the size again after each step.
  - A foldable's inner display is wider than tall in portrait. The step judges it by the window's change of shape. On the iOS 27.2 runtime a foldable reads back the new orientation but the app does not move. The step fails there.
  - `/screenshot` captures a landscape app from the screen, upright. A recording keeps the portrait frame.
  - The runner sets `portrait` before a cold launch.
  - The CLI side sets it before a warm launch when a scenario rotated the device or posed a hinge.
  - A runner without the route skips the reset.
- **Rotation on Android.** The step pins `user_rotation` with auto-rotation off ([`_rotation.py`](../../bajutsu/common/backend_cli/adb/_rotation.py)).
  - The rotation number counts quarter turns from the natural orientation.
    `dumpsys window displays` gives that size as `init=`. A landscape-natural tablet uses other numbers than a phone.
  - The step reads back `mCurrentRotation`, the rotation the display applies, and the app area `app=`. The front activity decides that rotation. An app locked to portrait holds the display there.
  - `wm size` keeps the natural size, so the viewport swaps width and height at an odd rotation. Each rotation drops every driver's cached size.
  - Before each scenario launches its app, the environment sets the portrait rotation. It checks `mUserRotation`, because the launcher in front may lock the display.
  - The reset waits up to 5 seconds for the window manager to take the value. A dump it cannot read skips the reset. The reset never touches a physical device.
  - `screencap` captures the rotated display upright. `screenrecord` keeps the frame it started with and letterboxes the turned content.
  - The root `sendevent` path maps points against the natural touchscreen axes. It scales each point by the display size from `wm size`, not by the accessibility tree's extent. Off rotation 0 or on an unreadable dump, a double tap uses `input tap`.
  - A two-finger gesture there needs the resident gesture server. Without it, the step fails with `UnsupportedAction`.
- **Foldable displays.** A foldable Simulator has two built-in displays. `simctl` captures neither without `--display`. `simctl io enumerate` reports both as powered on, so [`displays.py`](../../bajutsu/common/backend_cli/simctl/displays.py) picks the lit one from the pixels. Bajutsu asks `simctl` for the list once per device. A posture step, a screenshot error, or a recording that cannot start drops the cached list. Never run `simctl io screenConfig power` on such a device: it breaks SpringBoard.
  - `/screenshot` applies the capture's orientation, which saves the inner display upright.
  - A device records one display at a time. After `setPosture`, the video moves to the lit display. [`join_segments.swift`](../../bajutsu/common/evidence/intervals/join_segments.swift) then joins the segments into one `scenario.mp4` on one timeline. If the join fails, the segments stay beside it.
  - A recording keeps each panel's native orientation, so the inner display appears on its side.
- **Tree.** `/elements` returns the accessibility tree. Selector resolution runs in Python and hands the runner opaque handles. Under `stepExecution: device`, the runner resolves a single tap itself ([tap resolution config](../reference/config-step-execution.md)).
- **Dropped touches.** The Simulator can discard a synthesized touch. The driver sends a dropped single tap or system-alert tap again, at most twice. After that, the step fails with `TouchNotDelivered`. A long press, a double tap, and a continuous gesture fail with it at once. The app may already have acted on the delivered part.
- **Touch diagnostics.** The runner marks the start and the end (or abort) of each touch synthesis. The markers go to the unified log, subsystem `bajutsu.runner`, category `synthesis`. With them, the driver can tie a `backboardd` drop line to its touch ([`SynthesisLedger.swift`](../../BajutsuKit/Sources/BajutsuRunner/SynthesisLedger.swift)).
- **Phase timings.** A reply can carry a `Bajutsu-Phases` header of `name=milliseconds` pairs. Each pair times one phase of the request's work on the device ([`PhaseReport.swift`](../../BajutsuKit/Sources/BajutsuRunner/PhaseReport.swift), [`PhaseLog.swift`](../../BajutsuKit/Sources/BajutsuRunner/PhaseLog.swift)). The driver records them as each `transport` call's `response.phases_ms` in `driver_trace.json`. See [outputs](../reference/outputs.md).
- **Limits.** On a `stale` reply the driver re-queries and re-issues, at most twice, three attempts in all. The selector must still resolve to one element ([`xcuitest_driver.py`](../../bajutsu/common/drivers/xcuitest/xcuitest_driver.py)). Needs macOS and `xcodebuild`.

### xcuitest_live (reserved device over WebDriver)

- **Transport.** A W3C WebDriver client ([`web_driver_client.py`](../../bajutsu/common/drivers/xcuitest_live/web_driver_client.py)) against an endpoint given as the udid.
- **Capabilities.** Declared in [`xcuitest_live_driver.py`](../../bajutsu/common/drivers/xcuitest_live/xcuitest_live_driver.py): query, elements, and screenshot. Also semantic tap, condition wait, and multi-touch. Everything else raises `UnsupportedAction`.
- **Stale elements.** A query reads the tree with one `findElements`, then each element's attributes. A screen transition can remove an element mid-read. The server then answers `stale element reference` or `no such element`. The query re-takes the whole snapshot, three attempts at most. The first re-read runs at once, and a short backoff separates the later attempts. A third stale reply raises `WebDriverError`, as does any other WebDriver error. A gesture whose element goes stale after it resolved is not retried.

### adb (Android)

- **Transport.** Two read paths. `uiautomator dump` runs per read. The resident UI Automator server serves `GET /source`, `POST /keys`, and `POST /type`. It listens on device port 6790 ([`RESIDENT_DEVICE_PORT`](../../bajutsu/common/backend_cli/adb/_functions.py)), and `adb forward` reaches it. Loopback on a device is open to every app on it. Each launch of the server thus gets a secret of its own as an instrumentation argument. Bajutsu signs every request with that secret. It discards any answer the server did not sign back ([`ChannelAuth.kt`](../../BajutsuAndroidUIAutomatorServer/server/src/main/java/dev/bajutsu/android/server/ChannelAuth.kt)).
- **On-device part.** [`BajutsuAndroidUIAutomatorServer/`](../../BajutsuAndroidUIAutomatorServer/). The controlling machine installs it. It needs no app change.
- **Tree.** Elements are coordinate based ([`coordinate_tree.py`](../../bajutsu/common/drivers/coordinate_tree.py)); the mapping is in [`adb/__init__.py`](../../bajutsu/common/drivers/adb/__init__.py). `resource-id` becomes `identifier`, `text` becomes `label`, and `content-desc` becomes `value`. Class plus clickable become `traits`.
- **Foldable emulators.** `setPosture` sets the console's hinge sensor ([`_posture.py`](../../bajutsu/common/backend_cli/adb/_posture.py)). The console echoes the angle at once. So the step also waits for `dumpsys device_state` to name the state.
  - The first pose of a lease saves the hinge angle and the fold lock setting. It keeps the app running on the outer screen. The lease's end puts both back.
  - Each pose wakes the screen and dismisses the keyguard. It drops the cached screen size, display scale, and settled tree.
  - A rotation lock counts from the screen's natural orientation. The two screens differ there. The step pins the previous orientation again after a fold.
  - With two or more displays, the screenshot passes `screencap -d` with the lit display's id. A screen recording does not follow a fold.
- **Deadlines.** Each adb command bajutsu waits on runs under a deadline set by `bounded_run`. The `screenrecord` and `logcat` streams an interval owns are long-lived and carry none.
  - The default is 120 seconds.
  - Commands that move a payload or wait out a restart get 300 seconds.
    - These are `install`, `install-multiple`, `uninstall`, `push`.
    - Also `pull`, `wait-for-device`, and `connect`.
  - A command past its deadline raises `adb.DeviceTimeout`. The type extends `adb.DeviceError` and the platform-neutral `DeviceTimeout`.
  - A wedged adbd fails the scenario with a named device fault, as iOS does with `simctl.DeviceTimeout`.
  - The background screenshot join waits out two deadlines plus slack. Then it raises `adb.DeviceTimeout` itself.
- **Limits.** No native `NETWORK` capability. Network observation needs the in-app library.

### playwright (web)

- **Transport.** Playwright in process. The package loads on demand.
- **Partial start.** A start can stop part way, for example on an unreachable `baseUrl`. It then closes what it opened, so a later start in the same process works.
- **Tree.** A DOM walk (`QUERY_JS` in [`drivers/dom.py`](../../bajutsu/common/drivers/dom.py)) emits elements. `data-testid` is the id attribute. Clicks go to coordinates that the shared `resolve_unique` chose.
- **Browsers.** `runsOn.browser.kind` is `chromium`, `chrome`, or `edge`. It can also be `firefox` or `webkit`. The list lives in [`bajutsu/common/devices/browsers.py`](../../bajutsu/common/devices/browsers.py).
- **Extras.** Methods exclusive to web work here. They are `select_option`, `choose_files`, `read_attributes`, and `query_css`.
- **Tagged layer.** A `tag` selector makes the runner call `set_tagged_reads(True)` ([`TaggedReadProvider`](../../bajutsu/common/drivers/base/tagged_read_provider.py)).
  - `query` then returns a `TaggedElements`. It holds the page records and every visible element.
  - A separate script (`TAGGED_QUERY_JS`) reads the second set in the same page call.
  - The hit check also compares the element name.

### fake (tests)

- **Transport.** None. [`FakeDriver`](../../bajutsu/common/drivers/fake/fake_driver.py) keeps a screen in memory.
- **Scripting.** The `react(driver, kind, arg)` callback changes the screen after each action. A test can also mutate `driver.screen` in place: every read resolves against a fresh copy of the list. [`ResolvingFakeDriver`](../../bajutsu/common/drivers/fake/resolving_fake_driver.py) adds `RESOLVE_ALERTS`.
- **Use.** Runner, orchestrator, and report tests run on it with no device.

### WebView sources

A native app with a WebView exposes its DOM through `WebContextDriver`. The class lives in [`drivers/webview/web_context_driver.py`](../../bajutsu/common/drivers/webview/web_context_driver.py). It resolves selectors against the DOM and maps results into the native frame.

| Source | Platform | Channel |
|---|---|---|
| [`WebViewBridge`](../../bajutsu/common/drivers/webview/web_view_bridge.py) | iOS | HTTP client for the BajutsuKit WebView bridge. |
| [`CdpDomSource`](../../bajutsu/common/drivers/webview/cdp_dom_source.py) | Android | Chrome DevTools Protocol over the `webview_devtools_remote_<pid>` socket ([`cdp_discovery.py`](../../bajutsu/common/drivers/webview/cdp_discovery.py)). Needs the `websockets` package. |

Inside a web block these actions raise `UnsupportedAction`:

- `longPress`, `swipe`, `scroll`, `back`
- `navigate`, `setViewport`, `openUrl`, `pinch`
- `rotate`, `delete`, `select`, `copy`
- `paste`, `press`, `screenshot`
- `selectOption`, `chooseFiles`, `attribute`, `css`
- `setPickerValue`, `selectPhotos`, `handleSystemAlert`, `app`

Preflight refuses a `tag` selector inside a web block before the run starts.

## Adding a backend

1. Create [`bajutsu/common/drivers/`](../../bajutsu/common/drivers/)`<name>/` with a class that implements `Driver`. Inherit `UnsupportedOperations`. Set `CAPABILITIES` and `HOST_OS`. Word each refusal in `UNSUPPORTED`.
2. Build `Element` lists from the native tree. Reuse `resolve_unique` and `find_all` from [`base/_functions.py`](../../bajutsu/common/drivers/base/_functions.py). Never write a second resolver.
3. Add the provider protocols the backend can honor. Skip the rest.
4. Add an `Environment` in `bajutsu/common/platform_lifecycle/environments/`. Inherit `_BaseEnvironment`. Wire it in `factories.environment_for`.
5. Register the actuator in `bajutsu/common/backends.py`. Update `PLATFORMS` and `IMPLEMENTED`. Update `default_available`, `make_driver`, and the capability lookups.
6. Add a `ConformanceHarness` in `tests/`. Add `tests/test_driver_conformance_<name>.py`, which subclasses `DriverConformanceContract`.
7. Add the backend's tokens to the capability sources. Run `make docs-reference` so [capabilities](../reference/generated/capabilities.md) updates.
8. Run `make lint-imports`. The driver must not import the orchestrator or the runner. It must not import assertions, evidence, report, or config (see [architecture](architecture.md#import-contracts)).
9. Run `make check`.

## References

- [`bajutsu/common/drivers/base/`](../../bajutsu/common/drivers/base)
- [`bajutsu/common/drivers/actuation/`](../../bajutsu/common/drivers/actuation)
- [`bajutsu/common/drivers/xcuitest/`](../../bajutsu/common/drivers/xcuitest)
- [`bajutsu/common/drivers/adb/`](../../bajutsu/common/drivers/adb)
- [`bajutsu/common/drivers/playwright/`](../../bajutsu/common/drivers/playwright)
- [`bajutsu/common/drivers/fake/`](../../bajutsu/common/drivers/fake)
- [`bajutsu/common/drivers/webview/`](../../bajutsu/common/drivers/webview)
- [`bajutsu/common/drivers/xcuitest_live/`](../../bajutsu/common/drivers/xcuitest_live)
- [`bajutsu/common/backends.py`](../../bajutsu/common/backends.py)
- [`bajutsu/common/platform_lifecycle/`](../../bajutsu/common/platform_lifecycle)
- [`tests/driver_conformance.py`](../../tests/driver_conformance.py)
- [`bajutsu/common/capability/`](../../bajutsu/common/capability/)
- [`bajutsu/common/devices/browsers.py`](../../bajutsu/common/devices/browsers.py)
- [`BajutsuKit/Sources/BajutsuRunner/`](../../BajutsuKit/Sources/BajutsuRunner/)
- [`BajutsuAndroidUIAutomatorServer/`](../../BajutsuAndroidUIAutomatorServer/)
