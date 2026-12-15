**English** · [日本語](BE-XXXX-xcuitest-warm-reuse-cap-ja.md)

# BE-XXXX — Raise the XCUITest runner's warm-reuse cap on soak evidence

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-xcuitest-warm-reuse-cap.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| Implementing PR | [#3102](https://github.com/bajutsu-e2e/bajutsu/pull/3102) |
| Topic | Platform support |
| Related | [BE-0291](../BE-0291-xcuitest-runner-reuse-across-scenarios/BE-0291-xcuitest-runner-reuse-across-scenarios.md), [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md), [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md), [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md) |
<!-- /BE-METADATA -->

## Introduction

This item raises the default warm-reuse budget of the XCUITest runner on iOS from 3 to 25.

The runner is the resident process that drives the app on the Simulator.

Today every fourth scenario of a run restarts that runner cold. Each restart costs about 3.5 seconds more than a warm boundary.

A soak on a leased Simulator ran 57 consecutive warm reuses in one process. The runner never exited. The cap of 3 sits far below what the device tolerates.

The environment variable `BAJUTSU_XCUITEST_MAX_WARM_REUSES` stays as the escape hatch.

## Motivation

[BE-0291](../BE-0291-xcuitest-runner-reuse-across-scenarios/BE-0291-xcuitest-runner-reuse-across-scenarios.md) keeps one runner resident across scenarios. Each warm reuse relaunches the app while XCTest keeps one automation attachment. After enough `app.launch()` cycles on a slow or busy machine, that attachment can turn unstable. The item caps reuse at three (`_MAX_WARM_REUSES`). The next lease then starts a fresh runner. The number came from watching a busy machine, and no measurement set it.

The cap now sits on the critical path of an ordinary run. A run of 11 showcase scenarios took 94 seconds on an iPhone 17 Pro Simulator (iOS 27.3). The boundaries between scenarios took 56 of those seconds. Two boundaries restarted the runner cold, before scenarios 5 and 9, and each took 8.4 seconds. The other boundaries took 4.9 seconds.

Setting the cap to 50 changed that picture. All 10 boundaries took between 4.7 and 5.1 seconds, and their total fell to 48.7 seconds. The run still passed 11 of 11 scenarios. At the cap of 3, a longer suite pays that cold restart once every four scenarios.

[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) unit 14 considered the same change and closed that half as decided against ([#1944](https://github.com/bajutsu-e2e/bajutsu/pull/1944)). The reason was a missing measurement. Nothing in that pass showed a device that tolerates more than three reuses. This item supplies the measurement.

A reader can check the outcome in the boundary times of a long run. After the change, a run of 11 or more scenarios on one Simulator shows no 8-second boundary. The boundaries stay near 5 seconds each.

## Detailed design

### Unit 1 — Soak evidence

A soak ran dozens of scenarios in one `bajutsu run` process. The Simulator was a leased iPhone 17 Pro on iOS 27.3. The run used `--touch-markers` and the default evidence capture. It set `BAJUTSU_XCUITEST_MAX_WARM_REUSES=100`, so no scheduled restart intervened.

The scenarios came from 17 showcase files. The first run listed the files once. The second run listed the whole set twice.

| Showcase files |
|---|
| modals, components, notices, navigation, controls, gestures, alert, evidence, foreach |
| data_driven, extract, firstlook, app, interrupts, paste, open_url, device |

| Run | Scenarios | Warm reuses on one runner | Passed | Runner exits | Exit reports written |
|---|---|---|---|---|---|
| 1 | 29 | 28 | 29 | 0 | 0 |
| 2 | 58 | 57 | 58 | 0 | 0 |

Neither run logged a runner exit, a health probe miss, or a recovery step. The machine was one local Mac with no other load on the Simulator. The result does not show that a busy CI machine tolerates 57 reuses. It shows that a quiet machine tolerates at least 57, which is 19 times the current cap.

### Unit 2 — The new default

The default `_MAX_WARM_REUSES` becomes twenty-five. That is under half of the longest clean soak, which leaves headroom for a slower machine.

A run of 26 scenarios or fewer then pays no scheduled cold restart. A longer run pays one per 26 scenarios, not one per four.

The variable `BAJUTSU_XCUITEST_MAX_WARM_REUSES` keeps its meaning and its precedence over the default. A lane that sees runner exits lowers the value, and `0` disables warm reuse.

The iOS end-to-end workflow already pins the value to 1 on busy CI machines. That lane does not change.

### Unit 3 — What a wrong guess costs

Suppose the runner exits in the middle of a scenario. The driver raises a backend error. The run pipeline treats that error as infrastructure, not as a verdict. The pipeline drops the lease and leases a fresh device, which starts a cold runner. The pipeline then re-runs the whole scenario once, because `crash_retries` defaults to 1.

A wrong default costs one cold start and one replay of the scenario. Two cases cost more than that replay. A scenario with a persistent side effect before the exit point can fail on replay. A scenario whose runner exits again fails with a clear error.

The [BE-0291](../BE-0291-xcuitest-runner-reuse-across-scenarios/BE-0291-xcuitest-runner-reuse-across-scenarios.md) health probe also stays. It finds a runner that ended between scenarios. The next lease then pays a cold start and nothing more.

### Unit 4 — Tests and docs

A unit test asserts the new default and the fallback for a blank or malformed variable. The existing budget test follows the constant. The iOS start page gains a section that documents the variable and the new default.

## Alternatives considered

- **Remove the cap.** The soak covers 57 reuses on a quiet machine. It says nothing about a busy one. An exit in the middle of a scenario costs a replay, so the cap stays as cheap insurance.
- **Restart on the first missed health probe.** The [BE-0291](../BE-0291-xcuitest-runner-reuse-across-scenarios/BE-0291-xcuitest-runner-reuse-across-scenarios.md) probe already does this, and it stays. It cannot replace the cap. The probe finds a runner that ended between scenarios, not one that ends during a scenario. A mid-scenario exit costs a replay, which is more than a scheduled cold start.
- **Keep the cap at three and rely on the variable.** Every default user keeps paying a cold start. Lanes that know the variable could recover the time.
- **A larger default such as 50.** A cap of 50 passed the 11-scenario run. The soak covers 57 reuses on one machine, though. A default of 25 keeps more than a factor of two of that evidence.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — Soak evidence.
- [x] Unit 2 — The new default.
- [x] Unit 3 — What a wrong guess costs.
- [x] Unit 4 — Tests and docs.

**Log**

- [#3102](https://github.com/bajutsu-e2e/bajutsu/pull/3102): units 1–4. The soak ran on a leased Simulator. The default rose from 3 to 25, and the variable gained a test and a start page section.

## References

- [BE-0291](../BE-0291-xcuitest-runner-reuse-across-scenarios/BE-0291-xcuitest-runner-reuse-across-scenarios.md): the runner reuse that introduced the cap of 3.
- [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md): unit 14 and the [#1944](https://github.com/bajutsu-e2e/bajutsu/pull/1944) decision this item reopens with data.
- [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md) and [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md): the trace and the benchmark that measure boundary time.
- Sibling boundary-cost issues from the same investigation: [#3091](https://github.com/bajutsu-e2e/bajutsu/issues/3091), [#3092](https://github.com/bajutsu-e2e/bajutsu/issues/3092), [#3093](https://github.com/bajutsu-e2e/bajutsu/issues/3093), and [#3094](https://github.com/bajutsu-e2e/bajutsu/issues/3094).
