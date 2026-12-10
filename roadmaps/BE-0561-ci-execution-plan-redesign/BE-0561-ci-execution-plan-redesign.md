**English** · [日本語](BE-0561-ci-execution-plan-redesign-ja.md)

# BE-0561 — Rebuild the CI workflow plan around the concurrency cap

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0561](BE-0561-ci-execution-plan-redesign.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0561") |
| Implementing PR | [#2807](https://github.com/bajutsu-e2e/bajutsu/pull/2807) |
| Topic | CI / build infrastructure |
| Related | [BE-0517](../BE-0517-ios-ci-simulator-service-reduction/BE-0517-ios-ci-simulator-service-reduction.md), [BE-0282](../BE-0282-real-backend-network-coverage/BE-0282-real-backend-network-coverage.md), [BE-0305](../BE-0305-driver-resilience-fault-injection/BE-0305-driver-resilience-fault-injection.md) |
<!-- /BE-METADATA -->

## Introduction

A pull request waits too long for CI results. The cause is queueing for a runner, not slow jobs.
The organization is on the GitHub Free plan. That plan allows 20 concurrent jobs, and at most 5 of
them can run on macOS. One push to an on-device pull request asks for about 153 macOS minutes. The
five macOS slots supply 300 minutes an hour. This item restructures the workflows. Each push then
asks for far fewer slot minutes, and the required checks finish sooner.

## Motivation

We measured the 150 most recent workflow runs, about 590 jobs, on 2026-12-06. Three facts explain
the delay.

First, every on-device pull request pays for jobs that never block a merge. The iOS workflow holds
six gating jobs, about 67 macOS minutes. It also holds six non-gating "signal" jobs, about 86 macOS
minutes. The Android workflow has the same split on Linux. About 59 slot minutes gate, and about 42
minutes signal. A signal job lets new coverage prove itself before it gates a merge
([BE-0282](../BE-0282-real-backend-network-coverage/BE-0282-real-backend-network-coverage.md),
[BE-0305](../BE-0305-driver-resilience-fault-injection/BE-0305-driver-resilience-fault-injection.md)).
Signal jobs still occupy the same slots as the gate.

Second, the queue is longest where the cap is lowest. The median macOS wait ran from 421 to 1847
seconds by job, and the worst wait reached 34 minutes. The median Android wait ran from 250 to 540
seconds. The Android `smoke` job is also the longest single job. It runs every scenario in series on
one emulator and takes about 34 minutes.

Third, some cost is pure duplication. The iOS `visual`, `network`, and `device-group` jobs rebuild
the app that `build` already made. Each pull request runs Android conformance on three
Application Programming Interface (API) levels. Each level takes about 16 minutes. CodeQL runs a 25-minute Swift analysis on macOS for every push to `main`. The CodeQL
concurrency group cancels the previous run on `main`. A burst of merges then spends the slots and never finishes the
analysis.

A reader can check the outcome later as a quantity. After the change, the macOS queue wait stays
under 5 minutes at the 90th percentile. The iOS gate finishes in 25 minutes or less at the median.
The Android gate finishes in 15 minutes or less. One on-device push asks for about 67 macOS minutes
instead of 153 minutes. The report script in unit 7 prints these numbers. Anyone can recheck the claim.

## Detailed design

This item changes workflow configuration and two scripts. The product code and the `run` verdict
stay as they are. No model enters the verdict path, so prime directive 1 holds.

A job asks for a runner slot, so the unit of cost is the slot minute, the time a job holds a
runner. The design cuts slot minutes per push first. It shortens the critical path second.

### 1. Make CodeQL on `main` cheap and keep a weekly baseline

Cancellation in `codeql.yml` works at the workflow level. Any merge to `main` cancels an
in-flight run. A running Swift analysis is no exception.
A paths filter inside the jobs cannot change that. It would also skip the Swift job on the run
that did the cancelling.

The `analyze-swift` job moves from `codeql.yml` to its own workflow, `codeql-swift.yml`.
That workflow gets its own concurrency group per event. It runs on a push to `main` that touches
Swift paths. It also runs on the weekly schedule and on `workflow_dispatch`.
A workflow-level `paths` filter stops a non-Swift merge from starting the workflow.
Such a merge cancels nothing.

`codeql.yml` keeps its Swift job, with a narrower condition.
The job runs on a pull request that touches Swift paths.
It also runs on every `merge_group` event, because the path detection has no diff data there.
Without that clause, the queue would skip Swift and still report a green `CodeQL` check.
Each weekly run, push, or dispatch starts one Swift analysis, in `codeql-swift.yml`. The required `CodeQL` check keeps its name and meaning.

A later Swift-touching merge cancels an older Swift run and analyses the newest commit.
The weekly run guarantees a completed Swift baseline.
The cost is at most one macOS slot, and arises on a merge that touches Swift paths.

### 2. Split each on-device workflow into a gate tier and a signal tier

The gate tier keeps today's required jobs.

| Platform | Gate jobs |
|---|---|
| iOS | `build`, `run`, `codegen`, `bundled-runner`, `conformance`, `fault-injection` |
| Android | `smoke`, `conformance`, `network`, `fault-injection` |

The signal tier moves to its own workflow with its own concurrency group. A label or a dispatch can
then no longer cancel the gate run on the same ref. A signal job runs in four cases:

- on a nightly schedule at an odd minute, because schedules at the top of the hour start late
- on `workflow_dispatch`
- on a pull request that changes that lane's own scenarios or workflow
- on a pull request with the label `e2e-signals`, once `labeled` joins the trigger types

Setting `types` replaces the defaults. The list reads `opened`, `synchronize`, `reopened`, and
`labeled`.

The per-job narrowing reuses `scripts/e2e_changes.py`, with two changes.
The lookup that reads a lane's workflow text learns about both workflow files.
The fragment of relevant paths for each lane names the signal workflow file as well.
Without that second change, editing the signal workflow alone would mark a pull request irrelevant.

Moving jobs out must not lower the bar. Promotion from signal to gate counts runs.
[BE-0282](../BE-0282-real-backend-network-coverage/BE-0282-real-backend-network-coverage.md) promoted a job after 50 runs in a row passed. A nightly cadence alone would need about 50 days. The
report in unit 7 counts runs per job across all four triggers. History then builds up from pull
request runs and dispatches too.

A signal job gates nothing, so a failure needs its own way to reach a person. A nightly run, or a
dispatch on `main`, ends with a job that keeps one GitHub Issue per platform. A failure opens the
Issue or comments on it. A run where every signal job passes closes it.
[Signal job failures](../../docs/contributing/README.md) says how to respond.

### 3. Harden the status jobs

Each status job (`E2E (iOS)` and `E2E (android)`) fails on `failure` or `cancelled` today. A
mistake in a tier condition could skip a gate job and still pass. Each status job gets a stronger
rule. When `changes.relevant` is `true`, every gate job must be `success`. A gate job may be
`skipped` when `relevant` is `false`. A downstream job sees `needs.<job>.result` and nothing finer. A matrix folds its legs into one value.
The gate thus uses no matrix for anything it must see per leg.
Each `smoke` shard and the gating conformance level gets its own job id, and `needs:` lists them all.

The rulesets keep pinning the status job names. A matrix value or a shard name never becomes a
required check. Renaming it would leave that check pending forever.

### 4. Reuse the build artifact in the iOS signal jobs

The signal workflow carries its own `build` job. A separate workflow cannot depend on the gate's `build`.
The `visual`, `network`, and `device-group` jobs download its products, as the other lanes do.
One signal run then builds the app once instead of three times.
That saves two builds of 3 to 8 minutes each per run.
The `visual` job keeps its pinned device model.

### 5. Run one Android API level per pull request

The gate holds one `conformance` job for API level 34, with its own job id.
The status job depends on that job.
API levels 32 and 33 move to the signal workflow as a matrix, since no gate needs them per leg.
They run nightly, and on a pull request that changes the adb driver or the resident server.

### 6. Take the Gradle warm-up off the pull request critical path

The `warm-gradle-cache` job writes a cache scoped to each pull request. Nothing on `main` writes
one, so the first push of every pull request builds cold. A nightly run on `main` takes over the
write, and the pull request jobs read that cache. The gate jobs stop waiting on the warm-up. That
saves about 2.5 minutes and one queue stage.

### 7. Shard Android `smoke` and report queue time

The `smoke` job splits into three jobs with their own ids. They hold the first half of the Compose scenarios,
the second half, and the Views subset. The longest job drops from about 34 minutes to about 12.

The parser in `scripts/e2e_changes.py` reads scenario declarations line by line.
It changes with the job split.
It also changes with the two-file lookup of unit 2.
Its test file changes in the same pull request.

A new script, `scripts/ci_queue_report.py`, reads the run history through the GitHub API. For each
job it prints queue wait and run time at the median and the 90th percentile. It groups them by
runner label and by trigger. A new rule goes into `docs/ai-development.md`. A new on-device lane
starts in the signal tier. Promotion to the gate states the slot minutes it adds.

## Alternatives considered

- **Merge the iOS gate jobs.** Folding two pairs of jobs saves about 9 percent of the
  slot minutes. The pairs are `bundled-runner` with `run`, and `fault-injection` with
  `conformance`. Each job's fixed cost is about 3 minutes of an 11 to 18 minute job. The critical path grows from about 23 to about 25
  minutes. We do not merge them.
- **Skip the on-device gate on drafts.**
  Authors mark a pull request ready after CI is green. A green run that skipped the on-device gate
  would mean nothing.
  The `ready_for_review` event would also need a full re-run.
- **A merge queue that runs the heavy lanes.** Each merge, not each push, would pay for them. The
  queue is off today. A broken change would surface after approval. A flaky lane would eject whole batches.
  Revisit the idea once this item's numbers are in.
- **Self-hosted macOS runners.** The repository is public. A pull request from a fork could run
  arbitrary code on a long-lived machine. We do not adopt them.
- **A higher concurrency limit.** GitHub Support can raise it, though a Free account may get a
  refusal. Asking costs nothing, so we ask in parallel. The plan does not depend on the answer.
- **Larger runners or arm Linux runners.** The Free plan has no larger runners. Arm Linux runners
  share the same 20-job pool. Neither adds capacity.
- **The Simulator service reduction.** [BE-0517](../BE-0517-ios-ci-simulator-service-reduction/BE-0517-ios-ci-simulator-service-reduction.md)
  owns it and measures a large drop in job time. This item leaves that decision with [BE-0517](../BE-0517-ios-ci-simulator-service-reduction/BE-0517-ios-ci-simulator-service-reduction.md).

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Make CodeQL on `main` cheap and keep a weekly baseline
- [x] Split each on-device workflow into a gate tier and a signal tier
- [x] Harden the status jobs
- [x] Reuse the build artifact in the iOS signal jobs
- [x] Run one Android API level per pull request
- [x] Take the Gradle warm-up off the pull request critical path
- [x] Shard Android `smoke` and report queue time

Log:

- 2026-12-06: proposed after measuring queue wait and job time on the 150 most recent runs.
- 2026-12-07: [#2807](https://github.com/bajutsu-e2e/bajutsu/pull/2807) implemented all seven units, plus the signal failure Issue under unit 2. Where the
  code differed from the design: a status job allows `skipped` when the job's own condition is
  false, because iOS narrows by scenario even on a relevant change. The iOS signal jobs reuse the
  build through a `PREBUILT=1` Makefile switch. The Gradle change moves only the cache writer,
  since pull request jobs already read without writing. The signal workflow file counts as
  relevant to the signal tier alone, so editing it does not run the gate. The queue-time targets
  remain to be measured with `scripts/ci_queue_report.py` after the merge.

## References

- [GitHub Actions limits](https://docs.github.com/en/actions/reference/limits): the Free plan allows
  20 concurrent jobs and 5 concurrent macOS jobs.
- [BE-0282](../BE-0282-real-backend-network-coverage/BE-0282-real-backend-network-coverage.md): the
  signal-then-gate precedent and its 50-run promotion rule
- [BE-0305](../BE-0305-driver-resilience-fault-injection/BE-0305-driver-resilience-fault-injection.md):
  a lane promoted from signal to gate
- [BE-0517](../BE-0517-ios-ci-simulator-service-reduction/BE-0517-ios-ci-simulator-service-reduction.md):
  the Simulator service reduction
