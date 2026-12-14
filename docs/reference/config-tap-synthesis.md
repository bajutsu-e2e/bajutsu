# Tap synthesis config

The iOS key `driver.runner.tapSynthesis` picks how the XCUITest runner delivers a tap. The default, `public`, uses the public XCUITest API alone. The other three modes call private API to skip waits that XCUITest spends on every tap. An Xcode or iOS update can break them.

## Modes

Legend: ✅ supported, ❌ refused.

| Mode | How a tap is delivered | Simulator | Physical device | Needs |
|---|---|---|---|---|
| `public` | XCUITest's own tap. | ✅ | ✅ | Nothing. |
| `eventPath` | A raw touch handed to the test daemon. The runner answers at once and lets the next actuation wait for the daemon's confirmation. | ✅ | ✅ | An Xcode whose XCUIAutomation still has the private classes. |
| `hid` | Touch events sent from the runner into the Simulator's human interface device event system. | ✅ | ❌ refused when the config loads | A Simulator runtime with a touch-screen digitizer. |
| `inApp` | The app synthesizes the touch in its own process, asked over a loopback channel. | ✅ | ✅ | A Debug build of the app that links BajutsuKit and calls `BajutsuInAppTap.startIfRequested()` at launch. |

Bajutsu starts the `inApp` channel itself. Each runner draws a free loopback port and a token and adds both to every launch of the app. A Release build of BajutsuKit compiles the channel out ([`BajutsuInAppTap.swift`](../../BajutsuKit/Sources/BajutsuKit/BajutsuInAppTap.swift)).

```yaml
targets:
  showcase-swiftui:
    driver:
      runner:
        tapSynthesis: inApp
```

## What the private modes give up

Every mode other than `public` gives up three steps XCUITest takes before each tap:

- It waits for the app to go idle first. The next step's condition wait is what waits instead.
- It hands an interrupting system alert to the runner's alert answer. The runner answers an alert when a later step reads the screen.
- A step that taps an element by its handle aims at the same point and keeps the not-hittable refusal. A double tap, a long press, and a tap on an in-app browser element still use XCUITest.

Each mode also has limits of its own:

| Mode | Limit |
|---|---|
| `eventPath` | The touch is checked for a drop only after the daemon confirms it. |
| `hid` | The event system confirms nothing, so no tap is checked for a drop. |
| `inApp` | The touch reaches the app's own views alone. It misses a system alert or another process's view drawn over the app. A tap inside `enterApp` uses XCUITest. |

## When a mode is unavailable

A runner that cannot deliver taps the way the mode asks never comes up. The run stops with `xcuitest runner did not come up` and the runner's reason. One such reason is `the app did not answer the in-app tap channel`. A run never falls back to another mode.

The config load refuses `hid` when `runsOn.ios.kind` can pick a physical device. A scenario run refuses a device group whose members disagree on the mode. It also refuses a device group that uses `inApp`. A change of mode between scenarios replaces the warm runner. An `--attach` run launches nothing, so `inApp` cannot start under it.

## References

- [`bajutsu/common/config/schema/xcuitest_config.py`](../../bajutsu/common/config/schema/xcuitest_config.py)
- [`bajutsu/common/config/schema/target_config.py`](../../bajutsu/common/config/schema/target_config.py)
- [`bajutsu/common/platform_lifecycle/environments/xcuitest/_functions.py`](../../bajutsu/common/platform_lifecycle/environments/xcuitest/_functions.py)
- [`bajutsu/common/runner/pipeline.py`](../../bajutsu/common/runner/pipeline.py)
- [`BajutsuKit/Runner/Sources/TapSynthesizers.swift`](../../BajutsuKit/Runner/Sources/TapSynthesizers.swift)
- [`BajutsuKit/Runner/Sources/XcuitestElementProvider.swift`](../../BajutsuKit/Runner/Sources/XcuitestElementProvider.swift)
- [`BajutsuKit/Sources/BajutsuKit/BajutsuInAppTap.swift`](../../BajutsuKit/Sources/BajutsuKit/BajutsuInAppTap.swift)
