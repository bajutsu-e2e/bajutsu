# Run pipeline

This page follows `bajutsu run` from the command line to the verdict.
It names the module behind each stage and the stop and retry rules. It also lists what the run injects.
The path calls no model.

## Stages

```mermaid
flowchart TD
  A["bajutsu run (wrapper)"] --> B["python -m bajutsu.run.internal"]
  B --> C["run_body: config, scenarios, checks, build"]
  C --> D["acquire devices"]
  D --> E["beforeRun commands"]
  E --> F["open pools, run_all: per scenario"]
  F --> G["capability preflight"]
  G --> H["lease, launch, readiness"]
  H --> I["run_scenario: setup, steps, expect, cleanup"]
  I --> J["RunResult"]
  J --> K["manifest.json, junit.xml, report.html"]
  K --> L["PASS or FAIL line, exit code"]
```

| # | Stage | Module |
|---|---|---|
| 1 | Wrapper spawns the run body in its own process (not on Windows) | [`bajutsu/run/cli.py`](../../bajutsu/run/cli.py) (`run`), [`bajutsu/serve/server/one_shot.py`](../../bajutsu/serve/server/one_shot.py) |
| 2 | Shared setup (`.env`, logging), then the body | [`bajutsu/run/internal.py`](../../bajutsu/run/internal.py) (`main`), [`bajutsu/cli/__init__.py`](../../bajutsu/cli/__init__.py) (`bootstrap`) |
| 3 | Config resolution and engine list | [`bajutsu/run/cli.py`](../../bajutsu/run/cli.py) (`_resolve_config_and_engines`), [`bajutsu/common/config/resolve.py`](../../bajutsu/common/config/resolve.py) |
| 4 | Scenario load and expansion | [`bajutsu/run/cli.py`](../../bajutsu/run/cli.py) (`_load_scenarios`), [`bajutsu/common/scenario/expand.py`](../../bajutsu/common/scenario/expand.py) |
| 5 | Selection and refusals (tags, worker capability, device groups) | [`bajutsu/run/cli.py`](../../bajutsu/run/cli.py) (`_filter_scenarios`), [`bajutsu/run/checks.py`](../../bajutsu/run/checks.py) (`_reject_*`) |
| 6 | App build when the binary is missing | [`bajutsu/common/runner/build.py`](../../bajutsu/common/runner/build.py) |
| 7 | Device provider, device acquisition, pool, lease | [`bajutsu/common/runner/device_provider/`](../../bajutsu/common/runner/device_provider/), [`bajutsu/common/runner/pool.py`](../../bajutsu/common/runner/pool.py) |
| 8 | `beforeRun` commands, then the per-scenario pipeline | [`bajutsu/run/dispatch.py`](../../bajutsu/run/dispatch.py) (`_dispatch`), [`bajutsu/common/runner/pipeline.py`](../../bajutsu/common/runner/pipeline.py) (`run_all`, `_ScenarioRunner`) |
| 9 | Capability preflight | [`bajutsu/common/capability/capability_preflight.py`](../../bajutsu/common/capability/capability_preflight.py) |
| 10 | Driver launch and readiness | [`bajutsu/common/runner/launch.py`](../../bajutsu/common/runner/launch.py), [`bajutsu/common/platform_lifecycle/`](../../bajutsu/common/platform_lifecycle/) |
| 11 | Step loop | [`bajutsu/common/orchestrator/loop/`](../../bajutsu/common/orchestrator/loop/) |
| 12 | Evidence | [`bajutsu/common/evidence/core/`](../../bajutsu/common/evidence/core/) |
| 13 | Manifest and report | [`bajutsu/common/runner/pipeline.py`](../../bajutsu/common/runner/pipeline.py) (`_assemble_report`), [`bajutsu/common/report/`](../../bajutsu/common/report/) |
| 14 | Verdict and exit code | [`bajutsu/run/cli.py`](../../bajutsu/run/cli.py) (`_finish`) |

## Before any device work

- `run` is a thin wrapper ([`cli.py`](../../bajutsu/run/cli.py)). It forwards its flags to `python -m bajutsu.run.internal`, which runs `run_body`.
- If a caller ends without a catchable signal, a pipe closes and the child cancels itself.
  The watcher is in [`internal.py`](../../bajutsu/run/internal.py).
- `run_body` resolves the primary target and loads and expands scenarios.
- It filters them by `--tag` and `--exclude`.
- It also checks each scenario against the worker capability.
- Every refusal here exits 2 before the run touches a device.
- Expansion replaces `use` and data rows ([`expand.py`](../../bajutsu/common/scenario/expand.py)). After it, the loop sees no component references.
- The runner builds a missing app binary from `subject.build`. The worker's command policy ([`command_policy.py`](../../bajutsu/common/capability/command_policy.py)) decides whether the command may run.
- Host-side XCUITest runner builds stop after one hour. These are `driver.runner.build`, the signed device runner build, and the bundled runner rebuild. Signing-identity reads stop after one minute. A hung `xcodebuild` or an unanswerable Keychain prompt fails the run. The error names the command and the limit. `run` also bounds `subject.build`, at one hour unless `subject.buildTimeout` says otherwise. A `SIGTERM` or `SIGHUP` that ends the run stops that app build first ([`bounded_process.py`](../../bajutsu/common/bounded_process.py)). A cancel during the run stops a runner build and its child processes at once. The scenario it stopped fails with a reason starting `cancelled`, and the run still writes its report. A `serve` or `worker` job bounds its own app build the same way ([`jobs.py`](../../bajutsu/serve/jobs.py)). The job spec carries the limit to a worker.
- Device providers ([`device_provider/`](../../bajutsu/common/runner/device_provider/)) resolve where devices come from.
  The kinds are `local`, `appium`, `leased`, and `devicefarm-host`.
- A provider decides where and never a step.
- `beforeRun` commands run once before the first lease. If one does not pass, no scenario runs and the run exits 2.

## Per scenario

[`run_all`](../../bajutsu/common/runner/pipeline.py) runs each scenario through `_ScenarioRunner.run_one`. With `--workers N` the scenarios run on a thread pool of N. Results keep declaration order.

1. **Preflight.** The runner checks the scenario's required capabilities against `capabilities_for_run`.
   That set is the actuator's, narrowed to the run's route.
   An unsupported construct ends the scenario before any lease.
   The reason reads `unsupported on backend '<actuator>' (target '<name>'): <reasons>`.
2. **Lease.** `lease(eff, scenario)` blocks until a pooled device is free. It launches the app.
   It returns a [`Lease`](../../bajutsu/common/runner/types.py). Its core members are driver, sink, relaunch.
   The others are control, collector, release.
3. **Readiness.** [`launch_driver`](../../bajutsu/common/runner/launch.py) polls until the UI has rendered. The `startWhen` selector is the strongest signal.
4. **Phases.** [`run_scenario`](../../bajutsu/common/orchestrator/loop/_functions.py) runs `setup`, `steps`, and `expect` in order. Then `cleanup` runs, dispatched by the verdict.
   Each phase numbers its steps from zero.
5. **Release.** The lease stops the app and returns the device to the pool.
6. **Result write.** The runner writes the `RunResult` and evidence under `<run>/<NN-slug>/`.

## Step loop

A step has one action. `wait` and `assert` are steps too. The loop runs these in order for an action step.

1. Check the cancel flag and the `--step` gate at the step boundary.
2. Clear a screen the pre-step read shows blocked (interrupts, entry alert).
3. Act through the action handler ([`bajutsu/common/orchestrator/actions/handlers/`](../../bajutsu/common/orchestrator/actions/handlers/)).
4. Wait for the screen to settle.
5. Capture evidence by `capturePolicy`, step `capture`, and `defaults.capture`.
6. Record a `StepOutcome`.

The rules:

- **Stop at the first error.** [`exec_steps`](../../bajutsu/common/orchestrator/loop/_step_runner.py) returns on the first step that does not pass. The phase ends.
  An error in `setup` skips `steps`. An error in `steps` skips `expect`.
- **Cleanup runs after the verdict.** Rules run in declaration order. A rule's `on` is `always`, `success`, or `failure`.
  A rule with an error does not stop the phase. Its reason becomes the `failure` of a passing run.
  On a run that already has a `failure`, the reason joins it.
  A `BackendCrashError` on such a run ends the phase and starts no retry.
  The reason then gains `cleanup: backend crashed: <message>`.
- **Conditions poll to a deadline.** Waits and asserts use [`deadline_ticks`](../../bajutsu/common/drivers/base/_functions.py).
  It has a monotonic deadline and a capped backoff.
  The one fixed pause is the `sleep` step.
- **A repeating screen can settle `settled` and `renderSettled`.**
  [`RecurrenceTracker`](../../bajutsu/common/orchestrator/waits/recurrence.py) keeps the distinct states a wait has seen.
  It asks whether new ones stopped arriving while the screen returned to seen ones.
  The caller supplies each state, its matching rule, and its clock.
  It adds a pass and removes none.
  The rules are in [waits](../reference/scenario/waits.md#a-repeating-screen).
- **Retry after a guard clears a blocker.** Each step gets at most one tip retry and one alert retry.
  Both retries cover a screen action, `wait`, `assert`, or `handleSystemAlert`.
  A blocker on screen can stop those kinds and no others.
  Every other kind would repeat what it already did, so neither retry runs for it.
  That covers `http`, `push`, `parallel`, and `websocket` ([`_step_runner.py`](../../bajutsu/common/orchestrator/loop/_step_runner.py)).
  A `handleSystemAlert` step named by a label selector gets the tip retry alone.
  Its own wait already drove the alert guard.
- **Interrupt entries are bounded.** The same interrupt entry triggers at most 3 times in a row.
  Past that within one step, it goes inert ([`_interrupt_guard.py`](../../bajutsu/common/orchestrator/loop/_interrupt_guard.py)).
  Entries whose recoveries hand off to each other reset that count.
  The guard also fails the step once an unbroken run of recoveries passes 3 times the entry count.
  A pass that triggers nothing restarts that run, so a banner recurring in a long `wait` is fine.
- **TipKit dismissals are bounded** at 2 per step inside a wait ([`_functions.py`](../../bajutsu/common/orchestrator/loop/_functions.py)).
- **The `expect` phase retries once.** Suppose `expect` does not pass and the alert guard is on.
  Then one recovery pass clears a blocking prompt.
  The runner then re-evaluates `expect` once.
- **Device fault.** A `DeviceError` ([`device_error.py`](../../bajutsu/common/devices/errors/device_error.py)) during a step or `expect` fails that scenario.
  The reason carries `device fault:`. Earlier steps keep their results, `cleanup` runs, and the next scenario starts.
  After a `DeviceTimeout`, the device service has stopped answering. Later scenarios fail at once without a lease.
  A `DeviceError` while leasing a device exits 2 and aborts the whole run.
  It still writes a report that does not pass ([aborted runs](../reference/outputs.md#aborted-runs)).
  A forced-erase retry differs. A refused lease falls back to a plain respawn.
  A lease that times out fails that scenario and every later one.
- **Internal error.** A step, `setup`, `cleanup`, or `expect` can raise an exception nothing handles.
  Its own scenario fails, `cleanup` still runs, and the other scenarios keep their results.
  The reason reads `internal error: <type>: <message>`, masked by the run's redaction.
  A `cleanup` entry's reason reads `cleanup: internal error: <type>: <message>`.
  The masked traceback is in `<sid>/internal_error.log` under the run directory.
  `KeyboardInterrupt`, `BackendCrashError`, and `DeviceError` are not internal errors.
- **Cancel.** A cancel request raises `RunCancelled` ([`cancellation.py`](../../bajutsu/common/cancellation.py)) at a step boundary or inside a poll.
  The scenario ends with `failure: "cancelled"`.
  A cancel can also stop `beforeScenario` or `afterScenario`.
  The reason starts with `cancelled: ` when every unsuccessful entry in that phase stopped that way.
  A scenario can already carry a `failure` when `afterScenario` runs.
  The reason from `afterScenario` then follows it, with no `cancelled: ` of its own.
  [Reports](../guides/reports.md#cancelled-runs) says how history views count a cancel.
- **`--step` gate.** A scenario driven by hand under `--step`
  gets `failure: "interactive: <action>"`. It gets this even if all assertions passed.

## `Crash` recovery

A `BackendCrashError` is infrastructure, not a verdict. [`run_one`](../../bajutsu/common/runner/pipeline.py) catches it and re-runs the whole scenario on a fresh lease.
A selector error, a refused action, or an assertion that did not pass is never retried this way.
Neither is an abnormal exit during `cleanup` once the run has a `failure`.
The scenario keeps that verdict.

| Knob | Env var | Default | Meaning |
|---|---|---|---|
| `crash_retries` | `BAJUTSU_CRASH_RETRIES` | 1 | Re-runs after an abnormal exit. 0 or a negative value disables recovery. An unparseable value reads as the default. |
| `crash_recovery_budget` | `BAJUTSU_CRASH_RECOVERY_BUDGET` | unbounded | Seconds one scenario may spend respawning, counted from its first abnormal exit. |
| `run_crash_recovery_budget` | `BAJUTSU_RUN_CRASH_RECOVERY_BUDGET` | unbounded | Total recovery seconds across one `run_all` call. |

- Total attempts are `crash_retries` plus 1. The env parsing is in [`recovery/_functions.py`](../../bajutsu/common/runner/recovery/_functions.py).
- For `crash_recovery_budget`, zero, a negative value, or a malformed one reads as unbounded.
- A budget never blocks the first respawn ([`run_crash_recovery_budget.py`](../../bajutsu/common/runner/recovery/run_crash_recovery_budget.py)).
- Attempt 2 and later force `reinstall: erase` ([`pipeline.py`](../../bajutsu/common/runner/pipeline.py)). Three cases keep the scenario's own value instead.
  The merged `reinstall` is `overwrite`, the run passed `--no-erase`, or the route cannot erase.
- When the run abandons recovery, later scenarios stop at once. Each reports
  `backend crash recovery skipped: <cause>, so this scenario was never leased`.
- [`CrashRecoveryBudget`](../../bajutsu/common/runner/recovery/crash_recovery_budget.py) makes the count and deadline decision.
  The conformance harness shares it.

## What is injected

| Seam | Type | Real | Test |
|---|---|---|---|
| Time | [`Clock`](../../bajutsu/common/orchestrator/types/clock.py) (`now`, `sleep`) | [`RealClock`](../../bajutsu/common/orchestrator/types/real_clock.py) (`time.monotonic`) | A fake clock so waits need no real sleep. |
| Wall clock | `wall_clock` argument to [`run_scenario`](../../bajutsu/common/orchestrator/loop/_functions.py) | `time.time` | Read once, beside `clock.now()`. Decisions never read it. |
| Evidence | [`EvidenceSink`](../../bajutsu/common/evidence/core/evidence_sink.py) | [`FileSink`](../../bajutsu/common/evidence/core/file_sink.py) | [`NullSink`](../../bajutsu/common/evidence/core/null_sink.py) when none is passed. |
| Driver | [`Lease.driver`](../../bajutsu/common/runner/types.py) | Backend driver | [`FakeDriver`](../../bajutsu/common/drivers/fake/fake_driver.py). |
| Cancel | [`CancelSource`](../../bajutsu/common/cancellation.py) | Run's SIGTERM handler | `not_cancelled`. |
| Device lease | [`LeaseFn`](../../bajutsu/common/runner/types.py) | [`device_pool`](../../bajutsu/common/runner/pool.py) | A stub lease. |

[`PumpingClock`](../../bajutsu/common/orchestrator/types/pumping_clock.py) wraps `Clock`. It keeps browser events flowing during every pause.

## Result types

`RunResult` ([`bajutsu/common/orchestrator/types/run_result.py`](../../bajutsu/common/orchestrator/types/run_result.py)) is one scenario's verdict.

| Field | Meaning |
|---|---|
| `scenario`, `ok` | Name and verdict. `ok` is true when `failure` is `None`. |
| `failure` | First error reason, or `None`. Prefixes: `setup:`, `expect:`, `unsupported:`, `control channel:`, `internal error:`. `cancelled` for a cancel. A device fault carries `device fault:`, which leads outside a step and follows `step N (kind):` inside one. |
| `steps`, `before_outcomes`, `after_outcomes` | `StepOutcome` lists for the scenario steps, `setup`, and `cleanup`. |
| `expect_results` | `AssertionResult` list from the scenario-level `expect`. |
| `after_verdict` | `success` or `failure`, the verdict `cleanup` dispatched on. Empty with no `cleanup`. |
| `artifacts` | Scenario-level evidence (the screen recording). |
| `backend`, `engine`, `device`, `device_name`, `device_runtime`, `coordinates` | Where it ran. Empty means not applicable. |
| `sid`, `evidence_prefix` | Evidence directory slug (`NN-slug`) and matrix subtree. |
| `duration_s`, `video_anchor_s`, `wall_offset_s` | Timing. Wall values derive from one anchor pair. |
| `skipped_captures`, `ignored_settings`, `device_notes`, `channel_notes`, `channel_degraded` | Evidence-only disclosures. The verdict never reads them. |
| `derived_secrets` | In-memory only. Never serialized. |

`StepOutcome` ([`bajutsu/common/orchestrator/types/step_outcome.py`](../../bajutsu/common/orchestrator/types/step_outcome.py)) is one step.

| Field | Meaning |
|---|---|
| `index`, `action`, `target` | Step number in its phase, action kind, declared target (empty when none). |
| `declared_index` | Position in the scenario's own step list. Empty on a nested, `setup`, or `cleanup` step. |
| `ok`, `reason` | Verdict and error text. |
| `duration_s`, `started_at` | Seconds taken and wall start (epoch seconds). |
| `assertion_results` | Results for an `assert` step. |
| `artifacts` | Evidence written for the step. |
| `alerts`, `actuations`, `dropped_actuations` | Prompts the guard cleared and what the driver did to the screen. |
| `warnings`, `generated`, `system_alert`, `parallel_exchanges`, `while_runs`, `while_checks` | Action-specific evidence. |
| `app_crashed`, `app_crash_artifacts` | Set when a driver confirmed an abnormal app exit. At most one outcome per scenario. |

These fields alone decide a verdict. They are `ok`, `reason`, `assertion_results`, and the scenario-level `ok` and `failure`.

## Report and exit

- [`_assemble_report`](../../bajutsu/common/runner/pipeline.py) writes `scenario.yaml`, then `manifest.json`, `junit.xml`, and `report.html`.
- It writes through a sink that masks secret values. Layout and fields: [outputs](../reference/outputs.md).
- [`_finish`](../../bajutsu/run/cli.py) prints `PASS  <manifest>` or `FAIL  <manifest>`, then runs `--zip` and `--evidence-store`. These can warn but never change the verdict.
- An `afterRun` command that does not pass leaves verdicts alone but exits 2.
- Exit codes: 0 all passed, 1 at least one did not pass, 2 a refusal or setup error.
- A matrix run (`--browsers`, `runsOn` conditions) calls `run_all` once per pass and writes one report. Evidence lands under `<engine>/` or `run-NN/`. A matrix whose every record is not applicable exits 1 with `no run executed`.

## References

- [`bajutsu/run/cli.py`](../../bajutsu/run/cli.py)
- [`bajutsu/run/checks.py`](../../bajutsu/run/checks.py)
- [`bajutsu/run/build.py`](../../bajutsu/run/build.py)
- [`bajutsu/run/dispatch.py`](../../bajutsu/run/dispatch.py)
- [`bajutsu/run/internal.py`](../../bajutsu/run/internal.py)
- [`bajutsu/common/runner/pipeline.py`](../../bajutsu/common/runner/pipeline.py)
- [`bajutsu/common/runner/pool.py`](../../bajutsu/common/runner/pool.py)
- [`bajutsu/common/orchestrator/loop/`](../../bajutsu/common/orchestrator/loop)
- [`bajutsu/common/orchestrator/types/`](../../bajutsu/common/orchestrator/types)
- [`bajutsu/common/orchestrator/waits/recurrence.py`](../../bajutsu/common/orchestrator/waits/recurrence.py)
- [`bajutsu/common/runner/recovery/`](../../bajutsu/common/runner/recovery)
