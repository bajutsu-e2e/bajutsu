# Tap resolution config

The iOS key `driver.runner.stepExecution` picks where a single tap resolves its selector. The default, `host`, keeps that work in Bajutsu. One request reads the element tree, and a second taps the element by its handle. With `device`, the XCUITest runner resolves and taps in one `POST /scenario` request. The key is independent of [`tapSynthesis`](config-tap-synthesis.md), and every pairing works.

## Values

| Value | Requests per tap | What the run needs |
|---|---|---|
| `host` | `GET /elements`, then `POST /tap` with the element's handle. | Nothing. |
| `device` | `POST /scenario` with one tap step. | A runner built from this version of BajutsuKit. |

```yaml
targets:
  showcase-swiftui:
    driver:
      runner:
        tapSynthesis: hid
        stepExecution: device
```

## What a device tap keeps

A tap under `device` matches a tap under `host` in these ways:

- The runner reads the same tree that `GET /elements` returns. Its resolver ports the rules of Bajutsu's own resolver. Shared fixtures pin the two together.
- The runner taps the element as `POST /tap` taps a handle. The hit point and the tap synthesis route stay the same. The runner refuses an element off screen or covered the same way.
- A selector that matches no element fails with the same error and message. So does a selector that matches two or more, and an `index` out of range.
- Bajutsu resolves and taps a stale element again, up to the same attempt count. It sends a dropped touch again, up to the same count.
- A refused element with its center on screen gets the same redirect to its one reachable named child. Bajutsu reads the tree for that redirect.
- The actuation record names the element the runner resolved. Its time is the instant Bajutsu sent the request.
- The reply carries the drain of alerts the runner answered, as a `POST /tap` reply does. The step then skips the separate drain request in the same cases.

The rest of the step runs in Bajutsu as before. That covers the screenshots, the evidence tree, and the system alert guard. It also covers the interrupt handlers and every wait and check.

## Taps that keep the default route

Bajutsu picks the route from the step and its own state before it sends anything. It never sends a tap to the runner and then again by the other route. These taps take the `host` route under `device` too:

- a double tap and a long press;
- a selector with `labelMatches`, because the runner's regular expressions follow another syntax;
- a selector with `tag` or `css`;
- a selector with a field value the request schema refuses, such as an empty `id` list;
- a tap by a device group member, since Bajutsu checks on its own read that the app is in front;
- a tap inside an open `app:` block, since the runner reads the base app's tree alone.

## Errors

Before its first device tap in a scenario, Bajutsu reads the runner's `stepExecutor` revision. The value comes from `GET /health`. A runner that states none, or another revision, stops the step with an error. The error asks for a rebuild with `make runner-build`. The run never falls back to the `host` route.

A device tap is one write request. It has the 30-second window of `POST /tap` and no retry. The runner holds its operation queue while it resolves and taps. A request that arrives meanwhile waits behind it.

## Speed

A device tap saves one request and one transfer of the element tree. That is 10 to 25 ms on a Simulator. The evidence screenshots and the touch itself take most of a step's time. The difference per step stays small.

## References

- [`bajutsu/common/config/schema/xcuitest_config.py`](../../bajutsu/common/config/schema/xcuitest_config.py)
- [`bajutsu/common/config/schema/platform/ios.py`](../../bajutsu/common/config/schema/platform/ios.py)
- [`bajutsu/common/drivers/xcuitest/step_execution.py`](../../bajutsu/common/drivers/xcuitest/step_execution.py)
- [`bajutsu/common/drivers/xcuitest/xcuitest_driver.py`](../../bajutsu/common/drivers/xcuitest/xcuitest_driver.py)
- [`BajutsuKit/Sources/BajutsuRunner/StepExecutor.swift`](../../BajutsuKit/Sources/BajutsuRunner/StepExecutor.swift)
- [`BajutsuKit/Sources/BajutsuRunner/SelectorResolver.swift`](../../BajutsuKit/Sources/BajutsuRunner/SelectorResolver.swift)
- [`BajutsuKit/Sources/BajutsuRunner/APIHandler.swift`](../../BajutsuKit/Sources/BajutsuRunner/APIHandler.swift)
- [`BajutsuKit/Sources/BajutsuRunner/openapi.yaml`](../../BajutsuKit/Sources/BajutsuRunner/openapi.yaml)
