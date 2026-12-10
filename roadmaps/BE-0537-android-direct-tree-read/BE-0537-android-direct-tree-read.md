**English** · [日本語](BE-0537-android-direct-tree-read-ja.md)

# BE-0537 — Read the Android element tree by direct traversal in the resident server

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0537](BE-0537-android-direct-tree-read.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0537") |
| Implementing PR | [#2709](https://github.com/bajutsu-e2e/bajutsu/pull/2709), [#2739](https://github.com/bajutsu-e2e/bajutsu/pull/2739), [#2767](https://github.com/bajutsu-e2e/bajutsu/pull/2767) (unit 1, tooling), [#2825](https://github.com/bajutsu-e2e/bajutsu/pull/2825) (units 1, 4–7) |
| Topic | Platform support |
| Related | [BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite.md), [BE-0245](../BE-0245-adb-resident-uiautomator-server/BE-0245-adb-resident-uiautomator-server.md), [BE-0332](../BE-0332-read-lag-barrier/BE-0332-read-lag-barrier.md), [BE-0355](../BE-0355-native-z-position/BE-0355-native-z-position.md), [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md), [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) |
<!-- /BE-METADATA -->

## Introduction

This item replaces how the Android resident server reads the element tree. Today the server calls
`UiDevice.dumpWindowHierarchy`. That call waits for the accessibility event stream to go idle, then
serializes the tree as XML. The new read walks `AccessibilityNodeInfo` directly. It skips the idle
waits and writes the same XML. The change covers both reads that return a tree. One is `GET /source`.
The other is the tree that `POST /act` returns after a gesture. The format stays the same, so the XML
parser of the driver stays unchanged.

The direct read is already on the roadmap as one unit of
[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md),
the Android on-device executor. [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) cannot start until the iOS executor of [BE-0409](../BE-0409-step-latency-ios-device-executor/BE-0409-step-latency-ios-device-executor.md) lands. This item
moves the direct read ahead of that chain. It lands the read in the request-and-response path that
runs today. [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) then builds on a read that has already shipped, with its measurements.

The item has one known risk, which shapes its whole design. An earlier change found that the
confirming dump keeps the accessibility event stream flowing. The read-lag barrier depends on that
stream. The two risky units each end in a measured gate, and no later unit starts until its gate passes.

## Motivation

The resident server ([BE-0245](../BE-0245-adb-resident-uiautomator-server/BE-0245-adb-resident-uiautomator-server.md)) answers each `GET /source` in three stages. Each stage can wait:

| Stage | What it does | Waits on |
|---|---|---|
| Idle | Calls `waitForIdle` before the read | A quiet accessibility event stream |
| Mark | With `since`, blocks for an event newer than the gesture ([BE-0332](../BE-0332-read-lag-barrier/BE-0332-read-lag-barrier.md)) | The next accessibility event |
| Settle | Dumps the tree until two dumps agree | Each dump, with two idle waits inside it |

The settle stage alone reads the tree at least twice. A comment in the server records that
`dumpWindowHierarchy` runs the idle wait twice inside itself. No argument reaches that wait. The
server bounds it through the process-wide `Configurator` setting. On a screen that keeps posting
events, every idle wait runs to its bound. A 10 Hz stopwatch screen once took 120.9 seconds for one
read, before the bound existed.

The Python driver already decides when a screen has settled. The adb driver polls in `_settle` until every
element keeps its identity and frame ([BE-0351](../BE-0351-adb-settle-proven-key/BE-0351-adb-settle-proven-key.md)). The server-side settle compares dumps for
the same purpose. The idle waits add a third, implicit judgment on top of those two explicit ones.
That third judgment costs time on every read and has no condition the scenario can see.

The tree walk inside `dumpWindowHierarchy` is also slower than it needs to be. Android 13 added
prefetch flags to the `getChild` method of each node. The flags exist from
Application Programming Interface (API) level 33 onward. With the flags, one binder call returns a batch of the subtree in
depth-first order. The platform caps a batch at 50 nodes (`MAX_NUMBER_OF_PREFETCHED_NODES`) per call. Without them, the walk makes a
binder call for every small group of nodes.
`dumpWindowHierarchy` passes no such flag.

Nobody has measured the share of a read that each stage costs. [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) timed whole HTTP calls. The
server logs one lap per stage, but nobody has collected those laps. The first unit of this item
collects them. Until that unit reports, the expected gain stays a hypothesis.

The observable outcome has two parts. The median of `GET /source` drops on the showcase scenario and
on an animated screen. The median of a `scroll` step holds steady. A stalled read mark would slow
that step. The second part checks that the barrier still works.

## Detailed design

The work splits into seven units. Units 4 and 5 each end in a gate. A unit after a gate waits until
the gate passes.

### 1. Baseline by stage

Collect the lap log that the server already writes for each stage of `GET /source`. Run the
showcase's `controls.yaml` and one screen with a running animation. Record the median per stage. Add
one variant that sets the `Configurator` idle timeout to zero and keeps `dumpWindowHierarchy`. That
variant separates the cost of the waits from the cost of the walk.

The repeatable step-latency benchmark proposed alongside this item supplies the method. Until it
lands, three runs per side with the lap log give this unit alone a rough first look. The gates
of units 4 and 5 need its confidence interval, so they wait for the benchmark.

### 2. A traversal that writes the same XML

Add a tree writer to the resident server. It walks `UiAutomation.getWindows()` in the order that
`dumpWindowHierarchy` uses. For each node, it writes the attributes that the dump writes, under the
same names. The `nativeZ` walk ([BE-0355](../BE-0355-native-z-position/BE-0355-native-z-position.md)) is not enough as it stands. It starts at the active window and clips
bounds at the display edge alone. The writer instead covers every window and reproduces the bounds
clipping of the dump. The `nativeZ` walk can reuse the writer later.
A request parameter, `read=traverse`, selects the new writer. Without it, the server reads as today. The parameter switches every tree read on two paths. One is
`GET /source`. The other is `POST /act`, whose bounds read and returned tree ([BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) unit 19) use
the same dump. On the driver side, the resident client sends `read=traverse` when an opt-in setting
asks for it. An environment variable serves, since a benchmark variant can set one. Until unit 6,
nothing else in the driver changes.

An equivalence test guards the switch. On fixed screens of the showcase app, the test reads each
screen both ways. It narrows both bodies to the app with `narrowed_root`.
The status-bar clock then cannot differ. It builds each element list from the
narrowed tree with `_elements_from_nodes`, as the driver does. The two lists must be equal. The
test runs in the Android end-to-end job, since the server code builds there alone. It also runs the
driver conformance suite ([BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite.md)) against the `read=traverse` path.

### 3. Prefetch and cache handling

The writer passes two flags on API level 33 and later. It passes them to `getChild` and to
`AccessibilityWindowInfo.getRoot`. The flags are as follows.

- `FLAG_PREFETCH_DESCENDANTS_DEPTH_FIRST`, which returns up to 50 nodes of the subtree per binder call.
- `FLAG_PREFETCH_UNINTERRUPTIBLE`, which keeps the next `getChild` from cancelling a prefetch.

On API level 34 and later, the settle already drops the node cache before each re-read. It does so
through `clearAccessibilityCache()` ([BE-0490](../BE-0490-adb-accessibility-cache-drop/BE-0490-adb-accessibility-cache-drop.md)). The writer reuses that helper and adds one drop before
the first read. On those levels, no read then serves a node from before the last change. Below API level 34 the
helper does nothing, as it does for the dump today. Below API level 33, the writer walks
with plain `getChild`. The Android end-to-end job runs API level 34 alone today. This unit adds
level 33 and one level below it. The equivalence test of unit 2 then runs every branch of the writer.

### 4. Gate on the read mark

An earlier measurement in [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) removed the second, confirming dump of the settle stage. The read
mark then stalled. The barrier spent its whole budget on each wait. A `scroll` step on an emulator
grew from about six seconds to between 7.5 and 10 seconds. [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) found no lighter platform call that
kept the mark moving.

The traversal changes what the server asks of the accessibility service. It might change the event
flow the same way. Rerun that `scroll` measurement with `read=traverse`, using the method of the first unit.
The baseline is a `read=dump` variant in the same interleaved benchmark run. The gate passes when
the two confidence intervals of the step median overlap. On a
fail, the item stops here and records the finding. The default read stays `dumpWindowHierarchy`.

### 5. Gate on dropping the idle waits

This unit changes the handlers of `GET /source` and `POST /act`. With `read=traverse`, each handler
skips its own idle waits before the settle. The settle keeps its idle wait between its two reads, and its rule holds. The
mark barrier and the settle comparison stay as well. Both are explicit condition waits. Rerun the gate
of the fourth unit, then the animated screen of the first unit. The gate passes on the same rule as
the fourth unit.

The idle waits may turn out to be what keeps the read mark moving. Unit 5 is then the unit that
fails. Its gate keeps that case from shipping.

### 6. Default flip and the fallback

Make `read=traverse` the default once both gates pass. Keep `read=dump` for one release as the A/B
baseline and as a fallback for maintainers. The environment variable of unit 2 stays the sole switch.
A later change removes the dump path. For that reason, the switch does
not become a user setting under `targets.<name>`. That change also removes the
`Configurator` bound, which nothing will need any more.

### 7. Documentation and cross-links

Update the Android section of `docs/architecture.md` and its `docs/ja/` mirror. The section should
describe the read that ships. Record the measured stage medians in the Progress log of this item. Use the id
that `roadmap-id` allocated to this item. Mark the direct-traversal half of the first unit of [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md)
as delivered here. The removal of the XML round trip stays with [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md). Add reciprocal `Related` links on [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) and [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md).

### Not doing

- **No change to the settle rule.** [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) owns the move to a settle driven by events. The idle
  wait between the two reads of the settle stays until that move. This item keeps the two-dumps-agree rule, now with two traversals.
- **No change to the wire format.** The body stays XML, so `parse_hierarchy` stays unchanged. [BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol.md)
  owns any new format between the driver and the device.
- **No change to screenshots or input.** Both stay on their current paths.
- **No change to typing or to the picker's waits.** Their idle waits guard input focus and picker rows.
  Typing returns no tree, so it has nothing to switch. The picker's reply does carry a tree.
  That tree follows `read=traverse`, so every body in a run comes from one writer. The picker's own
  bounds lookup stays on the dump.

## Alternatives considered

- **Wait for [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md).** Rejected. [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) cannot start before [BE-0409](../BE-0409-step-latency-ios-device-executor/BE-0409-step-latency-ios-device-executor.md) completes. The direct read
  stands on its own, and [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) already lists it as a separate unit. Landing it now delivers the
  gain sooner. It also tests the read-mark risk before the larger executor depends on the result.
- **Zero the idle timeout and keep `dumpWindowHierarchy`.** Rejected as the end state. It removes the
  waits but keeps the walk without prefetch flags. It also leaves [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) the same work to do later.
  Unit 1 still measures it, since it separates the two costs.
- **Emit JSON instead of XML.** Rejected for this item. A new format means a new parser in the driver,
  and a second parser to keep in step. [BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol.md) owns the format between the driver and the device.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — baseline by stage, including the zero-idle-timeout variant.
- [x] Unit 2 — the traversal writer on both paths, with the opt-in and the equivalence test.
- [x] Unit 3 — prefetch flags on API level 33 and later, the cache drop, and the added API levels.
- [x] Unit 4 — the read-mark gate on the `scroll` step.
- [x] ~~Unit 5 — the idle waits dropped on the traversal path, behind the same gate.~~
  - Measured, then not landed, by a maintainer decision on 2026-12-07. The gate passed by its
    rule, since the intervals of the step medians overlapped. The same runs showed no shorter tree
    read, though, and some `wait` steps came out slower.
- [x] ~~Unit 6 — the default flip, with `read=dump` kept for one release.~~
  - Not done, by the same decision. This departs from the design, which flips once both gates pass.
    The walk gave no reduction in read time beyond the noise. A flip would thus have missed the
    outcome that Motivation names. The default stays the platform dump, and `read=traverse` stays
    an opt-in.
- [x] Unit 7 — `docs/architecture.md` and its mirror, plus the cross-links to [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) and [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md).
  - One instruction of the unit went undone. It asks to mark the traversal half of the first unit of
    [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) as delivered here. Without the unit 6 flip, the walk is not the primary read. That half
    stays open, and [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) carries a note saying so.

Log:

- [#2709](https://github.com/bajutsu-e2e/bajutsu/pull/2709) — Unit 2. Added the traversal writer to the resident server, selected per request by
  `read=traverse` on `GET /source` and `POST /act` (the picker path stays on the dump). The driver sends
  the parameter when the environment variable `BAJUTSU_ADB_TREE_READ` equals `traverse`. An on-device test reads two fixed screens
  both ways and requires equal node attributes, equal elements, and the same window order. It found one
  divergence, now fixed: the platform dumper writes every window root with `index` 0. The conformance
  target now runs a second time on the traversal path; that step has not yet run on a clean emulator.

- [#2739](https://github.com/bajutsu-e2e/bajutsu/pull/2739) — Unit 3.
  On API level 33 and later, the traversal passes two prefetch flags.
  They go to every `getChild` and to each window's `getRoot`.
  Below that level, the walk uses plain `getChild`.
  The writer drops the node cache before each read on this path, through the helper the settle uses.
  The settle's own drop before a re-read is then redundant there.
  Below API level 34 that helper does nothing at all.
  The `conformance (adb)` job now covers API levels 34, 33, and 32 on separate emulators.
  The `read=traverse` rerun then reaches each branch of the writer.
  The writer builds in the Android end-to-end job alone, so that job's first run is its first build.

- [#2767](https://github.com/bajutsu-e2e/bajutsu/pull/2767) — Unit 1, the tooling. The server takes `idle=0`, which
  cuts each idle wait of a read to zero. The read still uses the platform dump. The driver sends the
  parameter when `BAJUTSU_ADB_IDLE_WAIT` equals zero. `scripts/resident_laps.py` summarizes the
  per-stage laps from a logcat dump. The measurement did not run. The machine's load average was near
  200, and both leased emulators lost `system_server` as a result. The box stayed unticked until a
  quiet machine could measure the three variants.

- [#2825](https://github.com/bajutsu-e2e/bajutsu/pull/2825) — Units 1 and 4 to 7. We measured them on an Android 14 Pixel 8 emulator.
  The [`misc/`](misc/README.md) directory holds the setup and the reports. It also holds the script
  that reruns them.
  - Unit 1: the idle wait in front of a read cost 1 to 2 milliseconds. The waits inside the platform
    dump slowed the act-reply tree by about 400 milliseconds. The read stage differed by screen. Its
    medians, in milliseconds, were as follows. Three runs per variant give a rough first look, not a
    confidence interval.
    - `controls.yaml`: 69 on the dump and 150 on the walk.
    - The animated screen: 324 on the dump and 288 on the walk.
  - Unit 4: the gate passed. The `scroll` median was 5.530 s on the dump and 5.241 s on the
    traversal. Their intervals overlapped, and the ratio put the traversal slightly ahead.
  - Unit 5: the gate passed on both screens, since the intervals overlapped. The time in
    `GET /source` did not fall on any step. It grew on the first two steps of `controls.yaml`. The
    last `wait` of the animated screen went from a median of 1.1 s to 3.5 s.
  - Unit 6 closed without the flip. `docs/architecture.md` and its mirror now describe the opt-in
    read. [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) and [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) now link back to this item. The walk did not become the primary read.
    The traversal half of the first unit of [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) stays open in that item for that reason.

## References

- [BE-0245](../BE-0245-adb-resident-uiautomator-server/BE-0245-adb-resident-uiautomator-server.md):
  the resident UI Automator server this item changes.
- [BE-0332](../BE-0332-read-lag-barrier/BE-0332-read-lag-barrier.md): the read-lag barrier and its
  read mark.
- [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md):
  unit 17 and its measurement of the stalled read mark.
- [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md):
  the on-device executor that lists the direct read as one of its units.
- Android API reference for `AccessibilityNodeInfo.getChild(int, int)`, the prefetch flags, and
  `UiAutomation.clearCache()`.
