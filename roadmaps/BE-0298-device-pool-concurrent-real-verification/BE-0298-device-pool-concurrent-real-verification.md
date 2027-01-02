**English** · [日本語](BE-0298-device-pool-concurrent-real-verification-ja.md)

# BE-0298 — Real concurrent-device verification of parallel device-pool isolation

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0298](BE-0298-device-pool-concurrent-real-verification.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0298") |
| Implementing PR | [#1666](https://github.com/bajutsu-e2e/bajutsu/pull/1666) · [#1732](https://github.com/bajutsu-e2e/bajutsu/pull/1732) |
| Topic | Verification & coverage |
| Related | [BE-0282](../BE-0282-real-backend-network-coverage/BE-0282-real-backend-network-coverage.md) |
<!-- /BE-METADATA -->

## Introduction

`device_pool` in `runner/pool.py` claims a specific isolation guarantee for `--workers N` runs. Each
worker leases its own `udid`. It writes evidence under its own `run_dir/<scenario_id>` subdirectory of
the one shared run directory (`run_dir = runs_dir / run_id` in `runner/pipeline.py`). It shares no mock
port or index with the scenario of any other worker.

This is the no-shared-state invariant that `DESIGN.md` §3.3 states. The wording of that section, with
its `runs/<runId>` per worker, predates today's shared `run_dir` layout.

Every test of this guarantee lives in `tests/runner/test_pool.py`. The tests monkeypatch
`bajutsu.backends.make_driver` to return `FakeDriver` instances against fabricated udids like
`"UDID-A"` and `"UDID-B"`. No CI lane boots two real Simulators or two real emulators concurrently.
Every job in `ios-e2e.yml` and `android-e2e.yml` boots exactly one device. This item adds a real
concurrent-device lane.

## Motivation

Fabricated udids and `FakeDriver` prove that the bookkeeping logic of the pool is internally
consistent. Worker A's resources stay separate from worker B's *in the data structures that the
pool manages*. They cannot prove that the guarantee holds against real OS-level device and process
contention.

Two questions remain open. The first is whether two real `simctl` or `adb` invocations that target
different devices can race on a shared resource that idb or adb touches outside the bookkeeping of the
pool. Such a resource could be a shared boot lock, a port collision, or an artifact path computed
before the `run_dir/<scenario_id>` subdirectory of a worker is fully established.

The second is whether the [evidence](../../docs/reference/glossary.md)
capture of two real devices can cross-write under real timing pressure. A synthetic, sequential fake
test cannot produce that pressure.

## Detailed design

Proposal altitude. The work is MECE along the units below.

- **Boot two real devices concurrently in an existing E2E lane.** Extend `ios-e2e.yml` (two booted
  Simulators) and, separately, `android-e2e.yml` (two booted emulators, resource permitting). Run
  `--workers 2` against a scenario set large enough to keep both workers busy at the same time.
- **Assert real isolation, not just completion.** Confirm that the `udid` and the
  `run_dir/<scenario_id>` subdirectory of each worker are cleanly separated. Confirm that no artifact
  from the scenario of one worker appears under that of another. This is the concrete, checkable form
  of the isolation claim.
- **Land as non-gating signal first.** A concurrent-device lane is more resource-intensive than the
  existing single-device jobs, and potentially more sensitive to its environment. Follow the precedent
  in [BE-0282](../BE-0282-real-backend-network-coverage/BE-0282-real-backend-network-coverage.md),
  and promote the lane once it is stable.

## Alternatives considered

- **Trust the fake-driver pool tests, since the bookkeeping logic is unit-tested.** Correct
  bookkeeping in the data structures of the pool says nothing about contention at the OS and
  subprocess level outside those structures. Concurrent real devices can surface that contention, and
  a sequential fake cannot.
- **Simulate contention with a synthetic stress harness instead of real devices.** A bespoke harness
  would not exercise the actual `simctl` and `adb` subprocess layer, where a real race would occur.
  Two real devices booted concurrently make the more faithful test, even if a more expensive one.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Boot two real devices concurrently and run `--workers 2` across them — emulators in
  `android-e2e.yml`. The Simulator half in `ios-e2e.yml` landed and was then withdrawn: the hosted
  macOS runner cannot hold two booted Simulators (the last log entry records what it measured).
- [x] Assert per-worker isolation of `udid` and the `run_dir/<scenario_id>` subdirectory.
- [x] Land non-gating first.
- [ ] Promote the Android lane to required once stable.

Log:

- [#1666](https://github.com/bajutsu-e2e/bajutsu/pull/1666) — landed both lanes as non-gating
  signals, plus the assertion they gate on. **The assertion:**
  `scripts/assert_pool_isolation.py` reads the finished run's `manifest.json` and the run directory's
  own subdirectory listing and fails on six distinct violations — an artifact recorded under another
  worker's slug, two results sharing one slug, a subdirectory no result claims, a recorded evidence dir
  the run directory does not hold, one device having taken every scenario, and no two scenarios on
  different devices having overlapped in wall-clock. The last one is what stops a lane passing without ever having produced contention: two devices and
  four scenarios yield two distinct udids even if the pool alternated them serially, so the check
  derives each scenario's window from its steps' own absolute `started_at` (manifest v6) and requires
  a genuine cross-device overlap. Every violation has a unit test
  (`tests/tooling/test_assert_pool_isolation.py`), including the case a same-device overlap must *not*
  satisfy. The device count is a lower bound rather than an equality: a run that loses a Simulator
  mid-flight continues on the replacement the pool adopts ([BE-0344](../BE-0344-xcuitest-device-recovery/BE-0344-xcuitest-device-recovery.md), reachable on a `--udid`-pinned run
  too), which names a device the pool was never handed, and exceeding the pool size is strictly more
  separation between workers — so only a run that used *fewer* devices than it was given fails.
  **iOS:** `pool (xcuitest)` boots two Simulators (a new `exclude-udid` input on the
  `boot-simulator` action is what makes the second one a different device — without it the action's
  reuse branch returns the first, and `--udid "$A,$A"` would pass every check for the wrong reason)
  and runs the showcase scenarios through one `bajutsu run --workers 2`. **Android:**
  `pool (adb)` boots a second instance of its cached AVD with `-read-only`, from inside the
  emulator-runner's own step, since that action has no two-emulator mode and its emulator lives only
  for that step's length (`scripts/android_pool_e2e.sh`, `make -C demos/showcase/android e2e-pool`);
  both instances run at `-memory 3072 -cores 1`, and the job keeps its own AVD cache key because that
  entry has to hold an AVD named `bajutsu-pool`. Both also run `-read-only`: the lane's first real run
  measured the second instance being refused outright ("Another emulator instance is running. Please
  close it or run all emulators with -read-only flag") because the emulator-runner's own emulator held
  the AVD read-write, so the flag had to move onto the action's options as well. It disables snapshot
  load, so this job always cold-boots both devices and starts its run inside the settling window
  `smoke`'s cache comment documents as a flake source. `search` therefore left this lane's scenario set
  for `interrupts` — that comment names `search` as the scenario whose app process was seen killed in
  that window, and a killed process loses the typed query no condition wait can recover; a second,
  cloned AVD is the remaining option if the cold boot proves flaky beyond that. The Android side buys
  that same distinctness with a check rather than an input: the second instance's console port is fixed at
  5556 while the action's own emulator takes only the first *free* even port, so the script fails before
  booting anything if any attached emulator already holds that serial — otherwise the second `emulator`
  would fail to bind, both boot waits would answer from an emulator it never booted, and the run would
  get either the same serial twice or a device nothing verified. **The change filter:** both
  jobs are keyed on a new `pool` output from `scripts/e2e_changes.py` (`touches_pool`), narrower than
  the lane-wide signal every other job reads, so an ordinary `bajutsu/` change does not pay
  for two booted devices; a `workflow_dispatch` fires them too, which is how they are exercised on
  demand. **DESIGN.md §3.3** was realigned in the same change ([BE-0113](../BE-0113-design-doc-realignment/BE-0113-design-doc-realignment.md)): its "a `runs/<runId>` per
  worker" wording predated the shared run directory this item's own Introduction describes, and its
  "`--udid` pins a single device" line contradicted the comma list this lane depends on.
- [#1666](https://github.com/bajutsu-e2e/bajutsu/pull/1666) — what CI then measured, and the
  configuration the next run measures. **`pool (adb)` is green:** two emulators booted, the run
  completed, and `assert_pool_isolation.py` returned its verdict, so the Android half of this item is
  verified on real concurrent devices. **`pool (xcuitest)` failed twice**, both times in the capture
  pipeline rather than on any pool check. Both Simulators booted with distinct udids
  (`Booting simulator 2A6DC5A9…` then `Booting simulator CB2B1AD7…`) and every scenario started, so
  the lane's wiring is right; then `recordVideo produced no new bytes … within 20.0s` on four
  scenarios, `xcrun simctl terminate … timed out after 60s`, the runner channel reported
  `GET /screenshot: the runner became unreachable past the retry budget — a mid-run crash`,
  `xcrun simctl uninstall … timed out (this host's CoreSimulator may be wedged)`, and 11 crash reports
  were collected, over ~34min of a 10x-billed runner. That is [BE-0361](../BE-0361-ios-ci-simulator-diagnostics/BE-0361-ios-ci-simulator-diagnostics.md)'s host-exhaustion signature, and
  the `SimRenderServer` capture-service queue it names is the one queue serving `simctl` video, step
  screenshots, and the XCUITest `/screenshot` alike — so the job is the host's victim, not the pool's.
  **The lightened configuration:** three cuts to that queue's load, and nothing to the isolation
  checks or to `--expect-devices 2`. A new `demos/showcase/showcase.pool.config.yaml` (following
  `showcase.bundled-runner.config.yaml`'s precedent of a small per-job config) omits `capture:`
  entirely, so the run falls through to the schema baseline — `screenshot.after`, `elements`,
  `actionLog` — instead of the main config's `video`-on-top list, and records no video on either
  device. The `bajutsu-e2e` action gains a `touch-markers` input, `true` by default so every existing
  caller is unchanged, and the pool job passes `false` to drop the per-touch CALayer drawn into each
  screenshot. The scenario set halves from four files to two, `smoke.yaml` and `notices.yaml`: they
  hold four scenario documents rather than seven, so the pool still has work for both workers at once
  and the cross-device overlap the verdict requires is untouched, at three fewer app launches, a
  shorter window to wedge in, and half the cold XCTest-host spawns — the lane caps warm reuse at 1
  workflow-wide, so a spawn covers two documents and seven of them cost four where four cost two.
  `notices` is kept as the longer file so the pair genuinely overlaps. Promotion stays unchecked
  until a run measures this configuration stable.
- The lightened configuration measured red too, and moved the failure rather than removing it (run
  32428315916). The capture-service symptoms are gone — no `recordVideo produced no new bytes`, no
  runner channel becoming unreachable — so cutting video, the touch markers, and half the scenarios
  did what it was meant to. What remains is earlier and cruder: both Simulators booted, the run
  started at 23:48:21, produced no output for 11 minutes 17 seconds, and failed on `device operation
  timed out after 60s: xcrun simctl uninstall … (this host's CoreSimulator may be wedged)` with 11
  crash reports. It never reached a scenario, so the isolation assertion was skipped and this run
  yields no isolation verdict either way. The reading is that two booted guests wedge CoreSimulator
  itself on this runner, which is upstream of every capture the lane could give up — so no further
  reduction of what the run records is expected to change the outcome, and the iOS half's viability
  is a question about the runner rather than about the lane. `pool (adb)` stayed green across the
  same pushes, so the Android half needs none of this.
- [#1732](https://github.com/bajutsu-e2e/bajutsu/pull/1732) — withdrew the iOS half, `pool (xcuitest)`, and with it the wiring no other job used. **What five
  runs measured:** four collapses and one verdict. The first two ran the original scenario set with
  a video recording and the touch markers on, and both died in the capture pipeline
  (`recordVideo produced no new bytes`, a wedged `simctl terminate` / `uninstall`, an unreachable
  runner channel). The third ran the capture-light configuration and wedged `simctl uninstall` after
  eleven minutes of silence, before any scenario started. The fourth reached the scenarios and met a
  `SimRenderServer` crash on its own dispatch queue, with `/screenshot` timing out on both workers
  within a second of each other. The fifth, on the smallest set the isolation verdict permits — ten
  leaf steps, no video, no touch markers — passed, which is one green after four reds rather than a
  stability record. **Why the cuts ran out:** each reduction moved the failure instead of removing
  it, and the third run wedged CoreSimulator upstream of every capture the lane could still give up.
  The capture list cannot drop the `before.png` / `after.png` the run loop records per leaf step
  ([BE-0341](../BE-0341-pre-action-evidence-capture/BE-0341-pre-action-evidence-capture.md)), so the scenario set was the last lever, and it is now at the floor the cross-device
  overlap check needs. [BE-0361](../BE-0361-ios-ci-simulator-diagnostics/BE-0361-ios-ci-simulator-diagnostics.md) measured this runner at 3 cores and 7 GiB, where a *single* booted
  Simulator already leaves 189 MB of physical memory unused. The one lever left is a larger runner —
  a paid one, and out of scope here. **What the job cost meanwhile:** about half an hour of a runner
  billed at 10x per red run, on a job keyed on `touches_pool`, whose surface is the runner package
  itself — so the cost landed on exactly the pull requests least able to ignore it, the ones changing
  the pool. **What went with the job:** `demos/showcase/showcase.pool.config.yaml`, the
  `exclude-udid` input on the `boot-simulator` action, and the `touch-markers` / `workers` /
  `diagnostics-udid` inputs on the `bajutsu-e2e` action. This item added each one for that job and no
  other caller passes any of them, so both composite actions return to their pre-BE-0298 shape.
  `touches_pool` keeps only the Android job's surface, and the iOS lane's `changes` job stops
  republishing the `pool` output nothing reads — the detector still emits it, as it does on the web
  lane. **What stays:** `pool (adb)`, green on every run since it landed, with
  `scripts/assert_pool_isolation.py` and its unit tests unchanged — so this item's claim is still
  checked against two real concurrent devices, on the lane whose host can hold them.

## References

- [BE-0282 — Real-backend network capture, mock, and assertion coverage in CI](../BE-0282-real-backend-network-coverage/BE-0282-real-backend-network-coverage.md)
- `bajutsu/runner/pool.py`, `bajutsu/runner/pipeline.py`, `tests/runner/test_pool.py`, `.github/workflows/ios-e2e.yml`,
  `.github/workflows/android-e2e.yml`, `DESIGN.md` §3.3 (parallel execution and isolation)
