**English** · [日本語](BE-0128-device-step-capability-preflight-ja.md)

# BE-0128 — Preflight-gate device-control steps by capability

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0128](BE-0128-device-step-capability-preflight.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0128") |
| Implementing PR | [#649](https://github.com/bajutsu-e2e/bajutsu/pull/649) |
| Topic | Driver & backend architecture |
<!-- /BE-METADATA -->

## Introduction

Device-control steps (`push`, `clearKeychain`, `setLocation`, and their siblings) carry simctl
semantics into the shared scenario vocabulary. On a backend without a real device environment, they
still fail only at runtime. This is the "late failure" problem [BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md) already fixed for gestures
and visual assertions.

This proposal extends the same preflight check to gate device-control steps by capability. An
unsupported step then fails before any device work starts.

## Motivation

`bajutsu/orchestrator/types.py:45-59` defines `DeviceControl`, a Protocol of simctl-backed
operations: `set_location`, `push`, `clear_keychain`, `clear_clipboard`, `set_clipboard`,
`get_clipboard`, `home`, `foreground`, `override_status_bar`, and `clear_status_bar`. The runner
injects it when a real device environment backs the run. It leaves `None` when none does (the fake
driver, or parallel runs that do not pin a single device).

Every device-control step handler in `bajutsu/orchestrator/actions/handlers/device.py` (for example
`_do_set_location`, `_do_push`, and `_do_clear_keychain`) calls
`_need_control(control, "<name>")` (`bajutsu/orchestrator/actions/_registry.py:72-78`). That call
raises `base.UnsupportedAction`, but only when the step actually executes.

[BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md) (the capability preflight check) was built to eliminate exactly this failure mode for
gestures and visual assertions. The check's own description states it: "a scenario whose last step
needed an unsupported capability ran every earlier step on a device first, then failed late"
(`bajutsu/capability_preflight.py:1-9`). [BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md)'s `unsupported()` gates `pinch`/`rotate` on
`MULTI_TOUCH` and a `visual` assertion on `SCREENSHOT`. Each driver class declares both tokens in
its `CAPABILITIES`.

Device-control steps have no capability token at all. Whether `DeviceControl` happens to be wired up
at runtime gates them. The preflight is a pure function of `scenario` and the driver's
`capabilities()` (`bajutsu/capability_preflight.py:109-122`), so it cannot see that wiring.

Today the gap is latent. idb always provides a real `DeviceControl`, and Playwright-backed scenarios
rarely use device-control steps. The gap turns into a forcing function once Android ([BE-0007](../BE-0007-android-backend/BE-0007-android-backend.md)) or a
wider Web surface lands. A scenario authored against one target that uses `push` or `setLocation`
would run every prior step on the new backend. Only then would it discover, mid-run, that the
construct has no equivalent there.

Severity is Medium. The two shipped backends show no active failure. The failure is predictable,
though, and it compounds with each new backend. It also directly regresses prime directive 2 ("fail
loudly"), the very concern [BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md) was written to close.

## Detailed design

1. **Add capability tokens for device-control steps.** Extend the `Capability` class in
   `bajutsu/drivers/base.py` with a token for simctl-style device control (for example
   `DEVICE_CONTROL = "deviceControl"`), following the existing pattern (`MULTI_TOUCH`, `WEBVIEW`).
   - A single shared token is enough while every device-control step is an all-or-nothing
     capability per backend. idb has all of them via `DeviceControl`, and a backend either supports
     the family or does not. The existing `DeviceControl` Protocol already groups them as one unit
     for this reason.
   - If a future backend supports only a subset, split into per-operation tokens instead. The
     decision can wait for whichever backend first needs partial support.
2. **Declare the capability on backends that support it.** Add the new token to idb's `CAPABILITIES`
   frozenset (`bajutsu/drivers/idb.py:326-328`), since idb backs a real `DeviceControl`. Add it to
   **xcuitest's** as well (`bajutsu/drivers/xcuitest.py`). xcuitest shares the iOS Simulator
   lifecycle (`_DeviceEnvironment.controller` in `bajutsu/platform_lifecycle.py`), which wires the
   same real simctl `DeviceControl` for its runs. Omitting the token would make the preflight
   *falsely reject* xcuitest scenarios that would actually run.
   - Playwright's `CAPABILITIES` (`bajutsu/drivers/playwright.py:566-576`) does not gain the token.
     That matches today's reality: Playwright scenarios have no `DeviceControl` wired in.
   - The `fake` backend likewise does not declare it, so the preflight rejects device-control
     scenarios on it up front.
3. **Extend `capability_preflight.py`'s requirement table.** Add a `_Requirement` entry to
   `_REQUIREMENTS` in `bajutsu/capability_preflight.py`, or one entry per device-control step kind,
   depending on the token granularity chosen in step 1. Its `locations` function walks the step
   tree (reusing `_walk_steps`) for steps where `step.set_location`, `step.push`,
   `step.clear_keychain`, and the like are not `None`. `unsupported()` then reports every
   device-control step location that needs a capability the target backend does not declare. It does
   so before any device work starts, exactly like the existing `pinch`/`rotate`/`visual` entries.
4. **Keep the runtime `_need_control` check as a safety net, not the primary gate.** The preflight
   check becomes the mechanism that fails a scenario deterministically and early. The existing
   `UnsupportedAction` from `_need_control` remains as a defense-in-depth check. It covers the case
   where capabilities say a backend supports device control, but the specific run's environment
   (fake driver, or a parallel run with no pinned device) wires none up. That case is an
   environment concern rather than a capability concern, and the preflight is not meant to resolve
   it.

The design directly serves prime directive 2 (fail loudly, before device work) and prime directive 3
(app-agnostic). The fix lives entirely in the capability/preflight abstraction, not in any
per-target config. It is also a forcing function for Android: the same table gates whichever
device-control operations the Android backend does or does not implement, with zero runner changes.

## Alternatives considered

- **Leave the gap and rely on `_need_control`'s runtime failure.** This option is the cheapest. It
  reproduces the exact "ran every earlier step, then failed late" problem [BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md) already eliminated
  for gestures. Inconsistent coverage of the same failure class is worse than no preflight at all,
  because it teaches users that the preflight is unreliable.
- **Fold device-control capability into the existing `MULTI_TOUCH`/`SCREENSHOT`-style ad hoc
  requirements without a dedicated token.** Rejected. Device control is a materially different
  concern: simctl-backed OS operations, not gesture or rendering capabilities of the actuator
  itself. Reusing an unrelated token would misname the requirement and make `unsupported()`'s error
  messages misleading.
- **Give every device-control operation its own fine-grained capability token from the start.** This option
  is more precise, but speculative before any backend needs partial support. idb supports the whole
  `DeviceControl` surface as one unit today, so a single shared token matches the current backend
  reality. Splitting later, when a real backend needs it, is a small, additive change to the
  requirement table, not a breaking one.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Add a device-control capability token to `Capability` in `bajutsu/drivers/base.py`
- [x] Declare the token on backends that provide a real `DeviceControl` (idb, and xcuitest, which
  shares the iOS Simulator lifecycle)
- [x] Extend `capability_preflight.py`'s `_REQUIREMENTS` to gate device-control steps
- [x] Keep `_need_control`'s runtime check as a defense-in-depth fallback, not the primary gate

- 2026-07-04 ([#649](https://github.com/bajutsu-e2e/bajutsu/pull/649)): Added
  `Capability.DEVICE_CONTROL`, declared it on idb and xcuitest `CAPABILITIES`, and added a
  `_REQUIREMENTS` entry gating the nine device-control steps (`relaunch` excluded — it is gated by
  the injected relauncher, not `DeviceControl`). The runtime `_need_control` check stays as
  defense-in-depth. Updated `docs/drivers.md` (both languages).

## References

- `bajutsu/orchestrator/types.py:45-59` — the `DeviceControl` Protocol grouping simctl-backed
  operations
- `bajutsu/orchestrator/actions/_registry.py:72-78` — `_need_control`, today's only (runtime) gate
- `bajutsu/orchestrator/actions/handlers/device.py` — the device-control step handlers
- `bajutsu/capability_preflight.py:1-9,109-122` — [BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md)'s preflight check and its `unsupported()`
  entry point, which this proposal extends
- `bajutsu/drivers/base.py` — `Capability`, where the new token is added
- `bajutsu/drivers/idb.py:326-328`, `bajutsu/drivers/playwright.py:566-576` — the backends'
  `CAPABILITIES` declarations
- Related: [BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md) (capability preflight check), [BE-0035](../BE-0035-device-control-primitives/BE-0035-device-control-primitives.md) (device control primitives), [BE-0007](../BE-0007-android-backend/BE-0007-android-backend.md)
  (Android backend)
- Originates from the 2026-07-02 codebase-analysis report (design).
