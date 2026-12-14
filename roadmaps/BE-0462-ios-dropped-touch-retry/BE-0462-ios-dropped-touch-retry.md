**English** · [日本語](BE-0462-ios-dropped-touch-retry-ja.md)

# BE-0462 — Detect and re-issue a synthesized touch the iOS Simulator drops

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0462](BE-0462-ios-dropped-touch-retry.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0462") |
| Implementing PR | [#2169](https://github.com/bajutsu-e2e/bajutsu/pull/2169) (Unit 2), [#2267](https://github.com/bajutsu-e2e/bajutsu/pull/2267) (Unit 1 instrument), [#2827](https://github.com/bajutsu-e2e/bajutsu/pull/2827) (Units 3–5), [#2963](https://github.com/bajutsu-e2e/bajutsu/pull/2963) (Unit 1), [#2965](https://github.com/bajutsu-e2e/bajutsu/pull/2965) (Unit 6) |
| Topic | Platform support |
<!-- /BE-METADATA -->

## Introduction

On the iOS Simulator, a touch that XCUITest synthesizes can be dropped before it reaches the app
under test. XCUITest still reports the touch as delivered, so a `tap` step passes having done
nothing. We propose that the XCUITest backend detect each such drop from the Simulator's own log
and re-issue the touch at most twice. A drop that survives both re-issues fails the step with a
reason that names it.

The drop has a single, observable cause. For every synthesized touch, XCUITest's test manager
(`testmanagerd`) attaches a fresh virtual touch digitizer to `backboardd`. `backboardd` is the
Simulator process that routes touches to apps. Now and then, `backboardd` registers that one
digitizer as two services. The touch-down then lands in one service's touch state, and the rest of
the touch lands in the other.

`backboardd` discards the rest of the touch and logs that it did. It then cancels the
half-delivered touch when the digitizer detaches. The app receives a cancelled touch, so no control
fires. Those log lines are a deterministic, per-touch signal. This item turns them into a verdict
for every touch the runner synthesizes.

## Motivation

A dropped touch is a false pass, the most expensive outcome a deterministic gate can produce. The
step that dropped the touch reports success. Whatever the scenario checks next decides whether
anyone notices. A later `wait` that times out turns the drop into a failure that names the wrong
step. A scenario with no later check stays green while it tests nothing.

The drop is not hypothetical. The `app-crash (xcuitest)` CI job runs a scenario that taps a button
that crashes the app, then expects the next step to fail. It failed twice in a row on
[#2154](https://github.com/bajutsu-e2e/bajutsu/pull/2154). The tap on the crash button never reached
the app, so the expected-to-fail scenario passed. In a later run, the `actuation (xcuitest)` job
dropped the tap that opens a tab in `paste_system_alert`. The step's `wait` timed out 20 seconds
later. Every drop we captured shows the same lines in the Simulator's unified log:

| Run | Dropped touch | `backboardd` lines |
|---|---|---|
| 38198619020, attempt 1 | crash button (first tap) | `digitizer event … from unsupported service`, then `skipping event` |
| 38198619020, attempt 2 | crash button (first tap) | `unknown digitizer`, then `skipping event` |
| 38241318813, attempt 1 | `perm` tab (62 s into the run) | `unknown digitizer`, then `skipping event` |

The 82 healthy taps in the third run show none of those lines. The signal and the drop line up one
to one. The full log analysis lives in [#2157](https://github.com/bajutsu-e2e/bajutsu/issues/2157).

The first two runs invite a misreading: that the race is tied to the first touch of a session. It
is not. The third drop came after an earlier warm-up touch, and its digitizer attached in 32 ms. A
warm-up touch cannot prevent the race ([#2160](https://github.com/bajutsu-e2e/bajutsu/pull/2160)
tried one and was closed). Nor can bajutsu avoid synthesizing touches, because XCUITest offers no
other way to drive an app.

Re-issuing a dropped touch is safe. `backboardd` cancels the half-delivered touch when the digitizer
detaches, so the app never sees a completed touch. No control fires, and no gesture recognizer
completes. A second touch cannot double an action that the first one performed, provided two
conditions hold:

- Each verdict covers one synthesized touch.
- The drop precedes that touch's first delivered event.

The design below guarantees the first condition. Unit 1 measures the second. A continuous
recognizer can report `.changed` before the cancel, which leaves travel that a re-issue would add
to. The pan behind `/swipe`, `/scroll`, and the picker drags is such a recognizer, as are the pinch
and rotate behind `/gesture`.

Until Unit 1 shows that a drop never lands mid-drag, the driver re-issues two kinds of touch:
`/tap` and `/systemAlert/tap`. Both are discrete. A continuous gesture whose verdict is `dropped`
fails the step by name instead.

One limit remains. A control that acts on touch-down rather than touch-up (for example, a
`UIControl` wired to `.touchDown`) has already received the down when a tap drops. A re-issue would
repeat its action. The design accepts that limit because standard controls act on touch-up, and
records it.

The change should be visible in two places once it ships. A run's evidence records each re-issued
touch against the actuation that needed it. And the false passes above stop recurring across
repeated iOS CI runs: `app-crash (xcuitest)` no longer passes with the crash button untapped.

## Detailed design

### Scope

Every runner endpoint that synthesizes a touch is in scope. That covers the following:

- `/tap`, by handle, by point, with a tap count, and as a long press
- `/gesture` (pinch and rotate)
- `/swipe`
- `/scroll`
- the picker-wheel adjustment
- the system-alert button tap

Typing goes through key events, not the touch digitizer, and stays out of scope.

Two existing behaviors would put more than one touch inside one verdict. The design removes or
contains both.

First, `/gesture` actuates a pinch or rotate inside the runner up to four times (three re-issues)
when a scenario sets `BAJUTSU_GESTURE_RETRY=1`. Unit 4 retires that loop once the driver's re-issue
covers `/gesture`. That happens after Unit 1 shows that a dropped pinch or rotate emits the drop
lines and never lands mid-gesture. Until then the loop stays, each of its attempts gets its own
markers, and the verdict covers the last attempt alone.

Second, the runner's interruption monitor taps an alert button or swipes away a notification banner
in the middle of an outer actuation. Those touches get markers of their own, described below.

Detection covers every endpoint above. Until Unit 1 clears the continuous gestures, the driver
re-issues the discrete touches alone: `/tap` and `/systemAlert/tap`. A `/tap` with a tap count above
one (a double tap) is the exception. Its verdict covers the whole window, so one of its taps may
already have reached the app, and a re-issue would act once more. A dropped double tap therefore
fails at once, as a continuous gesture does. A single tap and a long press are re-issued.

The picker-wheel adjustment may synthesize multiple drags in one call. Its drags are continuous, so
the adjustment follows the continuous rule above. If Unit 1 clears them, re-issuing the adjustment
is safe. The call targets a value, and a second adjustment toward the same value changes nothing
that the first one already set.

The mechanism runs on every iOS Simulator run with the XCUITest backend, with no configuration. A
false pass happens where nobody is looking for it, so the protection cannot wait for someone to opt
in. A physical device stays out of scope. Its unified log does not reach the host the same way, and
no drop has been observed there.

### The runner marks each synthesis

Each in-scope handler in the runner (`BajutsuKit/Runner/Sources/XcuitestElementProvider.swift`)
writes `os_log` lines around its touch synthesis. The lines go to a dedicated subsystem and
category:

```
bajutsu.synthesis begin <nonce>/<id>
bajutsu.synthesis end <nonce>/<id>
bajutsu.synthesis fence <nonce>/<id>
```

`<id>` is a counter the runner owns, unique for the life of the runner process. Each marker carries
a nonce that the runner generates at startup (`<nonce>/<id>`). The environment may respawn a runner
inside one device session, after a crash or once the warm-reuse budget is spent. The nonce keeps the
ids of the new runner from colliding with the previous runner's ids in the same stream.

The interruption monitor wraps each of its own touches in the same pair of markers, with an id of
its own. Its markers therefore nest inside the window of the outer actuation it interrupted.

The reply of each in-scope endpoint gains an optional `synthesisId` field
(`BajutsuKit/Sources/BajutsuRunner/openapi.yaml`). The runner also returns drained `labels` and
`banners` in some replies: the `/interruptionPolicy/drain` reply, and the `tap` and `resolveAlerts`
replies that fold the same store in. In each of them, the runner adds parallel arrays, as
`tappedAlerts` already does. Each array holds, per entry, the synthesis ids of the monitor touches
behind that entry.

A reply without the field means the runner never synthesized the touch (a stale handle, for
example). The driver then has nothing to verify.

### The host watches the Simulator's log

The XCUITest environment (`bajutsu/common/platform_lifecycle/environments/xcuitest/`) starts one
`xcrun simctl spawn <udid> log stream` process per device session, next to the runner. The process
filters to the runner's subsystem and to `backboardd`'s `TouchEvents` category. The `deviceLog`
evidence capture already builds the same command (`device_log_cmd` in
`bajutsu/common/evidence/intervals/_functions.py`).

A parser turns the stream into a small table. The table holds the begin and end time of each
synthesis id and the time of each drop line.

The parser attributes each drop line to the innermost window open at its timestamp. A dropped
monitor touch therefore never marks the outer actuation as dropped.

The parser classifies one `backboardd` message as a drop:

- `didn't see a previous touch down or range-in event … skipping event`

Two neighboring messages, `unknown digitizer` and `from unsupported service`, accompany a drop but
do not prove one. Unit 1 recorded a touch that logged `unknown digitizer` and still reached the app
in full. Re-issuing that touch would perform its action twice.

### A verdict for each synthesis

After an in-scope endpoint replies with a `synthesisId`, the driver asks the monitor for the
verdict on that id. The monitor waits for the id's end marker. The wait is a condition wait with a
bound of 30 seconds, never a fixed sleep. The monitor then answers with one of three verdicts:

| Verdict | Meaning | Driver response |
|---|---|---|
| `delivered` | No drop line between the id's begin and end markers, and the stream has since produced a line stamped after the end marker, so no drop line for the window is still in flight. | Continue. |
| `dropped` | At least one drop line inside that window. | Discrete touch: re-issue the same request. Continuous gesture: fail the step by name, unless Unit 1 clears it. |
| `unverified` | The end marker, or a later-stamped line, did not arrive within the bound. | Continue, and record the verdict. |

The runner emits a fence marker right after each end marker, so a later-stamped line always follows.

An `unverified` verdict leaves the run behaving as it does today, so a stalled log stream can never
fail a healthy scenario. The bound comes from Unit 1, where the fence marker's arrival lag reached
22 seconds.

A monitor that never worked is a separate case. The runner emits a startup marker when it begins
serving. If the stream does not deliver that marker within the bound, the run fails naming the
monitor. The cause may be a `log stream` process that failed to spawn or died, or a predicate that
matches nothing on a new iOS version. Passing every touch as `unverified` instead would silently
restore the false passes above.

The driver does not re-issue a dropped monitor touch. The banner swipe already confirms clearance
before it claims the interruption, and it declines when it cannot confirm. Suppose an alert that the
monitor claimed is still up. XCUITest then re-invokes the monitor on the next interaction, so a
dropped alert press is pressed again.

The report is what changes. The run marks an alert answer or a banner dismissal as unconfirmed when
every touch the monitor synthesized for that showing was dropped, and in no other case. The run
therefore never claims an answer the app did not receive.

### Re-issue, then fail by name

`XcuitestDriver` (`bajutsu/common/drivers/xcuitest/xcuitest_driver.py`) re-issues a `dropped`
discrete request (`/tap` with one tap or a long press, and `/systemAlert/tap`) at most twice. Each re-issue goes through the same
path as the original. That path includes the handle re-resolution that a `stale` reply already
triggers ([BE-0289](../BE-0289-xcuitest-stale-handle-reresolve/BE-0289-xcuitest-stale-handle-reresolve.md)).

A third `dropped` verdict raises a new `TouchNotDelivered` error. Its reason names the Simulator
race, not the selector, so the failure is not mistaken for a missing element. A continuous gesture
whose verdict is `dropped` raises the same error at once, without a re-issue, unless Unit 1 has
cleared it. So does a dropped double tap, for the reason given under Scope.

Each actuation record in the run's evidence gains the verdicts it went through. A re-issued tap
shows up in the report with its drop, not as an ordinary tap.

### Prime directives

- **AI never judges.** The verdict comes from fixed log messages and timestamps, with no large
  language model (LLM) anywhere on the path.
- **Determinism first.** The monitor waits on a condition, the end marker, with a bound. The bounded
  re-issue mirrors [BE-0289](../BE-0289-xcuitest-stale-handle-reresolve/BE-0289-xcuitest-stale-handle-reresolve.md)'s bounded stale-handle retry.
- **App-agnostic.** The signal comes from `backboardd` and the runner, never from the app under test.

### Work breakdown

1. **Measure the marker path on the CI host.** Emit the markers from a throwaway runner build and
   record the following on the iOS CI host:
   - The delay between an end marker and its arrival on the host. This number sets the bound.
   - Whether `backboardd` lines ever arrive after a later runner marker. This result decides
     whether the verdict may compare arrival order or must compare timestamps.
   - The lag of a `backboardd` line relative to its own timestamp, and whether logd ever delivers a
     `backboardd` line after a runner line stamped later than it. If it does, a fence alone cannot
     close the window, and the design must be revisited before Unit 3.
   - Whether a dropped two-finger pinch or rotate emits the same `backboardd` lines.
   - Whether a drop can follow a delivered touch-down mid-drag, for the swipe, scroll, picker drag,
     pinch, and rotate. That result decides whether continuous gestures join the re-issue.
2. **Runner markers and `synthesisId`.** Add the `os_log` markers, each carrying the startup nonce,
   to every in-scope handler and to the interruption monitor's touches. Emit a fence marker after
   each end marker and a startup marker when serving begins. Add the optional `synthesisId` field to
   `openapi.yaml` and to each in-scope reply. Add the monitor touches' ids, as parallel arrays, to
   every reply that drains `labels` and `banners` (`/interruptionPolicy/drain`, `tap`,
   `resolveAlerts`). While the `BAJUTSU_GESTURE_RETRY` loop stays, give each of its attempts its own
   markers, and have the reply carry the last attempt's id. Cover the id counter and the reply field
   in `swift test`.
3. **Host log monitor.** Start and stop the `log stream` process with the device session, parse it,
   and answer verdicts. Attribute each drop line to the innermost window. Report a monitor answer
   as unconfirmed when every touch it synthesized for that showing was dropped, and in no other
   case. Fail the run naming the monitor when the startup marker does not arrive within the bound.
   Cover the parser, the nesting, all three verdicts, and the dead monitor in the fast suite with a
   recorded stream.
4. **Driver re-issue and `TouchNotDelivered`.** Check the verdict after each in-scope actuation.
   Re-issue a discrete touch at most twice, and raise the new error after that. Fail a continuous
   gesture whose verdict is `dropped` at once with the same error, unless Unit 1 cleared it. Record
   the verdicts in the actuation evidence. Cover the retry bound and the error in the fast suite
   with a fake monitor. Once Unit 1 has shown that a dropped pinch or rotate never lands
   mid-gesture, extend the re-issue to `/gesture`, retire the `BAJUTSU_GESTURE_RETRY` loop, and drop
   the opt-in and its comment from `demos/showcase/scenarios/gestures_multitouch.yaml`. Until then
   the loop and the opt-in stay.
5. **Documentation.** Describe the verdicts, the re-issue, and the new error in `docs/` and its
   `docs/ja/` mirror. Describe them in `DESIGN.md` or `docs/architecture.md` too, wherever the
   XCUITest actuation path appears.
6. **Verify on CI.** Confirm that repeated `app-crash (xcuitest)` and `actuation (xcuitest)` runs
   record re-issues instead of false passes or misattributed timeouts.

## Alternatives considered

| Alternative | Why not |
|---|---|
| A warm-up touch before the runner serves | The race is not tied to the first touch. [#2160](https://github.com/bajutsu-e2e/bajutsu/pull/2160) built the warm-up, and a later tap in the same CI run still dropped. |
| Correlate by host time, plus a fixed grace period | A fixed wait breaks prime directive 2. A slow host could also deliver the drop line after the grace period ends, so the drop would go unseen. |
| Check the log once per step, at the step boundary | Cheaper per touch, but the drop surfaces after later actuations have run. Re-issuing the touch at that point is no longer safe, so the step could only fail. |
| Fail on a drop, without re-issuing | Removes the false pass but keeps a flake in every scenario the race hits. The re-issue is safe, because the app received a cancelled touch. |
| Record drops in the evidence only | Leaves the false pass in place; the drop becomes visible only to someone who reads the evidence after a run. |
| An opt-in configuration switch | The false pass happens where nobody expects it, so an opt-in protects only users who already know about the race. |
| Treat a dead monitor like a per-touch `unverified` | It would silently remove the whole protection while every run stays green. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — measure the marker path on the CI host
  - Closed without seeing a dropped pinch or rotate. A drag showed that a continuous touch drops
    after its touch-down is delivered, so no continuous gesture joins the re-issue, and which drop
    lines a two-finger gesture logs no longer decides that scope.
- [x] Unit 2 — runner markers and `synthesisId`
- [x] Unit 3 — host log monitor
- [x] Unit 4 — driver re-issue and `TouchNotDelivered`
- [x] Unit 5 — documentation
- [x] Unit 6 — verify on CI

Log:

- [#2169](https://github.com/bajutsu-e2e/bajutsu/pull/2169) — Unit 2. The runner now marks every touch it synthesizes; nothing reads the markers yet.
  - A new `SynthesisLedger` writes the `begin`, `end`, and `fence` markers from the `BajutsuRunner`
    package. It also writes a `serving` marker once the socket binds. The markers go to the unified
    log under subsystem `bajutsu.runner` and category `synthesis`. Their level is `.notice`, which the
    unified log persists, so a later `log show` extract keeps them.
  - A touch that throws, or raises an `NSException`, mid-interaction never reaches its end marker.
    `mark` writes an `abort` marker for a Swift throw. For a raise, the catching handler writes an
    `abort` marker for each window left open, innermost first. The design names no such marker.
    Without one, a window could stay open in the stream for good.
  - Each touch endpoint's reply carries the optional `synthesisId`. The drained interruption records
    gain `tappedSynthesisIds` and `bannerSynthesisIds`. The two arrays run parallel to `labels` and
    `banners`.
  - The CI diagnostics' guest unified-log extract now selects the runner's subsystem. The markers
    land beside `backboardd`'s lines in that extract. Unit 1 can measure the marker path from those
    artifacts instead of from a throwaway build.
  - The code differs from the design in four places:
    - One window covers the whole picker call. XCUITest drives the wheel inside a single
      `adjust(toPickerWheelValue:)` call, so the runner cannot mark each drag.
    - No separate `resolveAlerts` reply exists. The fold rides on `GET /elements?resolveAlerts=` and
      `/systemAlert/resolve`.
    - A resolving read presses alert buttons as well. Its presses carry ids on their records, like
      the interruption handler's presses.
    - A banner's id list names the swipe the runner made for it. That swipe need not be what
      cleared the banner. A banner that outlasts the swipe and goes on its own still carries the
      swipe's id. A banner the runner never swiped carries an empty list.
  - A re-press of an answered showing adds its id to that showing's entry while the entry is still
    undrained. A re-press after the drain has no entry left to extend. Unit 3 decides whether that
    gap matters for an "unconfirmed" answer.
- [#2267](https://github.com/bajutsu-e2e/bajutsu/pull/2267) — Unit 1, instrument only. Every iOS
  CI job now records what Unit 1 measures. The numbers themselves wait for enough runs, so the box
  stays open.
  - The `collect-ios-diagnostics` action's `start` phase runs
    [`scripts/synthesis_stream_record.py`](../../scripts/synthesis_stream_record.py). The script
    streams the guest log for the runner's markers and for `backboardd` and `testmanagerd`. It stamps
    each event with its arrival on the host. `collect` stops it. The file stays on green jobs too,
    because the arrival lag comes from every touch, not just from failing ones.
  - The recorder restarts a stream that ends mid-job, as a lane that reboots the device ends it.
    Every session starts and ends with a `meta` record. The report turns an empty recording, a
    restart, or an unreadable line into a warning, so a broken recording never reads as a run
    without drops. A window with no end marker takes no drop lines, and the report lists them apart.
  - [`scripts/synthesis_stream_report.py`](../../scripts/synthesis_stream_report.py) reads any number
    of those recordings. It reports three things:
    - the arrival lag per marker kind and for `backboardd`
    - the `backboardd` lines that arrived behind a later-stamped runner line
    - every drop line with its category

    It also attributes each drop line to the innermost window open at its timestamp, and prints
    every line inside each dropped window. It lists a drop line that no window covers apart.
  - The recorder takes `backboardd` whole, not just the design's `TouchEvents` category, and the
    report counts the drop lines' categories. Unit 3 can then pick its predicate from data. The CI
    guest `log show` extracts held no `TouchEvents` lines at all, which prompted this.
  - A local smoke run on a fresh iOS 27 Simulator recorded 410 `backboardd` events. During an app
    launch their arrival lag was 0.013 s at p50 and 1.4 s at p95. That run synthesized no touch, so
    it says nothing yet about the markers or about drops.
  - The first CI recording came from this PR's own `actuation (xcuitest)` job, run
    [41047132384](https://github.com/bajutsu-e2e/bajutsu/actions/runs/41047132384). That host had
    degraded: a video stall, a failed cold runner spawn, and a Simulator reboot. One run settles
    nothing, but four facts are worth carrying to the next ones:
    - It recorded 62 synthesis windows and one drop. The drop was the first touch of a runner
      session, with `unknown digitizer` and `skipping event` inside its window. Every drop line was
      in category `TouchEvents`, so the design's category holds.
    - `already have a main display digitizer` and `cancel -- digitizer did disappear` appeared in
      all 62 windows, delivered touches included. Neither line marks a drop.
    - Three `backboardd` lines arrived behind a later-stamped runner line, by up to 28 ms. None was
      a drop line. The count is not zero, though, and Unit 1 says that case must send the design
      back before Unit 3.
    - The end marker's arrival lag reached 2.3 s at p99. `backboardd` lines lagged 35 s at p95, on
      a host that was evidently starved.
- [#2827](https://github.com/bajutsu-e2e/bajutsu/pull/2827) — Unit 1, measurement over 327 recordings from 30 iOS CI runs, 5,863 synthesis windows. The box
  stays open, because no drop landed on a continuous gesture and none of the recordings answers
  whether one can drop mid-drag.
  - The end marker's arrival lag was 10 ms at p50, 1.2 s at p95, and 22 s at most.
  - 81 `backboardd` lines arrived behind a later-stamped runner line. No drop line was among them:
    all 57 arrived ahead of their window's fence. Of the other `TouchEvents` lines inside a window,
    14 of 78,221 arrived after it.
    The fence stays. A drop line that arrived late would leave the run behaving as it did before.
  - Eight windows held a line of the design's three kinds. Seven were drops and held `skipping event`.
    The eighth held `unknown digitizer` alone, and the app received the whole tap. The drop rule now
    requires `skipping event`.
- [#2827](https://github.com/bajutsu-e2e/bajutsu/pull/2827) — Units 3 to 5. `TouchMonitor` streams the log and `XcuitestDriver` re-issues or raises
  `TouchNotDelivered`. The code differs from the design in four places:
  - The stream lives as long as one runner rather than one device session, so a reboot between
    runners cannot leave a dead stream behind.
  - A stream that dies mid-run fails the run, as a stream that never showed the startup marker does.
  - A `handleSystemAlert` step does not take an interruption monitor press whose every touch
    dropped as its answer while the alert is still up. XCUITest's monitor may press the alert again
    on a later query, after the step drained the dropped press, and the runner records no entry for
    that re-press. The step therefore remembers the dropped press of its own button and passes once
    a later read finds no alert up.
  - A dropped double tap fails at once instead of being re-issued, because one of its two taps may
    already have reached the app.
- [#2963](https://github.com/bajutsu-e2e/bajutsu/pull/2963) — Unit 1 result, and two findings from 100 recordings taken after #2827, covering 1,622 touches. One
  conformance drag
  ([run 48899067770](https://github.com/bajutsu-e2e/bajutsu/actions/runs/48899067770)) logged
  170 `skipping event` lines.
  - The app received the touch-down, no movement followed, and the finger stayed down for about
    2.8 seconds until the cancel. Continuous gestures therefore stay out of the re-issue.
  - The drag did not raise `TouchNotDelivered`, and the test passed. The recorded lines replay to
    `dropped`, so what the live stream delivered is the open question. The monitor now keeps a
    journal beside the runner log to answer it. Unit 6 stays open until this is explained.
  - A long press now fails instead of being re-issued, which departs from the design. A finger held
    by a dropped touch can fire the app's long press before the cancel, so a second send could act
    twice. This is inferred from the drag above, not observed on a long press.
- [#2965](https://github.com/bajutsu-e2e/bajutsu/pull/2965) — Unit 6. The missed drag is explained. The test suite's autouse stub replaced `TouchMonitor`
  in the on-device pytest lanes too. `conformance (xcuitest)` and `fault-injection (xcuitest)`
  therefore judged every touch `delivered`. An on-device test now keeps the real monitor.
  - The `actuation (xcuitest)` and `app-crash (xcuitest)` jobs run the CLI, so the stub never
    reached them. Six runs of each since #2827 had artifacts.
  - In `actuation`, one tap was dropped ([run 48337401186](https://github.com/bajutsu-e2e/bajutsu/actions/runs/48337401186)). The driver recorded the drop,
    sent the tap again, and the step passed.
  - `app-crash` saw no drop, so it did not exercise the re-issue. All six runs failed by naming the
    crash, with no misattributed timeout.
- Two limits remain. The startup marker proves that the stream sees the runner, not that it sees
  `backboardd`, so a renamed message or category would pass every touch as `delivered`. A re-press
  made after its showing's record was drained is not added to that record, which then stays
  `unconfirmed` in the report, even when the step passed on the alert going away.

## References

- [#2157](https://github.com/bajutsu-e2e/bajutsu/issues/2157) — the issue, with the unified-log
  analysis of every captured drop.
- [#2160](https://github.com/bajutsu-e2e/bajutsu/pull/2160) — the warm-up-touch attempt, closed
  once a later dropped tap refuted it.
- [#2154](https://github.com/bajutsu-e2e/bajutsu/pull/2154) — where the `app-crash (xcuitest)`
  false pass first appeared.
- [BE-0289](../BE-0289-xcuitest-stale-handle-reresolve/BE-0289-xcuitest-stale-handle-reresolve.md) —
  the bounded stale-handle retry that this item's re-issue mirrors.
- [BE-0361](../BE-0361-ios-ci-simulator-diagnostics/BE-0361-ios-ci-simulator-diagnostics.md) — the
  CI diagnostics that captured the unified logs this item relies on.
