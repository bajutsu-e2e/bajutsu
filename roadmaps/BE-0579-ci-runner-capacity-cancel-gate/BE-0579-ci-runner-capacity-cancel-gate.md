**English** · [日本語](BE-0579-ci-runner-capacity-cancel-gate-ja.md)

# BE-0579 — Name a runner-capacity cancellation in the E2E (iOS) gate

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0579](BE-0579-ci-runner-capacity-cancel-gate.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0579") |
| Implementing PR | [#2923](https://github.com/bajutsu-e2e/bajutsu/pull/2923) |
| Topic | CI / build infrastructure |
<!-- /BE-METADATA -->

## Introduction

The `E2E (iOS)` gate cannot say why a macOS job stopped. A superseded run, a timeout, and a lack of
hosted-runner capacity all look alike to it. We teach the gate to recognize a job that GitHub never
started for lack of capacity. The gate then names that job in its message. The gate still reports red,
because a required check must not go green while a job has not run.

## Motivation

A macOS job on a GitHub-hosted runner can end before it starts. GitHub then annotates the job and
cites capacity constraints. The annotation says that no hosted runner acquired the job after repeated
attempts. No step of the job ran, so the job has no log to read.

The `E2E (iOS)` gate then prints `E2E failed`. Issue #2889 records what that costs. On one pull
request, the `codegen (xcuitest)` job ended this way on three reruns in a row. The workflow went green
on its seventh run. A contributor opened each stopped job to learn that the change had broken nothing.

Today the gate cannot tell the causes apart. Its loop in `.github/workflows/ios-e2e.yml` treats a red
job and a cancelled job alike. The value `needs.<job>.result` carries nothing finer. A cancelled job
may mean a newer push superseded the run. It may mean `timeout-minutes` stopped the job. It may mean
the runner pool had no free slot.

After this change ships, a red `E2E (iOS)` check names capacity as its cause. The log and the
annotations both say so. The message names each job that never started. It tells the reader to re-run those
jobs. The reader no longer sees a bare `E2E failed`, and opens no macOS job to learn the
cause. A job cancelled for another reason keeps the plain message.

## Detailed design

### 1. Classify each cancelled job

A new script, `scripts/ci_capacity_cancel.py`, takes the run id. It also takes the display names of
the gate's `needs` jobs that reported `cancelled`. An example is the name
`codegen (xcuitest)`, where the key `codegen` would not match. The
jobs API reports each job's `name:` and never its workflow key. The gate's step maps every `needs` id
to the `name:` the workflow gives it. The script lists the run's jobs through the Actions
API:

- jobs: `GET /repos/{owner}/{repo}/actions/runs/{run_id}/jobs`
- annotations of one check run: `GET /repos/{owner}/{repo}/check-runs/{id}/annotations`

For each named job, the script reads the annotations of its check run.

A job counts as cancelled for capacity when both facts hold:

- the job has no started step and no assigned runner
- an annotation carries the "not acquired by Runner" text

The annotation read is not new. Two scripts already read a check run's annotation to classify a
cancelled job:

- `scripts/ci_telemetry.py`
- `scripts/ci_queue_report.py`

Today, `ci_queue_report.py` alone applies a never-started pre-filter. The other script reads the
annotation for every cancelled job. This item extracts the read into one helper. The helper
sits beside the module that wraps the GitHub CLI. Each caller keeps its own never-started condition.
A timeout classifier skips a job that never started. This classifier reads an annotation for such a
job alone. GitHub's wording lives in a single named constant.

An API error makes the script classify the job as an ordinary cancellation. A job that fails either
fact gets the same classification.

### 2. Report the cause in the gate

The `E2E (iOS)` job in `.github/workflows/ios-e2e.yml` calls the script when a result is `cancelled`.
The script prints one `::error::` line per job that never started. An example line follows.

```text
::error::codegen (xcuitest) never started: hosted-runner capacity. Re-run the jobs that never started.
```

The script also appends the same list to the step summary.

In every case, the gate keeps its non-zero exit. A required check that went green with a job unrun would be a
mistake. [BE-0561](../BE-0561-ci-execution-plan-redesign/BE-0561-ci-execution-plan-redesign.md)'s status-job rules exist to prevent that mistake. This change adds a cause to the red
result and leaves the verdict alone. The gate job gains the `actions: read` and `checks: read`
permissions. Both read run metadata and write nothing.

### 3. Tests

A unit test feeds the script recorded job and annotation payloads. The payloads cover three cases:

- a capacity cancellation
- a timeout cancellation
- a superseded-run cancellation

A second test extends the existing gate test. It asserts that the gate step calls the script for
every job in its `needs:` list. Neither test calls a language model, so the gate stays deterministic.

### 4. Documentation

The page `docs/contributing/gate-and-ci.md` gains a short entry. The entry explains the capacity
message. It tells a contributor to re-run the jobs that never started
after a capacity cancellation.

## Alternatives considered

- **Re-run the jobs automatically.** A separate `workflow_run` workflow would call
  `rerun-failed-jobs` after a capacity cancellation. It needs the `actions: write` permission, a loop
  guard, and an iteration cap. It also spends macOS minutes on a retry that nobody requested. This item
  names the cause first. A later item can add the retry on top of the classifier.
- **Treat a capacity cancellation as neutral.** The gate would go green while a macOS job had not run.
  A required check must not do that.
- **Enlarge the runner pool or switch to a larger runner.** Capacity grows, and so does the cost.
  [BE-0517](../BE-0517-ios-ci-simulator-service-reduction/BE-0517-ios-ci-simulator-service-reduction.md) recorded that nobody has measured the benefit.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Extract the shared annotation read into one helper, and move the two existing scripts onto it
- [x] Add `scripts/ci_capacity_cancel.py` with its unit tests
- [x] Wire the gate step and the permissions in `.github/workflows/ios-e2e.yml`
- [x] Extend `tests/test_e2e_gate_needs.py`
- [x] Document the message in `docs/contributing/gate-and-ci.md`

Log:

- [#2923](https://github.com/bajutsu-e2e/bajutsu/pull/2923): units 1 to 5 shipped. Two points differ from the design. The gate job gains a checkout of `scripts/` that runs only when a `needs` result is `cancelled`, because the job had no checkout. The classifier call also needs `GH_TOKEN`, and the gate tests hold it empty so no test reaches the real API.

## References

- Issue #2889: macOS jobs cancelled for runner capacity turn `E2E (iOS)` red.
- [BE-0561](../BE-0561-ci-execution-plan-redesign/BE-0561-ci-execution-plan-redesign.md): the
  status-job rules that this item keeps.
- [BE-0502](../BE-0502-ci-flake-telemetry/BE-0502-ci-flake-telemetry.md): the CI telemetry, which
  leaves cancelled jobs out.
- [BE-0517](../BE-0517-ios-ci-simulator-service-reduction/BE-0517-ios-ci-simulator-service-reduction.md):
  the runner-size alternative.
