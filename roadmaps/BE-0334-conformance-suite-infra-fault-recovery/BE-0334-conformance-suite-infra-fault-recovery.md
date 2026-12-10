**English** · [日本語](BE-0334-conformance-suite-infra-fault-recovery-ja.md)

# BE-0334 — Give the on-device conformance suite the infrastructure-fault recovery the run pipeline already has

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0334](BE-0334-conformance-suite-infra-fault-recovery.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0334") |
| Implementing PR | [#1448](https://github.com/bajutsu-e2e/bajutsu/pull/1448), [#1450](https://github.com/bajutsu-e2e/bajutsu/pull/1450), [#1452](https://github.com/bajutsu-e2e/bajutsu/pull/1452), [#1453](https://github.com/bajutsu-e2e/bajutsu/pull/1453) |
| Topic | Platform support |
| Related | [BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite.md), [BE-0218](../BE-0218-e2e-simulator-flaky-readiness-actuation/BE-0218-e2e-simulator-flaky-readiness-actuation.md), [BE-0319](../BE-0319-xcuitest-cold-spawn-resilience/BE-0319-xcuitest-cold-spawn-resilience.md), [BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn.md) |
<!-- /BE-METADATA -->

## Introduction

`bajutsu run` recovers from a Simulator infrastructure fault. A `base.BackendCrashError` in the middle of a scenario counts as infrastructure, not as a verdict. The pipeline discards the dead lease, leases a fresh device in a cold respawn, and re-runs the scenario. The retries are bounded by `crash_retries` ([BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn.md)). The cold spawn itself is diagnosable and self-healing ([BE-0319](../BE-0319-xcuitest-cold-spawn-resilience/BE-0319-xcuitest-cold-spawn-resilience.md)).

The on-device driver conformance suite inherits none of that recovery. Among the iOS jobs that **gate a merge**, it is the one job that drives the device through Bajutsu's driver and still bypasses the pipeline's recovery. Two other gating iOS jobs differ:

- `codegen` runs native XCUITest and was never on the pipeline's path.
- `bundled-runner` reaches the device through `bajutsu run`, so it already inherits the recovery.

The conformance suite obtains its device by calling `launch_driver` directly from a module-scoped `pytest` fixture. A comment in the iOS workflow says as much: "a pytest-ondevice harness, not a `bajutsu run`". A Simulator fault during the suite therefore turns the required `E2E (iOS)` check red on a pull request that cannot have caused the fault.

This item proposes classifying an infrastructure fault in the harness and recovering from it the way the pipeline does. A genuine contract violation keeps failing as loudly as it does today.

## Motivation

The failure has been observed. PR [#1405](https://github.com/bajutsu-e2e/bajutsu/pull/1405) touched CI path-filter logic, a Makefile lint list, one docstring, and documentation. Its `conformance (xcuitest)` job failed:

```
bajutsu.drivers.xcuitest.XcuitestRunnerCrashError: runner channel POST /tap failed: timed out
FAILED tests/test_driver_conformance_ondevice.py::TestXcuitestDriverConformance::test_unique_match_acts_without_error
1 failed, 16 passed in 221.27s
```

Re-running the job with no code change passed. Within the same hour, `golden (xcuitest)` failed with `xcuitest runner did not come up: health never ready`. An unrelated branch's `actuation (xcuitest)` failed with the same readiness signature. This is the Simulator lane's known flakiness ([BE-0218](../BE-0218-e2e-simulator-flaky-readiness-actuation/BE-0218-e2e-simulator-flaky-readiness-actuation.md)), landing on whichever job draws a contended host.

Two properties make the conformance job the worst place for that fault to land:

- **It gates.** `golden` and `visual` are deliberately excluded from the aggregator's `needs:`. `conformance` is required, so the flake blocks a merge instead of surfacing as a signal.
- **Its lease is module-scoped.** One crash leaves every later test in the module driving a dead runner. A single infrastructure fault can cascade across the whole suite instead of costing one test.

The asymmetry is the point. Both jobs drive the same XCUITest backend against the same Simulator, and `run` survives the very fault that fails `conformance`. Nothing about the driver contract makes it less deserving of recovery. The suite never went through the code path where recovery lives.

## Detailed design

The design has four units. Each can land on its own.

### Unit 1 — Classify the fault in the harness

The harness must separate an infrastructure fault from a contract violation at its boundary.

- Infrastructure: a runner crash (`XcuitestRunnerCrashError`), a readiness timeout, and a lease bring-up failure.
- Contract violation: a selector that resolved wrongly, an actuator that did nothing, and a tree that came back malformed. These keep failing immediately.

The distinction rests on the exception type the driver already raises. The decision therefore stays a deterministic branch on a Python class. No large language model is involved, and the suite remains the judge of the driver contract, as prime directive 1 requires.

### Unit 2 — Re-lease and retry on an infrastructure fault

On an infrastructure fault, the harness discards the lease, cold-respawns a device, and re-runs the affected test. A retry budget bounds the re-runs, mirroring the pipeline's `crash_retries`. The harness reuses the pipeline's existing recovery instead of a second implementation, so the two cannot drift.

The budget must be small and explicit. A suite that retries indefinitely turns a chronic infrastructure problem into a slow green. That is worse than a red, because it removes the signal that the lane needs attention.

### Unit 3 — Contain the module-scoped lease

This unit decides whether the lease stays module-scoped. A module-scoped fixture amortizes one expensive cold spawn across seventeen tests, which is why it exists. It also lets one crash poison every later test. Re-leasing on the next test after a fault keeps the amortization in the common case and stops the cascade in the bad case.

### Unit 4 — Report every retry

Each recovery is emitted into the job log and the uploaded artifacts, and counted. A retry that leaves no trace turns a degrading lane into a lane that merely looks slower. The count tells a maintainer that the underlying fault is getting worse instead of staying rare.

## Alternatives considered

- **Demote `conformance (xcuitest)` from the required gate.** Rejected. The driver contract is deterministic and host-independent, which is the property the repository requires of a gating check. The flake comes from the Simulator underneath, not from the check. Demoting the check would give up a real gate to dodge an infrastructure problem.
- **Keep re-running the job by hand.** This is the status quo. It costs human attention on every occurrence. It also teaches contributors to re-run a red required check without reading it, which is how a genuine regression eventually gets waved through.
- **Run the conformance suite through `bajutsu run`.** Rejected. The suite is a `pytest` contract harness by design, and it shares its structure with the Android and web lanes' conformance jobs. Its assertions are driver-level, not scenario-level. Reshaping the suite into scenarios to inherit the recovery would distort the contract to reach the plumbing.
- **Raise the readiness ceiling instead.** Insufficient on its own. [BE-0319](../BE-0319-xcuitest-cold-spawn-resilience/BE-0319-xcuitest-cold-spawn-resilience.md) already made the cold spawn diagnosable and self-healing, and the `health never ready` failure still occurs. A larger budget moves the threshold without addressing a crash in the middle of the suite.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — classify infrastructure faults against contract violations at the harness boundary.
- [x] Unit 2 — re-lease and retry on an infrastructure fault, reusing the pipeline's recovery.
- [x] Unit 3 — contain the module-scoped lease so one crash cannot cascade.
- [x] Unit 4 — report and count every recovery in the log and the artifacts.

## References

- [`tests/test_driver_conformance_ondevice.py`](../../tests/test_driver_conformance_ondevice.py) — the
  harness this item changes; it calls `launch_driver` from a module-scoped fixture.
- [`bajutsu/runner/pipeline.py`](../../bajutsu/common/runner/pipeline.py) — where `crash_retries` and the
  existing recovery live.
- [`docs/ci.md`](../../docs/contributing/gate-and-ci.md) — which iOS jobs gate a merge and which stay signals.
- [BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite.md) — the driver
  conformance contract the suite enforces.
- [BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn.md) —
  the readiness and crash respawn the run pipeline gained, and the recovery Unit 2 reuses.
- [BE-0319](../BE-0319-xcuitest-cold-spawn-resilience/BE-0319-xcuitest-cold-spawn-resilience.md) — the
  diagnosable, self-healing cold spawn, whose `health never ready` failure still reaches CI.
- [BE-0218](../BE-0218-e2e-simulator-flaky-readiness-actuation/BE-0218-e2e-simulator-flaky-readiness-actuation.md)
  — the Simulator lane's flakiness history, and the reason `golden` and `visual` are not required.
