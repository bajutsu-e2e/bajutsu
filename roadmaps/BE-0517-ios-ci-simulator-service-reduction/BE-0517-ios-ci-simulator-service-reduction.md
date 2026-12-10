**English** · [日本語](BE-0517-ios-ci-simulator-service-reduction-ja.md)

# BE-0517 — Disable unneeded Simulator services on the iOS E2E lanes

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0517](BE-0517-ios-ci-simulator-service-reduction.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0517") |
| Implementing PR | [#2584](https://github.com/bajutsu-e2e/bajutsu/pull/2584) (units 1–3), [#2587](https://github.com/bajutsu-e2e/bajutsu/pull/2587) (unit 4, tooling), [#2594](https://github.com/bajutsu-e2e/bajutsu/pull/2594) (unit 4, log fetch fix), [#2617](https://github.com/bajutsu-e2e/bajutsu/pull/2617) (unit 4, verdict), [#2735](https://github.com/bajutsu-e2e/bajutsu/pull/2735) (unit 5, tooling), [#2796](https://github.com/bajutsu-e2e/bajutsu/pull/2796) (unit 5, verdict) |
| Topic | CI / build infrastructure |
| Related | [BE-0494](../BE-0494-simslim-ci-simulator-slimming/BE-0494-simslim-ci-simulator-slimming.md), [BE-0088](../BE-0088-overlap-simulator-boot/BE-0088-overlap-simulator-boot.md) |
<!-- /BE-METADATA -->

## Introduction

The iOS end-to-end (E2E) jobs run on hosted macOS runners. A runner spends most of a job at a load
average in the hundreds. This item proposes turning off Simulator services that the tests do not
need. In a first experiment, the median one-minute load fell from about 200 to about 20 in two
lanes. Criteria fixed in advance (unit 4) decide whether the `run` and `actuation` jobs adopt the
change.

## Motivation

A hosted runner has three virtual Central Processing Unit (CPU) cores and 7 GB of memory. Simulator
daemons, the logging system, and the push daemon compete for those cores all job long. One job that
did not pass shows the cost
([run](https://github.com/bajutsu-e2e/bajutsu/actions/runs/45312745997)). Over a 339-second window,
`diagnosticd` and `apsd` took about 31 percent of CPU time. The `diagnosticd` share counts both
copies, the Simulator one and the runner one. Python, `xcodebuild`, and the app took near one
percent each.

We compared a stock Simulator with one that had 173 `launchd` services turned off. Both arms
rebooted once before the tests. Each lane ran three times per arm ([run](https://github.com/bajutsu-e2e/bajutsu/actions/runs/45757812584) has details). All 18
jobs passed. The table gives medians, as stock to reduced.

| Metric | `run` | `actuation` | `golden` |
|---|---|---|---|
| One-minute load | 198 to 22 | 199 to 17 | 215 to 66 |
| Job seconds | 1686 to 911 | 2472 to 1137 | 805 to 481 |

A second experiment added a boot after the downloads ([run](https://github.com/bajutsu-e2e/bajutsu/actions/runs/45791991346) has details). The reduced
Simulator kept its load median at 25 or less in all six jobs. The load median of the other two arms ranged
from 102 to 254 across those jobs. A later boot shortened the setup steps. The test steps did not improve consistently. The table
gives median test-step seconds.

| Lane | Normal order | Boot after downloads | Reduced services |
|---|---|---|---|
| `run` | 1627 | 858 | 316 |
| `actuation` | 1851 | 2054 | 695 |

Reduced jobs showed none of three stall signals:

- a recording start that was not confirmed
- a retry on the runner channel
- a Simulator reboot after the test runner did not start

Other jobs showed these signals in both experiments. The numbers carry three limits:

- Each cell holds three runs.
- The `actuation` ranges overlap.
- The sample cannot show a change in how often scenarios do not pass.

[BE-0494](../BE-0494-simslim-ci-simulator-slimming/BE-0494-simslim-ci-simulator-slimming.md)
proposed a similar reduction. Its experiment showed no speedup, and the item ended as Rejected.
Two of its three stock `run` passes took 404 and 426 seconds. The third took 2,423 seconds. The
first two are much faster than ordinary CI, and we do not know why. Boot order leaves part of the
gap unexplained. Variance between runners may explain it. [BE-0494](../BE-0494-simslim-ci-simulator-slimming/BE-0494-simslim-ci-simulator-slimming.md) asked a new proposal to address
three points:

| Request | Answer |
|---|---|
| Target stability | The pass criteria count stall signals, not speed. |
| Explain free memory | Not explained. See the paragraph below. |
| Use a larger sample with a fixed threshold | Unit 4 sets both. |

[BE-0494](../BE-0494-simslim-ci-simulator-slimming/BE-0494-simslim-ci-simulator-slimming.md) read free memory once, after the app install. Its slimmed runs read less free memory than
its stock runs. Our figure is the lowest reading over a whole job. It rose from 25–72 to 52–83 percent.
The two readings are not comparable, so the earlier result stays unexplained.

We will judge success by one observable difference. Reduced jobs should report fewer
unconfirmed recording starts than unmodified jobs.

## Detailed design

This item changes CI configuration alone. The product code and the `run` verdict stay as they are.

### 1. Choose the service list

The experiment named 173 labels. That count is a ceiling, not a count of stopped services. The
committed list keeps a label when we can write a reason for it, grouped by category. These services
stay on:

- SpringBoard and `backboardd`
- notification delivery
- privacy permissions, managed by Transparency Consent Control (TCC)
- the pasteboard and location services

We measure the trimmed list again before unit 4.

### 2. Apply the change

The first choice writes the entries before the first boot. The job then still boots once. The boot
also keeps overlapping the downloads
([BE-0088](../BE-0088-overlap-simulator-boot/BE-0088-overlap-simulator-boot.md)). `launchctl`
cannot run against a shut-down device. This route writes the undocumented launchd store of the
Simulator. [BE-0494](../BE-0494-simslim-ci-simulator-slimming/BE-0494-simslim-ci-simulator-slimming.md) counted that private interface as a cost. It has not had a trial yet.

The fallback runs `launchctl disable` through `simctl spawn` after boot, then reboots. It adds no
private interface. In the experiments that reboot took 73 to 253 seconds.

### 3. Wire the jobs

Turn the change on for the `run` and `actuation` jobs. Leave it off elsewhere. An offline
write belongs in the `boot-simulator` action. The toolchain setup action passes the input to it.
That action returns before the boot ends. The fallback runs as its own step, after each job
waits for `bootstatus`. The path that reuses a booted device states whether it applies the
change. Each job logs two numbers at the start and the end:

- the count of services turned off
- the count of Simulator processes

### 4. Decide adoption

Run the `run` and `actuation` jobs ten times with the change and ten times without it. Alternate
them in the same hours. Use fresh runs and leave out the pilot runs above. With the fallback route,
the jobs without the change reboot the same way. Each job logs which route it used. `golden` runs
three scenarios, too few to gather a countable signal. Unit 5 covers it.

Fix these criteria before the first run:

| Criterion | Pass condition |
|---|---|
| Unconfirmed recording start | Fewer jobs with the change, by Fisher's exact test |
| Runner-channel retries | Total with the change is not above the total without it |
| Recovery reboots | Total with the change is not above the total without it |
| Scenario results | No scenario traces back to a service that we turned off |

A job counts for the first criterion when it logs `recordVideo did not report 'Recording started'`.
The test covers both jobs together, one-sided, at 0.05.

The pilot runs give the baseline for that line. It appeared in 10 of 12 `run` and `actuation` jobs
without the change, and in none of 12 reduced jobs. With no such job on the change side, at least
5 of the 20 other jobs must log it. A count of 4 gives p of about 0.053. The pilot rate leaves a wide margin.

Every job stays in its own arm, even after an erase or a replacement device. Dropping such jobs
would remove the recoveries that the third criterion counts. A job that loses the change
midway weakens the measured effect, so the bias runs against adoption. Report the count of such
jobs per arm. To trace a scenario that does not pass, run
it again with the suspect service left on. A pass then counts against the change.

Each job records its runner image and setup-step times. The measurement costs about 20 runner hours.

### 5. Extend the scope

Add `golden`, `conformance`, `fault-injection`, and `network` checks one at a time. Each one passes
when its scenarios pass with the change on and no recovery rises. A device erase or a replacement
device should drop the entries. We have verified neither case. The scenarios of `run`, `actuation`,
and `golden` do not erase. A retry after a runner problem does erase the device, and a recovery
step can replace it. Count both events in the logs. A frequent loss calls for a separate item. That
item would design how to apply the list again from configuration.

## Alternatives considered

- **A third-party slimming tool**, as in [BE-0494](../BE-0494-simslim-ci-simulator-slimming/BE-0494-simslim-ci-simulator-slimming.md). The fallback route needs `simctl` and `launchctl`
  alone. The offline route shares the private-interface cost of such a tool.
- **A different boot order.** It helps the setup steps, not the load during tests.
- **A larger runner.** It adds capacity at a higher cost. Nobody has measured it.
- **The stock Simulator with existing recovery.** The load stays in the hundreds. Each recovery
  reboot also repeats the boot-time work.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Choose the service list
- [x] Apply the change before the first boot, or after it with a reboot
- [x] Wire the `run` and `actuation` jobs
- [x] Measure and decide adoption
- [x] Extend to other lanes and decide on applying again after an erase

Log:

- [#2584](https://github.com/bajutsu-e2e/bajutsu/pull/2584): units 1 to 3 shipped. The table lists where the implementation differs from the design.

| Point | What shipped, and why |
|---|---|
| Service list | 169 labels in 13 categories, each with its reason. `swcd` (universal links) and `assetsd` (the photo library) stay on, as do `ind` and `storagedatad`, for which no reason could be written |
| Route | The fallback: `launchctl disable` after the boot, then a reboot. The offline write into the private launchd store stays untried |
| Where it runs | Its own step after `bootstatus`, the same on a reused device as on a fresh one, so the boot action is unchanged |
| Control arm | A manual run picks `simulator-services: stock`, which reboots without turning anything off |

- [#2587](https://github.com/bajutsu-e2e/bajutsu/pull/2587): the tooling for unit 4 shipped. The
  measurement itself is still to run, so unit 4 stays open. The table lists what the change added.

| Point | What shipped, and why |
|---|---|
| Measurement runs | A manual run with `lanes: measure` runs the build, `run`, and `actuation` jobs alone, in a concurrency group of its own, so alternating arms do not cancel each other |
| Recovery counts | The telemetry counts recovery reboots and replacement devices from each job log. The third criterion sums the two |
| Lost change | A job counts as having lost the change when fewer services are off at its end than at its start. No log line marks an erase, so this count stands in for it |
| Verdict | `scripts/ci_telemetry.py adoption` applies the four criteria and prints `adopt`, `reject`, `trace`, or `incomplete`. A reduced job that did not pass sends the verdict to `trace` |

- [#2594](https://github.com/bajutsu-e2e/bajutsu/pull/2594): fixed the log fetch that unit 4 relies on. A newer `gh` refused job logs that hold terminal
  escape sequences. Every log then read as unreadable, and the verdict could not move past `incomplete`.
- [#2617](https://github.com/bajutsu-e2e/bajutsu/pull/2617): ran the unit 4 measurement and adopted the
  reduced list. Each arm ran ten times on 2026-11-27, for 20 jobs per arm. One reduced run and one
  stock run started together, so both arms shared the same hours. The `adoption` command printed
  `adopt`, with every criterion met. The table gives the figures per arm.

| Figure | Reduced | Stock |
|---|---|---|
| Jobs | 20 | 20 |
| Jobs that did not pass | 0 | 1 |
| Jobs with an unconfirmed recording start | 0 | 19 |
| Runner-channel retries | 0 | 13 |
| Recovery reboots | 0 | 8 |
| Replacement devices | 0 | 0 |
| Jobs that lost the change | 0 | 0 |
| Median `run` job time in seconds | 891 | 1521 |
| Median `actuation` job time in seconds | 1102 | 2331 |

The one-sided Fisher's exact test on the first criterion gives a p value near 1.5 × 10⁻¹⁰.
The `run` and `actuation` jobs already turn the services off by default.
Adopting the list keeps that default and changes no workflow. Unit 5 stays open, and the item stays
In progress.

- [#2735](https://github.com/bajutsu-e2e/bajutsu/pull/2735): the tooling for unit 5 shipped. The
  measurement itself is still to run, so unit 5 stays open. The table lists what the change added.

| Point | What shipped, and why |
|---|---|
| Dispatch | A manual run with `lanes: extend` runs the build, `golden`, `conformance`, `fault-injection`, and `network` alone. Only that run turns the services off in those four lanes, so no other trigger pays the reboot |
| Per-lane judgment | `scripts/ci_telemetry.py extension` judges each lane against its own stock jobs. A lane adopts when every reduced job passes and recoveries are not above stock. Five jobs an arm fix the sample before the first run |
| Erase | Each job logs its service count at the start and the end, so a lower end count in `conformance` and `fault-injection` shows an erase dropping the list. The count is reported and never judged |
| One at a time | The design adds the lanes one at a time. One dispatch runs all four, each a separate job on its own runner, and `extension` gives each its own verdict and its own five pairs, so a lane's decision never waits on another's. Each lane is still adopted or left stock on its own |

- [#2796](https://github.com/bajutsu-e2e/bajutsu/pull/2796): unit 5 measured and closed. Five pairs of `lanes: extend` runs ran on `main` on 2026-12-07, one
  pair at a time. The table gives what `extension` printed, with reboots and replacements summed.
  Its last row adds median job times from the same records. Each cell reads reduced against stock.

| Figure | `golden` | `conformance` | `fault-injection` | `network` |
|---|---|---|---|---|
| Verdict | `adopt` | `trace` | `adopt` | `adopt` |
| Jobs that did not pass | 0 / 0 | 1 / 0 | 0 / 0 | 0 / 0 |
| Jobs with an unconfirmed recording start | 0 / 5 | 0 / 0 | 0 / 0 | 0 / 3 |
| Runner-channel retries | 0 / 1 | 0 / 0 | 0 / 0 | 0 / 0 |
| Recovery reboots and replacement devices | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| Jobs that lost the change | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 0 |
| Median job time in seconds | 549 / 813 | 775 / 902 | 622 / 822 | 862 / 1008 |

`golden`, `fault-injection`, and `network` now turn the services off on every trigger.
`conformance` stays on the stock Simulator and applies the list on `lanes: extend` alone.

One reduced `conformance` job
([run](https://github.com/bajutsu-e2e/bajutsu/actions/runs/47742111278)) did not pass
`test_app_context_capability_matches_behavior`. The app did not reach the foreground while leaving
Settings. Pull requests on the stock Simulator have shown the same message. Their dates are
[2026-10-01](https://github.com/bajutsu-e2e/bajutsu/actions/runs/36800430561),
[2026-10-13](https://github.com/bajutsu-e2e/bajutsu/actions/runs/38460631498), and
[2026-11-25](https://github.com/bajutsu-e2e/bajutsu/actions/runs/45559929488). The test may be
unstable on its own. We did not trace the job to a service. The fixed criteria did not give
`adopt`, so the lane keeps the stock Simulator.

No job lost the list, here or in unit 4, so we file no item for applying it again. No measured job
erased or replaced its device. We have not verified whether either event drops the list.

## References

- [First experiment](https://github.com/bajutsu-e2e/bajutsu/actions/runs/45757812584): stock against reduced Simulator
- [Second experiment](https://github.com/bajutsu-e2e/bajutsu/actions/runs/45791991346): boot order against reduced Simulator
- [BE-0494](../BE-0494-simslim-ci-simulator-slimming/BE-0494-simslim-ci-simulator-slimming.md):
  the earlier proposal and its numbers
- [BE-0088](../BE-0088-overlap-simulator-boot/BE-0088-overlap-simulator-boot.md): why the boot
  overlaps the build
