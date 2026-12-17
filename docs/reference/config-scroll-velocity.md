# Scroll speed config

The iOS key `driver.runner.scrollVelocity` pins one speed for every `scroll` drag. When the key is unset, the XCUITest runner picks the speed from the length of the drag. A drag that is too fast for its length carries the content past the requested distance.

## Values

| Value | Drag speed |
|---|---|
| unset (default) | 200 points per second for a drag under 150 points, and 300 from 150 points up. |
| a positive number | That many points per second, for every drag. |

```yaml
targets:
  showcase-swiftui:
    driver:
      runner:
        scrollVelocity: 200
```

## Choosing a value

- Leave the key unset unless long scrolls travel past the requested distance on your device.
- Set it to `200` on such a device. Short and long drags then both stop where the drag ends.
- Do not set it above `300`. Faster drags can carry the content past the requested distance, even long ones.

## Behavior

- The length is the distance between the two ends of the drag, in points. The direction plays no part.
- The key changes `scroll` alone. A `swipe` keeps its own speed.
- A changed value starts a new runner, because the runner reads the key once at launch.
- The targets in one device group share a runner, so they must agree on the key.

## Errors

Config load refuses zero, a negative number, and anything that is not a finite number. A run stops before it starts when the targets in one device group disagree.

## References

- [`bajutsu/common/config/schema/platform/ios.py`](../../bajutsu/common/config/schema/platform/ios.py)
- [`bajutsu/common/runner/pipeline.py`](../../bajutsu/common/runner/pipeline.py)
- [`BajutsuKit/Sources/BajutsuRunner/ScrollVelocity.swift`](../../BajutsuKit/Sources/BajutsuRunner/ScrollVelocity.swift)
- [`tests/driver_conformance.py`](../../tests/driver_conformance.py)
