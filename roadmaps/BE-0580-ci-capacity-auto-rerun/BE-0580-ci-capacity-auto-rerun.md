**English** · [日本語](BE-0580-ci-capacity-auto-rerun-ja.md)

# BE-0580 — Re-run a job that never started for runner capacity

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0580](BE-0580-ci-capacity-auto-rerun.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0580") |
| Implementing PR | [#2927](https://github.com/bajutsu-e2e/bajutsu/pull/2927) |
| Topic | CI / build infrastructure |
<!-- /BE-METADATA -->

## Introduction

A macOS job that GitHub never starts for lack of hosted-runner capacity turns the `E2E (iOS)` gate red
until someone re-runs it by hand. We add a small `workflow_run` workflow that re-runs such a job on its
own, a bounded number of times. The gate keeps its verdict: a job that has not run still fails the
required check.

## Motivation

[BE-0579](../BE-0579-ci-runner-capacity-cancel-gate/BE-0579-ci-runner-capacity-cancel-gate.md) taught
the gate to name a job that never started for lack of capacity, and it told the reader to re-run that
job. The reader still performs the re-run. Issue #2889 records the cost: on one pull request the
`codegen (xcuitest)` job was cancelled this way on three reruns in a row, and the workflow passed on
its seventh run. Each cancelled job leaves no log and no step, so every re-run is a click with no
information behind it. The [BE-0579](../BE-0579-ci-runner-capacity-cancel-gate/BE-0579-ci-runner-capacity-cancel-gate.md) item named this follow-up as its own alternative: a later item can
add the retry on top of the classifier.

After this change ships, a pull request whose macOS job was never acquired recovers without a click.
The run that failed for capacity is followed by a new attempt of that job, and the `E2E (iOS)` check
turns green on that attempt when the change itself is sound. A reader checking the pull request's
Actions tab sees at most a few extra attempts on a capacity-starved run, and none on a run without a capacity cancellation.

## Detailed design

### 1. Pick the job to re-run

`scripts/ci_capacity_rerun.py` reads the finished run's jobs through the helpers that
[`scripts/ci_capacity_cancel.py`](../../scripts/ci_capacity_cancel.py) already exports. A job qualifies when all three facts hold, and the run itself must still be current (see the head check below):

- its conclusion is `cancelled`
- it has no assigned runner and no step that began
- its check-run annotation carries the "not acquired by Runner" text

A job cancelled by a newer push, or killed by `timeout-minutes`, fails the third fact and is never
re-run. An API error leaves the job unqualified, so a read failure retries nothing.

The run must also still be current. The script compares the run's `head_sha` with the current head of its branch and re-runs nothing when they differ. Both E2E workflows cancel an in-progress run of the same ref when a newer one starts, and we have not confirmed that a re-run attempt stays outside that group, so a stale run could cancel the run of the newer push. An unreadable head counts as stale, and a run from a fork is left alone, because its head branch lives in another repository.

### 2. Re-run one job per event

The script re-runs the first qualifying job through the single-job endpoint
(`POST /repos/{repo}/actions/jobs/{job_id}/rerun`). That endpoint also re-runs the job's dependents,
so the `E2E (iOS)` aggregate runs again with it. We chose it because it re-runs only the starved job and its dependents, never a job whose failure is real. We have not confirmed whether `rerun-failed-jobs` includes a cancelled job, and it would also re-run every other failed job. A community report says GitHub accepts one job per call and refuses a second call against a job of an older attempt, so a second qualifying job waits for the next
event: the new attempt finishes, fires the workflow again, and the script re-runs the next job. The cost is one extra attempt per additional starved job, and the attempt cap below counts it. We have not confirmed that the completion of a re-run started with `GITHUB_TOKEN` fires `workflow_run` again, because GitHub documents that `GITHUB_TOKEN` events create no new runs. If it does not, each run gets one automatic retry; a token minted from the repository's GitHub App would lift that limit and is the follow-up.

### 3. Bound the loop

The script takes the run's attempt number and a cap, `5` by default. It re-runs nothing when the
attempt number has reached the cap, and it prints a notice that says why. The cap counts the run's attempts whatever their origin, so a contributor's manual re-runs spend it too: it is a ceiling on a run's attempts, not a counter of this script's retries. When a re-run's completion fires `workflow_run` again, the cap is what ends a persistent starvation. A job that
never started consumes no runner minutes, so the cap bounds queue churn, not spend.

### 4. The workflow

`.github/workflows/ci-capacity-rerun.yml` runs on `workflow_run` of `iOS E2E (Simulator)`, type `completed`. That workflow ends in `failure` when its `E2E (iOS)` aggregate fails, which a cancelled macOS job causes. The job runs only when the run's conclusion is `failure`. A superseded run concludes `cancelled`, so it is skipped. `Swift (BajutsuKit)` also has a macOS job, but it is a single job with no aggregate, so a capacity cancellation most likely concludes the run as `cancelled`, and the filter would skip it. We leave it out until we confirm how such a run concludes. The job has these properties:

- It checks out the default branch, never the run's head, because `workflow_run` executes with write
  permissions and must not run code from a pull request.
- It holds `actions: write`, `checks: read`, and `contents: read`, and nothing else.
- It runs on `ubuntu-latest` with the system `python3`, so it takes no macOS slot.
- It never fails the workflow on an API or payload error (a refused re-run is a warning; an unreadable read re-runs nothing), because a retry helper that turns red adds
  a second failure to the one it tried to fix.

### 5. Tests and documentation

A unit test drives the script with recorded job and annotation payloads: a capacity cancellation, a
timeout, a superseded run, a started job, two starved jobs, a run at the cap, a stale head, and an API error. Each
asserts which call the fake `gh` received. A second test pins the workflow: its trigger names the iOS lane alone, its checkout takes no head ref, and its permissions are the three above.
Neither test calls a language model.

The page `docs/contributing/gate-and-ci.md` gains a workflow row and a changed bullet. The bullet no
longer tells a contributor to re-run by hand first; it says the retry is automatic and bounded, and
the gate stays red until a job has run.

## Alternatives considered

- **Re-run the whole run.** `gh run rerun` without a job id re-runs every macOS job again, including
  the ones that passed, which spends the runner minutes this item is trying not to waste.
- **Use `rerun-failed-jobs`.** We have not confirmed that it includes a cancelled job, and it re-runs every other failed job too, including one whose failure is real.
- **Retry inside the workflow.** A job that GitHub never starts runs no step, so no in-job retry can
  run. Only a workflow outside the run can act.
- **Treat a capacity cancellation as neutral.**
  [BE-0579](../BE-0579-ci-runner-capacity-cancel-gate/BE-0579-ci-runner-capacity-cancel-gate.md)
  rejected it: a required check must not pass while a job has not run.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Add `scripts/ci_capacity_rerun.py` with its unit tests
- [x] Add `.github/workflows/ci-capacity-rerun.yml` and the test that pins it
- [x] Document the retry in `docs/contributing/gate-and-ci.md`

## References

- Issue #2889: macOS jobs cancelled for runner capacity turn `E2E (iOS)` red.
- [BE-0579](../BE-0579-ci-runner-capacity-cancel-gate/BE-0579-ci-runner-capacity-cancel-gate.md): the
  classifier this item builds on, and the source of the "later item can add the retry" note.
- [BE-0561](../BE-0561-ci-execution-plan-redesign/BE-0561-ci-execution-plan-redesign.md): the
  status-job rules that keep the gate red.
