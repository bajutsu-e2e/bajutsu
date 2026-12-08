# Drivers

The `Driver` Protocol is the one seam between the deterministic runner and a device. This page lists its methods and types, the optional provider protocols, and how backends register capabilities. It also covers the lifecycle seam, each backend's transport, and a checklist for a new backend.

Source: `bajutsu/common/drivers/base/`, `bajutsu/common/drivers/actuation/`, `bajutsu/common/drivers/xcuitest/`, `bajutsu/common/drivers/adb/`, `bajutsu/common/drivers/playwright/`, `bajutsu/common/drivers/fake/`, `bajutsu/common/drivers/webview/`, `bajutsu/common/drivers/xcuitest_live/`, `bajutsu/common/backends.py`, `bajutsu/common/platform_lifecycle/`, `tests/driver_conformance.py`

## The Driver Protocol

`Driver` is in `bajutsu/common/drivers/base/driver.py`. The runner, the assertions, and the evidence code call only these methods. A method a backend cannot honor raises `UnsupportedAction`, and the runner reads the declared capabilities first so it rarely gets that far.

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

- `query` returns the current `list[Element]`. It is the only read the selector algorithm needs.
- `wait_for` is one check. The polling loop and its deadline live in the orchestrator, never in a driver.
- `scroll` must not coast. The conformance contract fails a backend whose scroll is inertial.
- An ambiguous selector raises `AmbiguousSelector` from `tap` and every selector-taking method. See [selector resolution](selector-resolution.md).

## Element and Selector

`Element` (`base/element.py`) is a `TypedDict` that every backend produces from its native tree.

| Key | Meaning |
|---|---|
| `identifier` | Stable id (accessibility id, `resource-id`, `data-testid`). Empty when none. |
| `label` | Visible or accessibility text. |
| `traits` | List of `Trait` names (for example `button`, `other`). |
| `value` | Current value text. |
| `frame` | Tuple `(x, y, w, h)` in the backend's point space. |
| `nativeZ` | Backend paint order, used only to break overlap ties. |
| `crossOriginFrame` | Optional. Set on an element inside a cross-origin frame. |

`Selector` (`base/selector.py`) holds `id`, `idMatches` (a string or an OR list), `label`, `labelMatches`, `traits`, `value`, `within`, `index`, and `css`. Its meaning is in the [scenario selectors reference](../reference/scenario/selectors.md).

## Optional provider protocols

A backend implements a provider protocol only when it has the capability. The runner tests with `isinstance` on a runtime-checkable Protocol and skips the feature when the check fails. All live in `bajutsu/common/drivers/base/`.

| Group | Protocols |
|---|---|
| Evidence and capture | `EvidenceProvider`, `BackgroundScreenshotProvider`, `FullPageCaptureProvider`, `RawSourceProvider`, `RenderGridProvider`, `DisplayScaleProvider`, `ViewportProvider` |
| Read timing | `SettledReadProvider`, `SettledCacheInvalidator`, `ReadLagProvider`, `ReadOrderProvider`, `Queryable` |
| Interruptions | `AlertResolvingTarget`, `InterruptionPolicyTarget`, `BannerDismissalReporter` |
| Health and crash | `BackendLifecycle`, `AppCrashPollResettable`, `AppCrashSignal`, `ChannelHealthReporter` |

Backend failures use `BackendCrashError`, `AppCrashedError`, `TouchNotDelivered`, and `AppNotInFront` from the same package. Only `BackendCrashError` triggers scenario re-runs (see [run pipeline](run-pipeline.md#crash-recovery)).

## Capability declaration

Each driver class carries two constants.

| Constant | Meaning |
|---|---|
| `CAPABILITIES` | Frozen set of capability tokens the backend supports. |
| `HOST_OS` | Host operating systems that can run the backend (`xcuitest` is `{"darwin"}`). |

- Preflight compares what a scenario needs (`bajutsu/common/capability/capability_preflight.py`, `KIND_CAPABILITY` in `backends.py`) against `CAPABILITIES`. A gap fails the scenario before any device is leased.
- `capabilities_for(actuator)` returns the static set. `capabilities_for_run` narrows it by route: a live WebDriver endpoint, a real device (`runsOn.ios.kind: device`), a `devicefarm-host` simulator, a web device preset (drops `viewportResize`), and a web browser kind outside `PlaywrightDriver.FULL_PAGE_SCREENSHOT_KINDS` (drops `fullPageScreenshot`). `capabilities_for_route` serves the worker token `cap:<route>:<capability>`.
- The per-backend table of tokens is generated. See [capabilities](../reference/generated/capabilities.md).
- `Driver.capabilities()` is the runtime answer. The conformance contract fails a backend whose runtime answer differs from its behavior.

## Backend registry

`bajutsu/common/backends.py` maps platforms to actuators and builds drivers.

| Name | Role |
|---|---|
| `PLATFORMS` | `ios: (xcuitest,)`, `android: (adb,)`, `web: (playwright,)`, `fake: (fake,)`. |
| `IMPLEMENTED` | Actuators with a driver: `fake`, `playwright`, `xcuitest`, `adb`. |
| `default_available` | Host check per actuator: `xcodebuild` for `xcuitest`, the `adb` executable for `adb`, the package for `playwright`. |
| `resolve_actuators`, `select_actuator`, `select_actuator_for_scenario`, `backend_override` | Choose the actuator from target config, scenario, and `--backend`. |
| `ensure_web_runtime` | Imports Playwright lazily so non-web runs never load it. |
| `make_driver` | Constructs the driver for an actuator. |
| `capabilities_for`, `capabilities_for_run`, `capabilities_for_route`, `host_os_for` | Capability and host lookups. |
| `evidence_backends`, `resolve_evidence_providers` | Which evidence providers a backend offers. |

## Lifecycle seam

A driver only talks to a screen. Installing, launching, and tearing down the app belongs to an `Environment` (`platform_lifecycle/protocols/environment.py`). It combines `RunEnvironment` and `CrawlEnvironment`.

- `factories.environment_for(actuator, udid, ...)` selects `WebEnvironment`, `AndroidEnvironment`, `FakeEnvironment`, `XcuitestEnvironment`, or `XcuitestLiveEnvironment`. The last is chosen when the udid is an http(s) endpoint.
- `RunEnvironment` includes `start`, `start_member`, `install_member`, `end_member`, `resolve_device`, `relauncher`, `controller`, `teardown`, `bridge_collector`, `collector_host`, `reach_device_port`, `webview_source`, and `app_crash_artifacts`.
- The runner uses only these methods, so a new platform adds an environment and no runner branch.
- Implementations live in `bajutsu/common/platform_lifecycle/environments/`. Device-control commands (`simctl`, `adb`) live in `bajutsu/common/backend_cli/`.

## Backends

### xcuitest (iOS Simulator and device)

- **Transport.** HTTP over loopback to a resident XCUITest runner. `xcodebuild test-without-building` starts it. A real device is reached through a usbmuxd tunnel.
- **On-device part.** `BajutsuKit/Sources/BajutsuRunner/Router.swift` serves `/health`, `/elements`, `/screen`, `/tap`, `/isHittable`, `/gesture`, `/swipe`, `/scroll`, `/type`, `/deleteText`, `/pressKey`, `/setPickerValue`, `/interruptionPolicy`, `/interruptionPolicy/drain`, `/systemAlert/query`, `/systemAlert/tap`, `/notificationBanner/query`, and `/screenshot`.
- **Tree.** `/elements` returns the accessibility tree. Selector resolution runs in Python and hands the runner opaque handles.
- **Limits.** A `stale` reply triggers one re-query and re-issue, only while the selector still resolves to exactly one element. Needs macOS and `xcodebuild`.

### xcuitest_live (reserved device over WebDriver)

- **Transport.** A W3C WebDriver client (`web_driver_client.py`) against an endpoint given as the udid.
- **Capabilities.** Query, elements, screenshot, semantic tap, condition wait, and multi-touch. Everything else raises `UnsupportedAction`.

### adb (Android)

- **Transport.** Two read paths. `uiautomator dump` runs per read. The resident UI Automator server serves `GET /source`, `POST /keys`, and `POST /type` on device port 6790, reached with `adb forward`.
- **On-device part.** `BajutsuAndroidUIAutomatorServer/`. The host installs it. It needs no app change.
- **Tree.** Elements are coordinate based (`coordinate_tree.py`). `resource-id` becomes `identifier`, `text` becomes `label`, `content-desc` becomes `value`, and class plus clickable become `traits`.
- **Limits.** No native `NETWORK` capability. Network observation needs the in-app library.

### playwright (web)

- **Transport.** Playwright in process. The package is imported lazily.
- **Tree.** A DOM walk (`QUERY_JS` in `drivers/dom.py`) emits elements. `data-testid` is the id attribute. Clicks go to coordinates that the shared `resolve_unique` chose.
- **Browsers.** `runsOn.browser.kind` is one of `chromium`, `chrome`, `edge`, `firefox`, `webkit` (`bajutsu/common/devices/browsers.py`).
- **Extras.** Web-only methods (`select_option`, `choose_files`, `read_attributes`, `query_css`) are real only here.

### fake (tests)

- **Transport.** None. `FakeDriver` keeps a screen in memory.
- **Scripting.** The `react(driver, kind, arg)` callback changes the screen after each action. `ResolvingFakeDriver` adds `RESOLVE_ALERTS`.
- **Use.** Runner, orchestrator, and report tests run on it with no device.

### WebView sources

A native app with a WebView exposes its DOM through `WebContextDriver` (`drivers/webview/web_context_driver.py`). It resolves selectors against the DOM and maps results into the native frame.

| Source | Platform | Channel |
|---|---|---|
| `WebViewBridge` | iOS | HTTP client for the BajutsuKit WebView bridge. |
| `CdpDomSource` | Android | Chrome DevTools Protocol over the `webview_devtools_remote_<pid>` socket. Needs the `websockets` package. |

Inside a web block these actions raise `UnsupportedAction`: longPress, swipe, scroll, back, navigate, setViewport, openUrl, pinch, rotate, delete, select, copy, paste, press, screenshot, `selectOption`, `chooseFiles`, `attribute`, `css`, `setPickerValue`, `selectPhotos`, `handleSystemAlert`, and `app`.

## Adding a backend

1. Create `bajutsu/common/drivers/<name>/` with a class that implements `Driver`. Set `CAPABILITIES` and `HOST_OS`. Raise `UnsupportedAction` for the rest.
2. Build `Element` lists from the native tree. Reuse `resolve_unique` and `find_all` from `base/_functions.py`. Never write a second resolver.
3. Add the provider protocols the backend can honor. Skip the rest.
4. Add an `Environment` in `bajutsu/common/platform_lifecycle/environments/`. Wire it in `factories.environment_for`.
5. Register the actuator in `bajutsu/common/backends.py`: `PLATFORMS`, `IMPLEMENTED`, `default_available`, `make_driver`, and the capability lookups.
6. Add a `ConformanceHarness` in `tests/` and a `tests/test_driver_conformance_<name>.py` that subclasses `DriverConformanceContract`.
7. Add the backend's tokens to the capability sources. Run `make docs-reference` so [capabilities](../reference/generated/capabilities.md) updates.
8. Run `make lint-imports`. The driver must not import the orchestrator, runner, assertions, evidence, report, or config (see [architecture](architecture.md#import-contracts)).
9. Run `make check`.
