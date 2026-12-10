**English** · [日本語](BE-0550-adb-target-scoped-settle-ja.md)

# BE-0550 — End the adb pre-actuation settle once the target and what overlaps it are at rest

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0550](BE-0550-adb-target-scoped-settle.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0550") |
| Implementing PR | [#2707](https://github.com/bajutsu-e2e/bajutsu/pull/2707) (units 1–3), [#2777](https://github.com/bajutsu-e2e/bajutsu/pull/2777) (unit 4 fixture and measurement), [#2809](https://github.com/bajutsu-e2e/bajutsu/pull/2809) (closes the item) |
| Topic | Driver & backend architecture |
| Related | [BE-0332](../BE-0332-read-lag-barrier/BE-0332-read-lag-barrier.md), [BE-0339](../BE-0339-adb-device-side-actuation/BE-0339-adb-device-side-actuation.md), [BE-0351](../BE-0351-adb-settle-proven-key/BE-0351-adb-settle-proven-key.md), [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md), [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) |
<!-- /BE-METADATA -->

## Introduction

Before each gesture aimed at a selector, the Android [driver](../../docs/reference/glossary.md) waits for the screen to settle. The wait runs on the Python side,
the computer that runs Bajutsu, in `AdbDriver._settle()`. It reads the accessibility tree until two
reads in a row agree on every node's identifier and frame.

A single moving node can hold that wait for its whole budget. Suppose a node elsewhere on screen
keeps changing its frame. Each gesture then waits eight seconds, even when its target never moved.

The device side of the same gesture already narrowed this check. Its `/act` handler compares the
target's own bounds across re-reads. A node moving elsewhere no longer holds it. A follow-up
recorded in [BE-0332](../BE-0332-read-lag-barrier/BE-0332-read-lag-barrier.md) made that change.

This item gives the Python-side settle a second, narrower exit. Two reads in a row may end the wait
when all three of these hold:

- The selector resolves to one element with one frame.
- The tree keeps the same nodes in the same order.
- Every node that overlaps the target keeps its frame.

The change shortens the wait and keeps every pass/fail rule. An ambiguous selector never takes the
narrower exit. It still raises `AmbiguousSelector`, as it does today.

## Motivation

Today the Python-side settle cannot tell motion that matters from motion that does not. It compares
the sorted `(identifier, frame)` pairs of every node. The projection is `_stable_key` in
[`coordinate_tree.py`](../../bajutsu/common/drivers/coordinate_tree.py). Labels and values stay out
of it, so a ticking clock label does not hold the wait. A changing frame anywhere does. Typical
sources:

- an auto-advancing carousel
- a progress bar that grows
- a list elsewhere on screen that keeps easing after a fling

On such a screen every tap pays the full budget. The loop in `AdbDriver._settle()` lives in
[`adb_driver.py`](../../bajutsu/common/drivers/adb/adb_driver.py). It stops when two limits have
both passed:

- `_SETTLE_DEADLINE_S`, which is eight seconds
- `_MIN_DEVICE_WAITS`, which is four completed reads

The driver then logs `settle: the tree was still changing`. It resolves the target from the latest
read anyway. The scenario passes, yet each gesture on that screen spends eight seconds deciding
nothing.

The device side met the same kind of screen and fixed it on its own side. A status bar clock or a spinner once forced each `/act` through its full re-read budget. Since the
[BE-0332](../BE-0332-read-lag-barrier/BE-0332-read-lag-barrier.md) follow-up, `/act` releases once the target's own bounds stop moving. The Python-side settle
runs right before `/act`, and it kept the whole-screen comparison.

The whole-screen comparison guards more than a coordinate. A narrower rule must keep those guards.
The Python side decides three questions from the settled tree:

| Decision | What it reads |
|---|---|
| Which element the selector names, and whether the match is ambiguous | The matching nodes and their order |
| Whether another node covers the target | The nodes that overlap the target, in document order |
| Where to inject, on the coordinate fallback path | The target's frame and the screen size |

The first two rows read no frame outside the selector's matches and the target's neighborhood. The
three exit conditions above cover both of them. The third row reads more.
`screen_size_from_elements` takes the screen size as the largest extent over every node's frame.
An off-target node crossing the viewport edge moves that extent. That row explains why the
coordinate fallback path keeps the whole-screen comparison.

A later reader can check the result through the settle's read count. Take a unit test whose fake
tree moves one off-target node on every read. Today `_settle()` runs to its deadline in that test.
After this change it returns after two reads, with no warning. On a device, the measurement listed under *Progress* should show the same drop.

## Detailed design

### Where the narrower exit applies

`_settle()` gains an optional selector argument. Two call sites pass one:

- `_device_act()`'s call to `_resolve_target()`, which resolves a gesture that `/act` will serve
- `_scroll_into_view()`, which forwards the selector to its post-scroll settle when its caller
  `_resolve_target()` received one

The narrower exit covers `tap`, `doubleTap`, and `longPress` when `/act` serves them.
`pinch` and `rotate` keep the whole-screen comparison.
They place both contacts from the Python-side frame, even with the resident server.

The narrower exit also needs four preconditions:

| Precondition | Why |
|---|---|
| The device-side actuation channel serves this gesture | `/act` re-reads the target's bounds on the device before it injects |
| The device reported both reads as settled | A read the device could not settle proves nothing |
| `_await_catchup()` has closed | The read-lag barrier keeps a tree older than the last gesture out of the test |
| The clock channel is configured and has not yet answered None | The next barrier then closes on a device mark rather than on a changed key |

The fourth precondition protects the read-lag barrier that the gesture arms. `_device_act()` sets
that barrier's baseline to `_last_stable_key`, the key of the settled tree. Without a device mark,
the barrier closes once the key has changed and then held for a dwell. Suppose the baseline came
from a read mid-animation. The animation alone could then change the key before the gesture
published. For that reason the narrower exit requires a configured clock probe, `_fetch_clock`,
in the driver.

A configured probe can still answer None. An older resident server without the clock endpoint
does so on every gesture. The driver captures the mark before it sends the request, in
`_device_act()` itself. Suppose that mark is None after a scoped exit. The driver then runs today's
whole-screen settle before the send. It takes the baseline key from the tree that settle returns.
On a screen with off-target motion, that settle ends at its deadline rather than on agreement. It
spends the full budget and logs `settle: the tree was still changing` as a warning. The key it
returns comes from a read mid-animation. The markless barrier then has today's protection and no
more. The fourth precondition's protection does not extend to this one gesture. The
driver latches the None answer for the channel. Later gestures on it take no scoped exit. An older
server pays that cost once and then behaves as it does today.

The call site decides the first precondition, not the channel's state.
`_device_act()` passes the selector to its own `_resolve_target()` call.
The `_scroll_into_view()` that call reaches passes it on.
The picker path passes none, and neither does `_resolve_frame_and_screen()`.
Every coordinate fallback after `_device_act()` returns False passes none either.
A scoped exit clears `_settled_key`, so such a fallback polls the whole screen afresh.

The coordinate fallback path keeps the whole-screen comparison. On that path the Python-side frame
becomes the place the touch lands. [BE-0351](../BE-0351-adb-settle-proven-key/BE-0351-adb-settle-proven-key.md)
recorded a torn frame that agreed with itself across two reads. The frame corrected itself later.
The stronger proof stays where a torn frame would steer the touch. With the resident server
running, `/act` is the normal path. The fallback runs when that channel is missing.

`settled_query()` and `is_tappable()` keep the whole-screen comparison too. Neither one feeds a
gesture that `/act` re-resolves on the device.

### The scoped agreement test

Let A and B be two reads in a row inside the wait. They agree for the selector when every row
holds:

| Check | Passes when |
|---|---|
| Unique target | The selector matches one element in A and one in B, under the rule `resolve_unique` uses |
| Same target | The two matches share their identifier and their frame |
| Same structure | The node identifiers in document order form the same sequence in A and B |
| Still neighborhood | The nodes whose frames intersect the target's frame have equal `(identifier, frame)` multisets |

A node without an identifier counts as an empty string in the structure check.

The structure check catches a node that appears, disappears, or changes place in document order.
The neighborhood check catches an overlay or a sibling that slides across the target. A node that moves into the target's area shows up in one neighborhood alone. The two multisets then differ.
Each ancestor's frame contains the target's frame, so every ancestor falls inside the neighborhood. A moving container holds the wait, as it does today.

The wait ends on whichever test passes first, the whole-screen test or this one. Both tests use the
same two reads. On a still screen the settle costs what it costs today, and the narrower test never
adds a read.

### What stays the same

The narrower exit changes when the wait may stop. It changes no rule a verdict depends on.

| Aspect | Behavior |
|---|---|
| Ambiguity | A pair of reads with two or more matches fails the unique-target check, and the wait goes on |
| Ambiguity, at the end | The final `resolve_unique` raises `AmbiguousSelector` as before |
| Not found | A pair with no match fails the same check, and the scroll toward the target runs as before |
| The proven key | A scoped exit clears `_settled_key`, as the timeout exit does |
| The budget | The deadline, the read floor, and the timeout warning keep their values |

The scroll toward a missing target comes from
[BE-0210](../BE-0210-android-actuation-fidelity/BE-0210-android-actuation-fidelity.md).
[BE-0351](../BE-0351-adb-settle-proven-key/BE-0351-adb-settle-proven-key.md) reserves `_settled_key` for a whole-screen proof of rest. The narrower test gives no such
proof. A later settle cannot skip its poll on the strength of a scoped exit. An older proven key
left in place would let one later read skip the poll through a chance match.

### Determinism

A reader may worry that the narrower exit taps a unique match before a duplicate appears. The worry
concerns a duplicate absent from both reads. The structure check catches one that reaches B.
Against such a late duplicate, today's whole-screen settle protects no better.

On a still screen the whole-screen settle stops after the same two reads. The whole-screen settle
waits longer when an unrelated frame keeps moving, and at no other time. A duplicate that appears
during that extra wait gets caught by chance. The chance comes from unrelated motion, not from a
rule. The narrower test removes that chance. The outcome no longer depends on whether something
unrelated is animating.

Every decision stays a deterministic comparison of two trees. No fixed pause enters the wait. No
Large Language Model (LLM) enters any path.

### Tests

The unit tests drive `_settle()` with a fake resident channel and a fake clock:

| Case | Expected |
|---|---|
| One off-target node moves on every read | Returns after two reads, with no warning |
| The target moves | No scoped exit, as today |
| A node overlapping the target moves | No scoped exit |
| A node appears between two reads | No scoped exit |
| The selector matches two elements | The wait goes on, and the gesture raises `AmbiguousSelector` |
| A scoped exit follows a key proven earlier | `_settled_key` is `None` afterwards |
| No device-side actuation channel | The whole-screen behavior holds |
| The device reports a read as unsettled | No scoped exit |
| No clock probe configured | No scoped exit |
| The clock probe answers None after a scoped exit | A whole-screen settle runs before the send, and the barrier takes its baseline from that settle |
| A later gesture follows a None answer | No scoped exit |
| A `pinch` or `rotate` on a screen with off-target motion | No scoped exit |
| `_device_act()` falls back to coordinates after its settle | The fallback's settle uses the whole-screen comparison |
| A resolution through coordinates or `set_picker_value` scrolls toward its target | The post-scroll settle uses the whole-screen comparison |

## Alternatives considered

- **Look ahead to the next step's selector.** A post-action wait would then end on that selector.
  Rejected. No such wait exists at the loop level. The step loop runs no settle after an action. The
  settle after a gesture runs inside the next gesture. That gesture already holds its own selector.
  A `wait for` step returns on its first match. A plain `assert` reads once. Neither has a settle to
  shorten, so a look-ahead would add state and save nothing.
- **Scope an authored `wait until: settled` to the next target.** Rejected. The author asked for a
  still screen. A narrower wait would change what the step checks without saying so. An author who
  needs the target alone writes `wait for` on it.
- **End the tree-diff `settled` wait on two agreeing reads instead of three.** Rejected. [BE-0351](../BE-0351-adb-settle-proven-key/BE-0351-adb-settle-proven-key.md)
  recorded a frame that stayed wrong across two reads in a row. A shorter proof would accept it.
- **Read the tree before the quiet window closes.** This applies to `wait until: settled` on
  iOS. There the signal of [[BE-0310](../BE-0310-ios-accessibility-screen-change-readiness/BE-0310-ios-accessibility-screen-change-readiness.md)][be-0310] sets a
  quiet window. The window follows a screen transition. The adb backend has no such signal.
  The idea has no Android counterpart. Rejected. The read would describe a moment inside the
  window. The iOS executor
  ([BE-0409](../BE-0409-step-latency-ios-device-executor/BE-0409-step-latency-ios-device-executor.md))
  moves that wait onto the device. A read there costs tens of milliseconds.
- **Skip the device's second read when no event fired.** [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) tried and reverted it. Unit 17
  there records the measurement. The second read also keeps the read mark moving.
- **Drop the Python-side settle on the `/act` path.** Rejected. The Python side still decides
  ambiguity, identity, and occlusion from its own tree.
- **Compare the target's frame alone.** Rejected, because an overlay could slide over a still
  target. A duplicate could also appear while the target held still.
- **Wait for the Android executor in
  [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md).**
  Not a substitute. [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) changes how a settle decides the screen is still. It does not change
  which nodes the settle must watch. The scoped agreement test carries over to that executor.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Pass the selector into `_settle()` from `_device_act()`'s resolution path alone.
- [x] Add the scoped agreement test, clearing `_settled_key` on a scoped exit.
- [x] Add the unit tests listed under *Tests*.
- [x] Measure a tap step's settle on a screen with off-target motion, and record the figures here.

Log:

- 2026-12-02 — [#2707](https://github.com/bajutsu-e2e/bajutsu/pull/2707) landed units 1–3.
  Those units are the scoped agreement test in `AdbDriver._settle()` and its unit tests.
  The selector now comes from `_device_act()`'s resolution path alone.
  The on-device measurement (unit 4) was still open, so the item stayed `In progress`.
- 2026-12-06 — [#2777](https://github.com/bajutsu-e2e/bajutsu/pull/2777) added the measurement
  fixture and took the reading. The result came out negative.
  The fixture is the `SHOWCASE_MOTION` launch env of the Android Compose showcase.
  It shows a button plus a ticker that never stops moving.
  The scenario is `tap_with_motion_android.yaml`.
  `scripts/step_bench.py` alternated two variants on one emulator: the pre-BE-0550 commit and this one.
  The script ran the scenario six times per variant.
  The table gives the median duration of each of the five tap steps, in seconds.

  | Tap step | 1 | 2 | 3 | 4 | 5 |
  |---|---|---|---|---|---|
  | Before | 17.2 | 22.9 | 22.9 | 21.0 | 22.0 |
  | After | 18.0 | 23.8 | 24.0 | 23.4 | 22.5 |

  The after-to-before ratios were 1.02–1.12.
  Every confidence interval spans 1, so the change is within the noise.
  Other work on the same machine inflated both variants.
  No run logged the scoped exit's "target and its neighbors at rest" line.
  Every tap still logged `the tree was still changing after 5 reads`.
  By reading the code, the cause is the *device reported both reads as settled* precondition.
  The device settles on two agreeing whole-tree dumps ([BE-0505](../BE-0505-adb-read-lag-attempt-bound/BE-0505-adb-read-lag-attempt-bound.md)).
  A screen with perpetual motion never gives such a pair.
  The exit cannot apply to the case that motivated it.
  Unit 4 stayed unticked at the time, and a stronger device-side settled judgment is separate work.
- 2026-12-07 — [#2809](https://github.com/bajutsu-e2e/bajutsu/pull/2809) closed the last unit.
  The unit asked for a measurement and its figures, and the 2026-12-06 entry records both.
  The effect this item predicted did not follow.
  Gestures on a screen with off-target motion are no faster.
  A follow-up proposal carries that goal.
  Its title is *Report where an unsettled adb read moved, so the scoped settle can apply*.
  The item is `Implemented`, since its whole work breakdown has shipped.

## References

| Source | What it holds |
|---|---|
| [BE-0332](../BE-0332-read-lag-barrier/BE-0332-read-lag-barrier.md) | The read-lag barrier, and the follow-up that narrowed the `/act` settle |
| [BE-0339](../BE-0339-adb-device-side-actuation/BE-0339-adb-device-side-actuation.md) | The device-side actuation channel |
| [BE-0351](../BE-0351-adb-settle-proven-key/BE-0351-adb-settle-proven-key.md) | The proven key, and the torn frame that agreed across two reads |
| [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) | The step-latency investigation, its Android report, and unit 17 |
| [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) | The planned Android executor |
| [`adb_driver.py`](../../bajutsu/common/drivers/adb/adb_driver.py) | The settle, the target resolution, and the scroll toward a target |
| [`coordinate_tree.py`](../../bajutsu/common/drivers/coordinate_tree.py) | The whole-screen projection |
| [`AccessibilityNodeInfo`](https://developer.android.com/reference/android/view/accessibility/AccessibilityNodeInfo) | The Android node type whose bounds the device reads |

[be-0310]: ../BE-0310-ios-accessibility-screen-change-readiness/BE-0310-ios-accessibility-screen-change-readiness.md
