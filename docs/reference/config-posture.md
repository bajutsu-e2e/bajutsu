# Posture config

The target key `posture` picks how `setPosture` poses a foldable Simulator's hinge. An Android emulator has one route and reads none of it ([`posture.py`](../../bajutsu/common/scenario/models/posture.py)). A step cannot choose the route. The route depends on the Mac and its Xcode, so the target records it once. The step is in [app and device steps](scenario/steps-app-device.md#device-state).

## `posture.strategy`

| Value | Behavior |
|---|---|
| `xcuitest-hinge` | The default. The runner sets `XCUIDevice.shared.hinge.angle` and reads it back. It needs a foldable Simulator on iOS 27.3, and Xcode 27.3 or later to build the runner. |
| `runner-hid` | The runner sends the vendor Human Interface Device (HID) event that Device Hub sends, from inside the Simulator. It reads the angle back through CoreMotion. It serves the runtimes the native route cannot pose, and it rests on a private interface. |
| `external-command` | Bajutsu runs the `command` and `readback` the target names. A team can use its own tool. Bajutsu ships no private interface for this route. |

Any other value fails when the config loads. The step never falls back to a route the config did not name.

A `setPosture` step notes the strategy that posed the device, except for the default `xcuitest-hinge`. A report that shows a layout in a pose also shows which route the config chose.

The step waits for two conditions. The hinge must read back within tolerance of the request. Two consecutive element reads must also match. The wait is a condition, with no fixed pause.

Screenshots and the video follow the display that is lit after the step ([foldable displays](../internals/drivers.md#xcuitest-ios-simulator-and-device)).

Assert on the app's own UI after the step, not on the angle. `posture.settleTimeoutS` bounds the wait at 10 seconds by default. Raise it for a route whose read-back is slow.

### `runner-hid`

The strategy is opt-in, because Apple can change the HID event in any Xcode update. The iOS 27.2 runtime is the one measured. Any other runtime still runs, with one logged warning that names the measured version.

On iOS 27.2 the route needs no Device Hub window and no accessibility permission. A request for 0 or 180 degrees reads back with no error, in about 0.3 seconds. Any other angle settles within about 4 degrees of the request. The settle accepts 10 degrees.

A jump across more than 90 degrees goes out as a sweep of at least 0.4 seconds. Reports say an instant jump between closed and open can leave the iOS 27.1 runtime on one screen. Recreating the simulator recovers it.

### `external-command`

```yaml
targets:
  duo:
    posture:
      strategy: external-command
      command: "posture-tool -d {udid} hinge {angle}"
      readback: "posture-tool -d {udid} state"
      readbackPattern: '"hingeAngle":\s*(-?\d+(?:\.\d+)?)'
```

| Key | Meaning |
|---|---|
| `command` | The command line that poses the device. Required. |
| `readback` | The command line that prints the angle. Required. |
| `readbackPattern` | A regular expression with one group that captures the angle in degrees. Without it, the output must be the angle alone. |

Bajutsu splits each line into words first. It then puts the device identifier into `{udid}` and the angle in degrees into `{angle}`. A value never reaches a shell, and it cannot add a word to the command.

Each command has a 30-second bound. A read-back that runs longer fails the step.

A JSON state needs `readbackPattern`. A bare first-number read would take a digit of the device identifier for the angle.

The command is a kind under the worker's command policy ([`command_policy.py`](../../bajutsu/common/capability/command_policy.py)). It runs when the worker's mode for the config's source is `allow`. A container has no Mac to pose a Simulator on. Under `sandbox`, `named`, and `deny` the step fails and names the source and the mode.

The refusal lands when the step reaches the command, not before device work. Each command that ran appears in `commandExecutions` of `manifest.json`. The fields are `posture.command` and `posture.readback`. The read-back runs on every poll but appears once.

## When the step fails

The runner answers `unsupported` when the device has no hinge. The step then fails and quotes the runner's reason. Each strategy adds its own cases:

- `xcuitest-hinge`: the runtime predates iOS 27.3, or an older toolchain built the runner.
- `runner-hid`: the runtime lacks a symbol the private interface needs.
- `external-command`: a command exits non-zero, is missing, or runs past its bound. The read-back may also print no angle. The message gives the exit code and the last output line.

A runner build that predates the `/posture` or `/posture/hid` route fails with a rebuild hint. The hint names `make runner-build`.

Keys and defaults are in [Posture](generated/config.md#posture).

## References

- [`bajutsu/common/scenario/models/posture.py`](../../bajutsu/common/scenario/models/posture.py)
- [`bajutsu/common/platform_lifecycle/posture_strategy.py`](../../bajutsu/common/platform_lifecycle/posture_strategy.py)
- [`bajutsu/common/config/schema/target_config.py`](../../bajutsu/common/config/schema/target_config.py)
