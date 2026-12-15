**English** · [日本語](BE-0409-step-latency-ios-device-executor-ja.md)

# BE-0409 — iOS on-device step executor inside the XCTest runner

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0409](BE-0409-step-latency-ios-device-executor.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **In progress** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0409") |
| Implementing PR | [#2964](https://github.com/bajutsu-e2e/bajutsu/pull/2964) (tap synthesis modes, `POST /scenario`, the selector port, a single tap run on the device) |
| Topic | Platform support |
| Related | [BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite.md), [BE-0310](../BE-0310-ios-accessibility-screen-change-readiness/BE-0310-ios-accessibility-screen-change-readiness.md), [BE-0396](../BE-0396-ios-sfsafariviewcontroller-tree/BE-0396-ios-sfsafariviewcontroller-tree.md), [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md), [BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol.md), [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) |
<!-- /BE-METADATA -->

## Introduction

[BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol.md) defines a device-side step-execution protocol. The protocol fixes three points:

- which work moves to the device;
- which work stays host-side;
- the selector-semantics contract that both platforms share.

The protocol is the route to Bajutsu's per-step target of 250–500 milliseconds. Host-side driver tuning alone cannot reach that target.

This item is the iOS half of the protocol's implementation. The item adds a step executor inside the XCTest runner process. The executor sits on top of the existing `APIHandler` HTTP server. The executor resolves selectors and evaluates conditions natively. It no longer sends every poll back over HTTP to the host-side driver.

## Motivation

Today, iOS actuation and reading both go through `XcuitestElementProvider`. Every host-issued `query` or `tap` is a full HTTP round trip into the runner. A `wait for` step polls this way every 50 milliseconds. `POST /tap` alone reads about eleven element attributes in sequence before it synthesizes the tap.

Moving resolution and condition evaluation into the runner process removes a round trip. Today, each poll and each attribute read pays that round trip. The runner already holds the accessibility tree. No intermediate read then needs a host-side round trip.

Once the executor exists, check a tap step against this estimate:

- about 35 milliseconds for a single `app.snapshot()`
- 100–200 milliseconds for a coordinate-based tap
- 35–70 milliseconds for the settle judgment
- around 200–350 milliseconds for the whole step, with the screenshot moved off the critical path

A later reader can confirm the estimate the way [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) measured driver-internal tuning. Trace a real tap step against this executor. Compare the result to today's iOS baseline of 0.95–1.07 seconds.

## Detailed design

**Implementation order.** This item is the third of four related items, and the order is strict:

1. the driver-internal-tuning item ([BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md))
2. the device-side protocol ([BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol.md))
3. this item
4. the Android executor ([BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md))

**Work on this item waited until [BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol.md) was complete**. [BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol.md) is now implemented, so that condition holds. This item implements the protocol and the selector-semantics contract of [BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol.md). Starting against a design still in flux would have forced rework at every design change.

[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) likewise must not begin until this item is complete. Sequencing the two platform executors lets this item do the selector-semantics port once, first. The other platform repeats the port afterward. The port moves `resolve_unique` to Swift here and to Kotlin there. Both platforms then avoid rediscovering, each on its own, a gap that this port surfaces.

### Why the runner process, not BajutsuKit

The executor runs inside the XCTest runner process rather than BajutsuKit, the in-app SDK. Three reasons support that choice:

- BajutsuKit has no event injection and no keyboard input. It has no frame-bearing accessibility tree and no screenshot capture either. Its `BajutsuTouch` component is a swizzle that observes touches and synthesizes no input.
- The app process cannot reach SpringBoard's permission dialogs or the system keyboard. It cannot reach `SFSafariViewController` content either. [BE-0396](../BE-0396-ios-sfsafariviewcontroller-tree/BE-0396-ios-sfsafariviewcontroller-tree.md) already had to cross the same boundary to read that content.
- A process boundary lets the executor observe the app crashing. An in-app executor would go down with the app under test.

### The executor

The executor is an addition to the existing `APIHandler` HTTP server. It adds a `POST /scenario` endpoint that takes a step sequence (per [BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol.md)'s stage 4). The executor handles four jobs natively:

1. **Resolve selectors from a single `app.snapshot()`**. The item ports the host-side `resolve_unique` selector logic to Swift. That logic lives in `bajutsu/common/drivers/base.py`. The Swift port runs inside the runner. The port works against the same snapshot, not a fresh read per attribute.
2. **Tap by coordinate at the resolved element's frame center**. The executor re-reads the element's attributes when it suspects staleness, and at no other time. [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) takes the same posture for the same technique. This item extends that posture to every tap the executor performs. The coordinate tap is not new either. [BE-0396](../BE-0396-ios-sfsafariviewcontroller-tree/BE-0396-ios-sfsafariviewcontroller-tree.md) already uses it for `SFSafariViewController` content. This unit needs review before landing, for the reason [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) flags. A coordinate tap trades one correctness risk, a moved element, for latency. The staleness fallback must be right for that reason. See the Alternatives considered section below.
3. **Check condition waits with a `snapshot()` loop, entirely inside the runner**. The loop runs at a 30–40 millisecond cadence. Today, BajutsuKit's screen-transition signal ([BE-0310](../BE-0310-ios-accessibility-screen-change-readiness/BE-0310-ios-accessibility-screen-change-readiness.md)) reaches the Python-side collector alone. Extending the signal to the runner lets `settled` use the signal as its condition. The signal then replaces a tree-diff poll.
4. **Return the screenshot and the element tree asynchronously**. Both travel with the step's result over chunked transfer, one step at a time. Evidence capture then stays off the critical path. We measure the step's own completion against that path.

### A tap-synthesis floor, and what removes it

The first implementation ([#2964](https://github.com/bajutsu-e2e/bajutsu/pull/2964)) measured the floor. A `POST /tap` through XCUITest takes about 374 milliseconds on an iPhone Simulator. About 195 milliseconds of that time pass after the touch lands. The test daemon waits there before it returns. The idle wait before the event costs about two milliseconds. Disabling `waitForQuiescenceIncludingAnimationsIdle:` thus gains nothing. The item leaves that wait in place.

The item removes the floor by sending the touch on another route. A new config key, `targets.<name>.driver.runner.tapSynthesis`, selects the route:

| Value | Route | Median `POST /tap` |
|---|---|---|
| `public` | XCUITest's own tap. The default, with public API alone. | 374 ms |
| `hid` | The runner injects a digitizer event into the Simulator. | 83 ms |
| `inApp` | The app delivers the touch in its own process, through UIKit's event queue. | 107 ms |

`hid` and `inApp` depend on Apple private API. An Xcode or iOS update could change that API without notice. `public` stays the default for that reason. `hid` works on a Simulator alone. `inApp` needs a Debug build of the app that links BajutsuKit. `inApp` is the route meant for a physical device.

Both private routes keep the two checks that XCUITest runs before a tap:

- the idle wait;
- the check for a system alert in front of the app.

The runner picks the route before it sends a touch, and never sends a touch twice. XCUITest delivers any tap that the fast route cannot deliver. Examples are a system alert, the keyboard, and a view that another process draws.

We also built a fourth route, which posted the event through XCUITest's private event path. That route was no faster than `hid` and no more portable than `inApp`, so we withdrew it.

### What moving a step to the device measured

A second key, `driver.runner.stepExecution: device`, sends a single tap as one `POST /scenario` call. The runner resolves the selector and taps in the same call. On a Simulator the change is within three milliseconds per tap. The runner's own tree read costs about 36 milliseconds. A host-side read over loopback HTTP costs the same. The key stays `host` by default. A physical device, where each round trip crosses a tunnel, is the case still to measure.

Evidence capture is the cost left in a step. Each step takes two screenshots at about 100 milliseconds each. Unit 4 of the executor moves capture off the critical path and addresses that cost. Unit 4 has not landed yet.

## Alternatives considered

- **Keep resolving element attributes per read, not from one snapshot inside the runner**. Rejected. Per-read resolution is the redundant-read pattern that [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) already targets host-side. A new executor that repeated that pattern on the device would lose most of this item's motivation.
- **Route the executor's selector resolution through the host-side driver, not a Swift port**. Rejected. A host-side detour for selector resolution brings back the round trip this item exists to remove. The detour would leave no latency win over today's driver.
- **Disable XCUITest quiescence waiting from the start, rather than treating it as a fallback**. Rejected as a starting point. Disabling the wait depends on an undocumented private API. Nobody knows the wait's measured impact until the rest of this design exists and has a trace. A fallback gated on the measured floor defers that fragility until a trace shows its worth.
- **Always re-verify identity after a coordinate tap, not on suspected staleness alone**. Considered, not rejected outright. Always re-verifying is the safer default, and the place to start. Re-verifying adds a second attribute-read round trip after every tap. That round trip gives back part of what unit 2 saves. A staleness heuristic keeps the saving on the common path. One heuristic skips re-verification when no actuation came between resolution and injection. That heuristic matches what the executor already knows about its own timing. Which heuristic is safe enough to use by default needs review before this unit lands. The Progress checklist below tracks the choice as an open question, not a decided design.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

**Sequence status: unblocked.** [BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol.md) reached Implemented, and work began with [#2964](https://github.com/bajutsu-e2e/bajutsu/pull/2964).

- [ ] Port `resolve_unique` selector semantics to Swift. Verify the port against the driver
  conformance suite ([BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite.md)). Run that check once the protocol item's fixture extension lands.
- [x] Add `POST /scenario` to `APIHandler`, accepting a step sequence per the protocol item's stage 4.
- [ ] Decide and document the staleness heuristic for re-verifying identity after a coordinate
  tap. See Alternatives considered. Settle the heuristic before building the tap itself.
- [ ] Build the coordinate-based tap against the resolved frame center, with that heuristic wired in.
- [ ] Extend the [BE-0310](../BE-0310-ios-accessibility-screen-change-readiness/BE-0310-ios-accessibility-screen-change-readiness.md) screen-transition signal to reach the runner process directly. Use the
  signal as the `settled` condition.
- [ ] Move screenshot and tree capture off the critical path. Return both asynchronously with the
  step result.
- [x] Trace a real tap step against this executor and record its per-step wall-clock time here.
  Compare that time against the 200–350 millisecond estimate above.
- [x] If the tap-synthesis floor still matters after the above, weigh disabling
  `waitForQuiescenceIncludingAnimationsIdle:` as a follow-up.
- [x] Once the `roadmap-id` workflow allocates the four ids on `main`, backfill a reciprocal
  `Related` link with [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md), [BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol.md), and [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) (see the same box on [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md)).

**Log**

- 2026-12-15: [#2964](https://github.com/bajutsu-e2e/bajutsu/pull/2964).
  - Adds the three tap routes and the Swift selector port.
  - Adds `POST /scenario` for tap, type, wait, and assert steps.
  - Adds a mode that runs a single tap on the device in one call.
  - On an iPhone Simulator, a tap by selector plus the read after it takes 419 ms under `public`.
    The same pair takes 96 ms under `hid` and 100 ms under `inApp`.
  - The 52 showcase scenarios ran in all three modes on four Simulators. Three are iPhones, on
    the iOS 18.6, 26.5, and 27.3 runtimes. The fourth is an iPad on the 27.3 runtime. The verdicts
    match in all three modes on the 18.6 and 26.5 iPhones. On both 27.3 Simulators, two paste
    scenarios pass under `hid` alone.
  - The summed step time of that suite on the iOS 26.5 iPhone is 180 s under `public`. The sum is
    136 s under `hid` and 146 s under `inApp`.
  - A measurement of disabling the quiescence wait shows no gain. That result closes the last unit
    by decision.
- Open after [#2964](https://github.com/bajutsu-e2e/bajutsu/pull/2964):
  - Unit tests and the showcase suite verify the selector port. The conformance suite does not
    verify the port yet, so its box stays open.
  - A fast route resolves the element again right before the tap. The route reports a handle that
    no longer resolves as stale. The staleness rule for a coordinate tap is still to write down.
  - `hid` returns before the app takes the touch. A read right after a `hid` tap can then see the
    earlier screen. `inApp` answers after UIKit takes the touch.
  - The app's check that UIKit took an `inApp` touch missed one touch in about 200 scenarios. The
    cause is unknown.
  - A fast route sends a tap through XCUITest when the hit point falls outside the element's
    frame. An app turned to landscape gives such a hit point, so a tap there gains no speed.
  - No run on a physical device exists yet.

## References

- [BE-0114 — Driver conformance suite](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite.md)
- [BE-0310 — iOS accessibility screen-change readiness](../BE-0310-ios-accessibility-screen-change-readiness/BE-0310-ios-accessibility-screen-change-readiness.md)
- [BE-0396 — iOS SFSafariViewController tree](../BE-0396-ios-sfsafariviewcontroller-tree/BE-0396-ios-sfsafariviewcontroller-tree.md)
- [`bajutsu/common/drivers/base.py`](../../bajutsu/common/drivers/base)
- [`BajutsuKit/Runner/Sources/XcuitestElementProvider.swift`](../../BajutsuKit/Runner/Sources/XcuitestElementProvider.swift)
