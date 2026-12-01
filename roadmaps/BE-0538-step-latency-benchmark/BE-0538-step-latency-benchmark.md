**English** · [日本語](BE-0538-step-latency-benchmark-ja.md)

# BE-0538 — Repeatable step-latency benchmark with confidence intervals

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0538](BE-0538-step-latency-benchmark.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0538") |
| Topic | Contributor workflow |
| Related | [BE-0102](../BE-0102-run-stats-dashboard/BE-0102-run-stats-dashboard.md), [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md), [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md), [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md) |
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
them, the same step took 5.99–6.02 seconds. BE-0407 recorded that result as unchanged within the
noise. The same item noted that the noise of the emulator swamps a cut in a single call. Three
samples cannot tell a modest real gain from a slow minute on the device.

The remaining latency work raises the stakes. Two items each promise a cut on Android. One is the on-device
executor of
[BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md).
The other is the direct tree read proposed alongside this item. Each cut needs a before and an after that a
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

The work splits into six units. Each unit owns one concern.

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

BE-0415 leaves the web backend out of the driver trace. For that backend, the report carries step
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

### Not doing

- **No latency gate in CI.** A latency threshold would turn device noise into red builds. A benchmark
  is diagnostic evidence, like `--trace-driver`. It never touches the verdict of a run.
- **No new timing code in the run command.** It reads the manifest and the driver trace as they
  are. The driver and the orchestrator stay unchanged.
- **No device reset between repetitions.** The setup of the scenario decides the app state. A fresh
  device for each repetition would turn a thirty-run benchmark into hours of boot time.

## Alternatives considered

- **Extend `bajutsu stats` instead
  ([BE-0102](../BE-0102-run-stats-dashboard/BE-0102-run-stats-dashboard.md)).** Rejected as the home of
  the loop. The `stats` command aggregates runs that already exist. A benchmark must also create the
  runs, interleave the variants, and pin the conditions. The statistics code can still share helpers
  with `stats` where the summaries overlap.
- **Promote the `misc/step-performance/` scripts of BE-0407.** Rejected. `trace_run.py` patches the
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

- [ ] Unit 1 — the repetition loop in `scripts/step_bench.py`, with `make step-bench`.
- [ ] Unit 2 — variant specification and its up-front check.
- [ ] Unit 3 — collection from `manifest.json` and `driver_trace.json`.
- [ ] Unit 4 — the median, p90, and bootstrap confidence intervals, with a fixed seed.
- [ ] Unit 5 — `bench.json` and `bench.md`, with the conditions of the measurement.
- [ ] Unit 6 — fixture-based unit tests, plus the section in `docs/cli.md` and `docs/ja/cli.md`.
- [ ] Once the `roadmap-id` workflow allocates the id of this item on `main`, backfill a reciprocal
  `Related` link on BE-0407, BE-0410, and BE-0415.

## References

- [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md):
  the step-latency investigation whose three-run samples motivate this item.
- [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md): the
  driver trace for each scenario, which this item reads.
- [BE-0102](../BE-0102-run-stats-dashboard/BE-0102-run-stats-dashboard.md): the run-stats dashboard,
  weighed as another home for this command.
- Efron and Tibshirani, *An Introduction to the Bootstrap* (1993): the percentile bootstrap.
