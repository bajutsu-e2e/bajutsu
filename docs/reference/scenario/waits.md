# Waits and sleep

The `wait` step blocks on a condition: an element, the network, or a settled screen. The `sleep` step is the one fixed pause, capped and justified. This page covers every wait form, its timeout, and what each does when the timeout passes.

Source: `bajutsu/common/orchestrator/waits/`, `bajutsu/common/scenario/models/assertions/wait.py`

The generator writes the field tables: [Wait](../generated/scenario-steps.md#wait) and [Sleep](../generated/scenario-steps.md#sleep). Rationale for condition waits is in [concepts](../../concepts.md).

## `wait`

```yaml
- wait: { for: { id: home.title }, timeout: 5 }
- wait: { until: renderSettled, timeout: 5 }
```

| Field | Type | Meaning |
|---|---|---|
| `for` | [element selector](selectors.md) | Wait until at least one element matches. |
| `until` | form below | Wait until the condition holds. |
| `timeout` | number, required | Seconds to wait. There is no default. |

Write one of `for` and `until`. A wait with both, or with neither, fails to load.

A wait returns at the first poll where its condition holds. A large `timeout` never slows a passing run.

## Forms

| Form | Holds when | On timeout |
|---|---|---|
| `for: <selector>` | One or more elements match the selector. | Step fails: `wait timeout: for <selector> (Ns)`. |
| `until: { gone: <selector> }` | No element matches. An empty screen counts. | Step fails: `wait timeout: gone <selector> (Ns)`. |
| `until: { request: <matcher> }` | The matcher has matched `count` observed exchanges (default 1). | Step fails: `wait timeout: request <label> (Ns)`. |
| `until: screenChanged` | The element tree differs from the one read when the wait began. | Step fails: `wait timeout: screenChanged (Ns)`. |
| `until: settled` | The screen has stopped changing. | The step passes and proceeds. |
| `until: renderSettled` | The rendered pixels changed, then stopped changing. | Step fails: `wait timeout: renderSettled (Ns)` plus the area still changing. |

`for` and `gone` accept a `css` selector on the web. `for` does not require a unique match, so `for: { idMatches: "row.*" }` is valid.

### `until: request`

The matcher is the `request` assertion matcher, and it needs the run's network collector to be on. `count` is a lower bound here. See [network](network.md) for the matcher fields and the collector.

### `until: settled`

`settled` is a best-effort stabilization, never a verdict. It ends when either of these holds:

- Two consecutive reads return the same tree and at least one element has an identifier. An empty or id-less tree is never settled.
- The app reported a screen transition during the wait, then none for 0.3 s.

Reaching `timeout` passes the step. The determinism audit lists `settled` and `screenChanged` as loose conditions.

### `until: renderSettled`

`renderSettled` compares captured pixels, not the element tree. It needs the `renderGrid` capability: iOS Simulator and Android. A scenario that uses it on another backend stops at preflight.

1. **Onset.** A change of `onsetArea`, a transition report, or `onsetTimeout` ends it.
2. **Quiet.** The changed area stays below `quietArea` for `quietWindow` seconds, over `minSamples` comparisons.

The thresholds come from the target's `renderSettle` key in the config. A step cannot override them.

| `renderSettle` key | Default | Meaning |
|---|---|---|
| `cellSize` | `4` | Edge of one comparison cell, in points on iOS and dp on Android. |
| `tolerance` | `4` | A cell changed when its luminance differs by more than this (0 to 254). |
| `onsetArea` | `0.0025` | Changed fraction of the screen that ends onset. |
| `quietArea` | `0.01` | Changed fraction the quiet phase must stay below. |
| `quietWindow` | `0.5` | Seconds without such a change that end the quiet phase. |
| `minSamples` | `3` | Comparisons the quiet phase needs. |
| `onsetTimeout` | `2.0` | Seconds onset may spend. At most `10`. |
| `regionOnsetArea` | `0.01` | The `scroll` step's onset threshold, as a fraction of the scrolled region. |
| `regionQuietArea` | `0.01` | The `scroll` step's quiet threshold, as a fraction of the scrolled region. |

`renderSettled` reads no element tree, so the alert guard and `interrupts` do not run during it.

## Timeout floor

The environment variable `BAJUTSU_MIN_WAIT_TIMEOUT` sets a floor in seconds. Each wait then uses the larger of its own `timeout` and the floor. It lets a slow environment give every wait more time without editing scenarios.

## Interaction with interrupts

[Interrupts](interrupts.md) clear a blocking screen during `for`, `screenChanged`, and `settled` waits.
A `for` or `screenChanged` wait stops when the tree stays collapsed past `frozenScreenTimeout`.
The stop message is `wait stopped: ...`.

## `sleep`

`sleep` pauses for a fixed time. Use it for a delay that no screen or network condition shows, such as a server throttle.

```yaml
- sleep: { seconds: 2, reason: "Server throttles the next request for 2 s" }
```

| Field | Type | Rule |
|---|---|---|
| `seconds` | number, required | Greater than 0 and at most `30`. Must be a number: `"2"` and `true` fail. |
| `reason` | string, required | Must not be blank. |

- A `seconds` above 30 fails to load and points at `wait`.
- The report shows the `reason`.
- The determinism audit lists each sleep as a `fixed-sleep` finding. More than 10 s of total sleep stops the scenario grading Stable.
- A cancelled run interrupts a sleep within 0.25 s.
