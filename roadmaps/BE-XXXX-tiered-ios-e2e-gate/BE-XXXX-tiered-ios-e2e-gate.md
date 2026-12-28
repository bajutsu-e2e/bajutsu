**English** · [日本語](BE-XXXX-tiered-ios-e2e-gate-ja.md)

# BE-XXXX — Tier the iOS E2E gate by what a pull request changed

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-tiered-ios-e2e-gate.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-XXXX%22) |
| Implementing PR | [#3298](https://github.com/bajutsu-e2e/bajutsu/pull/3298) |
| Topic | CI / build infrastructure |
<!-- /BE-METADATA -->


## Introduction

The iOS end-to-end (E2E) gate runs six macOS jobs on every pull request that is relevant to the iOS
lane. This item tiers those jobs by what the pull request changed, moves the deferred ones to a run
after the merge, and stops triggering the lane for paths no iOS job executes.

## Motivation

Hosted macOS concurrency is the bottleneck of continuous integration (CI). Of the last 80 merged
pull requests, 48 triggered the iOS lane, and 42 of those touched no iOS-specific file. The six jobs
total about 74 macOS minutes, while `build` and `run (xcuitest)` take about 22. A pull request gets
about three pushes (400 recent gate runs over 134 branches), and each one paid the full 74 minutes.

## Detailed design

The decision stays in [`scripts/e2e_changes.py`](../../scripts/e2e_changes.py), deterministic and
tested.

1. **Tier the gate.** The `changes` job writes a `tier` output.
   - `full` runs all six jobs. A change that reaches the iOS-specific surface selects it: the lane's
     own files (BajutsuKit, the Swift package manifest, the XCUITest drivers and environments, the
     showcase, the workflow and composite actions, the on-device harness modules), plus
     `codegen/xcuitest.py`, the `simctl` package, the shared iOS environment modules, the
     conformance and fault-injection harnesses, and the selector itself.
   - `core` runs `build` and `run (xcuitest)`. A change relevant only through shared code selects
     it, `pyproject.toml` and `uv.lock` included: a runtime dependency that breaks would break
     `run`, and the development group reaches only pytest harnesses that run after the merge.
   - `merge_group` is always `full`, being the last run before `main`. The merge queue is off, so
     this costs nothing today.
2. **Run the deferred jobs after the merge.** A push to `main` selects `post-merge`: every gate job
   except `run`. It diffs from the last green post-merge run, so a run GitHub drops while pending,
   or one that fails, stays covered. It has its own concurrency group and is never cancelled once
   started.
3. **Report a failure.** A `report-failures` job opens or updates one Issue, through the script the
   signal workflows use, and closes it once every job passes.
4. **Keep the required check honest.** The `E2E (iOS)` verdict reads `tier`, so a skip passes only
   where the job's own `if:` was false.
5. **Narrow the trigger.** No iOS job executes the scenario-author skill bundle, the Playwright and
   UI Automator generators, or the `record` package. The bundle now triggers no lane, each generator
   triggers only its own lane, and `record` triggers the web and Android lanes. Tests pin the proof:
   the iOS codegen recipes pass no `--emit`, and the modules that import `record` are enumerated.
   The command-line interface still imports these modules, which the fast gate covers.

### Trade-off

A failure in `codegen`, `bundled-runner`, `conformance`, or `fault-injection` caused by shared code
now surfaces after the merge. [BE-0305](../BE-0305-driver-resilience-fault-injection/BE-0305-driver-resilience-fault-injection.md) made fault injection a required check deliberately,
and conformance guards the driver contract: for a shared-code change both become a signal that
someone has to act on. A change to the XCUITest channel itself is `full`, so it is still blocked
before the merge. The post-merge run also costs about 58 macOS minutes, so a shared-code pull
request with a single push costs more in total than before. At three pushes it falls from about 222
minutes to about 124, less when merges coalesce in one pending run.
While a post-merge job stays red, the base does not advance, so every later merge, a documentation
one included, pays for that run again.

## Alternatives considered

- **Leave the deferred jobs to the nightly signal run** ([BE-0561](../BE-0561-ci-execution-plan-redesign/BE-0561-ci-execution-plan-redesign.md)). It costs less, but a
  day of merges would share one failure.
- **One concurrency group per commit.** Every merge would get its own run, which spends the macOS
  slots this item is saving.
- **Diff each post-merge run from the previous commit.** A run dropped while pending would leave its
  change untested.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — tier the gate.
- [x] Unit 2 — run the deferred jobs after the merge.
- [x] Unit 3 — report a post-merge failure.
- [x] Unit 4 — keep the required check honest.
- [x] Unit 5 — narrow the trigger.

Log:

- 2026-12-22 — all five units, in [#3298](https://github.com/bajutsu-e2e/bajutsu/pull/3298).

## References

- [`scripts/e2e_changes.py`](../../scripts/e2e_changes.py)
- [`.github/workflows/ios-e2e.yml`](../../.github/workflows/ios-e2e.yml)
- [`scripts/ci_signal_issue.py`](../../scripts/ci_signal_issue.py)
- [BE-0449](../BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs.md), which routes `bajutsu run` through the one-shot job wrapper
