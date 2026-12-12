**English** · [日本語](BE-0582-iphone-duo-posture-step-ja.md)

# BE-0582 — Pose the iPhone Duo simulator with a setPosture step

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0582](BE-0582-iphone-duo-posture-step.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0582%22) |
| Implementing PR | [#2944](https://github.com/bajutsu-e2e/bajutsu/pull/2944) (unit 1, partial), [#2945](https://github.com/bajutsu-e2e/bajutsu/pull/2945) (units 2 and 3), [#2948](https://github.com/bajutsu-e2e/bajutsu/pull/2948) (unit 6), [#2949](https://github.com/bajutsu-e2e/bajutsu/pull/2949) (units 4 and 5), [#2954](https://github.com/bajutsu-e2e/bajutsu/pull/2954) (unit 7) |
| Topic | Platform support |
| Related | [BE-0212](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities.md), [BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md), [BE-0492](../BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy.md) |
<!-- /BE-METADATA -->

## Introduction

We add a `setPosture` step. It folds and unfolds the iPhone Duo simulator to a named pose or a
hinge angle. A scenario can then check an app's layout in each pose. No person has to click in
Device Hub.

The step is one backend-agnostic operation. A strategy chosen in config decides how the device gets
posed. Xcode 27.3 may offer a native route, `XCUIDevice.shared.hinge`. Xcode 27.1 and 27.2
need a fallback, so the step must not bind to one API.

The scope is the simulator alone. A physical Duo is a non-goal.

A two-display device also breaks the screenshot path. The proposal fixes that path to capture the
display that is lit.

## Motivation

The iPhone Duo reached developers in November 2026 with Xcode 27.1. Apple's guide asks developers to
test an app "when closed, open, or partially folded". It also asks them to rotate the device in each
pose ([Preparing your app for iPhone Duo](https://developer.apple.com/documentation/technologyoverviews/preparing-your-app-for-iphone-duo.md)).
A Bajutsu scenario cannot do that today, for four reasons.

- **No command poses the device.** `xcrun simctl` and `devicectl` have no fold, hinge, or posture
  command. The sole first-party control is the button row in the Device Hub window.
- **The test API arrived late.** Xcode 27.2 has no hinge API in XCUITest. A write-up of the 27.3 beta names an `XCUIHinge` class. The class sits behind `XCUIDevice.shared.hinge` and takes radians ([ideaxecution](https://www.ideaxecution.com/xcode-27-3-beta-aea-xcuihinge-ui-tests/)). The write-up
  is second-hand, and Apple's reference has not confirmed it yet.
- **Rotation fails too on 27.2.** `XCUIDevice.shared.orientation` succeeds on a Duo and changes nothing
  there. It does rotate the app on 27.3 (see the *Progress* log).
- **The evidence path breaks.** `simctl io screenshot` fails on a Duo: "Cannot choose between 2 displays". The outer display is dark while the device is open. The inner display is dark
  in the closed pose ([shaman #710](https://github.com/jake-tucker/shaman/issues/710)).

Community tools already pose the simulator without the GUI on Xcode 27.2. The authors of
[duoctl](https://github.com/skarol/duoctl) report verification on 27.1 and 27.2. Appium's HID setter reads back within 0.1 degrees on 27.2 and 27.3 ([appium #22857](https://github.com/appium/appium/issues/22857)).

Both routes send the event that Device Hub sends. That event is a Human Interface Device (HID) report
on a private interface. The goal is reachable. The routes differ by Xcode version, and their
lifespan is unknown.

After delivery, a reader can check one outcome on an iPhone Duo simulator. A scenario runs
`setPosture: { pose: open }` and then expects an element from the unfolded layout. That scenario
passes on each Xcode version whose route unit 1 confirms. The run's evidence holds a screenshot of
the lit display for each pose. A scenario with the step fails in preflight on every backend that
cannot pose a device.

## Detailed design

The work splits into seven units that do not overlap. Unit 1 comes first. Its measurements set the
native route's behavior. Units 4 and 5 measure their own routes, and unit 6 sets the tolerance.

**Unit 1: measure the routes on a Mac.** Run each route on Xcode 27.2 and 27.3 on a fresh Duo
simulator. Record the results in this item's *Progress* log.

- Whether the route needs a Device Hub window or accessibility permission.
- The read-back error at 30, 90, 128, and 150 degrees.
- The effect of an instant jump from closed to open.
- Whether `app.screenshot()` is dark in the open pose, and which display numbers are lit.

The candidates are `XCUIDevice.shared.hinge` on 27.3 and a Runner-side HID send. The Appium driver
models the send. The external commands duoctl and devicehubctl complete the list.

Every figure here comes from third-party reports. Unit 1 re-checks each one. It reads the `XCUIHinge` names and units from Apple's SDK headers. It confirms the 128-degree pose, the HID usage values, and the sweep limit. It also confirms that rotation does nothing on the iOS 27.2 runtime and that `screenConfig power` breaks SpringBoard.

**Unit 2: step, config, capability.** Add `setPosture` beside `setLocation` in the scenario model. The step takes one of two fields.

```yaml
- setPosture: { pose: open }          # closed | partiallyOpen | open
- setPosture: { angle: 128 }          # degrees, 0 to 180
```

The poses map to 0, 128, and 180 degrees, the values reports give for the simulator. The same unit
adds the config model `targets.<name>.posture` with its `strategy` field. It also adds the strategy
selection. A target without a `strategy` uses `xcuitest-hinge`. It fails with an error when that strategy is unavailable. The other strategies run when the config names them, and not otherwise.

The capability token `deviceControl.posture` joins the per-operation tokens of
[BE-0212](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities.md).
The token joins the static `xcuitest` set and stays out of `DEVICE_CONTROL_ALL`. Then `capabilities_for_route("ios-simulator")` advertises it. A posture scenario then reaches an iOS worker. The `ios-live` narrowing drops it, because that route advertises the live driver's own allow-list. The `ios-device` narrowing subtracts the token by name. It removes `DEVICE_CONTROL_ALL`, and this token is not in that set. Preflight ([BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md)) refuses a run on a route without the token. It does so before any device work. A simulator that is not a Duo fails at run time. The strategy probe reports it unavailable. The `DeviceControl` protocol gains `set_posture(angle)` and `get_posture()`.
Then `make docs-reference` regenerates the reference.

**Unit 3: the `xcuitest-hinge` strategy.** A `PostureStrategy` poses the device and reads its angle.
It sits behind `DeviceControl.set_posture` in the `device_control()` factory. The strategy follows
the layers that `setLocation` crosses on iOS.

- Two routes in the Runner's `openapi.yaml`: one sets the angle, one reads it back.
- A Runner handler for `XCUIDevice.shared.hinge`, next to the location handler.
- A method on `XcuitestDriver` and a callable on the XCUITest environment.
- The `unsupported` answer below a toolchain floor, and the stale-runner error that
  `xcuitest_route_missing_error.py` already raises for a missing route.

Two guards protect the Swift side. `#if canImport(XCUIAutomation, _version: 25511)` gates the build.
A reference project uses that condition. It compiled its hinge tests and never ran them. At run time, a
probe reports the strategy as unavailable instead of crashing.

**Unit 4: the `runner-hid` strategy.** It serves Xcode 27.1 and 27.2. It adds its own route pair, the
same way unit 3 does. The Runner sends the HID event that Device Hub sends (usage page `0xFF61`,
usage `0x5B`). It reads the angle back through the motion service. Apple can change this private
interface in any Xcode update. This unit measures the route first, on Xcode 27.1 and 27.2: the
read-back error, the effect of an instant jump, and whether it needs a Device Hub window. That measurement sets this unit's own version allow-list. The run's evidence records the strategy that posed the device. Unit 2
ships one strategy, so the record lands here, with the second.

The strategy needs an explicit opt-in. It carries a version allow-list from its own measurement. Outside the
list, it warns. The warning names the verified versions. A request that jumps between closed and
open becomes a sweep. The sweep lasts 0.4 seconds or more, and it adds no fixed pause. Reports say
an instant jump on iOS 27.1 can strand the simulator on one screen. Recreating the simulator
recovers it.

**Unit 5: the `external-command` strategy.** The target config names a command template. A team can
use duoctl, devicehubctl, or an in-house tool. Bajutsu ships no private interface. This unit measures the read-back error of each command on the
iOS 27.2 runtime, and unit 6 fixes its tolerance from that measurement.

```yaml
targets:
  duo:
    posture:
      strategy: external-command
      command: "duoctl -d {udid} hinge {angle}"
      readback: "duoctl -d {udid} state"
```

Bajutsu runs these commands from config. That puts them under the worker command policy of
[BE-0492](../BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy.md).
The posture command becomes a new command kind under that policy. The runner renders `{udid}` and `{angle}` into an argument vector, never into a shell string. A config source that the policy
blocks cannot run the strategy. Per-app differences stay in `targets.<name>`, as the app-agnostic
directive requires.

**Unit 6: a deterministic settle.** After posing, the step waits on a condition. The read-back angle
must fall within a tolerance of the request. The element hierarchy from `query()` must also match across two reads. The render grid
[BE-0547](../BE-0547-rendered-screen-settle-signal/BE-0547-rendered-screen-settle-signal.md) was set aside because it reads `XCUIScreen.main`, which reports said is dark in the open pose. Unit 1 measured the opposite on iOS 27.3, and unit 6 still chose the element-tree match: it needs no backend capability, while the grid needs a backend that captures one.

The tolerance is zero at 0 and 180 degrees. Every report shows exact values there. Elsewhere it starts at 10 degrees, and unit 6 fixes the final value from the measurements of units 1, 4, and 5. Reports show duoctl returning 128 to 138 for a request of 135 on iOS 27.2. The wait has a timeout and no fixed pause. When the timeout passes, the step
fails and names the last read-back angle. The scenario then asserts on the app's own UI. Apple
advises against inferring layout from the angle alone.

**Unit 7: capture the lit display.** The evidence path changes in each place that captures the
screen.

- `app.screenshot()` and its `XCUIScreen.main` fallback in the Runner, plus the render grid.
- `screenshot_cmd` and `record_video_cmd` in `bajutsu/common/backend_cli/simctl/_functions.py`.
- The separate `record_video_cmd` in `bajutsu/common/evidence/intervals/_functions.py`.

Interval video evidence spawns that last one. None of the three passes a display today.

Each place enumerates the displays and reads which one is lit. A pose-to-index map would hard-code an index. The rule forbids that map. Unit 1 records the enumeration output. It sits next to the indices that reports give today: display 1 when closed, display 3 when open. The indices cross-check the lit-display probe. Code that reads pixels applies the image orientation. The inner display's bitmap has a different rotation from its reported size. Bajutsu never issues
`simctl io screenConfig power` on a Duo, and the docs warn readers off it.

**Tests and docs.** A recording `DeviceControl` test double captures `setPosture` calls. The other device-control tests do the same. The gate then covers the model, preflight, and strategy selection. It
covers the settle logic too, with no Simulator. On-device checks stay manual, like the other
simulator steps. The step lands in `docs/reference/scenario/steps-app-device.md`. The strategies and
the display rule land in `docs/internals/drivers.md`.

## Alternatives considered

- **Automate the Device Hub window with AppleScript.** It needs no private HID event. It does need
  accessibility permission, an unlocked screen, and a window on the current Space. A changed button
  label breaks it. We leave it out of the default order and allow it as an `external-command`.
- **Use `XCUIDevice.shared.orientation` or `devicectl`.** On iOS 27.2, both succeed and change nothing. Rotation needs its own route there. This item leaves rotation
  to a follow-up item and covers the hinge alone.
- **Wait for Xcode 27.3 and use the native API.** This end state is cleanest. The default strategy already points there. Appium reports an intermediate-angle error from the native
  `XCUIHinge` setter on the 27.3 beta. Its HID setter reads back within 0.1 degrees. Teams on 27.2
  have no other route, so waiting would leave them without the step.
- **Vendor duoctl into the repository.** It would remove the external dependency. It would also put a
  private interface inside Bajutsu's tool and driver code. A configurable command leaves that risk
  with the team that picks the command.
- **Emulate a fold by resizing an iPad window.** It exercises size classes. It misses the hinge
  angle, the reserved regions, and the two displays. It cannot stand in for the Duo.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1: measure the routes on Xcode 27.2 and 27.3
  - The native route is measured. The `runner-hid` route on 27.1 and 27.2 and the external commands
    are not, and they move to units 4 and 5, which build those routes and measure them with the
    real implementation.
- [x] Unit 2: step, config, capability
- [x] Unit 3: the `xcuitest-hinge` strategy
- [x] Unit 4: the `runner-hid` strategy
  - Measured on the iOS 27.2 runtime only: the iOS 27.1 runtime and Xcode 27.1 are not installed on
    the measuring host, so the allow-list holds iOS 27.2 alone.
- [x] Unit 5: the `external-command` strategy
  - ~~Measure the read-back error of the external commands.~~ Not run, and Bajutsu does not
    depend on any particular tool. The strategy runs whatever command the config names, so its
    behavior is the contract the tests pin: argument splitting, the policy gate, and the read-back
    parse. The read-back error of a command that sends the same HID event is the one unit 4
    measured, so the tolerance rests on that measurement and on the report quoted in unit 6.
- [x] Unit 6: the deterministic settle
- [x] Unit 7: capture the lit display
  - `simctl io enumerate` reports both displays as powered on, so each capture probes for the one
    that is not black instead of reading the lit one from the enumeration.

Log:

- [#2944](https://github.com/bajutsu-e2e/bajutsu/pull/2944) (2026-12-11) — Unit 1, partial: the native route on Xcode 27.3, and its limits on iOS 27.2. A
  throwaway XCUITest harness ran on fresh iPhone Duo simulators with Xcode 27.3 against the iOS
  27.3 and iOS 27.2 runtimes. Findings, each checked against what the design assumed:
  - **The `XCUIHinge` API matches the report.** The Xcode 27.3 SDK header declares
    `XCUIDevice.hinge` as `nil` on a device without a hinge, and `XCUIHinge.angle` in radians.
    XCUIAutomation's bundle version is 25517 on 27.3 and 25435 on 27.2, so the
    `canImport(XCUIAutomation, _version: 25511)` guard admits 27.3 and refuses 27.2.
  - **The native route needs the iOS 27.3 runtime, not only Xcode 27.3.** On the iOS 27.2 runtime
    `hinge` is not `nil`, yet both a set and a get record an XCTest failure, "Setting hinge angle
    is unsupported on this device". Reading the angle cannot serve as the availability probe, so
    unit 3's probe must gate on the runtime version.
  - **Read-back is exact on iOS 27.3.** Requests of 0, 30, 90, 128, 135, 150, and 180 degrees each
    read back with an error of 0.00 degrees within about 0.4 seconds. The route ran with no
    Simulator or Device Hub window open and with no accessibility permission.
  - **An instant jump strands nothing on iOS 27.3.** Jumps between 0 and 180 degrees, both ways,
    left the simulator responsive.
  - **The angle alone does not decide the lit display.** Opening in 10-degree steps keeps the
    outer display lit up to 160 degrees and switches at 170. Closing in 10-degree steps keeps the
    inner display lit down to 20 degrees and switches at 10. A direct jump from 0 to 128, 135, or
    150 degrees lights the inner display, and a step from 90 to 128 does not. A `pose` therefore
    needs a defined approach path, and unit 4's slow sweep may leave the outer display lit. This
    supports the design's rule that a scenario asserts on the app's UI, not on the angle.
  - **`app.screenshot()` and `XCUIScreen.main` capture the lit display in every pose.** The open
    pose returned the inner display, not a dark image: 951×669 points, a 2006×2852 portrait bitmap,
    and `imageOrientation` `.right`. Unit 7's Runner part may need only the orientation fix. Unit 6 set [BE-0547](../BE-0547-rendered-screen-settle-signal/BE-0547-rendered-screen-settle-signal.md)'s render grid aside
    because `XCUIScreen.main` "is dark in the open pose". That premise does not hold on 27.3, so
    unit 6 reconsiders the grid as its settle signal.
    Requesting the inactive display through XCUITest fails the test, "Cannot screenshot inactive
    display".
  - **`simctl io screenshot` fails as reported, and the display numbers match.** It fails with
    "Cannot choose between 2 displays". `--display=1` is the outer display (1398×2034) and
    `--display=3` the inner (2007×2853). `simctl io enumerate` reports both as powered on in every
    pose, so it cannot identify the lit one. An unlit display captures as all black, with a mean
    brightness of 0, so unit 7 needs a different lit-display probe than enumeration.
  - **Rotation works on iOS 27.3.** `XCUIDevice.shared.orientation = .landscapeLeft` changed the app's
    layout from 951×669 to 669×951 points in the open pose, so the claim that rotation does nothing
    does not hold on 27.3. The window frame and the screenshot size followed the rotation, but
    `app.frame` reported 669×951 in portrait and in landscape alike, so its axes do not follow the
    layout. Unit 7 must not size a capture from `app.frame`.

  - **Rotation does nothing on iOS 27.2, as reported, in the closed pose.** Setting
    `XCUIDevice.shared.orientation` to landscape left, landscape right, and upside down succeeded and
    updated the reported orientation. The layout stayed 466×678 points, and so did the window frame,
    the screenshot, and `app.frame`. The open pose cannot be reached on that runtime, because the
    hinge setter is unsupported there, so rotation in the open pose on 27.2 is unmeasured.

  Not measured, and moved to units 4 and 5 when unit 1 closed: the `runner-hid` route on 27.1 and 27.2, and the external
  commands. Neither the Xcode 27.2 nor the 27.3 host frameworks (DeviceHub, DeviceKit,
  SimulatorKit) carry a readable hinge symbol, and the iOS 27.2 runtime image is sealed against
  reading. Prototyping the HID send means reverse-engineering a private interface. duoctl and
  devicehubctl are third-party binaries that this measurement did not install. `screenConfig
  power` was not tried, so that it could not break a shared simulator.

- [#2945](https://github.com/bajutsu-e2e/bajutsu/pull/2945) (2026-12-11) — Units 2 and 3: the `setPosture` step, the `targets.<name>.posture.strategy` config, the
  `deviceControl.posture` capability, and the `xcuitest-hinge` strategy behind `DeviceControl`.
  - The Runner gained `/posture` routes (`POST` sets, `GET` reads). The setter's XCTest failure is
    collected, so an iOS 27.2 runtime answers `unsupported` with its reason. This rests on the unit 1
    measurement of that failure message, and no run on the 27.2 runtime re-checked it here.
  - On an iPhone Duo on iOS 27.3, the built Runner served both verbs. A request of 90 degrees read back
    90 once it landed, and 200 answered 400. **The angle in a `POST` reply is read straight after the
    assignment, so it lags.** A request of 128 read back 0, then swept through the intermediate
    angles. Unit 6's read-back wait is what makes a scenario safe to assert on after the step.
  - The protocol number is unchanged: `/posture` is additive, and an older runner answers
    `unknown endpoint` to it alone, which the driver reports as a rebuild hint.
  - The evidence record of the posing strategy moved to unit 4's design. With one strategy there is
    nothing to tell apart, so it lands with the second.

- [#2945](https://github.com/bajutsu-e2e/bajutsu/pull/2945) (2026-12-11) — Unit 1 closed. Its unmeasured routes moved to the units that build them: the
  `runner-hid` route to unit 4, and the external commands to unit 5. Measuring them needs a private HID
  interface or third-party binaries, and the real implementation measures them better.

- [#2948](https://github.com/bajutsu-e2e/bajutsu/pull/2948) (2026-12-12) — Unit 6: `setPosture` now waits on a condition before it returns. The read-back angle must
  fall within tolerance of the request, and two consecutive element reads must match. On timeout the
  step fails and names the last read-back angle. The wait has no fixed pause.
  - The tolerance is float noise at 0 and 180 degrees and 10 degrees elsewhere. Units 4 and 5 have not
    measured their routes yet, so the 10 degrees stays the starting value, and those units adjust it
    from their measurements.
  - The render grid of [BE-0547](../BE-0547-rendered-screen-settle-signal/BE-0547-rendered-screen-settle-signal.md) is not the settle signal. The element-tree match meets the design's
    condition on every backend, while the grid needs a backend that captures one.

- [#2949](https://github.com/bajutsu-e2e/bajutsu/pull/2949) (2026-12-12) — Units 4 and 5: the `runner-hid` and `external-command` strategies, and the strategy
  name in each step's evidence.
  - **A runner process can send the HID event.** On a fresh iPhone Duo on the iOS 27.2 runtime with
    Xcode 27.2, a harness and then the built runner sent the vendor event (usage page `0xFF61`, usage
    `0x5B`) through the private HID and IOKit frameworks. The route needed no Device Hub window and no
    accessibility permission.
  - **The ends read back exactly, the middle settles a few degrees off.** 0 and 180 degrees read back
    with an error of 0.0 degrees in about 0.3 seconds. A request settles at a steady error that
    depends on the approach: 28.5 for 30, 86.9 for 90, 126.0 for 128, 131.7 for 135, and 148.9 for 150
    in the harness; 124.6 for 128, 146.0 for 150, and 93.1 for 90 through the runner. The largest
    error is 4.0 degrees, inside unit 6's 10-degree tolerance, which stays.
  - **The reply of `POST /posture/hid` lags, like the native route's.** It reads straight after the
    event, so a request of 128 degrees first reads back about 60. Unit 6's settle absorbs this.
  - **An instant jump strands nothing on iOS 27.2.** Two round trips between 0 and 180 degrees left
    the device answering. The sweep stays for a jump across more than 90 degrees, because reports have
    iOS 27.1 stranded by an instant jump, and 27.1 is not measured here.
  - **`external-command` runs the config's commands under [BE-0492](../BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy.md).** `posture` is a new command kind.
    It runs only under `allow`, since a container has no Mac to pose a Simulator on, and the other
    modes fail the step instead of skipping it. The refusal lands when the step reaches the command,
    not in preflight, because the command is only known once the config is loaded.
  - **Two keys beyond the design.** `readbackPattern` captures the angle from a read-back that is not
    a bare number. A tool's state can be JSON that carries the device identifier, where reading the
    first number would take a digit of the identifier for the angle, so the default accepts a bare
    number only. `settleTimeoutS` bounds
    unit 6's wait per target, for a route whose read-back is slow.
  - A route the config chose is a note on the step (`setPosture posed through the runner-hid
    strategy`), so the evidence of a run read back later names it. The default route adds no note,
    since it is what a run does anyway.

- [#2954](https://github.com/bajutsu-e2e/bajutsu/pull/2954) (2026-12-12) — Unit 7: captures and the video follow the lit display. Measured on an iPhone Duo
  on the iOS 27.3 runtime with Xcode 27.3.
  - **The lit display is read from pixels.** An unlit display captures with every colour byte at
    zero, and nothing in the enumeration output separates it from the lit one.
  - **The Runner's screenshot was saved on its side in the open pose**, because
    `pngRepresentation` drops the image orientation. It now redraws a rotated capture upright.
  - **A device records one display at a time**, so `setPosture` stops the recording and starts it
    on the newly lit display. A Swift script joins the segments into one clip that keeps each at
    its own instant. It holds each segment's last frame to the stated duration, because an
    `AVAssetExportSession` dropped a recording's still tail. A closed, open, 90-degree, closed run
    produced one clip that showed all four poses.
  - **The video keeps each panel's native orientation**, so the inner display appears on its side,
    as any rotated `simctl` recording does.
  - **The stall diagnostics capture every display** instead of choosing one, so a device already
    suspected of stalling takes no extra probes.

## References

- [Preparing your app for iPhone Duo](https://developer.apple.com/documentation/technologyoverviews/preparing-your-app-for-iphone-duo.md), Apple: the two displays, reserved regions, and testing each pose.
- [Xcode 27.3 beta: XCUIHinge](https://www.ideaxecution.com/xcode-27-3-beta-aea-xcuihinge-ui-tests/): the native hinge API, second-hand.
- [Foundation-Models-Framework-Lab #235](https://github.com/rudrankriyam/Foundation-Models-Framework-Lab/pull/235): hinge UI tests, compiled but not run.
- [appium #22857](https://github.com/appium/appium/issues/22857): the Appium route, read-back results on 27.2 and 27.3, physical-device limits.
- [duoctl](https://github.com/skarol/duoctl) and [devicehubctl](https://github.com/ChrisThoma/devicehubctl): external commands that pose the simulator.
- [shaman #710](https://github.com/jake-tucker/shaman/issues/710): the display numbers and screenshot behavior on a Duo.
- [Maestro #3617](https://github.com/mobile-dev-inc/maestro/issues/3617): a comparable request with no implementation yet.
