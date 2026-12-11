**English** · [日本語](BE-XXXX-iphone-duo-posture-step-ja.md)

# BE-XXXX — Pose the iPhone Duo simulator with a setPosture step

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-iphone-duo-posture-step.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-XXXX%22) |
| Topic | Platform support |
| Related | [BE-0212](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities.md), [BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md) |
<!-- /BE-METADATA -->

## Introduction

We add a `setPosture` step. It folds and unfolds the iPhone Duo simulator to a named pose or a
hinge angle. A scenario can then check an app's layout in each pose. No person has to click in
Device Hub.

The step is one backend-agnostic operation. A strategy chosen in config decides how the device gets
posed. Xcode 27.3 offers a native route, `XCUIDevice.shared.hinge`. Xcode 27.1 and 27.2 need a
fallback, so the step must not bind to one API.

The scope is the simulator alone. A physical Duo is a non-goal.

A two-display device also breaks the screenshot path. The proposal fixes that path to capture the
display that is lit.

## Motivation

The iPhone Duo reached developers in November 2026 with Xcode 27.1. Apple's guide asks developers to
test an app "when closed, open, or partially folded". It also asks them to rotate the device in each
pose ([Preparing your app for iPhone Duo](https://developer.apple.com/documentation/technologyoverviews/preparing-your-app-for-iphone-duo.md)).
A Bajutsu scenario cannot do that today, for three reasons.

- **No command poses the device.** `xcrun simctl` and `devicectl` have no fold, hinge, or posture
  command. The sole first-party control is the button row in Device Hub, a graphical window.
- **The test API arrived late.** Xcode 27.2 has no hinge API in XCUITest. A write-up of the 27.3 beta names an `XCUIHinge` class. The class sits behind `XCUIDevice.shared.hinge` and takes radians ([ideaxecution](https://www.ideaxecution.com/xcode-27-3-beta-aea-xcuihinge-ui-tests/)). The write-up
  is second-hand, and Apple's reference has not confirmed it yet.
- **Rotation fails too.** `XCUIDevice.shared.orientation` succeeds on a Duo and changes nothing.
- **The evidence path breaks.** `simctl io screenshot` fails on a Duo: "Cannot choose between 2 displays". The outer display is dark while the device is open. The inner display is dark
  in the closed pose ([shaman #710](https://github.com/jake-tucker/shaman/issues/710)).

Community tools already pose the simulator without the GUI on Xcode 27.2. The authors of
[duoctl](https://github.com/skarol/duoctl) report verification on 27.1 and 27.2. Appium reads its setter back within 0.1 degrees on 27.2 and 27.3 ([appium #22857](https://github.com/appium/appium/issues/22857)).

Both routes send the event that Device Hub sends. That event is a Human Interface Device (HID) report
on a private interface. The goal is reachable. The routes differ by Xcode version, and their
lifespan is unknown.

After delivery, a reader can check one outcome on an iPhone Duo simulator. A scenario runs
`setPosture: { pose: open }` and then expects an element from the unfolded layout. That scenario
passes on Xcode 27.2 and on Xcode 27.3. The run's evidence holds a screenshot of the lit display for
each pose. A scenario with the step fails in preflight on every backend that cannot pose a device.

## Detailed design

The work splits into seven units that do not overlap. Unit 1 comes first. Its measurements set the
defaults of units 4 and 5.

**Unit 1: measure the routes on a Mac.** Run each route on Xcode 27.2 and 27.3 on a fresh Duo simulator. Record the results in this item's *Progress* log.

- Whether the route needs a Device Hub window or accessibility permission.
- The read-back error at 30, 90, 128, and 150 degrees.
- The effect of an instant jump from closed to open.

The candidates are `XCUIDevice.shared.hinge` on 27.3 and a Runner-side HID send. The Appium driver models the send. The external commands duoctl and devicehubctl complete the list. This unit also checks the
`XCUIHinge` names and units against Apple's SDK headers. The write-up above is second-hand.

**Unit 2: the step and its capability.** Add `setPosture` to the scenario model beside
`setLocation`. The step takes one of two fields.

```yaml
- setPosture: { pose: open }          # closed | partiallyOpen | open
- setPosture: { angle: 128 }          # degrees, 0 to 180
```

The poses map to 0, 128, and 180 degrees, the values the simulator reports. The capability token
`deviceControl.posture` joins the per-operation tokens of
[BE-0212](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities.md).

Preflight ([BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md))
refuses the step before any device work on a backend without the token. An iPhone Duo simulator
target alone declares it. The `DeviceControl` protocol gains `set_posture(angle)` and
`get_posture()`. Then `make docs-reference` regenerates the reference.

**Unit 3: the `xcuitest-hinge` strategy.** A `PostureStrategy` poses the device and reads its angle. The `xcuitest-hinge` strategy calls `XCUIDevice.shared.hinge` from the Runner.
The Runner already calls `XCUIDevice.shared.location` the same way.

Two guards protect the strategy. On the Swift side, `#if canImport(XCUIAutomation, _version: 25511)`
gates the build. A reference project uses that condition for the same API. At run time, a probe
reports the strategy as unavailable instead of crashing. The scope is the simulator. A physical Duo is out of scope, and preflight refuses the step there.

**Unit 4: the `runner-hid` strategy.** It serves Xcode 27.1 and 27.2. The Runner sends the HID event that Device Hub sends (usage page `0xFF61`, usage `0x5B`). It reads the angle back through the
motion service. Apple can change this private interface in any Xcode update.

The strategy needs an explicit opt-in. It carries a version allow-list from unit 1. It warns with the
verified versions. A request that jumps between closed and open turns into a sweep of at least 0.4
seconds. On iOS 27.1, an instant jump can leave the simulator unable to switch screens. Someone must
recreate the simulator to recover.

**Unit 5: the `external-command` strategy.** The target config names a command template. A team can
use duoctl, devicehubctl, or an in-house tool. Bajutsu ships no private interface.

```yaml
targets:
  duo:
    posture:
      strategy: external-command
      command: "duoctl -d {udid} hinge {angle}"
      readback: "duoctl -d {udid} state"
```

A target without a strategy tries them in order. First `xcuitest-hinge`, then `runner-hid`, then `external-command`. Per-app differences stay in `targets.<name>`. The app-agnostic
directive requires that.

**Unit 6: a deterministic settle.** After posing, the step waits on a condition. The read-back angle
must fall within a tolerance of the request. The layout must stop changing. The tolerance is zero at
0 and 180 degrees, where every report shows exact values. Elsewhere it defaults to 10 degrees.
duoctl reports 128 to 138 for a request of 135 on iOS 27.2.

The wait has a timeout and no fixed pause. When the timeout passes, the step fails and names the last
read-back angle. The scenario then asserts on the app's own UI. Apple advises against inferring
layout from the angle alone.

**Unit 7: capture the lit display.** The simulator screenshot and video path picks a display by pose. Today `screenshot_cmd` in `bajutsu/common/backend_cli/simctl/_functions.py` passes no display.
The reports say display 1 is lit in the closed pose and display 3 in the open pose.

The XCUITest screenshot follows the same rule. `XCUIScreen.main.screenshot()` is dark while the
device is open. Code that reads pixels applies the image orientation. The inner display's bitmap
has a different rotation from its reported size. The runner also blocks
`simctl io screenConfig power` on a Duo. That command keeps SpringBoard crashing until reboot.

**Tests and docs.** The fake driver records `setPosture` calls. The gate then covers the model, preflight, and strategy selection. It covers the settle logic too, with no Simulator. On-device checks stay manual,
like the other simulator steps. The step lands in `docs/reference/scenario/steps-app-device.md`. The
strategies and the display rule land in `docs/internals/drivers.md`.

## Alternatives considered

- **Automate the Device Hub window with AppleScript.** It needs no private HID event. It does need
  accessibility permission, an unlocked screen, and a window on the current Space. A changed button
  label breaks it. We leave it out of the default order and allow it as an `external-command`.
- **Use `XCUIDevice.shared.orientation` or `devicectl`.** On a Duo, both succeed and change nothing. Rotation needs its own route. This item leaves rotation
  to a follow-up item and covers the hinge alone.
- **Wait for Xcode 27.3 and use the native API.** This end state is cleanest. The strategy order ends there. Appium's maintainers report an intermediate-angle error on the 27.3 beta. Teams
  on 27.2 have no other route, so waiting would leave them without the step.
- **Vendor duoctl into the repository.** It would remove the external dependency. It would also put a
  private interface inside Bajutsu's tool and driver code. A configurable command leaves that risk
  with the team that picks the command.
- **Emulate a fold by resizing an iPad window.** It exercises size classes. It misses the hinge
  angle, the reserved regions, and the two displays. It cannot stand in for the Duo.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] Unit 1: measure the routes on Xcode 27.2 and 27.3
- [ ] Unit 2: the step and its capability
- [ ] Unit 3: the `xcuitest-hinge` strategy
- [ ] Unit 4: the `runner-hid` strategy
- [ ] Unit 5: the `external-command` strategy
- [ ] Unit 6: the deterministic settle
- [ ] Unit 7: capture the lit display

## References

- [Preparing your app for iPhone Duo](https://developer.apple.com/documentation/technologyoverviews/preparing-your-app-for-iphone-duo.md), Apple: the two displays, reserved regions, and testing each pose.
- [Xcode 27.3 beta: XCUIHinge](https://www.ideaxecution.com/xcode-27-3-beta-aea-xcuihinge-ui-tests/): the native hinge API, second-hand.
- [Foundation-Models-Framework-Lab #235](https://github.com/rudrankriyam/Foundation-Models-Framework-Lab/pull/235): hinge UI tests, compiled but not run.
- [appium #22857](https://github.com/appium/appium/issues/22857): the Appium route, read-back results on 27.2 and 27.3, physical-device limits.
- [duoctl](https://github.com/skarol/duoctl) and [devicehubctl](https://github.com/ChrisThoma/devicehubctl): external commands that pose the simulator.
- [shaman #710](https://github.com/jake-tucker/shaman/issues/710): the display numbers and screenshot behavior on a Duo.
- [Maestro #3617](https://github.com/mobile-dev-inc/maestro/issues/3617): a comparable request with no implementation yet.
