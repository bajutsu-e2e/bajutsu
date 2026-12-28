# Scenario steps: app and device

These steps move between screens and control the app process. They also change device state and
answer system alerts. The last two switch the UI context to a WebView or another app. The step frame is in
[input steps](steps-input.md). Each action links to its key table in the
[generated step schema](../generated/scenario-steps.md).

## Platform rules

- A step that needs a capability the backend lacks fails preflight, before any device work. Preflight
  names each unsupported step ([`capability_preflight.py`](../../../bajutsu/common/capability/capability_preflight.py)). Tokens are in [backend capabilities](../generated/capabilities.md).
- The device-control steps need a real device environment. Without one they fail with
  `requires a real device environment` ([`_registry.py`](../../../bajutsu/common/orchestrator/actions/_registry.py)).
- `setPosture` runs on a foldable iOS Simulator and a book-style foldable Android emulator. A physical device and a live Appium endpoint do not advertise `deviceControl.posture`.
  - On iOS the target's `posture.strategy` picks the route and its runtime floor ([posture config](../config-posture.md)). The native route needs iOS 27.3 or later. A device the route cannot pose fails the step with `unsupported` and the route's reason.
  - On Android the step moves the console's hinge sensor. It reads no `posture` config. It needs API level 31. A virtual device without a hinge fails the step with the console's reply.
  - The step waits for the hinge to read back within tolerance of the request. Two consecutive element-tree reads must also match. The tolerance is zero at 0 and 180 degrees, and 10 degrees elsewhere.
  - The wait lasts 10 seconds, or `posture.settleTimeoutS` on iOS. When it runs out, the step fails and names the reason and the last read-back angle.
  - Android also waits for the guest's fold state. It expects `CLOSED` up to 30 degrees and `OPENED` above 150. Between them it expects `HALF_OPENED`.
  - At 150 degrees, either `HALF_OPENED` or `OPENED` counts, since profiles differ there.
  - Assert on the app's own UI afterward: the angle alone does not say which layout is showing.
- `setOrientation` runs on a local iOS Simulator and an Android emulator. Preflight refuses it on every route without `deviceControl.orientation`.
  The step waits until the device reads back the value and the app's screen takes that shape. Two consecutive element-tree reads must also match. The wait ends after 10 seconds, so the step fails on an app locked to another orientation.
  A half turn keeps the screen's shape and element tree. Three turns count as one.
  They are a turn to `portraitUpsideDown`, the return to `portrait`, and a landscape switch.
  On iOS the step also waits for the app's interface orientation to follow. Two screen captures must then match.
  The target's `renderSettle` sets how close they must be.
  An app that refuses the half turn fails the step, a one-landscape app included.
  An iPhone keeps its UI upright, so `portraitUpsideDown` checks the device and tree alone there.
  A screen with a large moving area, such as a video, never holds still. A half turn that checks captures then fails.
  An older runner build does not read the interface orientation. Rebuild it to get these checks.
  Android reads back the applied rotation, so the step fails on an app that refuses the half turn.
  Every scenario starts in `portrait`. An Android emulator keeps auto-rotation off afterward.
- A physical iOS device keeps `setLocation` alone of the device-control family. A device-farm
  managed Simulator also loses the clipboard steps and `setOrientation`. It loses `background`,
  `foreground`, and `clearKeychain` too ([`backends.py`](../../../bajutsu/common/backends.py)).
- A live Appium iOS endpoint declares none of the capability tokens these steps need ([`backends.py`](../../../bajutsu/common/backends.py)).

## Navigation

| Form | Behavior | Platforms |
|---|---|---|
| `back: {}` | Goes back one level: the system back key on Android, the OS back button on iOS, history on web. | All |
| `navigate: <url>` | Loads the URL in the current page. It takes `http` or `https`, or a path under the target's `baseUrl`. | Web |
| `openUrl: <url>` | Hands an absolute URL to the OS for the app being driven. | iOS, Android |
| `setViewport: { width, height, timeout }` | Resizes the page, then waits until the page reports the new size. | Web |

Keys: [Back](../generated/scenario-steps.md#back), [Navigate](../generated/scenario-steps.md#navigate),
[OpenUrl](../generated/scenario-steps.md#openurl),
[SetViewport](../generated/scenario-steps.md#setviewport).

- `navigate` and `openUrl` take a plain string, not a mapping. The steps accept `${...}` tokens. An
  unresolved token or a refused URL protocol fails the step.
- `navigate` refuses any protocol other than `http` and `https` ([`navigate.py`](../../../bajutsu/common/scenario/models/actions/navigate.py)).
- `openUrl` needs a protocol prefix, such as `myapp://orders/42`. It refuses `javascript:`, `data:`, and
  `file:`, an empty value, and a value with a line break or tab. On iOS it needs iOS 16.4 or later,
  which preflight cannot check ([`open_url.py`](../../../bajutsu/common/scenario/models/actions/open_url.py)).
- `setViewport` takes integers above 0 for `width` and `height`, and `timeout` in seconds. The
  resize lasts until the scenario ends. A target with
  `runsOn.browser.emulate` does not support it ([`set_viewport.py`](../../../bajutsu/common/scenario/models/actions/set_viewport.py), [`backends.py`](../../../bajutsu/common/backends.py)).

## App lifecycle

| Form | Behavior | Platforms |
|---|---|---|
| `relaunch: { env?, args? }` | Stops and starts the app process, then waits until it is ready. The device is not reset. | iOS, Android, web |
| `background: {}` | Sends the app away as the Home button does. The process keeps running. | iOS, Android |
| `foreground: {}` | Brings the backgrounded app back without restarting it. It adds no wait. | iOS, Android |
| `installApp: { from, keepData? }` | Installs the build of device-group member `from` on this step's device. | iOS, Android |
| `setPrimaryTarget: { target }` | Moves the target that steps without `target` run on. | Any multi-target run |

Keys: [Relaunch](../generated/scenario-steps.md#relaunch),
[InstallApp](../generated/scenario-steps.md#installapp),
[SetPrimaryTarget](../generated/scenario-steps.md#setprimarytarget).
`background` and `foreground` take none.

- `relaunch` re-applies the scenario's launch env and args, and `env` and `args` add to them. On
  Android the step ignores `args`. On web the step re-navigates to the base URL and ignores both ([`relaunch.py`](../../../bajutsu/common/scenario/models/actions/relaunch.py), [`device.py`](../../../bajutsu/common/orchestrator/actions/handlers/device.py)).
- `foreground` adds no wait. Follow it with a condition wait.
- `installApp` takes the build from the config of target `from`, never from a path in the
  scenario. `keepData` defaults to `true` and installs over the existing build. With `false`, the
  step uninstalls the identifier first. The step launches nothing; follow it with `foreground` ([`install_app.py`](../../../bajutsu/common/scenario/models/actions/install_app.py)).
- `setPrimaryTarget` changes routing alone. Write `target` as its argument, never as the step
  modifier. See [multi-target](multi-target.md).
- `installApp` and `setPrimaryTarget` run in `bajutsu run`. Elsewhere they fail ([`lifecycle.py`](../../../bajutsu/common/orchestrator/actions/handlers/lifecycle.py)). A scenario
  with no declared targets fails them ([`target_roster.py`](../../../bajutsu/common/orchestrator/loop/target_roster.py)).
- `from` names a member of the scenario's device group, which needs the `deviceGroup` capability.

## Device state

| Form | Behavior | Platforms |
|---|---|---|
| `setLocation: { lat, lon }` | Overrides the GPS location. `lat` is -90 to 90, `lon` is -180 to 180 ([`set_location.py`](../../../bajutsu/common/scenario/models/actions/set_location.py)). | iOS, Android |
| `setPosture: { pose }` or `{ angle }` | Poses the hinge of a foldable Simulator or emulator. `pose` is `closed` (0 degrees), `partiallyOpen` (128), or `open` (180); `angle` is 0 to 180 degrees. Exactly one of the two is set ([`set_posture.py`](../../../bajutsu/common/scenario/models/actions/set_posture.py)). | iOS Simulator, Android emulator |
| `setOrientation: <value>` | Rotates the device to `portrait`, `portraitUpsideDown`, `landscapeLeft`, or `landscapeRight`, with the meaning `XCUIDevice` gives each: `landscapeLeft` puts the home button on the right ([`set_orientation.py`](../../../bajutsu/common/scenario/models/actions/set_orientation.py)). | iOS Simulator, Android emulator |
| `push: { payload }` | Delivers a simulated push notification to the app. | iOS, Android |
| `overrideStatusBar: { ... }` | Pins the status bar for stable screenshots. Fields you omit stay unchanged. | iOS, Android |
| `clearStatusBar: {}` | Restores the live status bar. | iOS, Android |

Keys: [SetLocation](../generated/scenario-steps.md#setlocation),
[Push](../generated/scenario-steps.md#push),
[OverrideStatusBar](../generated/scenario-steps.md#overridestatusbar),
[ClearStatusBar](../generated/scenario-steps.md#clearstatusbar).
The hinge step has its own key list: [SetPosture](../generated/scenario-steps.md#setposture).

- `push` `payload` is an APNs payload and needs an `aps` object. `aps.alert` is a string or an
  object whose `title` and `body` are strings. The payload's JSON text is at most 4096
  characters. A YAML date such as an unquoted `2024-01-01` is not JSON and fails at load; quote
  it ([`push.py`](../../../bajutsu/common/scenario/models/actions/push.py)). On Android the app's in-app push receiver gets the title, body, and data map.
- `overrideStatusBar` sets any of five fields: `time`, `batteryLevel`, `batteryState`,
  `cellularBars`, and `wifiBars` ([`override_status_bar.py`](../../../bajutsu/common/scenario/models/actions/override_status_bar.py)). On iOS the step fails when the Simulator refuses a value.
- On Android, preflight refuses a value the demo mode cannot pin: `time` must be `H:MM` or
  `HH:MM`, `batteryState` one of `charging`, `charged`, or `discharging`, `batteryLevel` 0 to 100,
  `cellularBars` 0 to 4, and `wifiBars` 0 to 3 ([`_device_state.py`](../../../bajutsu/common/backend_cli/adb/_device_state.py)).

## Clipboard and keychain

| Form | Behavior | Platforms |
|---|---|---|
| `setClipboard: { text }` | Seeds the device clipboard, for a later `paste`. | iOS, Android |
| `clearClipboard: {}` | Empties the clipboard. | iOS, Android |
| `clearKeychain: {}` | Resets the Simulator keychain: saved passwords and certificates. | iOS Simulator |

Keys: [SetClipboard](../generated/scenario-steps.md#setclipboard),
[ClearClipboard](../generated/scenario-steps.md#clearclipboard),
[ClearKeychain](../generated/scenario-steps.md#clearkeychain).

Check the clipboard with the `clipboard` assertion. See [assertions](assertions.md). The clipboard and keychain steps are in [`set_clipboard.py`](../../../bajutsu/common/scenario/models/actions/set_clipboard.py) and [`clear_keychain.py`](../../../bajutsu/common/scenario/models/actions/clear_keychain.py).

## System alerts

Form: `handleSystemAlert: { sel | (prompt, choice), timeout }`. Keys:
[HandleSystemAlert](../generated/scenario-steps.md#handlesystemalert).

- It waits up to `timeout` seconds for an iOS permission alert, then taps one button. It fails
  with the wait's reason when no alert appears.
- Name the button by `sel` or by `prompt` with `choice`. `sel` takes `label`, `labelMatches`, and
  `index`. A SpringBoard button has no id, trait, or value ([`handle_system_alert.py`](../../../bajutsu/common/scenario/models/actions/handle_system_alert.py)).
- `prompt` and `choice` name the intent. Set them together. `prompt` is `notifications`,
  `tracking`, `paste`, or `localNetwork`. `choice` is `grant` or `deny`.
- The run picks the button from the scenario locale's label table. When the locale has no entry,
  it picks by position: deny first, grant second ([`system_alerts/`](../../../bajutsu/common/scenario/system_alerts/)).
- This step refuses `savePassword`. Declare it as a `systemAlert` entry of
  [interrupts](interrupts.md).
- Permissions a `permissions` setting can pre-answer belong in [phases](phases.md).
- Platforms: iOS XCUITest ([`backends.py`](../../../bajutsu/common/backends.py)). It needs `handleSystemAlert`. Android does not declare it.

## Context steps

| Form | Behavior | Platforms |
|---|---|---|
| `web: { within, steps }` | Runs `steps` against the DOM of a native WebView. | iOS, Android |
| `app: { bundleId, steps }` | Activates another app, runs `steps` on its UI, then returns. | iOS, Android |

Keys: [Web](../generated/scenario-steps.md#web), [App](../generated/scenario-steps.md#app).

- `web.within` resolves natively to a single WebView and must name an `id`. Inner steps
  address the page's `data-testid` values as ids. After the block, steps address the native tree
  again. A run with no WebView source fails the step; the web backend has none.
- Preflight refuses `press` inside a `web:` block ([`capability_preflight.py`](../../../bajutsu/common/capability/capability_preflight.py)).
- Preflight also refuses `doubleTap`, `longPress` and `swipe` there, before any device work.
- Inside a `web:` block the bridge performs `tap`, `tapPoint` and `type`. Most other action steps
  fail with `UnsupportedAction`. That covers `doubleTap`, `longPress` and `swipe`. It covers
  `pinch` and `rotate`. It also covers `select`, `clear`, `delete`, `copy` and `paste`, plus
  `selectOption` and `chooseFiles`
  ([`web_context_driver.py`](../../../bajutsu/common/drivers/webview/web_context_driver.py)).
- `app.bundleId` names any installed app, and is the package name on Android. It accepts `${...}`
  tokens. Blocks nest. The runner leaves the app even when an inner step fails ([`_step_runner.py`](../../../bajutsu/common/orchestrator/loop/_step_runner.py)).
- `app` needs the `appContext` capability.

## Example

```yaml
- name: context steps
  steps:
    - setLocation: { lat: 35.681, lon: 139.767 }
    - openUrl: "showcase://log"
    - relaunch: { env: { SHOWCASE_UITEST: "1" } }
    - handleSystemAlert: { prompt: notifications, choice: grant, timeout: 10 }
    - web:
        within: { id: [webview.host, webview_host] }
        steps:
          - tap: { id: web.greet }
    - app:
        bundleId: com.apple.mobilesafari
        steps:
          - assert:
              - exists: { id: TabBarItemTitle }
    - background: {}
    - foreground: {}
```

## References

- [`bajutsu/common/scenario/models/actions/`](../../../bajutsu/common/scenario/models/actions/)
- [`bajutsu/common/scenario/models/steps/`](../../../bajutsu/common/scenario/models/steps/)
- [`bajutsu/common/orchestrator/actions/handlers/`](../../../bajutsu/common/orchestrator/actions/handlers/)
- [`bajutsu/common/backends.py`](../../../bajutsu/common/backends.py)
- [`bajutsu/common/capability/capability_preflight.py`](../../../bajutsu/common/capability/capability_preflight.py)
- [`bajutsu/common/scenario/system_alerts/`](../../../bajutsu/common/scenario/system_alerts/)
