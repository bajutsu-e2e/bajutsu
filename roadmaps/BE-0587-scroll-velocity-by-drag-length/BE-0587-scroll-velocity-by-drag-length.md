**English** · [日本語](BE-0587-scroll-velocity-by-drag-length-ja.md)

# BE-0587 — Choose the iOS scroll drag velocity from the drag length

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0587](BE-0587-scroll-velocity-by-drag-length.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **In progress** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0587%22) |
| Implementing PR | [#3147](https://github.com/bajutsu-e2e/bajutsu/pull/3147) (units 1–3, 5, 6), [#3274](https://github.com/bajutsu-e2e/bajutsu/pull/3274) (unit 4, CI stability) |
| Topic | Driver & backend architecture |
| Related | [BE-0326](../BE-0326-scroll-to-element/BE-0326-scroll-to-element.md), [BE-0329](../BE-0329-scroll-observed-motion-decisions/BE-0329-scroll-observed-motion-decisions.md), [BE-0400](../BE-0400-scroll-step-amount/BE-0400-scroll-step-amount.md), [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md), [BE-0409](../BE-0409-step-latency-ios-device-executor/BE-0409-step-latency-ios-device-executor.md), [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md) |
<!-- /BE-METADATA -->

## Introduction

The iOS runner drags every `scroll` step at one fixed speed of 200 points per second. That speed sits at the slow end of the gesture's safe range. It costs a full-size step 2.6 seconds of drag. This item lets the runner choose the speed from the length of the drag. A long drag then travels at 300 points per second, and a short drag keeps 200.

On the iPhone 17 Pro Simulator, a 0.6 step of 524 points falls from 3.02 to 2.13 seconds. Its realized travel stays the same. The scenario that scrolls to an off-screen notice takes four such gestures. It saves about 3.5 seconds of its 13.3.

The runner owns the choice. The orchestrator keeps asking for a fraction of the viewport, and the wire API stays unchanged. A new setting, `driver.runner.scrollVelocity`, pins one fixed speed. The setting gives an escape hatch and a measurement tool for each device class.

## Motivation

### What a scroll step costs

Scrolling is the largest single cost in the showcase suite. Three runs on an iPhone 17 Pro Simulator (iOS 27.3) spent 16 of 30 step seconds scrolling. The scenario "scroll to an off-screen notice and open it" takes 13.3 seconds for four swipes. That is 3.2 seconds per gesture. An action-sheet scroll with one gesture takes 3.5 seconds. The times match under all three tap synthesis modes, so the tap route plays no part.

The cost is the drag. Each full step asks for 0.6 of an 874-point viewport, which is 524 points. At 200 points per second, the drag alone takes 2.62 seconds. The device log shows the last pointer move at 2.72 seconds. The press before the drag adds 0.1 second, and the call adds about 0.3 second. The drag accounts for 79 percent of the step.

Splitting the distance into more swipes does not help. Drag time is the distance divided by the speed, whatever the swipe count. Each extra swipe adds about 0.4 second of press and call overhead. The speed is the lever.

The runner's `scrollVelocity` comment put this cost at about 0.9 second per full step. The drag at the default speed measures 2.62 seconds. That is about 1.7 seconds more. This item removed the comment with the constant. Issue #3096 still tracks the same correction in the docs.

### Why the speed is 200 today

[BE-0400](../BE-0400-scroll-step-amount/BE-0400-scroll-step-amount.md) fixed the speed at 200 points per second, with a 0.1-second press and no hold. A drag traversed fast enough lifts with momentum, and the scroll view then flings past the endpoint. The fling made realized travel exceed the request by 133 to 225 points. It also made the scroll non-deterministic. At 200 and at 100, every step from 17 to 525 points came back 10 points short with no scatter.

That item also found that one speed can fling a short drag and spare a long one. It named "varying the speed with the drag length" as the preferred correction. It shipped one speed, set where the shortest drag holds. Nothing yet showed how speed and length interact.

### What the speed and length sweep shows

We swept six speeds from 200 to 500 points per second. We swept thirteen step sizes from 0.02 to 0.8 of the viewport, which are drags of 17 to 699 points. Each cell ran three or four repeats on a freshly reset list. The travel came from the element tree, as in [BE-0400](../BE-0400-scroll-step-amount/BE-0400-scroll-step-amount.md). The rows and the harness are in the [`misc/`](misc/) directory of this item.

The table marks a length "ok" when every repeat met the tolerance of the realized-travel case. It marks "fling" when a repeat travelled at least 80 points more than the request. A clean drag stops about 10 points short, so 80 points is far outside the noise. A fraction such as 1/4 counts the flung repeats.

| Drag length (pt) | 200 | 300 | 350 | 400 | 450 | 500 |
|---|---|---|---|---|---|---|
| 17 | ok | fling | – | fling | – | fling 2/3 |
| 26 | – | ok | fling | fling | fling | – |
| 35 | – | fling | fling | fling | fling | – |
| 44 | ok | ok | fling | fling | fling | fling |
| 52 | – | fling 1/4 | – | fling | – | – |
| 66 | – | ok | ok | fling | fling | – |
| 87 | ok | ok | fling | ok | fling | fling |
| 109 | ok | ok | – | ok | – | fling |
| 175 | ok | ok | ok | ok | ok | fling |
| 262 | ok | ok | ok | ok | fling | fling |
| 393 | ok | ok | ok | ok | ok | ok |
| 524 | ok | ok | ok | ok | fling 1/3 | fling |
| 699 | ok | ok | ok | ok | ok | – |

Three facts follow from the table.

- **The safe speed rises with the drag length.** Speed 400 is clean from 87 points up. Speed 300 is clean from 66 points up. Speed 200 is clean from the shortest drag measured. A long drag has the most to gain, because drag time grows with length.
- **The boundary has gaps.** Speed 300 flings at 35 points and holds at 26 points. Speed 450 holds at 175 points and flings at 262 points. Two clean cells do not give a threshold. A run of clean neighbours earns trust. An edge needs a margin above its last fling.
- **Speed 400 is the ceiling on this device.** Speeds 350 and 450 fling at lengths where 400 holds. Speed 500 flings at nearly every length. A continuous speed function would sample speeds that nobody measured.

Drag time follows the speed as expected. The call time in seconds, from the same rows:

| Drag length (pt) | Speed 200 | Speed 300 | Speed 400 |
|---|---|---|---|
| 175 | 1.32 | 0.98 | 0.86 |
| 262 | 1.74 | 1.28 | 1.1 |
| 524 | 3.05 | 2.13 | 1.71 |

A drag under 100 points gains little, so those drags keep speed 200.

### The outcome to check

After this ships, a 0.6 step on the measured device takes about 2.1 seconds instead of 3.02. Its realized travel stays inside the existing realized-travel tolerance. The scenario with four swipe gestures takes about 3.5 seconds less on its median. The driver conformance suite shows zero flings at the lengths on each side of the band edge.

### What we have not established

The sweep covers one device model, one iOS version, and one machine. A Simulator on a hosted CI runner renders in software, and this machine does not. A fling depends on the speed estimate at lift. That estimate depends on how touch events reach the scroll view. The path differs between a Simulator and a physical device. It may also differ between an iPhone and an iPad. We treat the bands as provisional. The measurement plan below settles them per device class.

## Detailed design

### The velocity function

The runner picks the speed of a scroll drag from its length in points. It computes the length from the `from` and `to` coordinates of the request. The function has two bands.

| Drag length | Speed (pt/s) |
|---|---|
| Under 150 pt | 200 |
| 150 pt and over | 300 |

The 300 band starts at 150 points. The last fling at speed 300 sits at 60 points, so the edge keeps a margin of 2.5 times. Speed 300 was clean at every measured length from 66 points up. A clean run thus precedes the edge. An earlier draft used speed 400 from 175 points. *What the device classes showed* says why.

The function stays in the runner, which already receives both endpoints. The property belongs to the iOS touch pipeline. It names the finger speed that leaves the scroll view at rest. The orchestrator stays unaware of it and keeps requesting a fraction of the viewport.

The edge is in points, not in a fraction of the viewport. A fling depends on finger speed and on the time the finger travels. Neither scales with the screen. Unit 4 checks this assumption on a tablet-sized viewport. There, the same 0.6 step is far longer than any length measured here.

### What stays unchanged

The orchestrator sends the same `from` and `to` coordinates to the runner, as today. The reply and the `Driver.scroll` contract do not change. The handler keeps its 0.6 step fraction and its 0.125 floor. The `xcuitest_live` driver passes a drag duration, not a speed. It falls outside this item.

The `/scroll` description in `openapi.yaml` still describes a hold before lift that no longer exists. Unit 2 rewrites the description to state the speed rule.

Unit 2 also moves the comment's rationale to `ScrollVelocity.swift`, with the bands.

### Escape hatch

```yaml
targets:
  showcase-swiftui:
    driver:
      runner:
        scrollVelocity: 200
```

`scrollVelocity` is an optional positive number of points per second under `driver.runner`. When set, the runner uses it for every scroll drag and skips the bands. The value reaches the runner through its launch environment, the way `tapSynthesis` does. An omitted key means the bands apply.

The key has two uses. A device class where the bands fail the conformance suite pins 200 and loses nothing it had. A measurement run sweeps speeds without a scratch build of the runner. [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md) unit 9 would otherwise need such builds. The setting lives in target config and never in per-app code.

Values above 300 fling on the measured devices. The reference page for the key says so and names the 300 ceiling.

### The no-fling guarantee per band

The realized-travel case from [BE-0400](../BE-0400-scroll-step-amount/BE-0400-scroll-step-amount.md) already runs in `tests/driver_conformance.py`. It measures steps of 0.05, 0.125, and 0.6. It fails any backend whose travel departs from the request by more than the tolerance. Unit 3 extends the case in two ways.

- It adds steps on both sides of the band edge. It derives their fractions from the viewport that the run reports. On every device class, one step then falls below 150 points and two fall above.
- It repeats the two edge steps and the 0.6 step five times each. That catches a misplaced band. The sweep and the stability rule cover a fling as rare as 1 in 20.

The on-device `conformance (xcuitest)` job runs the case on the CI Simulator. A physical device and an iPad run the same case by hand through the harness in `misc/`. Unit 4 records the results.

### What an overshoot costs

A fling travels past the request. A step shorter than the viewport still shows every newly exposed row on screen at the next read. The target cannot slip past between two reads. A fling of that kind costs the determinism of the position, and the stop condition stays correct.

A step that travels a full viewport trips the overshoot detection of [BE-0329](../BE-0329-scroll-observed-motion-decisions/BE-0329-scroll-observed-motion-decisions.md). The recovery halves the fraction until it reaches its floor.

On the measured viewport, the first halved drag of 262 points keeps the fast speed. The second halved drag of 131 points falls into the lower band. The recovery needs no change. It reaches the slower band on its own.

### Measurement plan and go/no-go

Unit 4 runs the sweep of this item with `scrollVelocity` set per run. The device classes are:

- an iPhone Simulator on the maintainer's machine, which the table above covers for iOS 27.3;
- the Simulator image on the CI runner, which renders in software;
- a physical iPhone;
- an iPad Simulator, for the long-drag extrapolation;
- an iPhone with a smaller viewport, for the short-drag side.

Each class runs speeds 200, 300, and 400 over step sizes from 0.03 to 0.8. Each cell gets at least ten repeats. The go/no-go rules follow.

| Rule | Go | No-go |
|---|---|---|
| No fling | Every repeat at or above the edge lands inside the realized-travel tolerance | Any fling at or above the edge: raise the edge until the clean run holds, or pin 200 for that class |
| Edge margin | The edge sits at least twice the longest length that flung at the fast speed | A smaller margin: raise the edge |
| Time saved | A 0.6 step takes at most 2.2 seconds, and the four-gesture notice scenario gains at least 3 seconds on a median of five runs | A smaller gain: defer the item, because the risk buys too little |
| Stability | The `conformance (xcuitest)` job passes 20 consecutive runs | Any fling in those runs: raise the edge or defer |

The scenario times come from the [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md) benchmark command. Unit 9 of that item records the onset of overshoot by drag speed. This item reuses its method.

### What the device classes showed

The sweep ran on leased Simulators through the `scrollVelocity` setting. The rows are in [`misc/device-classes/`](misc/device-classes/), and the harness is [`misc/device_class_sweep.py.txt`](misc/device_class_sweep.py.txt). Each cell holds 10 to 30 repeats.

| Device | Longest fling at 400 | Longest fling at 300 | Flings at 200 |
|---|---|---|---|
| iPhone 17 Pro, iOS 26.5 | 231 pt | 60 pt | none |
| iPhone 17 Pro, iOS 27.3 | 220 pt | 60 pt | none |
| iPhone SE (3rd generation), iOS 18.6 | 231 pt | 60 pt | none |
| iPad Pro 13-inch (M4), iOS 26.5 | 420 pt | none (35, 52, and 60 pt not measured) | none |

The first sweep in *Motivation* called speed 400 clean from 87 points. It had no step between 175 and 262 points. Drags of 200 and 220 points flung in most repeats. The margin rule puts an edge for speed 400 at 840 points. No default phone step is that long, so speed 400 would save nothing on a phone.

Speed 300 held in every repeat from 66 points up, over 1,050 drags. An edge at 150 points is 2.5 times its longest fling. A 524-point step takes 2.13 seconds instead of 3.02. The four-gesture notice scenario ran ten times per side, alternating, on the iOS 27.3 Simulator. Its median `scroll` step fell from 13.27 to 9.77 seconds. The report is [`misc/notice-scenario-bench.md`](misc/notice-scenario-bench.md).

The time rule first asked for a step within 2.0 seconds and a 4-second gain. Speed 300 cannot meet either. The maintainer relaxed the rule to 2.2 seconds and 3 seconds. The edge keeps its full margin, and a third of the drag time still goes away.

The CI Simulator met the stability rule. The `conformance (xcuitest)` job completed 46 times, and the last 37 passed in a row. No drag flung. One earlier run had a 0.6 step that fell 280 points short. That step missed the realized-travel tolerance that the no-fling rule asks for. The rule thus stays open for the CI Simulator, and [#3272](https://github.com/bajutsu-e2e/bajutsu/issues/3272) tracks the step. See [`misc/ci-conformance-runs.md`](misc/ci-conformance-runs.md) for each run.

Two measurements remain: a physical iPhone and the speed sweep on the CI image. The conformance job measures the shipped bands, so it does not replace the sweep.

### Not in this item

- **A fast-then-slow profile.** The finger would drag fast for most of the distance and slow near the end. It would then lift at low speed. XCUITest, Apple's UI-test framework, offers no such profile. The profile needs a custom touch event path. That path means private API on the Simulator and a refusal on a physical device. Lift speed decides a fling, so control over it could beat the gain of this item. The risk is the maintenance cost that the private routes of `hid` tap synthesis already carry.
- **Scrolling through the `hid` route.** The `hid` tap route sends touch events straight into the Simulator. A scroll could take that route. It would control lift speed the same way. The route works on the Simulator alone. It repeats the risk above.
- **Android.** The adb driver already pans at a fixed 550 device pixels per second. This item does not measure whether a length-dependent speed helps there.
- **Fewer, longer gestures.** Each gesture costs about 0.4 second beyond its drag. A larger `amount` would trim that cost. [BE-0400](../BE-0400-scroll-step-amount/BE-0400-scroll-step-amount.md) shows that a step near a full viewport trips the overshoot detection by construction.

### Work breakdown (`MECE`)

Mutually Exclusive, Collectively Exhaustive (`MECE`) units of work follow.

1. **The `scrollVelocity` setting.**

   Add the optional key to the iOS runner config model with a positive-number check. Pass the key through the runner launch environment. Read it in the runner next to the tap synthesis mode.

2. **The length-banded speed in the runner.**

   Replace the `scrollVelocity` constant in `XcuitestElementProvider+Actuation.swift` with a function. Its inputs are the drag length and the setting. Keep the 0.1-second press and the zero hold. Document the bands in `ScrollVelocity.swift`. Rewrite the stale `/scroll` description in `openapi.yaml` to state the speed rule.

3. **Band-edge cases in the conformance suite.**

   Extend the realized-travel case in `tests/driver_conformance.py` with steps on both sides of the edge. Derive their fractions from the reported viewport. Repeat the edge steps and the 0.6 step. Keep the tolerance of [BE-0400](../BE-0400-scroll-step-amount/BE-0400-scroll-step-amount.md) unchanged.

4. **Measurement per device class.**

   Run the sweep on each class listed above and apply the go/no-go rules. Settle the edge and the bands. Record each class's table in the *Progress* log and in `misc/`.

5. **Tests.**

   Cover the speed function with a Swift unit test at its edges. Cover the config key with Python tests. They check the accepted range, the launch environment, and the omitted default.

6. **Docs.**

   Document `scrollVelocity` on a page that `docs/reference/config.md` links, with the 300 ceiling. Update the scroll description in `docs/internals/drivers.md`. Add the glossary entries below in the pull request that ships the behavior.

### Glossary

- **Scroll velocity band**: the range of drag lengths that share one drag speed in the iOS runner. It belongs on the configuration glossary page next to the runner settings.
- **`scrollVelocity`**: the `driver.runner` key that pins one drag speed. Its entry sits beside the previous one.

### Prime directives preserved

- **AI never judges.**

  The speed is a function of a length. The no-fling check compares travel read from two element trees against a numeric tolerance. No model call enters any path.

- **Determinism first.**

  The change keeps what [BE-0400](../BE-0400-scroll-step-amount/BE-0400-scroll-step-amount.md) bought: a drag that lands where it asked. It adds no wait and no sleep. The conformance suite holds the property per band. A device that flings fails the gate and does not make scenarios flaky.

- **App-agnostic.**

  The function depends on a drag length and a device class, never on an app. The escape hatch is runner config, not per-app code.

## Alternatives considered

- **Keep 200 points per second.**

  Rejected. The speed is safe, and it costs 0.9 seconds more than speed 300 on each full step. Long drags gain no safety from it.

- **One higher fixed speed.**

  Rejected. Speed 300 flings at 35 and 52 points. Speed 400 flings at every length up to 66 points. A fixed speed that helps a long drag breaks the short drags that `amount` and the recovery ask for. [BE-0400](../BE-0400-scroll-step-amount/BE-0400-scroll-step-amount.md) resolved the same trade-off by taking the slow end.

- **A continuous function, such as speed proportional to length.**

  Rejected. The boundary has gaps, and speeds off the measured grid fling where their neighbours hold. Speed 350 flings at 87 points. Speed 450 flings at 262 points. A continuous function would pick speeds that nobody tested. Bands use speeds that the conformance suite measures.

- **The orchestrator passes the speed in `POST /scroll`.**

  Rejected. It would add a field to the wire API and to the generated runner code. Every backend's `Driver.scroll` would carry a detail of the iOS touch pipeline that one runner honors. The runner already has the endpoints and the device. The orchestrator cannot read the safe speed of a device class.

- **Speed 400 for long drags, alone or as a third band.**

  Rejected. It flung a 420-point drag on an iPad, and 231 points on two iPhones. An edge with a twofold margin is longer than every default phone step. An edge at 480 points would save 1.3 seconds on an 874-point viewport. Its margin would be 1.14, and a 667-point viewport would gain nothing.

- **Read the realized travel back in the runner and adapt.**

  Rejected. The runner would need two tree reads around every drag. Those reads cost more time than the speed gain on short steps. The conformance gate already proves the property per device class.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — the `driver.runner.scrollVelocity` setting
- [x] Unit 2 — the length-banded speed in the runner, and the corrected `/scroll` description
- [x] Unit 3 — band-edge cases in the realized-travel conformance case
- [ ] Unit 4 — measurement per device class and the go/no-go decision
- [x] Unit 5 — tests for the speed function and the config key
- [x] Unit 6 — docs and glossary entries

### Log

- Measured scroll speed against drag length on an iPhone 17 Pro Simulator with iOS 27.3. The viewport was 402 by 874 points. The sweep covered six speeds and thirteen lengths, in 200 rows. Speed 400 was clean from 87 points up. Speeds above 400 flung at scattered lengths. The rows and the harness are in `misc/`.
- 2026-12-17: [#3147](https://github.com/bajutsu-e2e/bajutsu/pull/3147): Shipped every unit but unit 4, which ran on four Simulators. Speed 400 flung drags of up to 420 points. The fast band became 300 points per second from 150 points up. The time rule became 2.2 seconds and 3 seconds. A warm runner restarts when the setting changes. The run refuses a device group whose targets disagree on the setting. Unit 4 stays open for a physical iPhone, the CI image, and the 20 runs.
- 2026-12-21: [#3274](https://github.com/bajutsu-e2e/bajutsu/pull/3274): Read the CI history of `conformance (xcuitest)` since #3147. The last 37 runs passed in a row, which meets the stability rule. Unit 4 stays open for a physical iPhone and the sweep on the CI image.

## References

- [`BajutsuKit/Sources/BajutsuRunner/ScrollVelocity.swift`](../../BajutsuKit/Sources/BajutsuRunner/ScrollVelocity.swift) — the velocity function
- [`BajutsuKit/Sources/BajutsuRunner/openapi.yaml`](../../BajutsuKit/Sources/BajutsuRunner/openapi.yaml) — the `/scroll` description
- [`bajutsu/common/orchestrator/actions/handlers/scroll.py`](../../bajutsu/common/orchestrator/actions/handlers/scroll.py) — the step fraction and the halving recovery
- [`tests/driver_conformance.py`](../../tests/driver_conformance.py) — the realized-travel case
- [`misc/sweep.json`](misc/sweep.json) — the sweep rows
- [`misc/velocity_sweep.py.txt`](misc/velocity_sweep.py.txt) — the harness
- [`misc/runner-velocity-override.patch`](misc/runner-velocity-override.patch) — the scratch runner change that let the harness set a speed
- [BE-0326](../BE-0326-scroll-to-element/BE-0326-scroll-to-element.md) — the `scroll` action and its fixed-distance contract
- [BE-0329](../BE-0329-scroll-observed-motion-decisions/BE-0329-scroll-observed-motion-decisions.md) — the overshoot detection and the halving recovery
- [BE-0400](../BE-0400-scroll-step-amount/BE-0400-scroll-step-amount.md) — the 200 points per second, and the length-varying speed it named
- [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) — the step latency tuning that left the drag time in place
- [BE-0409](../BE-0409-step-latency-ios-device-executor/BE-0409-step-latency-ios-device-executor.md) — `stepExecution: device`, which bundles taps and leaves scrolls
- [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md) — the benchmark command and its overshoot-onset unit
