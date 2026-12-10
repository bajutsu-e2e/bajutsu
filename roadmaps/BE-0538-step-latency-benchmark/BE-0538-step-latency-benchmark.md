**English** · [日本語](BE-0538-step-latency-benchmark-ja.md)

# BE-0538 — Repeatable step-latency benchmark with confidence intervals

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0538](BE-0538-step-latency-benchmark.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0538") |
| Implementing PR | [#2729](https://github.com/bajutsu-e2e/bajutsu/pull/2729) (units 1–6), [#2771](https://github.com/bajutsu-e2e/bajutsu/pull/2771) (units 7–8, partial unit 9), [#2832](https://github.com/bajutsu-e2e/bajutsu/pull/2832) (unit 9) |
| Topic | Contributor workflow |
| Related | [BE-0102](../BE-0102-run-stats-dashboard/BE-0102-run-stats-dashboard.md), [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md), [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md), [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md), [BE-0548](../BE-0548-android-on-device-key-text-entry/BE-0548-android-on-device-key-text-entry.md) |
<!-- /BE-METADATA -->

## Introduction

This item adds one command that measures step latency the same way every time. The command repeats
one scenario on one device dozens of times. When asked, it alternates between two variants, so both
see the same device drift. It reports the median of each step with a 95 percent confidence interval.
It does the same for each driver call. A contributor who changes a driver can then state the effect
as a number with error bars.

Bajutsu already records the raw material. The `manifest.json` of every run stores the wall-clock
duration of each step. The `--trace-driver` flag of `bajutsu run` writes `driver_trace.json` for each
scenario
([BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md)).
That file records every call between Python and the driver. Each record carries its elapsed time. A
separate `transport` record marks each round trip to the device inside a driver call. Two pieces are absent. One is a loop that repeats a run. The
other is the statistics that turn repeated runs into one result.

## Motivation

Step latency work in this repository has hit the limits of a small sample. The investigation behind
[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md)
timed three runs per side. After its Android changes, a `scroll` step took 5.97–8.24 seconds. Before
them, the same step took 5.99–6.02 seconds. [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) recorded that result as unchanged within the
noise. The same item noted that the noise of the emulator swamps a cut in a single call. Three
samples cannot tell a modest real gain from a slow minute on the device.

The remaining latency work raises the stakes. Two items each promise a cut on Android. One is the on-device
executor of
[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md).
The other is the direct tree read proposed alongside this item. A shipped cut waits on this item too.
[BE-0548](../BE-0548-android-on-device-key-text-entry/BE-0548-android-on-device-key-text-entry.md)
moved 7-bit text entry into the resident server. It left the before and after of a `type` step to
this benchmark. Each cut needs a before and an after that a
reviewer can trust. Without a shared method, each contributor writes another one-off script. Each
also picks a sample size by feel.

Interleaving matters as much as the sample size. A device warms up and fills its caches as a
benchmark goes on. The machine that drives it also picks up unrelated load. Suppose every sample of variant A
runs before any sample of variant B. Those trends then leak into the comparison. Alternating the two
variants spreads the trends over both evenly.

The observable outcome concerns later pull requests. A pull request that claims a latency change will
quote two medians for the affected step. One median comes from before the change and one from after.
Each comes with its 95 percent confidence interval from this command. A reviewer can read from the
same report whether the two intervals
overlap.

## Detailed design

The work splits into nine units. Each unit owns one concern. Units 1–6 build the command. Units 7–9
take three iOS measurements that later latency work needs, and unit 9 is optional.

### 1. The repetition loop

A new script, `scripts/step_bench.py`, repeats one scenario on one target. The `make step-bench`
target wraps it and passes flags through `ARGS`. The script takes these arguments:

| Argument | Meaning | Default |
|---|---|---|
| `--config` | The config file that `bajutsu run` takes | Required |
| `--scenario` | The scenario file to repeat | Required |
| `--target` | The target to run on | The default of the config |
| `--runs` | Measured repetitions per variant | Thirty |
| `--warmup` | Repetitions per variant that run first and stay out of the result | Three |
| `--variant NAME=SPEC` | A named variant, repeated for a comparison | One variant named `base` |
| `--keep-partial` | Keep the passing steps of a stopped repetition in the sample | Off |
| `--out` | The directory for every run and the report | A dated folder under `runs/bench/` |

Each repetition calls `bajutsu run --trace-driver` into a run directory of its own. The loop runs the
warm-up repetitions first. It then alternates the variants in a fixed round-robin order.
A repetition whose scenario does not pass stays out of the compared sample. The `--keep-partial`
flag opts its passing steps back in. The report marks each such repetition and carries the sample
count of each step. A reader can then tell when the sample includes a run that stopped partway.

### 2. Variant specification

A variant spec sets the extra environment variables and the extra arguments for `bajutsu run`. A spec
can also replace the command that starts `bajutsu`. That replacement lets a variant run the `bajutsu`
of another worktree. Two revisions of the code then compete on the same device. A spec holds
`KEY=VALUE` pairs joined by commas. The keys `args` and `cmd` carry the extra arguments and the command.
Every other key becomes an environment variable for the runs of that variant. Each pair splits at its
first `=`. A value cannot contain a comma, and the up-front check refuses a value that does.
The script checks every
spec before the first repetition. A typo then stops the command in seconds, not after an hour of
device time.

### 3. Collection

After each repetition, the script reads two files from the run directory:

- `manifest.json`: the `duration_s` of each step, keyed by scenario, step index, and action.
- `driver_trace.json`: the elapsed time of each `driver` record, by step and method.
- `driver_trace.json`: the round-trip count of each `driver` record. The trace is one flat list. The
  count takes each `transport` record that shares the `step` and `attempt` of that record. Each counted record
  starts inside the time window of the `driver` record.
- `driver_trace.json`: the elapsed time of each `transport` record, by name such as `GET /source`.

The script reads the records of the final attempt of each scenario alone, by their `attempt` field.

[BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md) leaves the web backend out of the driver trace. For that backend, the report carries step
durations alone.

### 4. Statistics

For each step, each driver method, and each transport name, the script computes five figures:

| Figure | Meaning |
|---|---|
| `n` | The sample count |
| `p50` | The median |
| `p90` | The 90th percentile |
| `low`, `high` | The smallest and the largest sample |
| `ci95` | The 95 percent confidence interval of the median |

The interval comes from a percentile bootstrap with 2,000 resamples. The bootstrap uses a fixed seed.
The same samples then always produce the same report.

With two variants, the script also reports the ratio of the two medians. The interval of that ratio
comes from the same bootstrap, which resamples each variant on its own. When the interval contains
1.0, the report labels the difference as within the noise.

### 5. The report

The script writes `bench.json` and `bench.md` into the output directory. The JSON file holds every
sample and every statistic for later analysis. The Markdown file holds one table per variant. It adds
a comparison table when the run had two variants. Both files record the conditions of the
measurement:

- The Git commit of the `bajutsu` that each variant ran.
- The operating system and the processor of the machine that drove the device.
- The device name and its OS version, as the run manifest records them.
- A content hash of the scenario file, so a reader can match two reports to one input.

### 6. Tests and documentation

Unit tests cover the collection and the statistics. They use fixture manifests and fixture trace
files. They need no device, so they run inside `make check`. The repetition loop drives a real device
and stays out of the gate. A new section next to `--trace-driver` in `docs/cli.md` explains the
command. It covers the variant syntax and how to read the report. The `docs/ja/cli.md` mirror gets
the same section.

### 7. iOS scroll time by step fraction

A `scroll` step on iOS is slow, and nobody has measured how its cost depends on the step size. The
[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) report timed one `POST /scroll` call to the iOS runner at 3.1–3.5 seconds per call. The same
report timed a `GET /elements` read at 63 milliseconds on average. That report broke down `tap`
alone. Its open questions list no iOS candidate for cutting the cost of `scroll`.

The runner drags every scroll at a fixed speed of 200 points per second.
[BE-0400](../BE-0400-scroll-step-amount/BE-0400-scroll-step-amount.md) chose that speed. The
constant is `scrollVelocity` in `BajutsuKit/Runner/Sources/XcuitestElementProvider.swift` today. The
drag time should then grow in proportion to the drag length. On an 874-point viewport, a 0.6 step
drags 524 points and takes about 2.6 seconds at that speed.

Unit 7 runs the command on an iOS Simulator with four scenario files. Each file scrolls a long list
toward a row more than one step away. The `amount` field of its `scroll` action sets the step size of the
file. The four sizes are 0.05, 0.125, 0.3, and 0.6 of the viewport. [BE-0400](../BE-0400-scroll-step-amount/BE-0400-scroll-step-amount.md) measured no overshoot at
the current speed. The recovery that halves a step after an overshoot should then stay idle. Every
`POST /scroll` record of a report keeps the step size of its file. The statistics of unit 4 then
serve unchanged. The result is one table with the median and the interval of `POST /scroll` for each
step size. The scenario files and the reports belong in the `misc/` directory of this item.

One invocation takes one scenario, so the four sizes run as four invocations in sequence. The
comparison across them then lacks the interleaving that a comparison of two variants gets. The
drag length spans a twelvefold range over these four sizes. That range is far beyond the drift
that interleaving exists to cancel.

### 8. The parts of an iOS element read

The [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) report attributes the cost of an iOS element read to three parts. The first two alone
run inside the 63-millisecond mean of `GET /elements`. The `/zorder` round trip is a separate
request. The driver sends it after a public tree read, either `query()` or `query_resolving()`.
[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) unit 10 dropped it from the internal reads that resolve a handle:

| Part | What is known |
|---|---|
| `app.snapshot()` | About 34 milliseconds. [BE-0105](../BE-0105-xcuitest-single-snapshot-query/BE-0105-xcuitest-single-snapshot-query.md) recorded that median for the whole `GET /elements` read. The [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) report reads it as the share of the snapshot. Unit 8 confirms which reading holds |
| The `safariViewService.state` query | A call to another process on every read, never timed alone |
| The `/zorder` round trip | A second request on a public tree read of an app linked with BajutsuKit, never timed alone |

[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) unit 9 tried to skip the call to another process. The unit gated the call on a node in the
snapshot of the app. [#2117](https://github.com/bajutsu-e2e/bajutsu/pull/2117) reverted that gate.
On an iOS 26.5 Simulator the node never reached the snapshot of the app. The gate then kept every
browser element out of the tree. A new gate needs the cost of each part first, so that a reviewer can
weigh its expected saving.

Unit 8 times the three parts apart. The driver trace cannot split them. The snapshot and the
`safariViewService.state` query run inside the runner, behind one round trip. The `/zorder` request
leaves no `transport` record. Unit 8 runs one variant whose `cmd` starts the `bajutsu` of a scratch
worktree. That worktree carries an uncommitted change that logs the time of each part on every read.
Two of the parts are runner code. The target must then take its runner from that worktree. The
bundled runner meets that need. A development checkout rebuilds the bundled runner from its own
BajutsuKit source. A target with a `testRunner` path keeps the unmodified runner instead. That path
resolves against the shared config.
The collection of unit 3 reads `manifest.json` and `driver_trace.json` alone. Unit 8 instead
reads the logged times with a parser of its own. It then summarizes them with the statistics that
unit 4 computes. The table goes
into the `misc/` directory of this item. It sets the first two parts against the `GET /elements`
total. The time of the `/zorder` round trip sits beside them.

### 9. Overshoot onset by drag speed

Unit 9 is optional. It exists to decide whether a later proposal should scale the scroll speed with
the drag length. It changes no gesture. A slow, fixed speed costs a long step the most time, and a
long step tolerates a faster drag. [BE-0400](../BE-0400-scroll-step-amount/BE-0400-scroll-step-amount.md) found the following on one device, an iPhone 17 Pro with
iOS 26.5:

| Speed (points per second) | Result |
|---|---|
| 400 | A 0.6 step travelled the distance it asked for. A 0.05 step travelled five times its request. |
| About 500, the `.default` speed | A 0.6 step overshot by 133 points. |

The margin between those two speeds is thin, and one device is a single sample. Unit 9 records the
lowest speed at which a drag starts to overshoot its request. It does so for each step size of unit
7, on more than one device or iOS version. It reads the travel the way [BE-0400](../BE-0400-scroll-step-amount/BE-0400-scroll-step-amount.md) did. Two element-tree
reads bracket the drag, and a row present in both reads gives the displacement.

The command cannot vary the speed, because the speed is a constant of the runner. Unit 9 runs scratch
builds of the runner instead, each with another constant. The builds follow the method of unit 8.
Unit 9 adds no runner setting for the speed. If the measurement proves to need one, that setting
belongs to the later proposal. The results belong in the `misc/` directory of this item. Each row names its device
and its iOS version.

### Not doing

- **No latency gate in CI.** A latency threshold would turn device noise into red builds. A benchmark
  is diagnostic evidence, like `--trace-driver`. It never touches the verdict of a run.
- **No new timing code in the run command.** It reads the manifest and the driver trace as they
  are. The driver and the orchestrator stay unchanged. Unit 8 keeps its timing
  change in a scratch worktree, and unit 9 keeps its speed builds there too. Neither enters the tree.
- **No change to the scroll gesture.** Units 7 and 9 measure the gesture as it ships. A change to its
  speed waits for a proposal of its own.
- **No device reset between repetitions.** The setup of the scenario decides the app state. A fresh
  device for each repetition would turn a thirty-run benchmark into hours of boot time.

## Alternatives considered

- **Extend `bajutsu stats` instead
  ([BE-0102](../BE-0102-run-stats-dashboard/BE-0102-run-stats-dashboard.md)).** Rejected as the home of
  the loop. The `stats` command aggregates runs that already exist. A benchmark must also create the
  runs, interleave the variants, and pin the conditions. The statistics code can still share helpers
  with `stats` where the summaries overlap.
- **Promote the `misc/step-performance/` scripts of [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md).** Rejected. `trace_run.py` patches the
  driver at run time, and `--trace-driver` already replaced it. `bench_orchestrator.py` models the cost
  of each call instead of repeating real runs.
- **Report the mean and the standard deviation.** Rejected. Step latency skews toward slow samples,
  since one slow device read stretches a step. The mean follows the slow samples, while the median holds still.
- **A fixed sample count with no interval.** Rejected. A bare number hides how far it can move. The
  interval lets a reviewer dismiss a claimed gain that sits inside the noise.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — the repetition loop in `scripts/step_bench.py`, with `make step-bench`.
- [x] Unit 2 — variant specification and its up-front check.
- [x] Unit 3 — collection from `manifest.json` and `driver_trace.json`.
- [x] Unit 4 — the median, p90, and bootstrap confidence intervals, with a fixed seed.
- [x] Unit 5 — `bench.json` and `bench.md`, with the conditions of the measurement.
- [x] Unit 6 — fixture-based unit tests, plus the section in `docs/cli.md` and `docs/ja/cli.md`.
- [x] Unit 7 — iOS `POST /scroll` time at 0.05, 0.125, 0.3, and 0.6 of the viewport.
- [x] Unit 8 — the three parts of the iOS `GET /elements` time, timed apart.
- [x] Unit 9 (optional) — the overshoot onset by drag speed, on more than one device or iOS version.
- [x] Once the `roadmap-id` workflow allocates the id of this item on `main`, backfill a reciprocal
  `Related` link on [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md), [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md), and [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md).

Log:

- [#2729](https://github.com/bajutsu-e2e/bajutsu/pull/2729): units 1–6.
  - Added `scripts/step_bench.py` and `make step-bench`.
  - The command repeats a scenario, with warm-ups and round-robin variants.
  - It checks the variants up front and reads `manifest.json` and `driver_trace.json`.
  - It reports medians with seeded bootstrap intervals in `bench.json` and `bench.md`.
  - Fixture-based tests cover collection and statistics.
  - `docs/cli.md` and its mirror describe the command.
  - Units 7–9 are iOS measurements and stayed open.
- [#2771](https://github.com/bajutsu-e2e/bajutsu/pull/2771): units 7 and 8, the backfill, and a partial unit 9.
  - Unit 7 timed `POST /scroll` on an iPhone 17 Pro with iOS 26.5.

    | Step size | 0.05 | 0.125 | 0.3 | 0.6 |
    |---|---|---|---|---|
    | Median (seconds) | 0.86 | 1.16 | 2.30 | 3.58 |

  - All 120 repetitions passed, 30 per size, and the overshoot recovery stayed idle.
  - Unit 8 timed `app.snapshot()` at 51.7 ms of a 59.0 ms `GET /elements`.
  - The `safariViewService.state` read takes about 0 ms, and the `/zorder` round trip 1.5 ms.
  - Unit 9 stayed open with one device measured.
  - On that device, the onset was 300 points per second at the 0.05 step.
  - The 0.125 and 0.3 steps started to overshoot at 400 and 500.
  - The end of the Notices list clamped the 0.6 drag.
  - A second simulator never booted while the machine's load average was 131–200.
  - [`BE-0407`](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md), [`BE-0410`](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md), and [`BE-0415`](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md) now list this item under `Related`.
- 2026-12-08: unit 9 completed on two Simulators.
  - The devices were an iPhone 16 with iOS 18.6 and an iPhone 17 Pro with iOS 26.5.
  - We measured on the driver conformance scroll screen.

    | Step size | 0.05 | 0.125 | 0.3 | 0.6 |
    |---|---|---|---|---|
    | Onset, iPhone 16 (points per second) | 300 | 400 | 500 | 600 |
    | Onset, iPhone 17 Pro (points per second) | 300 | 400 | 500 | 500 |

  - The shipped 200 points per second stays below every onset.
  - The tables and raw drags are in `misc/`.

## References

- [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md):
  the step-latency investigation whose three-run samples motivate this item.
- [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md): the
  driver trace for each scenario, which this item reads.
- [BE-0102](../BE-0102-run-stats-dashboard/BE-0102-run-stats-dashboard.md): the run-stats dashboard,
  weighed as another home for this command.
- [BE-0400](../BE-0400-scroll-step-amount/BE-0400-scroll-step-amount.md): the fixed scroll speed of
  the iOS runner, and the overshoot data behind units 7 and 9.
- [BE-0105](../BE-0105-xcuitest-single-snapshot-query/BE-0105-xcuitest-single-snapshot-query.md): the
  single-snapshot element read. Its 34-millisecond median for a whole read is where unit 8 starts.
- Efron and Tibshirani, *An Introduction to the Bootstrap* (1993): the percentile bootstrap.
