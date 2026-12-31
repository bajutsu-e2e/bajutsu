# Waits and sleep

The `wait` step blocks on a condition: an element, the network, or a settled screen. The `sleep` step is the one fixed pause, capped and justified. This page covers every wait form, its timeout, and what each does when the timeout passes.

The generator writes the field tables: [Wait](../generated/scenario-steps.md#wait) and [Sleep](../generated/scenario-steps.md#sleep). Rationale for condition waits is in [concepts](../../concepts.md).

## `wait`

```yaml
- wait: { for: { id: home.title }, timeout: 5 }
- wait: { until: renderSettled, timeout: 5 }
```

| Field | Type | Meaning |
|---|---|---|
| `for` | [element selector](selectors.md) | Wait until an element matches; with `index`, until the element at that position matches. |
| `until` | form below | Wait until the condition holds. |
| `timeout` | number, required, `n >= 0` | Seconds to wait. There is no default. `0` reads the screen once. A negative or non-finite value fails to load. |

Write one of `for` and `until`. A wait with both, or with neither, fails to load ([`wait.py`](../../../bajutsu/common/scenario/models/assertions/wait.py)).

A wait returns at the first poll where its condition holds ([`waits/_functions.py`](../../../bajutsu/common/orchestrator/waits/_functions.py)). A large `timeout` never slows a passing run.

## Forms

The messages come from [`waits/_functions.py`](../../../bajutsu/common/orchestrator/waits/_functions.py) and [`render_settle.py`](../../../bajutsu/common/orchestrator/waits/render_settle.py).

| Form | Holds when | On timeout |
|---|---|---|
| `for: <selector>` | One or more elements match the selector. With `index`, the element at that position exists, so `index: 3` needs at least four matches. | Step fails: `wait timeout: for <selector> (Ns)`, followed by `— index I is out of range for N candidates` when the selector has `index` and too few elements match. |
| `until: { gone: <selector> }` | No element matches. An empty screen counts. With `index`, the element at that position is absent, so `index: 1` holds while only one element matches. It never holds over [an iframe the driver cannot place](selectors.md#web-iframes), unless the selector uses `css`. | Step fails: `wait timeout: gone <selector> (Ns)`, followed by `: absence cannot be confirmed: …` when such an iframe is all that blocks it. |
| `until: { request: <matcher> }` | The matcher has matched `count` observed exchanges (default 1). | Step fails: `wait timeout: request <label> (Ns)`. |
| `until: screenChanged` | The element tree differs from the one read when the wait began. | Step fails: `wait timeout: screenChanged (Ns)`. |
| `until: settled` | The screen has stopped changing, or only repeats states it has shown. | The step passes and proceeds. |
| `until: renderSettled` | The rendered pixels changed, then stopped changing or only repeated states. | Step fails: `wait timeout: renderSettled (Ns)` plus the area still changing and the states seen. |

`for` and `gone` accept a `css` selector on the web. `for` does not require a unique match, so `for: { idMatches: "row.*" }` is valid ([`wait.py`](../../../bajutsu/common/scenario/models/assertions/wait.py)).

### `until: request`

The matcher is the `request` assertion matcher, and it needs the run's network collector to be on. `count` is a lower bound here.

The count covers every exchange observed since the scenario began, including earlier ones. A request that completed before the wait satisfies it at the first poll. To wait for a repeat of a request, raise `count`.

See [network](network.md) for the matcher fields and the collector ([`wait_request.py`](../../../bajutsu/common/scenario/models/assertions/wait_request.py)).

### `until: settled`

`settled` is a best-effort stabilization, never a verdict. It ends when any of these holds:

- Two consecutive reads return the same tree and at least one element has an identifier. An empty or id-less tree is never settled.
- The app reported a screen transition during the wait, then none for 0.3 s (`_TRANSITION_QUIESCENCE`).
- The screen repeats trees it has shown ([a repeating screen](#a-repeating-screen)).

Reaching `timeout` passes the step. The determinism audit lists `settled` and `screenChanged` as loose conditions ([`audit`](../../../bajutsu/analysis/audit/_functions.py)).

### `until: renderSettled`

`renderSettled` compares captured pixels, not the element tree. It needs the `renderGrid` capability ([`capability_preflight.py`](../../../bajutsu/common/capability/capability_preflight.py)): iOS Simulator and Android. A scenario that uses it on another backend stops at preflight.

1. **Onset.** A change of `onsetArea`, a transition report, or `onsetTimeout` ends it.
2. **Quiet.** The changed area stays below `quietArea` for `quietWindow` seconds, over `minSamples` comparisons.

The thresholds come from the target's `renderSettle` key in the config ([`RenderSettle`](../../../bajutsu/common/scenario/models/render_settle.py)). A step cannot override them.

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

`renderSettled` reads no element tree ([source](../../../bajutsu/common/orchestrator/waits/render_settle.py)).
So the alert guard and `interrupts` do not run during it.

A timeout reason also lists the states seen:

```text
wait timeout: renderSettled (5s): 41% of the screen still changing in (0,88)–(402,760); 9 states seen, last new state 0.8s ago, 1 of 2 recurrences
```

When the set outgrew `maxStates`, the reason adds `maxStates (16) overflowed 1x`.

### A repeating screen

A blinking banner or a stepped pulse never stops changing, yet the screen is at rest. `settled` and `renderSettled` both accept it. Each wait records the distinct states it observes. It returns when every item holds:

- The screen has shown at least two states.
- No new state has arrived for `window` seconds.
- The screen has moved back to an already seen state at least `minRecurrences` times since then.

A transition or a progress bar keeps producing new states, so neither passes this way. The values come from the target's [`cycleSettle`](../config-settle.md#cyclesettle) key ([`recurrence.py`](../../../bajutsu/common/orchestrator/waits/recurrence.py)).

Settled means at rest, not loaded. A spinner repeats its states, so both waits report it as settled. To reach the content behind a spinner, wait for that content with `for`. `settled` reads element trees. When its reads beat the blink, two unchanged reads end the wait first.

These skip it: the adb driver's own settle, the transition signal path, and `scroll`. The settle after a system alert skips it too.

## Timeout floor

The environment variable `BAJUTSU_MIN_WAIT_TIMEOUT` ([`diagnostics.py`](../../../bajutsu/common/diagnostics.py)) sets a floor in seconds. Each wait then uses the larger of its own `timeout` and the floor. It lets a slow environment give every wait more time without editing scenarios.

## Interaction with interrupts

[Interrupts](interrupts.md) clear a blocking screen during `for`, `screenChanged`, and `settled` waits.
A `for` or `screenChanged` wait stops when the tree stays collapsed past `frozenScreenTimeout`.
The stop message is `wait stopped: ...` ([`waits/_functions.py`](../../../bajutsu/common/orchestrator/waits/_functions.py)).

## `sleep`

`sleep` pauses for a fixed time. Use it for a delay that no screen or network condition shows, such as a server throttle.

```yaml
- sleep: { seconds: 2, reason: "Server throttles the next request for 2 s" }
```

| Field | Type | Rule |
|---|---|---|
| `seconds` | number, required | Greater than 0 and at most `30`. Must be a number: `"2"` and `true` fail. |
| `reason` | string, required | Must not be blank. |

- A `seconds` above 30 fails to load and points at `wait` ([`sleep.py`](../../../bajutsu/common/scenario/models/actions/sleep.py)).
- The report shows the `reason`.
- The determinism audit lists each sleep as a `fixed-sleep` finding. More than 10 s of total sleep stops the scenario grading Stable.
- A cancelled run interrupts a sleep within 0.25 s ([`loop/_functions.py`](../../../bajutsu/common/orchestrator/loop/_functions.py)).

## References

- [`bajutsu/common/orchestrator/waits/`](../../../bajutsu/common/orchestrator/waits/)
- [`bajutsu/common/scenario/models/assertions/wait.py`](../../../bajutsu/common/scenario/models/assertions/wait.py)
- [`render_settle.py`](../../../bajutsu/common/scenario/models/render_settle.py)
- [`cycle_settle.py`](../../../bajutsu/common/scenario/models/cycle_settle.py)
- [`sleep.py`](../../../bajutsu/common/scenario/models/actions/sleep.py)
- [`audit`](../../../bajutsu/analysis/audit/_functions.py)
