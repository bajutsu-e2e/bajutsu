**English** · [日本語](BE-0573-adb-unsettled-region-report-ja.md)

# BE-0573 — Report where an unsettled adb read moved, so the scoped settle can apply

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0573](BE-0573-adb-unsettled-region-report.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0573") |
| Implementing PR | [#2928](https://github.com/bajutsu-e2e/bajutsu/pull/2928) |
| Topic | Driver & backend architecture |
| Related | [BE-0505](../BE-0505-adb-read-lag-attempt-bound/BE-0505-adb-read-lag-attempt-bound.md), [BE-0550](../BE-0550-adb-target-scoped-settle/BE-0550-adb-target-scoped-settle.md) |
<!-- /BE-METADATA -->

## Introduction

Before a gesture, the Android [driver](../../docs/reference/glossary.md#driver-backend-actuator-platform)
waits until the screen settles. [BE-0550](../BE-0550-adb-target-scoped-settle/BE-0550-adb-target-scoped-settle.md)
added a second, narrower way to end that wait. The target and everything overlapping it must hold
still across two reads. Motion elsewhere does not matter.

That narrower exit never applies to a screen with perpetual motion. The exit requires the device to
report both reads as settled. The device does so when the whole screen held still, and not
otherwise.

This item has the device say where an unsettled read moved. The resident server is the Bajutsu
process on the device. It adds the rectangles of the moving nodes to its reply. The driver then takes
the narrower exit when none of those rectangles touches the target.

## Motivation

[BE-0550](../BE-0550-adb-target-scoped-settle/BE-0550-adb-target-scoped-settle.md) set out to shorten gestures on moving screens. Examples are a carousel, a growing progress
bar, and a ticker.
Its own measurement shows no shorter gestures. The Android showcase app has a
fixture for this case. A button sits beside a ticker that never stops moving. A benchmark ran five taps
on that screen, six times per variant.

| Observation | Result |
|---|---|
| Median tap-step duration, after-to-before ratio | 1.02 to 1.12, with every confidence interval spanning 1 |
| Runs that logged the narrower exit | None |
| What every tap logged instead | `the tree was still changing after 5 reads` |

The cause follows from two rules that conflict. The resident server compares the last two tree
dumps of a read, node by node, over the whole screen. A node that keeps moving makes every pair
differ, so the reply says `X-Bajutsu-Settled: false`. The driver refuses the narrower exit for any
read marked that way.

The refusal has a reason. A dump taken while Android republishes node bounds can mix old and new
bounds. We call that dump torn. The single `false` flag cannot say which part is torn, so the driver
distrusts the whole tree, including a target that never moved.

The *Progress* log records the result on the same fixture. A tap step logs
`target and its neighbors at rest`, so the narrower exit applies. Its median duration did not fall,
because the `query()` re-reads and the discarded tap-reply tree still dominate the step.

## Detailed design

### What the resident server reports

The server already compares two consecutive dumps when it decides the `X-Bajutsu-Settled` header.
When that verdict is `false`, the server adds one header, `X-Bajutsu-Unsettled-Frames`. The header
lists the bounds of each node that differed in the identity-and-bounds projection the settled
verdict itself rests on, not in every attribute. A moved node contributes
both its old and its new rectangle. Two replies carry a settled verdict:
`GET /source` and a confirmed `POST /act`. Both carry the new header.

The server omits the header whenever the list could be incomplete:

| Situation | Why the server cannot name a region |
|---|---|
| The two dumps differ in node count | A node appeared or disappeared |
| The dumps differ in a node's depth, package, class, or identifier | The tree changed shape |
| A dump did not parse | No comparison took place |
| The wait budget ran out before a second dump | No pair exists |
| More than 32 rectangles differ | The screen is changing broadly, and the header stays short |

An omitted header means the whole read stays unsettled, as it does today.

### What the driver accepts

The driver's scoped test today requires the device to report both reads as settled. The new rule
accepts a read in either of two states:

- The device reported the read as settled.
- The device reported it as unsettled, named the moving rectangles, and none overlaps the target.

The other preconditions and the four checks of [BE-0550](../BE-0550-adb-target-scoped-settle/BE-0550-adb-target-scoped-settle.md) stay as they are. Those checks require a
unique target, the same frame, the same node order, and a still neighborhood.

The driver also takes the scoped exit when every frame agrees, a read carries the unsettled mark,
and none of the rectangles that read names overlaps the target. Two cases produce that pair. A
content description elsewhere keeps changing in place. Or a moving node sits at the same spot when
both reads land. Today the scoped
test skips both, because it requires the two reads' frames to differ. A pair of settled reads with
equal frames still ends through the whole-screen test, because that test records a proof of rest and
the scoped exit records none.

A node outside every reported rectangle held still across the device's two dumps. The settled
verdict rests on that same proof. Here it covers the part of the screen the gesture reads. When a
node covering the target changes, its rectangle overlaps the target, so the wait goes on. An
ancestor of the target is such a node.

### Compatibility

An older resident server sends no new header. A driver paired with it behaves as it does today.
An older driver ignores the header. The XML body of both replies stays unchanged.

### Scope

These paths keep their current rules: the coordinate fallback, `pinch`, `rotate`, and `query()`.
The server takes the same number of dumps per read as before. One read on a moving screen thus costs what it
costs today. The saving comes from ending the wait after two reads.

### Work breakdown

| # | Unit | Done when |
|---|---|---|
| 1 | The server computes the moving rectangles and sends the header | A device-side test sees the rectangles for a moved node and no header for a changed tree shape |
| 2 | The driver side parses the header into each read | Unit tests cover a present, absent, and malformed header |
| 3 | The scoped test applies the new rule | Unit tests cover motion away from the target, over the target, and no header |
| 4 | The fixture measurement repeats | The scoped exit is logged and the figures are recorded under *Progress* |

A malformed header counts as absent. No unit adds a Large Language Model (LLM) call or a fixed
pause. An ambiguous selector still fails.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Drop the settled precondition from the scoped test | A torn target could then pass two reads in a row |
| Send the selector to the server for a scoped verdict | Selector matching would exist twice, in Python and in Kotlin |
| Send the target's frame with the read request | The first read has no target frame to send |
| Compare the two dumps' differences in the driver | The driver receives one dump per read, not the device's pair |
| Raise the server's dump count | A node that never stops moving never produces an equal pair |

[BE-0562](../BE-0562-cycle-aware-settle/BE-0562-cycle-aware-settle.md) treats a screen that repeats a
small set of states as settled. That item leaves the driver's pre-gesture settle unchanged. A progress bar
or a ticker also keeps producing new states, which that rule does not accept.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Send the moving rectangles from the resident server.
- [x] Parse the header on the driver side.
- [x] Apply the new rule in the scoped test.
- [x] Repeat the fixture measurement and record the figures.

Log:

- 2026-12-11 — [#2928](https://github.com/bajutsu-e2e/bajutsu/pull/2928) landed all four units.
  The resident server adds `X-Bajutsu-Unsettled-Frames` beside a `false` settle verdict, built by
  `UnsettledFrames` with JVM unit tests (`make -C BajutsuAndroidUIAutomatorServer unit-test`).
  `HierarchyRead` carries the parsed frames. The scoped test in `AdbDriver._settle()` now accepts
  an unsettled read whose named rectangles miss the target.
  The measurement used `scripts/step_bench.py` on one Pixel 8 (API 34) emulator, six runs per
  variant after one warm-up, with `tap_with_motion_android.yaml`.
  A debug run of the new build logged `settled for {'id': 'motion.target'} after 2 reads in
  0.64s (target and its neighbors at rest)` for each tap, and no `the tree was still changing`
  warning. The scoped exit now applies on the fixture.
  The tap steps did not get faster, though. The after-to-before ratios of the median step
  duration were 0.98 to 1.11 for taps 2 to 4, and every confidence interval spans 1.
  The medians of the last two taps were 5 to 10 s in both variants.
  The cause is outside this item's scope. The device still reports the tree as unsettled, so
  `query()` re-reads it up to four more times, and the tap reply's tree is discarded
  ("never settled; reading again"). Those paths keep their current rules here.
  A follow-up item can take them on.

## References

| Source | What it holds |
|---|---|
| [BE-0550](../BE-0550-adb-target-scoped-settle/BE-0550-adb-target-scoped-settle.md) | The narrower exit and the negative measurement |
| [BE-0505](../BE-0505-adb-read-lag-attempt-bound/BE-0505-adb-read-lag-attempt-bound.md) | The settled verdict the server sends |
| [`ResidentServerTest.kt`](../../BajutsuAndroidUIAutomatorServer/server/src/androidTest/java/dev/bajutsu/android/server/ResidentServerTest.kt) | The resident server and its dump comparison |
| [`adb_driver.py`](../../bajutsu/common/drivers/adb/adb_driver.py) | The settle and the scoped test |
| [`tap_with_motion_android.yaml`](../../demos/showcase/scenarios/tap_with_motion_android.yaml) | The measurement scenario |
