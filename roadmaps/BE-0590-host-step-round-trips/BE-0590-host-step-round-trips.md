**English** · [日本語](BE-0590-host-step-round-trips-ja.md)

# BE-0590 — Cut host-mode step round trips and synchronous evidence work on iOS

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0590](BE-0590-host-step-round-trips.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **In progress** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0590%22) |
| Implementing PR | [#3277](https://github.com/bajutsu-e2e/bajutsu/pull/3277) (unit 1's instrumentation) |
| Topic | Platform support |
| Related | [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md), [BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol.md), [BE-0409](../BE-0409-step-latency-ios-device-executor/BE-0409-step-latency-ios-device-executor.md), [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md), [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md) |
<!-- /BE-METADATA -->

## Introduction

In `stepExecution: host` mode, the iOS backend spends most of a step on two device reads. The reads are the screenshot and the element tree. It also spends time on the evidence work around them. This item measures what each read costs. It ranks the cuts that remain after [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md). It then builds the ones the measurement supports. The scope is `stepExecution: host`. The on-device executor of [BE-0409](../BE-0409-step-latency-ios-device-executor/BE-0409-step-latency-ios-device-executor.md) is out of scope.

## Motivation

A traced showcase run gives the totals below for the runner channel. The run used an iPhone 17 Pro Simulator on iOS 27.3 and covered 66 steps. The `--trace-driver` flag wrote one `driver_trace.json` per scenario.

| Call | Count | Total | Mean |
|---|---|---|---|
| `GET /screenshot` | 143 | 13.0 s | 91 ms |
| `GET /elements`, with and without `resolveAlerts` | 134 | 20.2 s | 150 ms |
| `POST /notificationBanner/query` | 32 | 0.63 s | 20 ms |
| `POST /interruptionPolicy/drain` | 38 | 0.02 s | 1 ms |

The `GET /elements` total includes each scenario's first read, which takes 1.8 s. That cost belongs to the scenario-switch items. A step's own tree read takes 35 to 50 ms for a tap, an assert, or a back. A wait or scroll poll takes 46 to 83 ms.

The run loop takes 2.17 screenshots per step. A wait step costs 0.23 s on average and an assert step 0.22 s. Nearly the whole cost is the two reads. The gap before the next step is 0.10 to 0.12 s after a wait or an assert. After a tap the gap grows to 0.18 to 0.27 s. Gaps add 8 to 10 s per run.

The traced step spans leave under 12 ms of wall clock outside the runner calls.

The gap holds the evidence work after the step. It has three parts: the `after.png` capture, the post-step tree read, and the evidence write.

[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) already took the large cuts. It reuses the previous `after.png` as the next `before.png`. It folds the drain into `/tap`. It keeps one connection alive. It skips `/zorder` on handle-resolution reads. Its closed units stay closed here. Those are units 8 and 15, units 17 and 20, and unit 24. The cap half of unit 14 stays closed too.

Its unit 2 measured the `elements.json` write at 0.36 ms and decided not to move it. It also records that the XCUITest runner cannot take a second call while one is in flight. The screenshot cannot overlap the tree read.

Three costs in the trace have no explanation. Each decides whether a cut is worth building.

- The screenshot takes 91 ms. The split between pixel grab, PNG encode, and transfer is unknown. That split alone shows whether moving the encode off the critical path pays.
- `GET /zorder` goes straight to the app under test. The driver trace records no transport call for it. Nobody has measured its cost on the evidence tree read.
- A `POST /tap` takes 172 ms on average. Under the in-app tap mode, a tap step ends 0.217 s after its actuation record. [BE-0409](../BE-0409-step-latency-ios-device-executor/BE-0409-step-latency-ios-device-executor.md) measured a 107 ms median for `POST /tap`. The 80 to 110 ms per tap between those two numbers has no owner.

## Detailed design

Unit 1 comes first because it turns three guesses into numbers. Each later unit waits on its result. A unit that saves under 2 percent of a step lands as a documented decision with no code. [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) closed its `elements.json` unit the same way.

No unit changes a scenario's YAML, the `Driver` protocol, or what a condition wait polls for. The capture point stays "after the step".

### Unit 1: Make the unexplained costs visible

Record the three costs in the existing driver trace ([BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md)). A run without `--trace-driver` does not change.

1. Wrap the call to the in-app `/zorder` responder. It then appears as a transport record.
2. Have the runner report its phase timings in a response header of `GET /screenshot` and `POST /tap`. The body stays unchanged. For a screenshot the phases are the pixel grab, the PNG encode, and `app.state`. For a tap they are the resolve, the touch-marker draw, and the synthesis. The trace stores them beside the call.
3. Time the run loop's own evidence work for each step. That covers the PNG file write, the `elements.json` masking and write, and the step-chain hash.

The unit then runs the showcase suite once. It writes the resulting table into this item's Progress log. The table decides units 2 to 6.

### Unit 2: Drop the app frame invalidation on capture

`screenshot()` in [`XcuitestElementProvider.swift`](../../BajutsuKit/Runner/Sources/XcuitestElementProvider.swift) clears the cached app frame on every capture. It then reads `app.state` and the frame again. Each read is a round trip to another process. The `app.state` read also picks the source. A background app gets a screen capture ([BE-0447](../BE-0447-install-app-step/BE-0447-install-app-step.md) relies on that for an `AppNotInFront` fault). The invalidation covers an app that rotates itself ([BE-0585](../BE-0585-simulator-orientation-step/BE-0585-simulator-orientation-step.md) fixed the crop that way).

This unit keeps the `app.state` read on every capture, because the source choice needs a fresh value. It keeps the rotation guarantee too. It drops the repeated window frame read. The runner reads the frame when the cache could be stale. That covers a step that can rotate the app, such as a tap or a launch. An interruption triggers it. A bitmap shape that disagrees with the cached frame triggers it too. A wait or an assert polling an unchanged screen skips the frame read. An app that leaves the foreground needs no trigger. The fresh state read already sends that capture to the screen.

The saving is the frame read alone. Unit 1 reports the time. A saving under 2 percent of a step closes this unit as a decision.

### Unit 3: Take the PNG encode off the main thread

Today `GET /screenshot` holds the runner's main thread through the grab and the encode. The run loop waits for both before it sends the next call. This unit splits the reply in two.

1. `GET /screenshot?deferred=1` grabs the pixels on the main thread. It hands the bitmap to a background queue for encoding and returns a capture id at once.
2. `GET /screenshot/<id>` serves the encoded bytes from memory. It never touches XCUITest. The server can answer it off the main-thread funnel. That sidesteps the limit that stopped [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) unit 2 from overlapping the call with the tree read.
3. The XCUITest driver declares `base.BackgroundScreenshotProvider`. Its join fetches the bytes and writes them into the path the run loop reserved. The existing `finally` joins it before the step returns. Nothing waits at a scenario boundary, and the report never reads an unwritten file.

This unit lands in the seam that [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) unit 2 built. The run loop keeps one deferral path. The shutter-order guarantee stays in one place. The owner-restricted write contract of [BE-0131](../BE-0131-run-artifact-permissions/BE-0131-run-artifact-permissions.md) stays there too. XCUITest declines that protocol today for one reason. The `?deferred=1` request removes that reason.

The capture point does not move. The pixels come after the step, as they do now. The runner keeps a small number of encoded captures. It drops one when the driver fetches it or when the lease ends.

Build this unit if unit 1 shows that encode and transfer take a large share of the 91 ms capture. The estimate is a saving of 20 to 60 ms per mutating step.

A capture the run loop needs at once keeps the existing request. A visual assertion's image is one case.

The alternatives below turn down one request that returns both reads.

### Unit 4: Gate `nativeZ` on the target key

The iOS driver sends a `/zorder` request on every public `query()`. The run allocates the responder by default in [`pool.py`](../../bajutsu/common/runner/pool.py). No code on the run path decides anything from `nativeZ`. Selector resolution excludes it on purpose. Golden comparison drops it as a diagnostic field. Its readers are the `elements.json` evidence and the serve element inspector. A run that nobody inspects still pays for it on every evidence tree read.

[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) unit 10 kept the request on the public query path because evidence consumes it. This unit asks a narrower question about the field. It asks who turns the read on.

The answer is the target key that Android already has. [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) unit 18 added `driver.nativeZ`, with the alias `nativeZ` and the default `false`. The iOS read follows the same key, so one evidence field has one name and one gate on both backends.

The key is the whole gate. With it unset, a `run` sends no `/zorder` request. The field in `elements.json` stays `None`, whatever the evidence policy keeps. That is the value the field already has when the responder is unavailable. A serve or record run turns the same key on for its own lease. The `elements.json` evidence then shows which rule produced the field.

The responder allocation from [BE-0355](../BE-0355-native-z-position/BE-0355-native-z-position.md) stays, so a lease with the key on can answer the request. What this unit adds over [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) unit 10 is the decision by target key instead of by call path. Unit 1 measures the saving first. The upper bound is 5 to 30 ms on each of the 49 public queries in the traced run.

### Unit 5: Skip the focusing tap of a `type` step when the field has focus

The one `type` step in the trace spent 231 ms in `POST /tap` and 502 ms in `POST /type`. The focusing tap may wait for the keyboard animation under the public and in-app tap modes. Three earlier runs showed about 0.5 s there. Under `hid` it took about 0.07 s.

The unit first checks, with unit 1's phase timings, that the wait belongs to the keyboard. If it does, the driver asks the runner whether the target already holds keyboard focus. The answer comes from the `hasKeyboardFocus` attribute of the snapshot that resolved the selector. When focus is present, the driver sends `POST /type` alone.

The tap stays whenever focus is absent or unknown. Some scenarios depend on the tap's own effect, such as a field that selects its text on a tap. Those scenarios keep their tap. The skip applies when the target is the focused element and the platform reports the tap as a no-op.

### Unit 6: Attribute the tap residual

Use unit 1's runner phase timings to split the 80 to 110 ms residual. That span sits between the actuation record and the step's end. The leading suspect is the touch marker. The main thread draws it inside the tap reply. The number to explain is 0.217 s under `inApp`. Compare the median in [BE-0409](../BE-0409-step-latency-ios-device-executor/BE-0409-step-latency-ios-device-executor.md).

The unit's deliverable is the attribution. If the marker is the cause, the fix draws it after the reply goes out. That changes when the overlay appears and leaves the tap target alone. If another phase is the cause, the unit records it and files a follow-up.

### Measured and not built

The trace settles four candidates. They get no unit.

- **Fold the interruption drain into `GET /elements` and `GET /screenshot`**. The run made 77 `drain_interruptions` calls. Of those, 38 reached the wire at 1 ms each. Together they took 0.02 s of the 94 s run. [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) unit 6 already removed the cost that mattered.
- **Fold or gate the notification banner sweep**. The sweep makes one 20 ms call about each second. That is 0.63 s per run, under 1 percent. A banner can come from any source, and the sweep keeps it out of the next screenshot. Gating it by configuration would trade a visible fault for a sub-percent saving.
- **Move the `elements.json` masking and write to a thread**. [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) unit 2 measured the write at 0.36 ms. Unit 1 times the step-chain hash too. A cheap hash keeps the candidate closed.
- **Return the screenshot and the tree from one request**. See the alternatives below.

### Relation to the on-device executor

[BE-0409](../BE-0409-step-latency-ios-device-executor/BE-0409-step-latency-ios-device-executor.md) lists "move screenshot and tree capture off the critical path" as open. That unit covers a step the executor runs on the device. This item covers the capture the Python side asks for in `stepExecution: host`.

Units 2, 4, and 5 change shared code: the runner's `screenshot()` and the driver's tree read. The executor's capture benefits from them too. Unit 3 is transport on the Python side. The executor returns its capture with the step result. It would absorb unit 3 for any step it runs. Scenarios the executor does not accept keep unit 3's benefit.

This item does not repeat the scenario-switch work in issues [#3091](https://github.com/bajutsu-e2e/bajutsu/issues/3091) to [#3094](https://github.com/bajutsu-e2e/bajutsu/issues/3094). It also leaves alone the warm-reuse cap in [#3102](https://github.com/bajutsu-e2e/bajutsu/pull/3102) and the iOS video prestart in [#3099](https://github.com/bajutsu-e2e/bajutsu/pull/3099). The scroll drag velocity in [#3101](https://github.com/bajutsu-e2e/bajutsu/pull/3101) stays out too.

Before-image reuse under interrupts, in [#3098](https://github.com/bajutsu-e2e/bajutsu/pull/3098), touches the same step runner ([`_step_runner.py`](../../bajutsu/common/orchestrator/loop/_step_runner.py)). It removes one of the 2.17 screenshots per step. The units here assume it lands first. Then the per-step count falls toward 1. Each capture's own cost becomes the target. Unit 3 works with or without it.

## Alternatives considered

- **One request that returns the screenshot and the tree**. A combined reply saves one HTTP round trip. Unit 11 of [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) made that trip cheap. It costs 1 to 3 ms per call. The two reads still run in turn on the main thread. A poll that reads the tree alone would also carry unneeded bytes. Rejected.
- **Overlap the screenshot with the tree read**. [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) unit 2 already decided against it. The runner funnels XCUITest onto one thread. Unit 3 avoids that by moving work that does not touch XCUITest.
- **Drop `after.png` for wait and assert steps**. The capture is evidence of the state at the step's end. The report and the video index rely on one capture per step. Rejected.
- **Cache the app frame for the whole lease**. A self-rotating app would get a bad crop again ([BE-0585](../BE-0585-simulator-orientation-step/BE-0585-simulator-orientation-step.md)). Rejected for unit 2.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] Unit 1: record `/zorder`, the runner's phase timings, and the evidence work in the trace.
- [ ] Unit 2: drop the app frame invalidation on capture, and keep the `app.state` read.
- [ ] Unit 3: take the PNG encode off the main thread with a deferred fetch.
- [ ] Unit 4: gate `nativeZ` on the target key.
- [ ] Unit 5: skip the focusing tap of a `type` step when the field already has focus.
- [ ] Unit 6: attribute the per-tap residual.

**Log**

- 2026-12-15: proposed from a traced showcase run (66 steps, iPhone 17 Pro Simulator, iOS 27.3).
- 2026-12-21: unit 1's instrumentation landed; the showcase run and its table still need a Simulator, so the box stays open. The runner's `ledger_log` phase times its unified-log lines, not the `--touch-markers` overlay, which the app draws: unit 6 compares runs with and without that flag ([#3277](https://github.com/bajutsu-e2e/bajutsu/pull/3277)).

## References

- [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md): the evidence-read and driver cuts that landed, and the units it closed by decision.
- [BE-0409](../BE-0409-step-latency-ios-device-executor/BE-0409-step-latency-ios-device-executor.md): the on-device executor and its open items.
- [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md): the driver call trace that unit 1 extends.
- [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md): the repeatable step-latency benchmark that verifies each unit.
