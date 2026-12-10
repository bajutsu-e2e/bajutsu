**English** · [日本語](BE-0231-smoke-idb-first-wait-settling-ja.md)

# BE-0231 — Harden the E2E first-wait against Simulator settling flake

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0231](BE-0231-smoke-idb-first-wait-settling.md) |
| Author | [@hirosassa](https://github.com/hirosassa) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0231") |
| Implementing PR | [#952](https://github.com/bajutsu-e2e/bajutsu/pull/952), [#970](https://github.com/bajutsu-e2e/bajutsu/pull/970), [#1013](https://github.com/bajutsu-e2e/bajutsu/pull/1013) |
| Topic | Platform support |
<!-- /BE-METADATA -->

## Introduction

The `smoke (idb)` continuous-integration (CI) lane intermittently fails at the very first scenario
step. The showcase smoke scenario opens with a `wait` for the first list row (`stable.row.1`). That
wait times out after 10 seconds, before any interaction happens. The Simulator booted, the app
launched, and the post-launch readiness gate declared the app ready. The failure is byte-for-byte
identical across occurrences and clears on rerun. On PR #936 the lane failed three times and went
green only on the fourth attempt.

This item proposes to **root-cause and harden that first wait**. The goal is a lane that is green on
its first attempt without manual reruns.

The item deliberately does **not** propose automatic retry of a failed lane. The roadmap lists that
under *Not adopting* because it hides flakiness and is in tension with determinism-first. The fix
here makes the wait itself robust to a cold CI Simulator's settling. It does not paper over the
timeout by running again.

## Motivation

Every rerun of the `smoke (idb)` lane costs roughly seven minutes of Simulator boot, build, and run.
More importantly, reruns erode trust in the gate. A lane that is green only after three reruns trains
contributors to re-run red checks reflexively. Determinism-first exists to avoid exactly that habit:
a green that needed four tries is not a dependable signal.

The flake is environmental, not a product defect. On PR #936 the change under test was pure
read-only Python aggregation. It touches no runner, driver, wait logic, or device path. The sibling
`conformance (idb + xcuitest)` lane runs the same idb backend against the same Simulator, and it was
green throughout. So the cause lives in the smoke lane's *own* startup timing on a cold-booted CI
Simulator, independent of the code under test.

Prior work hardened adjacent layers but not this one:

- **[BE-0218](../BE-0218-e2e-simulator-flaky-readiness-actuation/BE-0218-e2e-simulator-flaky-readiness-actuation.md)** made `_await_ready` namespace-aware, so SpringBoard's off-namespace icons no longer
  satisfy the readiness gate. That fixed a *readiness-gate* misfire.
- **[BE-0087](../BE-0087-idb-action-settle/BE-0087-idb-action-settle.md)** added projection-based settle and transient-empty backoff to the idb driver's
  *actuation* path.
- **[BE-0207](../BE-0207-xcuitest-channel-transient-retry/BE-0207-xcuitest-channel-transient-retry.md)** added transient-retry to the XCUITest channel.
- **[BE-0088](../BE-0088-overlap-simulator-boot/BE-0088-overlap-simulator-boot.md)** moved Simulator boot off the critical path.

This item targets the gap in the **handoff between the readiness gate and the scenario's first
`wait`**. `_await_ready` can declare the app ready when an in-namespace element appears. That can
happen a moment before the element the scenario waits on next, the first list row, has rendered and
settled on a slow cold-boot Simulator. The 10-second first wait then races that render and
occasionally loses.

The remedy must stay condition-based, with no fixed `sleep` (prime directive 2). It must also stay
app-agnostic, so any per-target difference lives in config (prime directive 3).

## Detailed design

The work is deterministic diagnosis first, then targeted hardening, then a machine-checkable
acceptance. Each unit is independently shippable.

1. **Make the failure diagnosable from artifacts, not from reruns.** On a first-wait timeout, capture
   enough state to tell *which* candidate cause fired:
   - the element tree at timeout;
   - whether the readiness gate had passed, and on which signal;
   - the time at which the awaited element (if ever) became queryable.

   Stamp that state with the existing [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md) run provenance (scenario hash, tool version, git
   revision). A rerun-to-green then no longer discards the evidence. This unit decides from data
   between the three hypotheses below, rather than guessing.

2. **Tighten the readiness → first-wait handoff.** Suppose the diagnosis shows the readiness gate
   declares ready before the content the scenario waits on is present. Then close that gap in one of
   two ways. Point the showcase target's `readyWhen` at the first content-bearing element the
   scenario needs. Or strengthen namespace readiness to require a content element rather than any
   in-namespace node. The change is config-first where possible (a target's `readyWhen`). It touches
   shared readiness logic only if the gap is general.

3. **Make the first `wait` resilient to a mid-transition empty tree.** Confirm that the
   scenario-level `wait_for` tolerates a transient-empty or mid-transition query, the way [BE-0087](../BE-0087-idb-action-settle/BE-0087-idb-action-settle.md)
   made the actuation path tolerate one. A first poll that lands on an empty tree during the launch
   transition must not quietly consume the wait budget. Extend the transient-empty backoff to this
   path if it does not already cover it.

4. **Right-size the first-wait budget for a cold CI Simulator.** Suppose the diagnosis shows the
   render genuinely takes longer than 10 seconds on a cold-booted CI Simulator, versus a warm local
   one. Then make the wait budget configurable per target or environment, rather than a hardcoded
   constant. The wait stays condition-based. A fast environment returns as soon as the element
   appears, and only a slow one spends the larger budget. No fixed `sleep` is introduced.

5. **Prove it stays green.** The acceptance is machine-checkable. The `smoke (idb)` lane passes on
   its first attempt across a bounded number of consecutive CI runs, with no manual rerun. This is a
   deterministic check on the gate itself, not an LLM judgment. It is the final unit, observed after
   the hardening in unit 6 lands.

6. **Recover a wedged idb accessibility bridge (the root cause unit 1 revealed).** Unit 1's
   diagnostic settled which cause fires, and it is none of the three above.

   On a cold CI Simulator's first app launch, `idb ui describe-all` intermittently returns only the
   top-level `application` element with a zero-area frame. idb's accessibility bridge has not
   attached to the app's window. Meanwhile the app has fully rendered: the run's screenshot shows the
   awaited first row on screen. The readiness gate and the first `wait` then poll a tree that is
   missing the content, and both time out, though the element is present.

   This is why units 2–4 could not hold. A content `readyWhen` and a larger budget cannot see an
   element that `describe-all` omits.

   Close the gap in the idb driver. When a query returns this signature, a lone `application` root
   with no geometry, reset that device's companion connection. The reset is `idb disconnect` then
   `idb connect`. It runs per-udid, so a concurrent crawl lane on another Simulator is untouched; it
   is not a global `idb kill`. The reset forces a fresh accessibility attach. Then re-read, bounded.

   A genuinely sparse but rendered screen keeps real geometry, so it is never reset. If the tree is
   still wedged after the bounded resets, the query returns it as-is. The wait then fails loudly with
   the unit 1 diagnostic, so the recovery never masks a real failure.

   The recovery is condition-based on a structural tree shape, so it adds no fixed `sleep` (prime
   directive 2). The behavior lives in the driver keyed on the tree, so it stays app- and
   target-agnostic (prime directive 3). No LLM is on the path (prime directive 1).

## Alternatives considered

- **Automatic retry (with reboot) of the failed lane.** Rejected as the spine of this item. The
  roadmap already lists *Automatic retry of failed tests* under *Not adopting*. It hides flakiness
  and is in tension with determinism-first. Suppose such a mechanism is ever adopted. It must be
  quarantine-only, loud (never silently masking an assertion failure), and provenance-stamped. A
  masked flake then stays visible to [BE-0220](../BE-0220-flaky-suggestion-and-cross-run-fix/BE-0220-flaky-suggestion-and-cross-run-fix.md)'s cross-run triage. That is a separate,
  carefully scoped item, not this one.
- **Blindly raising the global wait timeout.** Rejected. It masks the root cause and slows every run
  everywhere. Unit 4 raises the budget only where a diagnosis shows genuine cold-boot variance, and
  only as a condition-based, per-environment bound.
- **A fixed `sleep` warm-up after boot.** Rejected outright. Prime directive 2 forbids fixed sleeps,
  and waits are condition-based only.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — make the first-wait timeout diagnosable from artifacts (tree + readiness signal + provenance).
- [x] Unit 2 — tighten the readiness → first-wait handoff (`readyWhen` / content-aware readiness).
- [x] Unit 3 — make the first `wait` resilient to a mid-transition empty tree.
- [x] Unit 4 — right-size the first-wait budget for a cold CI Simulator (config, condition-based).
- [x] Unit 6 — recover a wedged idb accessibility bridge (per-udid companion reset on a lone zero-frame `application` tree).
- [x] Unit 5 — prove the lane stays green on first attempt across consecutive CI runs (observed after unit 6 lands).

Log (oldest first):

- [#952](https://github.com/bajutsu-e2e/bajutsu/pull/952) — Units 2–4: point the `showcase-swiftui` target's `readyWhen` at the first Stable row
  (`stable.row.1`), the element the smoke scenario's opening `wait` needs, so `_await_ready` no longer
  returns on some other in-namespace node and lets the first step race a not-yet-rendered row on a
  cold-boot CI Simulator (Unit 2); and lock in that the scenario `for`-wait treats an empty first poll
  as "not yet, keep polling" rather than consuming its budget (Unit 3). Unit 2 alone did not hold:
  the flake reproduced on this PR's own `smoke (idb)` run with the identical
  `wait timeout: for stable.row.1 (10.0s)`, so the render genuinely exceeds the ~20s the gate's 10s
  plus the scenario's 10s allow. Unit 4 raises the wait floor on the `smoke (idb)` lane via
  `BAJUTSU_MIN_WAIT_TIMEOUT=20` (the pre-existing knob the Android e2e lane already opts into),
  giving the row ~30s from launch — condition-based, so a fast render returns at once and no fixed
  sleep is introduced. Config-first (prime directive 3), condition-based (prime directive 2), no LLM
  on the verdict path (prime directive 1). Unit 5 (CI stays green on first attempt) is observed on the
  `smoke (idb)` lane after this lands.
- [#970](https://github.com/bajutsu-e2e/bajutsu/pull/970) — Unit 1: on a `for`-wait timeout the run loop
  writes `run_dir/<step_id>/wait-timeout.json` **unconditionally** (independent of `capturePolicy`), so
  a rerun-to-green no longer discards the evidence needed to decide which cause fired. It carries the
  element tree at timeout, the readiness gate outcome (`_await_ready` now returns which signal declared
  the app ready — `readyWhen` / `namespace` / `count` / `timeout`, threaded to the sink through the
  pool), the poll trace (polls, when the tree first became non-empty, element count at timeout), and the
  run's [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md) provenance stamp. Pure diagnosis — no LLM on the verdict path (prime directive 1), no
  fixed sleep (prime directive 2). Status stays **In progress**: Unit 5 (the lane green on first attempt
  across consecutive CI runs) is a post-merge observation with no code to ship.
- [#1013](https://github.com/bajutsu-e2e/bajutsu/pull/1013) — Unit 6: recover a wedged idb
  accessibility bridge. Unit 1's diagnostic on the post-#952/#970 recurrence (PR #987's `smoke (idb)`
  run) showed the first-wait timeout is not a readiness or budget gap at all: `describe-all` returned
  only the zero-frame `application` root while the run's `after.png` showed the Stable list fully
  rendered (`Horse 1`…`5`) — idb's accessibility bridge had not attached to the app window, so
  `stable.row.1` was on screen but absent from the tree both gates polled. Units 2–4 therefore could
  never hold. The idb driver now detects that signature — a lone `application` element with a
  zero-area frame — and resets the device's companion connection (per-udid `idb disconnect` then
  `idb connect`, not a global `idb kill`, so a concurrent crawl lane is untouched) to force a fresh
  attach, re-reading a bounded number of times; a genuinely sparse but rendered screen keeps real
  geometry and is never reset, and a persistent wedge returns the degenerate tree so the wait still
  fails loudly with the unit 1 diagnostic (no masking). Condition-based (prime directive 2),
  driver-scoped and app-agnostic (prime directive 3), no LLM on the path (prime directive 1). Status
  stays **In progress**: unit 5 (the lane green on first attempt) is observed after this lands.
- Unit 5 (observation, no code to ship) — with #1013 merged, the `smoke (idb)` lane passed on its
  first attempt across 20+ consecutive CI runs over the following day, spanning many unrelated
  branches, with zero first-wait timeouts and no manual reruns. The pre-#1013 recurrence signature
  (`wait timeout: for stable.row.1`, a lone zero-frame `application` tree) did not reappear. The
  machine-checkable acceptance in *Detailed design* unit 5 holds, so the item moves to
  **Implemented**. `ios-e2e.yml` has no `push` trigger at all, so neither `smoke (idb)` nor
  `visual (idb)` ever runs on a push to `main` — this evidence accrues entirely from the
  pull-request and merge-queue runs that touch the smoke lane's inputs.

## References

- [BE-0218](../BE-0218-e2e-simulator-flaky-readiness-actuation/BE-0218-e2e-simulator-flaky-readiness-actuation.md)
  — namespace-aware readiness gate (the adjacent readiness fix).
- [BE-0087](../BE-0087-idb-action-settle/BE-0087-idb-action-settle.md)
  — projection-based settle and transient-empty backoff on the actuation path.
- [BE-0207](../BE-0207-xcuitest-channel-transient-retry/BE-0207-xcuitest-channel-transient-retry.md)
  — idempotency-classified transient retry on the XCUITest channel.
- [BE-0088](../BE-0088-overlap-simulator-boot/BE-0088-overlap-simulator-boot.md)
  — Simulator boot overlapped with the build.
- [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md)
  — run provenance stamping and the stability ladder (reused for diagnosis).
- [BE-0220](../BE-0220-flaky-suggestion-and-cross-run-fix/BE-0220-flaky-suggestion-and-cross-run-fix.md)
  — product-side cross-run flaky triage (distinct: post-execution analysis, not CI-lane infra).
- `.github/workflows/e2e.yml` — the `smoke (idb)` job definition.
- `bajutsu/platform_lifecycle.py` (`_await_ready`) — the post-launch readiness gate.
- `bajutsu/drivers/idb.py` — the idb settle / `wait_for` / transient-empty backoff.
- [DESIGN.md](../../docs/concepts.md) §2, §3.1, §5 — determinism-first, the Tier1/Tier2 boundary, the stability ladder.
- PR #936 — the occurrence that motivated this item (four attempts to green).
