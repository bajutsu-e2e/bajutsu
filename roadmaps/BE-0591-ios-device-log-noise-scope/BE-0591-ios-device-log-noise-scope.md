**English** · [日本語](BE-0591-ios-device-log-noise-scope-ja.md)

# BE-0591 — Leave Bajutsu's own query chatter out of the iOS device log

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0591](BE-0591-ios-device-log-noise-scope.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **In progress** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0591%22) |
| Implementing PR | [#3266](https://github.com/bajutsu-e2e/bajutsu/pull/3266) |
| Topic | Platform support |
| Related | [BE-0424](../BE-0424-app-crash-diagnostics/BE-0424-app-crash-diagnostics.md), [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md), [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md), [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md) |
<!-- /BE-METADATA -->

## Introduction

On the iOS Simulator, the `deviceLog` interval streams the info log into `device.log` per scenario. Two thirds of the lines are chatter that Bajutsu causes: the XCTest accessibility-query trace. The app process writes most of it for every query the runner makes. SpringBoard and `testmanagerd` write the rest.

This item makes the iOS capture leave that one category out by default. Every other process stays in the log.

We measured before proposing. The question was whether a smaller capture saves real run time. It saves little. Masking secrets costs about 40 ms per megabyte. The stop path costs about 60 ms, and a safety check takes most of it.

A capture limited to the app under test would drop more bytes. It would also drop SpringBoard and the lifecycle daemons. A person debugging a red scenario needs both. This item narrows by exclusion, not by inclusion, and states its time saving as a bound.

## Motivation

A showcase run of 11 scenarios spent 56 s of its 94 s between scenarios. The device was an iPhone 17 Pro on iOS 27.3. [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) and [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md) already trace the driver side of that time.

This item asks how much of the boundary the `deviceLog` capture owns. It also asks whether a narrower capture would shrink that share. The question concerns what the log captures, not when it starts. A separate item owns concurrent starts of the video and the log (pull request [#3099](https://github.com/bajutsu-e2e/bajutsu/pull/3099)).

### What was measured

The measurements use three sources:

- the 11 `device.log` files of run `20261215-123334`
- a freshly leased Simulator
- the production `start_device_log` and `Interval.stop` code

We did not trace a full run again. The cost of a log stream does not depend on the scenario. Calling the production functions on a leased device isolates that cost.

| Quantity | Result |
|---|---|
| `device.log` size per scenario | 0.39–3.97 MB, 15.4 MB and 124,845 lines in the 11 files |
| Secret masking in `scrub_reserved` | about 40 ms per MB: 18–158 ms per scenario, 0.63 s for the 11 files |
| Reading the file | under 2 ms per scenario |
| Start: time to the first byte | median 0.29–0.75 s, with outliers up to 2 s |
| Stop: signal to exit | about 15 ms |
| Stop: `lsof` orphan check | median 40–60 ms, about 80 percent of the stop |

The start time depends little on the predicate. We ran 10 starts per variant in two alternating rounds. The unfiltered stream had medians of 0.62 s and 0.74 s. Two predicated streams had medians of 0.29–0.52 s.

The spread inside one variant (0.29–2.0 s) exceeds the gap between variants. We claim no start-time saving.

### What the log holds

We attributed each line to the process that wrote it. A continuation line joins the line above it. The table gives the share across the 11 files.

| Source | Lines (percent) | Bytes (percent) |
|---|---|---|
| App process, XCTest query trace (`com.apple.dt.xctest`, category `Default`) | 50.6 | 31.9 |
| App process, everything else | 7.6 | 11.2 |
| SpringBoard, everything else | 3.6 | 4.7 |
| `testmanagerd`, the same trace | 8.5 | 6.4 |
| SpringBoard, the same trace | 7.7 | 12.7 |
| `testmanagerd`, everything else | 2.8 | 4.0 |
| `runningboardd`, `ReportCrash`, and similar lifecycle processes | 1.3 | 1.9 |
| Other system processes | 17.9 | 27.2 |

The query trace dominates, and three processes write it. Each runner query makes the app process log a request, an evaluation, and a root snapshot.

Bajutsu records the same queries in the action log and in the driver call trace ([BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md)). The device log repeats what the run already keeps in a better form.

### Who reads the file

- The report shows the last 2,000 lines in its Device Log panel. In the measured run, 54 percent of those lines were the app process's query trace. The app's other lines were 3.7 percent.
- The serve evidence view links the file.
- `bajutsu triage` reads artifact kinds from the manifest. It never opens `device.log`.
- Abnormal-exit diagnostics ([BE-0424](../BE-0424-app-crash-diagnostics/BE-0424-app-crash-diagnostics.md)) take the iOS report from the `.ips` file, not from this log.
- The touch watcher runs its own separate `log stream`. It does not read `device.log`.

The remaining reader is a person investigating a red scenario. That reader sets the fidelity limit of the design.

### The outcome to check

After this item ships, a showcase scenario's `device.log` holds about 51 percent fewer bytes. That is the measured share of the excluded category, across all three processes that write it. The report's last-2,000-line view shows a larger share of app and system lines.

Masking saves at most about 0.08 s per deviceLog scenario. The value of this item is cleaner evidence and a smaller artifact. The time saving is a small extra. It does not shrink the 56 s boundary.

## Detailed design

The design has three units. They do not overlap.

1. **Default predicate.** By default, the iOS capture applies the predicate below the list. The constant sits beside `device_log_cmd`. Android and web stay unchanged: the Simulator path alone uses it. The predicate names a driver mechanism, not an app. The app-agnostic rule holds. The predicate matches that pair in every process. The leased device accepted it. The exclusion share comes from recorded logs, and unit 3 confirms it on a real run.
2. **Explicit predicate wins.** A non-empty `--log-predicate` applies as given. The CI input of that name works the same way. An investigator who wants the full log passes `TRUEPREDICATE`. This adds no config key or mode.
3. **Measurement and docs.** This unit repeats the measurement with the [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md) benchmark. It uses at least 30 interleaved runs. It records the saved bytes on a traced showcase run. It updates three pages: the evidence guide, the capture reference, and [the CI guide](../../docs/guides/ci.md). The CI guide documents `TRUEPREDICATE`.

The default predicate:

```text
NOT (subsystem == "com.apple.dt.xctest" AND category == "Default")
```

### What an investigator loses

Unit 1 removes the XCTest accessibility-query trace that the app process writes. A reader who wants a runner query and its match reads the action log and the driver call trace. A reader who debugs XCTest itself passes `TRUEPREDICATE`.

SpringBoard and `testmanagerd` lose the lines of that one category alone. SpringBoard's other lines (permission and system alerts) stay. So do `runningboardd` (termination reasons), the app's own lines, and the other daemons.

### Glossary

This item adds no term. It uses "device log" and "evidence interval" as the glossary defines them.

## Alternatives considered

- **Scope to the app's process.** This keeps about 58 percent of the lines and 43 percent of the bytes. The query trace stays, because the app process writes it. SpringBoard (17 percent of the bytes) and the lifecycle daemons go. Those hold the lines that explain an app that vanished. The saving does not repay that loss.
- **An opt-in `capture.deviceLog` mode.** It adds a config surface to save at most 0.08 s per scenario. Every user would have to know to choose it.
- **Skip the `lsof` check.** It costs 40–60 ms, and the code runs it after every stop on purpose. The guest's first output does not prove that `simctl` can forward the signal. The runner machine cannot tell afterward whether it did. A leaked stream would keep writing into the next scenario. That risk outweighs the saving.
- **Mask as a stream.** Reading costs under 2 ms. Masking time follows the patterns, not the I/O. A stream would save nothing measurable.
- **Close as too small.** On time alone this is a close call. The saving is at most 0.08 s per scenario against about 5 s of boundary per scenario. We keep the item because the evidence improves. The change is also small and local.
- **A per-target predicate.** The excluded category comes from the driver, not from an app. A per-target default would repeat the same string in every target. A target that needs more can set `--log-predicate`.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1: default predicate for the Simulator stream
- [x] Unit 2: an explicit predicate replaces the default
- [ ] Unit 3: measurement and docs

Log:

- 2026-12-21: Units 1 and 2 landed with the documentation part of unit 3 ([#3266](https://github.com/bajutsu-e2e/bajutsu/pull/3266)). The measurement
  part of unit 3 needs a Simulator and stays open.

## References

- [BE-0424](../BE-0424-app-crash-diagnostics/BE-0424-app-crash-diagnostics.md): app diagnostics that read the `.ips` report, not this log.
- [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md): the driver call trace that already records each runner query.
- [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) and [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md): the latency measurements and the benchmark that unit 3 reuses.
- Pull request [#3099](https://github.com/bajutsu-e2e/bajutsu/pull/3099): concurrent start of the video and the log, which owns when the capture starts.
