# Glossary: drivers and platforms

This page defines the terms for drivers, backends, devices, and cloud device runs. It extends [the glossary](glossary.md) and lists its entries in alphabetical order.

- **`BackendCrashError`**: The one backend error that makes the runner re-run a scenario. A backend raises it when it or its runner exits abnormally. Other backend errors fail the step. See [drivers](../internals/drivers.md) and [`backend_crash_error.py`](../../bajutsu/common/drivers/base/backend_crash_error.py).
- **BajutsuAndroid**: The Kotlin in-app library for Android debug builds. It offers device controls such as clipboard and push. It also offers network capture and WebView debugging. It mirrors BajutsuKit. See [architecture](../internals/architecture.md) and [`BajutsuAndroid/`](../../BajutsuAndroid/).
- **Browser engine**: The web `browser.kind` that Playwright drives. The values are `chromium`, `chrome`, and `edge` (installed), plus `firefox` and `webkit`. Bundled engines install on first use. Chrome and Edge are the machine's own installs. See [platform support](platform-support.md) and [`browsers.py`](../../bajutsu/common/devices/browsers.py).
- **Coordinate-tree driver**: The `CoordinateTreeDriver` base class for coordinate backends such as adb. It taps the center of a resolved frame. It retries a transient empty tree. It loops until a selector resolves.
  See [drivers](../internals/drivers.md) and [`coordinate_tree.py`](../../bajutsu/common/drivers/coordinate_tree.py).
- **Device Farm**: AWS Device Farm as a place to run scenarios on real or virtual devices. A submit packages the app and tests, schedules one run, polls it, and downloads the artifacts. The test spec runs `bajutsu run` on the device. The verdict comes from Bajutsu's manifest, never from the provider. See [device cloud](../guides/device-cloud.md) and [`verdict.py`](../../bajutsu/common/cloud/devicefarm/verdict.py).
- **Device Farm batch**: One Device Farm run that holds a batch of scenarios. A worker with `environment: devicefarm` submits each job as a batch. See [device cloud](../guides/device-cloud.md) and [`device_farm_batch_provider.py`](../../bajutsu/serve/batch_provider/device_farm_batch_provider.py).
- **Device mode**: The browser emulation of a web target, set by `runsOn.browser.emulate`. The value is `desktop` or a Playwright device preset such as an iPhone. A preset sets viewport, touch, scale, and user agent. It conflicts with an explicit viewport. See [config](config.md) and [`web_config.py`](../../bajutsu/common/config/effective/web_config.py).
- **Driver conformance contract**: The shared test suite that each backend's driver tests subclass. It fails a backend whose `capabilities()` answer differs from its behavior. It also fails a backend with an inertial scroll. See [drivers](../internals/drivers.md) and [`driver_conformance.py`](../../tests/driver_conformance.py).
- **Environment**: One platform's app lifecycle, from boot to teardown. It joins the run-side and crawl-side protocols. Each backend has one, and `environment_for` picks the class. A driver talks to the screen and nothing else. See [drivers](../internals/drivers.md#lifecycle-seam) and [`environment.py`](../../bajutsu/common/platform_lifecycle/protocols/environment.py).
- **IdentifierTool**: The Android library that sets Compose test tags and view ids as `resource-id` values. With it, `id:` selectors resolve on Android as on iOS. See [onboarding](../start/onboard-your-app.md) and [`IdentifierTool/`](../../IdentifierTool/README.md).
- **Native Windows**: Bajutsu running on Windows itself, outside WSL2. It runs web and Android scenarios, and refuses the server, the worker, and `hooks` commands. See [Windows](../start/windows.md) and [`native_windows.py`](../../bajutsu/common/native_windows.py).
- **Orientation**: The `setOrientation` step. It rotates a Simulator or an emulator and waits for the app's screen to follow. See [app and device steps](scenario/steps-app-device.md).
- **Posture**: The `setPosture` step and the target `posture` key. They pose the hinge of a foldable Simulator. The key records the route, because the route depends on the Mac and its Xcode. See [posture config](config-posture.md) and [`posture.py`](../../bajutsu/common/scenario/models/posture.py).
- **Read-lag barrier**: The wait that `scroll` gives a read to catch up with the last gesture. It runs before `scroll` decides that the content ended. A backend opts in with `ReadLagProvider.read_lag()`. See [drivers](../internals/drivers.md) and [`read_lag_provider.py`](../../bajutsu/common/drivers/base/read_lag_provider.py).
- **Resident UI Automator server**: The long-lived Android process on the device. It serves the screen tree (`GET /source`) over port 6790. It also takes key and text input.
  It replaces a per-read `uiautomator dump`. See [drivers](../internals/drivers.md) and [`adb_driver.py`](../../bajutsu/common/drivers/adb/adb_driver.py).
- **Stale handle**: An XCUITest element handle that went out of date before the driver used it. On a `stale` reply the driver queries again, at most twice. It acts again when the selector still matches one element. See [drivers](../internals/drivers.md) and [`xcuitest_driver.py`](../../bajutsu/common/drivers/xcuitest/xcuitest_driver.py).
- **TipKit guard**: The `tipKit: dismiss` interrupt entry. It clears an Apple TipKit popover that blocks a wait or a failing step on iOS. `tipKit: leave` keeps the tip, because a scenario may assert on it. See [interrupts](scenario/interrupts.md#tipkit-entries) and [`interrupt.py`](../../bajutsu/common/scenario/models/steps/interrupt.py).
- **Unsettled region**: The frames of moving nodes that the Android resident server reports. Motion elsewhere does not block a gesture on a still target.
  Without frames, the whole tree counts as unsettled. See [drivers](../internals/drivers.md) and [`hierarchy_read.py`](../../bajutsu/common/drivers/adb/hierarchy_read.py).
- **Version floor**: The oldest Xcode, runner build, or OS version that a capability needs. One table holds one floor per feature. Preflight checks it and names the floor and the version found. See [platform support](platform-support.md#version-floors) and [`version_floors.py`](../../bajutsu/common/capability/version_floors.py).
- **WebView source**: How a native app's WebView exposes its DOM to selectors, through `WebContextDriver`. iOS uses the BajutsuKit WebView bridge.
  Android uses the Chrome DevTools Protocol (CDP). See [drivers](../internals/drivers.md) and [`cdp_dom_source.py`](../../bajutsu/common/drivers/webview/cdp_dom_source.py).
- **Z-order responder**: The opt-in BajutsuKit part that reports each element's front-to-back position. The driver asks it beside its own element query.
  This shows which element is on top. See [architecture](../internals/architecture.md) and [`BajutsuZOrder.swift`](../../BajutsuKit/Sources/BajutsuKit/BajutsuZOrder.swift).

## References

- [`bajutsu/common/drivers/`](../../bajutsu/common/drivers/)
- [`bajutsu/common/cloud/devicefarm/`](../../bajutsu/common/cloud/devicefarm/)
- [`bajutsu/common/platform_lifecycle/`](../../bajutsu/common/platform_lifecycle/)
- [`bajutsu/common/capability/version_floors.py`](../../bajutsu/common/capability/version_floors.py)
- [`BajutsuKit/`](../../BajutsuKit/)
- [`BajutsuAndroid/`](../../BajutsuAndroid/)
- [`IdentifierTool/`](../../IdentifierTool/)
