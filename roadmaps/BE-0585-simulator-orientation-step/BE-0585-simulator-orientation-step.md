**English** · [日本語](BE-0585-simulator-orientation-step-ja.md)

# BE-0585 — Rotate simulators and emulators with a setOrientation step

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0585](BE-0585-simulator-orientation-step.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0585%22) |
| Implementing PR | [#2960](https://github.com/bajutsu-e2e/bajutsu/pull/2960), [#2961](https://github.com/bajutsu-e2e/bajutsu/pull/2961) |
| Topic | Platform support |
| Related | [BE-0582](../BE-0582-iphone-duo-posture-step/BE-0582-iphone-duo-posture-step.md), [BE-0567](../BE-0567-maestro-flow-run/BE-0567-maestro-flow-run.md) |
<!-- /BE-METADATA -->

## Introduction

We add a `setOrientation` step. It rotates an iOS Simulator or an Android emulator. A scenario can
then assert on an app's landscape layout in any of four orientations.

```yaml
- setOrientation: landscapeLeft   # portrait | portraitUpsideDown | landscapeLeft | landscapeRight
- wait: { for: { id: sidebar }, timeout: 5 }
- setOrientation: portrait
```

The step succeeds after the app's screen follows the device. It fails when the screen does not.
Every scenario starts in `portrait`.

We leave out the following:

- **Web.** A browser has no device to rotate. Preflight refuses the step there.
- **Physical devices.** Both `ios-device` and `android-device` refuse the step in preflight.
- **Asserting that a screen stays locked.** The step fails on a locked screen.
  It cannot express that expectation.
- **Upright video.** A recording keeps the orientation the platform's recorder gives it.

## Motivation

A scenario cannot rotate a device today, so no run checks a landscape layout. A person has to rotate
the simulator by hand and look. [BE-0582](../BE-0582-iphone-duo-posture-step/BE-0582-iphone-duo-posture-step.md) added posing for a foldable simulator and left
rotation to a follow-up item. The Maestro runner of [BE-0567](../BE-0567-maestro-flow-run/BE-0567-maestro-flow-run.md) also reports a flow that uses
`setOrientation` as unsupported.

After delivery, a reader can check one outcome. A scenario sets `landscapeLeft`. It waits for an
element that the landscape layout alone shows. It passes on both platforms. The same scenario on a
portrait-locked app fails at the `setOrientation` step.

## Detailed design

The work splits into eight units that do not overlap. Unit 1 comes first, because it fixes the
signals the later units rely on.

### Step semantics

The value names the device's orientation, with the meaning `XCUIDevice` gives it. `landscapeLeft`
puts the home indicator on the right. Android counts rotation numbers from the device's natural
orientation. A phone's is portrait, and a tablet's is often landscape. The Android code reads
the natural size and derives the number from it.

### Unit 1: measure on a Mac

Use an iPhone, an iPad, and an iPhone Duo simulator. Use a phone and a tablet emulator too. Record the results in *Progress*.

- Whether `XCUIDevice.shared.orientation` rotates the app on each supported iOS runtime.
  [BE-0582](../BE-0582-iphone-duo-posture-step/BE-0582-iphone-duo-posture-step.md) measured that it succeeds and changes nothing on an iPhone Duo on iOS 27.2, and
  that it works on iOS 27.3.
- Which signal on iOS tells the four orientations apart. The window's aspect separates portrait
  from landscape, but not a half turn.
- The Android rotation number for each of the four values.
- The orientation of screenshots and recordings after a rotation.

Done when the log states each result.

### Unit 2: step, capability, preflight

Add the `setOrientation` scalar step beside `setPosture` in the scenario model. Add the capability
token `deviceControl.orientation` and its row in the preflight table. The `ios-simulator` and
`android-emulator` routes advertise it. Five routes do not. They are `ios-device` and `ios-live`,
`ios-managed-simulator`, `android-device`, and `web`. A managed simulator gains a
device-control capability after a manual run measures it there.

The token stays out of `DEVICE_CONTROL_ALL`, so three routes subtract it by name. `ios-device` and
`ios-managed-simulator` derive from the XCUITest set. The two Android routes share one set today, so
`android-device` needs the third subtraction. The `DeviceControl` protocol gains `set_orientation`
and `get_orientation`.

Done when unit tests show two results. An unknown value fails at load.
Each excluded route refuses the step before any device work.

### Unit 3: iOS

The Runner gains an `/orientation` route pair in `openapi.yaml`. `POST` sets the orientation.
`GET` reads it. The XCUITest driver and environment pass the calls through. An older runner answers
`unknown endpoint`. The driver reports that as a rebuild hint, as for `/posture`.

The Runner caches the app frame on first read.
See `BajutsuKit/Runner/Sources/XcuitestElementProvider.swift`. A rotation swaps width and height, so
the route drops that cache. Without the drop, hit testing and scrolling use the old screen size.
`XcuitestDriver.viewport()` also caches the `/screen` reply for a whole run. The step drops that
cache too. Without that drop, scrolling and on-screen checks keep the portrait size.

Done when a rotated simulator reports a landscape screen size.
A tap must also land on a control near the right edge.

### Unit 4: Android

Turn off auto-rotation with `settings put system accelerometer_rotation 0`, then set
`user_rotation`. Read the applied rotation back from the window manager.

The adb driver caches `wm size` as its viewport and treats it as fixed for a run. `wm size` reports
the natural size, so the viewport must swap width and height in a rotated state.

Done when unit tests pin the commands and the viewport after a rotation.
They also pin the number mapping for both natural orientations.

### Unit 5: settle and reset

After the set, the step waits on a condition with a timeout and no fixed pause:

1. The device reads back the requested orientation.
2. The app's screen matches it, using the signal from unit 1.
3. Two consecutive element reads match.

On timeout the step fails and names what it last read.

Unit 1 may find no iOS signal for a half turn. In that case, iOS checks items 1 and 3 alone for
`portraitUpsideDown`. The same applies to a switch between the two landscape values.
The step's documentation says so.

The runner sets `portrait` before each scenario launches its app. It does so on every route with
the capability. An iOS runner build without the `/orientation` route skips the reset. Failing there
would stop every iOS scenario, including those that never rotate. A `setOrientation` step still
fails with the rebuild hint. This reset checks the device and ignores the app. An app that supports
landscape alone still launches. The reset also leaves auto-rotation off on the emulator.

Unit tests use a recording `DeviceControl` double. Done when they cover success and each timeout
cause. They also cover the reset after a scenario that ended in landscape.
They cover the skipped reset on an older runner too.

### Unit 6: codegen

The XCUITest output assigns `XCUIDevice.shared.orientation`. The UI Automator output calls
`uiAutomation.setRotation` with the matching freeze constant. Done when the codegen tests pin all
four values for both outputs.

### Unit 7: Maestro

The translator maps `PORTRAIT`, `UPSIDE_DOWN`, `LANDSCAPE_LEFT`, and `LANDSCAPE_RIGHT` to the four
values. Unit 1's measurement confirms that the two landscape names point the same way. Done when the
translator tests pass and the flow no longer reports `setOrientation` as unsupported.

### Unit 8: demo apps and documentation

The showcase iOS apps allow portrait alone, so add the landscape orientations to them. Add
`demos/showcase/scenarios/orientation.yaml`.
Document the step in `docs/reference/scenario/steps-app-device.md`.
Put the platform details in `docs/internals/drivers.md`. Then run `make docs-reference`.

Done when `make check` passes. The new scenario must also pass on an iOS Simulator and an Android
emulator.

## Alternatives considered

| Alternative | Why we did not choose it |
|---|---|
| Two values, `portrait` and `landscape` | A check of which side the sensor housing is on needs both landscape values, and Maestro flows name four. |
| Succeed once the device reports the orientation | A portrait screen would pass as a landscape check without anyone noticing. |
| An option that allows a locked screen | No current scenario needs it. We can add it without breaking the scalar form. |
| Restore at the end of a rotating scenario | A stopped process skips it. The next run starts in landscape. |
| The emulator console's `rotate` command | It turns from the current state. The result depends on history. |
| Web support by swapping the viewport | It changes the size alone. `setViewport` covers that. No device rotation happens. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1: measure on a Mac
- [x] Unit 2: step, capability, preflight
- [x] Unit 3: iOS
- [x] Unit 4: Android
- [x] Unit 5: settle and reset
- [x] Unit 6: codegen
- [x] Unit 7: Maestro
- [x] Unit 8: demo apps and documentation

Log:

- [#2960](https://github.com/bajutsu-e2e/bajutsu/pull/2960) landed the iOS side. It covers units 3 and 7 and the iOS part of units 1, 2, 5, 6, and 8.
  `android-emulator` does not advertise the capability yet, so preflight refuses the step there.
  UI Automator output, the Android reset, and the Android measurement and run remain.
- Unit 1 on iOS, measured with Xcode 27.2:
  - `XCUIDevice.shared.orientation` rotates the app on an iPhone 17, an iPad Pro 11-inch, and an
    iPhone Duo (closed and open) on iOS 27.3. On an iPhone Duo on iOS 27.2 the device reads back the
    value and the app does not move, so the step fails.
  - Portrait and landscape differ by the window's shape. The inner display of an iPhone Duo is wider
    than tall in portrait, so a foldable is judged by the change of shape instead.
  - A half turn gives no screen signal. An iPhone leaves its UI as it was, and an iPad turns to
    portrait.
  - `app.screenshot()` of a landscape app keeps one corner on a black canvas, so the runner captures
    a landscape app from the screen. A recording keeps the portrait frame.
- The runner sets `portrait` before a cold launch, since it launches the app itself. The host sets
  it before a warm resume.
- [#2961](https://github.com/bajutsu-e2e/bajutsu/pull/2961) landed the Android side. It completes units 1, 2, 4, 5, 6, and 8.
  `android-emulator` advertises the capability, and `android-device` drops it. The UI Automator
  output freezes the matching rotation. Before each scenario launches its app, the environment pins
  the portrait rotation and waits for the window manager to hold it. The Compose showcase app shows
  `layout.landscape`, and the Compose E2E lane runs `orientation.yaml`.
- Unit 1 on Android, measured on a Pixel 9 and a Medium Tablet emulator (API 35):
  - `wm size` keeps the natural size at every rotation. `dumpsys window displays` reports the
    natural size as `init=`, the app area as `app=`, the applied rotation as `mCurrentRotation`, and
    the requested one as `mUserRotation`.
  - On the phone, the three-button navigation bar sits on the right at rotation 1, so
    `landscapeLeft` is 1, `portraitUpsideDown` 2, and `landscapeRight` 3. The tablet is landscape
    natural (2560x1600), and its window manager assigns portrait 270, upside down 90, landscape 0,
    and seascape 180, which the code's mapping matches.
  - The app turned to all four rotations, the half turn included. The launcher, which locks to
    portrait, kept the applied rotation at 0 while `mUserRotation` changed, so the step judges the
    applied rotation and the reset judges the requested one.
  - `screencap` captures the rotated display upright (2424x1080). `screenrecord` keeps the
    portrait frame it started with and letterboxes the turned content.
  - `orientation.yaml` passed on both emulators. A rotation took 1.4 to 2.2 seconds on the
    resident channel and about 6.7 seconds on the `uiautomator dump` path.

## References

- [BE-0582](../BE-0582-iphone-duo-posture-step/BE-0582-iphone-duo-posture-step.md): posing a foldable simulator, and the rotation measurements on iPhone Duo.
- [BE-0567](../BE-0567-maestro-flow-run/BE-0567-maestro-flow-run.md): running Maestro flows.
