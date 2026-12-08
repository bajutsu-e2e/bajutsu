**English** · [日本語](BE-0336-serve-device-farm-bounded-fan-out-ja.md)

# BE-0336 — serve-driven Device Farm dispatch with bounded per-scenario fan-out

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0336](BE-0336-serve-device-farm-bounded-fan-out.md) |
| Author | [@hirosassa](https://github.com/hirosassa) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0336") |
| Implementing PR | [#1425](https://github.com/bajutsu-e2e/bajutsu/pull/1425) (Unit 1 — submitter core migration); [#1429](https://github.com/bajutsu-e2e/bajutsu/pull/1429) (Unit 2 — batch executor seam); [#1435](https://github.com/bajutsu-e2e/bajutsu/pull/1435) (Unit 3 — per-scenario fan-out); [#1438](https://github.com/bajutsu-e2e/bajutsu/pull/1438) (Unit 4 — device budget); [#1440](https://github.com/bajutsu-e2e/bajutsu/pull/1440) (Unit 5 — durable poll state); [#1441](https://github.com/bajutsu-e2e/bajutsu/pull/1441) (Unit 6 — docs and faked-AWS coverage); [#1641](https://github.com/bajutsu-e2e/bajutsu/pull/1641) (real-AWS fix — source-tree package root and nested-artifact landing) |
| Topic | Device-cloud execution |
| Related | [BE-0235](../BE-0235-aws-device-farm-submitter/BE-0235-aws-device-farm-submitter.md), [BE-0236](../BE-0236-device-cloud-provider-abstraction/BE-0236-device-cloud-provider-abstraction.md), [BE-0198](../BE-0198-serve-state-job-registry-split/BE-0198-serve-state-job-registry-split.md) |
<!-- /BE-METADATA -->

## Introduction

This item lets the serve web UI dispatch AWS Device Farm runs directly. It also splits the dispatch one scenario at a time, so scenarios run in parallel under a bounded device budget.

Bajutsu can already run Android and iOS scenarios on Device Farm, but only through the batch submitter of [BE-0235](../BE-0235-aws-device-farm-submitter/BE-0235-aws-device-farm-submitter.md). A manual GitHub Actions workflow packages every scenario into one run, and that run executes the scenarios back to back on a single reserved device.

This item moves that capability into serve, the surface where operators already dispatch runs and watch history, and changes its shape. Serve fans out one Device Farm run per scenario instead of one run for the whole suite. A configurable device budget `K` caps how many of those runs hold a reservation at once.

The device budget is the primary control. A hosted deployment must never reserve more Device Farm devices than its quota allows. Per-scenario parallelism fills the budget up to `K` without exceeding it.

## Motivation

The batch submitter serializes the suite. One run holds one reserved device, and its test spec lists the scenarios as sequential `bajutsu run` commands. Wall-clock time grows with the scenario count while every other device in the pool sits idle. A device cloud's value is running on many devices at once, and the shape shipped in [BE-0235](../BE-0235-aws-device-farm-submitter/BE-0235-aws-device-farm-submitter.md) uses one. Splitting the suite into one run per scenario turns that idle capacity into parallelism.

The capability also lives only in continuous integration today. A contributor reaches Device Farm by dispatching a GitHub Actions workflow by hand, away from the serve web UI. Serve already owns three things:

- run dispatch
- the concurrency caps of its job registry ([BE-0198](../BE-0198-serve-state-job-registry-split/BE-0198-serve-state-job-registry-split.md))
- run history for local device-pool runs

Extending serve to Device Farm gives the same operators the same surface for the cloud, instead of a second, hidden path.

The device count is the hard constraint that orders the two requirements. Device Farm reservations draw on a finite quota and cost money. A hosted Bajutsu serving many users must therefore cap how many devices it reserves at any moment. Unbounded per-scenario fan-out would reserve one device per scenario and overrun the quota. The parallelism this item introduces is what makes the cap necessary.

The device budget is thus the requirement that takes priority, and per-scenario parallelism is the requirement it bounds. Run as many scenarios in parallel as the budget allows, and no more.

None of this touches the verdict. A Device Farm run reports pass or fail from Bajutsu's own `manifest.json`, as a local run does, so prime directive 1 holds. The submission and polling machinery stays off the `run` / CI verdict path, and no large language model (LLM) call enters it.

## Detailed design

The design reuses two assets instead of building new machinery:

- The per-scenario execution unit is the `submit_and_collect` function of [BE-0235](../BE-0235-aws-device-farm-submitter/BE-0235-aws-device-farm-submitter.md).
- The bounded queue is serve's executor seam together with the job registry's concurrency caps ([BE-0198](../BE-0198-serve-state-job-registry-split/BE-0198-serve-state-job-registry-split.md)).

The device budget `K` maps onto the same atomic cap that already limits concurrent local runs. "Limit the device count" and "limit concurrent Device Farm jobs" thus become one mechanism.

The work breaks down into six units.

1. **Single-scenario submission unit.** `scripts/devicefarm_submit.py` already renders a scenario list into the test spec with `render_test_spec`. It uploads and executes the spec with `submit_and_collect`. Today the caller passes the whole suite to `render_test_spec`. Confirm the one-scenario invocation as the fan-out unit, so each Device Farm run carries exactly one scenario and reports that scenario's verdict from its manifest.

2. **Device Farm executor for serve.** Add an executor implementation alongside the local-thread and database-queue executors that serve already selects between. Its dispatch submits a Device Farm run for one scenario, polls the run to completion within the 150-minute hard cap the batch topology imposes, and records the manifest verdict. The executor stays off the verdict path. It ferries a deterministic run to the cloud and back, and makes no pass/fail judgment of its own.

3. **Per-scenario fan-out.** Add a serve dispatch mode that expands a scenario-set request into one job per scenario. Serve already dispatches one job per scenario for local runs. The fan-out is therefore a thin layer that enumerates the requested scenarios and registers a job for each.

4. **Device budget `K`.** Bound the number of in-flight Device Farm jobs with the job registry's concurrency cap, keyed on the Device Farm device pool as the contended resource. At most `K` runs reserve devices at once, and the rest queue.
   - The default `K` lives in config under `targets.<name>`, which keeps the per-target difference in config as prime directive 3 requires. A request may lower it.
   - Pin Device Farm's own `maxDevices` to one per run, so a single run reserves a single device. The Bajutsu-side cap alone then governs the device count.

5. **Durable state for long polls.** Prefer the hosted, database-backed backend, where the database-queue executor enqueues each job and workers lease it. The run's state (queued, submitted, polling, done) persists, so a serve restart during a 150-minute poll resumes the run instead of losing it. The local single-process backend keeps a thinner, best-effort path on a background thread for a single-operator deployment.

6. **Documentation and tests.** Extend the bilingual Device Farm how-to with the serve dispatch flow and the device-budget setting. Cover the fan-out and the cap with the in-memory AWS fake that [BE-0235](../BE-0235-aws-device-farm-submitter/BE-0235-aws-device-farm-submitter.md) already uses. The gate then exercises the seam without reaching real AWS.

## Alternatives considered

**One run with a `K`-device pool, letting Device Farm shard the scenarios.** A single `schedule_run` against a pool of `K` devices looks simpler than `K` separate submissions. However, Device Farm's custom test environment replicates the test spec on every device in the pool. It does not distribute scenarios across the devices. This approach would rerun the whole suite `K` times instead of splitting it. It cannot give per-scenario parallelism without extra sharding logic inside the spec. This item therefore fans out one run per scenario on the Bajutsu side, where the budget `K` and the device count are the same number.

**Keep Device Farm in continuous integration and add a build matrix.** A GitHub Actions matrix could dispatch one workflow leg per scenario and bound the legs. That bounds parallelism at the continuous-integration layer. It leaves serve, where operators already dispatch and watch runs, without the capability. It also cannot share serve's per-user and per-org caps or its run history. This item makes serve the primary path and leaves the existing manual workflow in place for headless use.

**A dedicated device semaphore separate from the job registry.** A standalone semaphore for Device Farm devices would work. The job registry, however, already enforces atomic global, per-user, and per-org caps ([BE-0198](../BE-0198-serve-state-job-registry-split/BE-0198-serve-state-job-registry-split.md)). A second mechanism would duplicate that logic and drift from it. This item routes the device budget through the registry's existing cap.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Single-scenario submission unit — expose and confirm the one-scenario `submit_and_collect`
  invocation as the fan-out unit.
- [x] Device Farm executor for serve — submit and poll one scenario, record the manifest verdict off
  the verdict path.
- [x] Per-scenario fan-out — expand a scenario-set request into one job per scenario.
- [x] Device budget `K` — bound in-flight Device Farm jobs through the job registry, default from
  config with a per-request override, and pin Device Farm `maxDevices` to one.
- [x] Durable state for long polls — persist queued/polling/done state on the hosted backend; keep a
  best-effort local path.
- [x] Documentation and tests — bilingual how-to update and faked-AWS coverage of the fan-out and the
  cap.

Log:

- [#1425](https://github.com/bajutsu-e2e/bajutsu/pull/1425) (Unit 1) — migrated the submitter core (`render_test_spec`, `build_package`,
  `verdict_from_manifest`, `submit_and_collect` and its helpers, the `DeviceFarmClient` / `Transfer`
  seams) from `scripts/devicefarm_submit.py` into `bajutsu/cloud/devicefarm.py`, so serve's coming
  fan-out and executor reuse one submitter on the coverage-measured path; `scripts/devicefarm_submit.py`
  is now a thin CLI wrapper holding only argparse and the real boto3/urllib adapters. Confirmed the
  one-scenario invocation as the fan-out unit (a single-scenario spec renders exactly one `bajutsu run`).
  Beyond the move, this hardens artifact collection: `_safe_extract` now rejects symlink members and
  `_store_artifact` sanitizes the artifact extension against path separators, each with a new test. The
  existing faked-AWS suite passes unchanged.
- [#1429](https://github.com/bajutsu-e2e/bajutsu/pull/1429) (Unit 2) — added the provider-generic batch seam `bajutsu/serve/batch_provider.py` (a
  `BatchProvider` Protocol + a fail-closed registry) and its first concrete, `DeviceFarmBatchProvider`,
  which renders a one-scenario spec, packages the project, and schedules one run reserving a *single*
  device via `deviceSelectionConfiguration` + `maxDevices:1` (the CI batch path keeps its static
  `devicePoolArn`). `Job` gained a `batch` request; serve's `run_job` branches on it to submit through
  the seam, land the downloaded run under `runs_dir`, and record the manifest verdict — no local device,
  no subprocess, off the `run`/CI verdict path. Scope is the executor mechanism, exercised end to end
  against the in-memory AWS fake; config-driven provider registration and the hosted object-store /
  durable-worker path follow in Units 3–5.
- [#1435](https://github.com/bajutsu-e2e/bajutsu/pull/1435) (Unit 3) — added the per-scenario fan-out dispatch: a neutral `POST /api/run-set` endpoint
  (`start_run_set`) expands a scenario-set request into one cloud-batch `Job` per scenario, each carrying
  its own `BatchRequest`, registered through the same concurrency-capped tail (`_register_and_dispatch`)
  as every other run. The target's config declares which batch provider its cloud runs use through a new
  `cloudBatch` field (`TargetConfig` → `Effective`), so the request never names a provider — the executor
  kind is a config decision, not a client one (design point ④). Scenarios are the requested subset or, when
  omitted, every scenario in the target's dir; each is resolved to its trusted runnable *before* any
  dispatch, so an unknown name fails the whole request closed with no partial fan-out. A web target, a
  target with no `cloudBatch`, one with no installable `appPath`, or a config/scenario that sits outside
  the run directory the provider packages is refused loudly. The device budget that bounds how many of
  these reserve a device at once is Unit 4.
- [#1438](https://github.com/bajutsu-e2e/bajutsu/pull/1438) (Unit 4) — bounded the per-scenario fan-out with the device
  budget `K`: a new per-target `cloudBatchBudget` (`TargetConfig` → `Effective`) resolves the default
  device count, and `start_run_set` keys the job registry's concurrency cap on the batch provider (the
  contended device pool) so at most `K` of a target's cloud runs reserve a device at once — the rest are
  deferred as a routine partial dispatch rather than an error. `JobRegistry.try_register` gained a
  `max_concurrent_batch` cap keyed on `job.batch.provider`, computed atomically under the same lock as the
  global/per-user/per-org caps, and `ServeState.try_register` forwards the per-target budget per call. A
  per-request `deviceBudget` may only *lower* the budget (`min` of the two); a non-positive or malformed
  request value, and a non-positive `cloudBatchBudget` in config, are both rejected loudly rather than
  silently meaning "unlimited" (determinism first). Device Farm's `maxDevices` stays pinned to one per run
  (Unit 2), so the Bajutsu-side cap alone governs the device count. The verdict path is untouched. Durable
  queued/polling state on the hosted backend and the bilingual how-to follow in Units 5–6.
- [#1440](https://github.com/bajutsu-e2e/bajutsu/pull/1440) (Unit 5) — made a cloud-batch run durable across a serve
  restart. First, the request now travels: `job_spec` serializes `Job.batch` and the worker rebuilds it, so a
  batch job dispatched through the DB queue runs on the batch seam on the hosted backend instead of degrading to
  a local subprocess. Then the long poll resumes: `submit_and_collect` reports the scheduled run ARN through an
  `on_scheduled` callback and `collect_run` (split from it) polls and downloads an already-scheduled run, so
  `DeviceFarmBatchProvider.submit` persists the ARN the moment the run is scheduled and, on a re-lease, resumes
  polling that run rather than re-uploading and rescheduling — the in-flight run and its reserved device are not
  orphaned. A new `jobs.batch_state` column (migration 0013 — `NOT NULL`, defaulting to `{}`) plus
  `Repository.save_batch_run_arn` / `load_batch_run_arn` back the checkpoint on the hosted DB backend; the local single-process backend passes no
  checkpoint (a restart there loses all in-memory state regardless), keeping the thinner best-effort path the
  design calls for. The verdict path is untouched, exercised end to end against the in-memory AWS fake. The
  bilingual how-to and the wider faked-AWS coverage are Unit 6.
- [#1441](https://github.com/bajutsu-e2e/bajutsu/pull/1441) (Unit 6) — documented the serve dispatch
  path and widened the faked-AWS coverage, closing the item. `docs/devicefarm.md` and its `docs/ja/` mirror
  gained a "Dispatching from serve" section: the per-scenario fan-out contrasted with the submitter's single
  serialized run, the two per-target config fields (`cloudBatch` selecting the provider, `cloudBatchBudget`
  setting the device budget `K` keyed on the provider pool), the `POST /api/run-set` request (its optional
  `scenarios` subset and lower-only `deviceBudget`, fail-closed on an unknown scenario, the routine partial
  dispatch when the budget is full, and the loud refusals), the restart-durable checkpoint on the hosted
  backend, and the unchanged manifest verdict. A new `tests/serve/test_run_set_devicefarm.py` drives the
  fan-out end to end through the real `DeviceFarmBatchProvider` against the in-memory Device Farm fake — the
  gap the earlier units left, since `test_run_set` stops at the dispatch layer and `test_batch_provider` runs
  a single scenario: three scenarios fan out to three scheduled runs that each land their own run and PASS
  verdict, a failing manifest surfaces as a failed job (verdict from `manifest.json`, not Device Farm's
  classification), and the device budget bounds a faked fan-out to `K` runs. No product code changed; the cap's
  provider-keyed counting stays covered by `test_job_registry_caps_concurrent_batch_by_provider_pool`.

## References

- [BE-0235 — AWS Device Farm batch submitter](../BE-0235-aws-device-farm-submitter/BE-0235-aws-device-farm-submitter.md)
  — the batch submitter and `submit_and_collect` this item fans out and drives from serve.
- [BE-0236 — Device-cloud provider abstraction](../BE-0236-device-cloud-provider-abstraction/BE-0236-device-cloud-provider-abstraction.md)
  — the live-device topology, distinct from the batch topology this item extends.
- [BE-0198 — serve state and job-registry split](../BE-0198-serve-state-job-registry-split/BE-0198-serve-state-job-registry-split.md)
  — the job registry whose concurrency cap enforces the device budget.
- [`docs/devicefarm.md`](../../docs/guides/device-cloud.md) — the Device Farm how-to this item extends with the
  serve dispatch flow.
