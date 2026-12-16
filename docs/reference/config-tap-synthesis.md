# Tap synthesis config

The iOS key `driver.runner.tapSynthesis` picks how the XCUITest runner delivers a tap. The default, `public`, uses the public XCUITest API alone. The other two modes call private API to deliver the touch faster than XCUITest's own synthesis. An Xcode or iOS update can break them, and the runner then refuses to start in that mode.

## Modes

Legend: ✅ supported, ❌ refused.

| Mode | How a tap is delivered | Simulator | Physical device | Needs |
|---|---|---|---|---|
| `public` | XCUITest's own tap. | ✅ | ✅ | Nothing. |
| `hid` | Touch events sent from the runner into the Simulator's human interface device event system. | ✅ | ❌ refused when the config loads | A Simulator runtime with a touch-screen digitizer. |
| `inApp` | The app synthesizes the touch in its own process, asked over a loopback channel. | ✅ | ✅ | A Debug build of the app that links BajutsuKit and calls `BajutsuInAppTap.startIfRequested()` at launch. |

Bajutsu starts the `inApp` channel itself. Each runner draws a free loopback port and a token. Every launch of the app gets both, a relaunch and a crawl reset included. A Release build of BajutsuKit compiles the channel out ([`BajutsuInAppTap.swift`](../../BajutsuKit/Sources/BajutsuKit/BajutsuInAppTap.swift)).

```yaml
targets:
  showcase-swiftui:
    driver:
      runner:
        tapSynthesis: inApp
```

## What every mode keeps

A tap in `hid` or `inApp` keeps these parts of a `public` tap:

- The runner waits for the app to go idle before the touch, with XCUITest's own wait.
- XCUITest's own interruption check runs before the touch. A system alert over the target goes to the scenario's alert answer, as under `public`.
- A tap on an element handle aims at XCUITest's own hit point for the element. The runner refuses an element off screen or covered as not hittable.
- A double tap, a long press, and a coordinate tap with a count or a hold take the mode's route too.
- Bajutsu checks each touch the route sends for a drop. A touch the route never sent is not reported as delivered.

## Routing between routes

The runner picks the route for each tap before it sends anything. It never sends a tap a second time on another route. These taps go through XCUITest's own tap in every mode:

- a tap on a system alert's button, an in-app browser's element, or an element of another app;
- a tap after the interruption check has answered an alert or left one unanswered;
- a tap on an element whose hit point the runner cannot read;
- a tap on an element whose hit point falls outside its frame, as in an app turned to landscape;
- a tap on the scrim behind a TipKit tip. The tip guard reads the screen at once after that tap. XCUITest's tap waits for the app to go idle after the touch.

`inApp` delivers a touch to a view that the app draws itself, while the app is active. The app declines any other tap without delivering it. The runner then sends that tap through XCUITest. The app declines these taps:

- a tap while a system alert keeps the app inactive;
- a tap on the keyboard, on a text menu, or on a view that another process draws;
- a tap while the app is not running in the foreground.

`hid` sends every touch through the Simulator's own touch path. A touch reaches whatever is in front at its point, the keyboard and system alerts included.

## What the private modes give up

- **Private API.** An Xcode or iOS update can remove a method that a mode calls. The runner then refuses that mode at startup.
- **Executor reads.** In these modes, the executor on the device reads a leaner tree for waits and checks. That tree leaves out the elements of an in-app browser. A tap under [`stepExecution: device`](config-step-execution.md) reads the full tree.
- **`hid` drop check.** The check counts a drop that the system logs while the runner sends the touch. The event system sends no answer back.
- **`hid` answer.** A `hid` tap returns once the runner has sent the touch. The app can take the touch later. A read right after the tap can then see the screen from before it.
- **`inApp` hand-over.** A tap counts as delivered once the app puts its last lift in UIKit's queue. That holds whatever the app answers next, and Bajutsu never sends the tap again. The app can exit before it answers, as under `public`.
- **`inApp` answer.** The app answers after UIKit takes the lift off its queue. The app waits up to two seconds for that. Its check can miss a lift that UIKit did take. Such a tap pays the whole wait. A read right after the tap can then see the screen from before it. The runner's log names each such tap. After two such waits in a row, the app stops waiting until its next launch. Later taps then answer at once, with the same limit on the next read.
- **`inApp` port.** The app listens on a loopback port that bajutsu draws for each runner. On a physical device, a port that another process holds stops the run at startup.

## When a mode is unavailable

A runner that cannot deliver taps in the requested mode never comes up. The run stops at once with the runner's own reason and no retry. One such reason is `tapSynthesis inApp is unavailable: the app did not answer the in-app tap channel`. A run never falls back to another mode.

- The config load refuses `hid` when `runsOn.ios.kind` can pick a physical device.
- A scenario run refuses a device group whose members disagree on the mode.
- A change of mode between scenarios replaces the warm runner.
- An `--attach` run that finds the app running launches nothing. The app then has no channel, so `inApp` refuses to start.
- An `--attach` run that launches the app gives it the channel.

## References

- [`bajutsu/common/config/schema/xcuitest_config.py`](../../bajutsu/common/config/schema/xcuitest_config.py)
- [`bajutsu/common/config/schema/target_config.py`](../../bajutsu/common/config/schema/target_config.py)
- [`bajutsu/common/platform_lifecycle/environments/xcuitest/_functions.py`](../../bajutsu/common/platform_lifecycle/environments/xcuitest/_functions.py)
- [`bajutsu/common/platform_lifecycle/environments/xcuitest/xcuitest_environment.py`](../../bajutsu/common/platform_lifecycle/environments/xcuitest/xcuitest_environment.py)
- [`bajutsu/common/runner/pipeline.py`](../../bajutsu/common/runner/pipeline.py)
- [`BajutsuKit/Runner/Sources/TapSynthesizerFactory.swift`](../../BajutsuKit/Runner/Sources/TapSynthesizerFactory.swift)
- [`BajutsuKit/Runner/Sources/XcuitestElementProvider.swift`](../../BajutsuKit/Runner/Sources/XcuitestElementProvider.swift)
- [`BajutsuKit/Runner/Sources/InAppTapClient.swift`](../../BajutsuKit/Runner/Sources/InAppTapClient.swift)
- [`BajutsuKit/Sources/BajutsuKit/BajutsuInAppTap.swift`](../../BajutsuKit/Sources/BajutsuKit/BajutsuInAppTap.swift)
