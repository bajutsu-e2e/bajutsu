# Posture config

The target key `posture` picks how `setPosture` poses a foldable Simulator's hinge ([`posture.py`](../../bajutsu/common/scenario/models/posture.py)). A step cannot choose the route. The route depends on the Mac and its Xcode, so the target records it once. The step is in [app and device steps](scenario/steps-app-device.md#device-state).

## `posture.strategy`

| Value | Behavior |
|---|---|
| `xcuitest-hinge` | The default. The runner sets `XCUIDevice.shared.hinge.angle` and reads it back. It needs a foldable Simulator on iOS 27.3. Xcode 27.3 or later must build the runner. |

Any other value fails when the config loads. The step never falls back to a route the config did not name.

## When the step fails

The step fails and quotes the runner's reason when the runner answers `unsupported`. It does so in three cases.

- The device has no hinge.
- The runtime predates iOS 27.3.
- An older toolchain built the runner.

A runner build that predates the `/posture` route fails with a rebuild hint (`make runner-build`).

Keys and defaults are in [Posture](generated/config.md#posture).

## References

- [`bajutsu/common/scenario/models/posture.py`](../../bajutsu/common/scenario/models/posture.py)
- [`bajutsu/common/platform_lifecycle/posture_strategy.py`](../../bajutsu/common/platform_lifecycle/posture_strategy.py)
- [`bajutsu/common/config/schema/target_config.py`](../../bajutsu/common/config/schema/target_config.py)
