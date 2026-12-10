**English** · [日本語](BE-0245-adb-resident-uiautomator-server-ja.md)

# BE-0245 — Resident UI Automator server for adb reads

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0245](BE-0245-adb-resident-uiautomator-server.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0245") |
| Implementing PR | [#1011](https://github.com/bajutsu-e2e/bajutsu/pull/1011), [#1017](https://github.com/bajutsu-e2e/bajutsu/pull/1017), [#1032](https://github.com/bajutsu-e2e/bajutsu/pull/1032), [#1042](https://github.com/bajutsu-e2e/bajutsu/pull/1042), [#1400](https://github.com/bajutsu-e2e/bajutsu/pull/1400) |
| Topic | Platform support |
| Related | [BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance.md), [BE-0007](../BE-0007-android-backend/BE-0007-android-backend.md), [BE-0233](../BE-0233-adb-clipboard-fidelity/BE-0233-adb-clipboard-fidelity.md), [BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite.md), [BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci.md) |
<!-- /BE-METADATA -->

## Introduction

Reading the screen on the Android adb backend is an order of magnitude slower than on iOS. The whole
gap is a per-invocation startup cost. Every `AdbDriver.query()` shells out to
`adb exec-out uiautomator dump`. Each call spins up a fresh instrumentation, connects a `UiAutomation`
session, waits for idle, dumps, and tears the session down. Each call costs ≈ 2.4 s, against
≈ 0.1–0.3 s for the same read on idb.

This item removes the startup cost. It keeps a **resident UI Automator instrumentation** alive for
the duration of a run and queries the hierarchy over a local socket / HTTP. Appium's UiAutomator2
driver takes the same approach.

The item is the fourth (and final, architectural) unit carved out of
[BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance.md). It stays separate because
it needs a device to verify and a packaged instrumentation, so it does not fit the fast-gate change
of [BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance.md).

Nothing here touches the determinism contract. Reads stay condition-driven, ambiguous selectors
still fail fast, and no LLM enters the `run` path.

## Motivation

[BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance.md) pinned the Android run's
slowness to the screen read. It shipped a retune of the adb `_settle`, plus two low-risk reductions:

- making the runner's end-of-step read lazy
- reusing the previous step's tree as the next step's `before`

Those reductions cut how *often* the runner reads. They cannot lower the floor, which is the ≈ 2.4 s
*per-invocation* cost of `uiautomator dump` itself. [BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance.md)'s own measurements show that this cost
is independent of tree size, compression, and output sink. It is the instrumentation startup, not
the XML transfer or traversal. No amount of reading less crosses that floor. A read-bound backend
where each necessary read still costs ≈ 2.4 s keeps Android authoring heavy, even after [BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance.md)'s
reductions.

A resident session pays the startup cost **once** for the whole run. It then answers each later read
over an already-open channel. The resident session closes the 10–20× gap with iOS. The expected result is a read
that drops from ≈ 2.4 s to ≈ 0.1–0.3 s. The cost is real (a packaged instrumentation and its
lifecycle), so the change is its own item rather than a knob. The payoff is that the Android read
becomes as cheap as the iOS read.

The resident server is a **uniform, app-independent** component. It drives whatever app is under
test, exactly as the on-device SDKs do
([BE-0233](../BE-0233-adb-clipboard-fidelity/BE-0233-adb-clipboard-fidelity.md), BajutsuKit /
BajutsuAndroid). A uniform library that every target uses identically is not a per-app carve-out.
The server therefore fits prime directive 3 (app-agnostic) the same way those SDKs do. The tool,
drivers, and runner stay unchanged across targets, and no scenario changes.

## Detailed design

The change is confined to how the adb driver *obtains* a hierarchy dump. It swaps the internals of
`AdbDriver._describe()` ([`bajutsu/drivers/adb.py`](../../bajutsu/common/drivers/adb)) alone. These parts
stay exactly as they are:

- the parsing (`parse_hierarchy`)
- the normalization to Elements
- the transient-empty retry
- `_settle`
- the whole selector / resolve contract

Every existing adb test and the driver conformance suite
([BE-0114](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite.md)) therefore keep
passing unchanged. The existing `uiautomator dump` path stays as a fallback. A device where the
resident server cannot start is never left worse off than today.

### Work breakdown (MECE)

1. **Package and launch the resident instrumentation.** Bundle a UI Automator instrumentation (an
   `androidx.test` UiAutomator server, in the shape Appium's UiAutomator2 server uses). Install and
   start it on the target device at the start of a run. The instrumentation is the app-independent
   component. Decide its distribution (a checked-in prebuilt APK, or built on demand). Decide where it
   lives in the repo, mirroring how the on-device SDKs are packaged
   ([BE-0233](../BE-0233-adb-clipboard-fidelity/BE-0233-adb-clipboard-fidelity.md)).

2. **A hierarchy-query channel.** Expose the accessibility hierarchy over a local socket / HTTP
   (`adb forward` to the resident server). Define the request/response for "dump the current
   hierarchy". The response must carry the same information as the current `uiautomator dump` XML.
   Then `parse_hierarchy` (or a thin adapter to it) still produces identical Elements. This unit adds
   no selector semantics. It changes transport, not meaning.

3. **Swap `AdbDriver._describe()` to the resident channel, with the dump path as fallback.** Route
   `_describe()` through the resident server when the server is available. On any startup or channel
   failure, fall back to `adb exec-out uiautomator dump` (today's path). The backend then degrades to
   the current behavior rather than failing. Everything above `_describe()` is untouched:
   `query()`'s transient-empty retry, `_settle`, `_resolve`, and actuation.

4. **Server lifecycle tied to the run.** Start the resident server once per device lease. Stop it
   when the run ends, including on failure or interrupt, so no instrumentation is left running on the
   device. Fold this into the existing device-pool / lease lifecycle rather than a bespoke path.

5. **Verify on device and guard against regression.** Record the before/after per-step read
   wall-clock on a real emulator (the [BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance.md) read-count yardstick is already in place). Confirm the
   read drops to ≈ 0.1–0.3 s. Extend the Android e2e lane
   ([BE-0208](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci.md)) so it exercises
   both the resident path and the dump fallback. A hard CI *timing* gate stays out of scope, because
   wall-clock is environment-dependent and would be flaky. That choice is consistent with [BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance.md).

## Alternatives considered

- **Keep per-invocation `uiautomator dump` and only read less ([BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance.md)'s units 1-3).** Already
  shipped, and worthwhile. It cannot cross the ≈ 2.4 s per-read floor, and this item removes that
  floor. The two are complementary: fewer reads *and* a cheap read.

- **`uiautomator dump --compressed`, or dump to a device file then `cat`.** [BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance.md) measured both at
  ≈ 2.0–2.5 s, with no improvement. The cost is the instrumentation startup, not the XML size or the
  output sink. [BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance.md) rejected both, and neither addresses the bottleneck here.

- **Adopt Appium's UiAutomator2 server wholesale as a dependency.** Tempting, but it brings a large
  surface for what bajutsu needs: a full Appium server, its command set, and its versioning.
  Bajutsu needs just a resident hierarchy dump. The design leans on Appium's *approach* (a resident
  instrumentation queried over a socket) without taking on the whole server. The exact boundary
  between reuse and a minimal server is an open question for the implementation.

- **A persistent `uiautomator` shell process reused across reads.** Does not help. Each
  `uiautomator dump` invocation starts its own instrumentation, however the shell is kept open. The
  startup cost is paid per dump, not per shell.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Package and launch the resident UI Automator instrumentation (app-independent component; decide distribution).
- [x] Define the hierarchy-query channel (local socket / HTTP) whose response `parse_hierarchy` consumes unchanged.
- [x] Swap `AdbDriver._describe()` to the resident channel, keeping `uiautomator dump` as the fallback.
- [x] Tie the resident server's lifecycle to the device lease (started once, stopped on run end / failure).
- [x] Verify on device (read drops to ≈ 0.1–0.3 s) and guard the resident + fallback paths in the Android e2e lane.

Log:

- PR-A ([#1011](https://github.com/bajutsu-e2e/bajutsu/pull/1011)) — Python-only, device-free scaffold for the resident-channel swap (unit 3). Adds an
  injectable `fetch_hierarchy` seam to `AdbDriver`: `_describe()` reads via `_read_source()`, which uses
  the resident fetch when configured and degrades to `uiautomator dump` with a loud warning on
  `AdbResidentError`. `parse_hierarchy` and everything above `_describe()` (transient-empty retry,
  `_settle`, `_resolve`, actuation) are unchanged, and the default (no fetch) keeps today's
  dump-every-read behavior exactly — so no box is ticked yet. Unit 2's hierarchy-query channel (the
  `adb forward` transport and its HTTP handshake) is not written yet; it lands in a follow-up PR.
- PR-B ([#1017](https://github.com/bajutsu-e2e/bajutsu/pull/1017)) — the resident server body and its
  distribution decision (units 1–2, server side). Adds `BajutsuAndroidUIAutomatorServer/`, a self-contained
  Gradle project (committed wrapper, so a fresh clone builds with only the Android SDK) holding an
  `androidTest` instrumentation: `am instrument -w` runs a blocking `@Test` that keeps one
  `UiAutomation` session warm and answers `GET /source` over a raw loopback `ServerSocket` (no HTTP
  library) with `UiDevice.dumpWindowHierarchy()`'s XML — the same `AccessibilityNodeInfoDumper` XML
  format `parse_hierarchy` already parses. Distribution is build-on-demand through the committed
  `gradlew` (mirroring how the XCUITest runner and the showcase Android build ship), keeping no
  prebuilt APK in the repo. Verified by hand on an API-34 emulator: after adding the `INTERNET`
  permission the host app needs to bind a socket, the server stays resident and `GET /source`
  returns hierarchy XML `parse_hierarchy` parses cleanly. That check also surfaced the equivalence
  work unit 2 still owes: `UiDevice.dumpWindowHierarchy()` traverses *all* windows, so it includes
  the SystemUI status-bar tree (clock, wifi, battery, notification icons — 29 nodes) that the
  platform `uiautomator dump` omits by scoping to the active window. The app content is identical,
  but scoping the resident dump to the active window so the two yield the same Elements is deferred
  to PR-C, alongside the `adb forward` client transport and the `fetch_hierarchy` wiring — where it
  can be regression-tested end to end. No box is ticked for the same reason: no read runs through
  the resident path until that wiring lands. Review also noted that the accepted socket's read
  timeout (`soTimeout`, added while hardening the single-threaded accept loop) bounds only reads, so
  a peer that stalls mid-response could still wedge the loop from the write side; a write-side bound
  belongs with PR-C's transport hardening and its regression tests, not this scaffold. CI wiring for
  the build is deferred to a later slice.
- PR-C ([#1032](https://github.com/bajutsu-e2e/bajutsu/pull/1032)) — the Python transport wiring
  (units 1 launch, 2, 3, 4). Adds `adb forward` / `am instrument` / install command builders to
  `bajutsu/adb.py`; a new `bajutsu/adb_resident.py` holding `fetch_source` (a stdlib `http.client`
  `GET /source` that raises `AdbResidentError` on any channel fault, decode error included, so the
  driver always degrades cleanly), `narrow_to_active_window` (drops the SystemUI decor windows so the
  resident `dumpWindowHierarchy` XML parses to the same Elements as `uiautomator dump` — the unit-2
  equivalence, gate-tested against a hand-built two-window tree), and a `ResidentServer` lifecycle
  (install both APKs, spawn the blocking instrumentation, `adb forward tcp:0`, a bounded connect-retry
  readiness wait — a condition wait, no fixed sleep — and a `stop` that reaps the client, force-stops
  the device-side package, and removes the forward). `make_driver` threads a `fetch_hierarchy` through
  to `AdbDriver`, and `AndroidEnvironment` starts the server per lease and stops it on teardown
  (fires on failure/interrupt too). The read fault latches: after the first `AdbResidentError` the
  channel is disabled for the rest of the lease, so a mid-run channel death does not re-log or re-pay
  the connect timeout on every read. The channel is **opt-in behind `BAJUTSU_ADB_RESIDENT`** until the
  e2e lane builds and installs the server; unset, the adb backend reads via `uiautomator dump`
  unchanged. The client's socket timeout bounds a server that stalls mid-response (an `AdbResidentError`
  → dump fallback), so PR-B's write-side-wedge note is covered from bajutsu's side; a server-side write
  bound stays a minor hardening for the on-device slice. Everything here is device-free and gate-tested;
  the on-device wall-clock verification (≈ 0.1–0.3 s) and the e2e-lane guard for both paths (unit 5)
  land in PR-D, which also flips the channel on by default — so that box stays unticked.
- PR-D ([#1042](https://github.com/bajutsu-e2e/bajutsu/pull/1042)) — unit 5, flips the
  channel on by default and guards both paths in CI. `_make_resident` now reads over the resident
  channel whenever the server APKs are built (`server_apks_built`, `make -C BajutsuAndroidUIAutomatorServer
  build`) and falls back to `uiautomator dump` otherwise, turning `BAJUTSU_ADB_RESIDENT` from an
  opt-in flag into an override (`0` pins the dump path even on a built tree, `1` forces the resident
  path and degrades loudly if it is not built). The Android e2e lane (`android-e2e.yml`) builds the
  server before booting the emulator, so `e2e`/`e2e-golden`/`e2e-visual` run over the resident
  channel, and a new `e2e-fallback` target re-runs the golden with the channel forced off — the same
  golden proving the two paths yield the same element tree, so the resident path and the
  `uiautomator dump` fallback are both exercised on every run. Per-step wall-clock is not asserted (a
  hard CI *timing* gate stays out of scope, consistent with [BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance.md)); the golden equivalence over the
  resident channel on the emulator is the on-device correctness check. `drivers.md` and
  `architecture.md` (both languages) now describe the resident-first read. The lane's first green
  run surfaced three resident-vs-dump equivalence gaps the fast read exposed, all fixed here so the
  two paths yield the same tree: the resident server now calls `UiDevice.waitForIdle()` before
  dumping (the double-tap's async accessibility value had not propagated when the fast read
  snapshotted, which `uiautomator dump` never saw because it waits for idle); `AdbDriver._settle`
  is now bounded by a wall-clock deadline rather than a fixed read count ([BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance.md)'s 3-poll cap
  assumed the ~2.4 s read paced the loop — the ~0.1 s resident read collapsed the settle window and
  let a still-moving tree pass as settled, so a tap after a scroll fired on a stale coordinate); and
  the trailing `expect` is now a condition wait (`bajutsu/orchestrator/loop.py`) rather than a single
  end-of-scenario read — a value an action mirrors into the tree can land a beat after the action
  (Compose recomposes the `content-desc` asynchronously), and the slow dump read had incidentally
  waited it out, so the fast read caught the pre-update value. Its budget is the lane's existing
  wait floor (`BAJUTSU_MIN_WAIT_TIMEOUT`), so it is a single read (today's behavior) off the Android
  lane and re-reads only the UI tree, ending the moment nothing a tree re-read could fix is still
  failing. With that, the item is complete.
- The wall-clock settle above closes one of two ways a tap after a scroll reaches a stale coordinate,
  not both. A wall-clock deadline catches a tree the reads show *moving*, because two consecutive reads
  then disagree and the poll continues. A tree that has not published the gesture at all shows nothing
  moving: every read agrees with every other read, on frames that are already wrong. The intermittent
  `gestures` red on the `smoke (adb)` lane was the second kind. Its own run artifacts recorded the whole
  sequence, because the runner captures a tree and a screenshot per step. A `swipe` scrolled the Log
  form 73px, four consecutive reads spanning 1.2s past the gesture all reported the pre-swipe frames,
  and the screenshots for those steps are pixel-identical, which rules out a value that landed late.
  The `longPress` then aimed 10px below the target's real bottom edge and pressed the gap, while the
  `doubleTap` a second later resolved against a caught-up tree and landed. The one condition that
  separates the two cases is "the projection differs from the one the gesture started at", so a pan now
  makes `AdbDriver` record that projection and re-read before the next coordinate resolve. The stability
  poll described above still runs afterwards, because the catch-up is not atomic: Android republishes node
  bounds one node at a time, so a read landing mid-catch-up carries some new frames and some old.
- "Differs from the recorded projection" needed three qualifications before it meant "caught up", each
  found by reviewing the first attempt rather than by a failing run. A *torn* read differs while still
  carrying the old frame for the element being resolved, so the differing projection also has to hold for
  a dwell — and crediting a torn read from an ordinary `wait` or `assert` would bypass that dwell
  entirely, handing the next actuator a partly-stale tree. A *degenerate* read differs from every real
  projection, so counting one spends the budget on a tree the read path is itself still retrying. And a
  baseline recorded from a read that predates an intervening actuation is worse than no baseline: the
  first post-pan read moves off it, the pan is credited as published, and the barrier silently does
  nothing — which is why the baseline is re-read whenever anything has actuated since the last read, and
  why every actuator routes through one helper that marks the cached projection stale.
- Re-reading the baseline is not enough when the preceding actuation is itself a pan, because the read
  returns the pre-pan screen and the new baseline predates the earlier pan. The earlier pan's publish is
  then mistaken for the newer one's, and the newer pan's delta goes unwaited. Two pans back-to-back is
  the shape of the failing scenario itself, whose consecutive `swipe` steps resolve their endpoints
  through `query()` and `resolve_unique` and never reach `_settle`, so nothing drains the barrier between
  them. A pan therefore waits out any outstanding barrier before taking its own baseline; a single pan
  pays nothing, because there is no barrier to drain.

## References

[BE-0234 — Speed up adb scenario runs (uiautomator dump bottleneck)](../BE-0234-adb-run-performance/BE-0234-adb-run-performance.md),
[BE-0007 — Android backend](../BE-0007-android-backend/BE-0007-android-backend.md),
[BE-0233 — adb clipboard on-device fidelity](../BE-0233-adb-clipboard-fidelity/BE-0233-adb-clipboard-fidelity.md),
[BE-0114 — Driver conformance suite](../BE-0114-driver-conformance-suite/BE-0114-driver-conformance-suite.md),
[BE-0208 — Android on-device e2e in CI](../BE-0208-android-emulator-e2e-ci/BE-0208-android-emulator-e2e-ci.md),
[`bajutsu/drivers/adb.py`](../../bajutsu/common/drivers/adb),
`bajutsu/adb.py`
