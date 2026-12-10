**English** · [日本語](BE-0212-granular-device-control-capabilities-ja.md)

# BE-0212 — Split the coarse deviceControl capability into per-operation tokens

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0212](BE-0212-granular-device-control-capabilities.md) |
| Author | [@hirosassa](https://github.com/hirosassa) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0212") |
| Implementing PR | [#856](https://github.com/bajutsu-e2e/bajutsu/pull/856) |
| Topic | Driver & backend architecture |
| Related | [BE-0128](../BE-0128-device-step-capability-preflight/BE-0128-device-step-capability-preflight.md), [BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md), [BE-0007](../BE-0007-android-backend/BE-0007-android-backend.md), [BE-0276](../BE-0276-scenario-permission-state/BE-0276-scenario-permission-state.md) |
<!-- /BE-METADATA -->

## Introduction

`deviceControl` (`bajutsu/drivers/base.py`) is a single capability token that stands for the whole
simctl `DeviceControl` family: `setLocation`, `push`, `clearKeychain`, `clearClipboard`,
`setClipboard`, `getClipboard`, `background`, `foreground`, `overrideStatusBar`, and
`clearStatusBar`.
[BE-0128](../BE-0128-device-step-capability-preflight/BE-0128-device-step-capability-preflight.md)
gates every device-control step on this one token.

That design treats the family as all-or-nothing. It is correct only while every backend supports
all of the family (idb) or none of it (fake, web). This item splits the coarse token into
per-operation capability tokens. Preflight can then gate each device-control step on exactly the
operation it needs.

## Motivation

A backend that supports part of the family breaks the all-or-nothing assumption. The Android adb
backend ([BE-0007](../BE-0007-android-backend/BE-0007-android-backend.md)) is the first such
backend. The emulator can honor `setLocation` (`emu geo fix`) and the clipboard operations. It has
no equivalent of `push`, `clearKeychain`, or the status-bar overrides. With a single token there is
no honest choice:

- Advertise `deviceControl`, and preflight green-lights a `push` step that then fails at runtime.
  This is the exact late-failure mode
  [BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md) and
  [BE-0128](../BE-0128-device-step-capability-preflight/BE-0128-device-step-capability-preflight.md)
  were built to eliminate.
- Withhold `deviceControl`, and preflight blocks a `setLocation` step the emulator would have run.

The coarse token thus reintroduces late failure for any backend that partially satisfies the
family. Per-operation tokens let a backend declare precisely what it can do. Preflight then gates
each step against that declaration, which keeps the fail-fast guarantee intact as backends
multiply.

This is a determinism-and-diagnostics change to the deterministic `run`/CI path. No LLM is
involved.

## Detailed design

The change is confined to the capability layer and the preflight mapping. The step handlers and the
`DeviceControl` Protocol are untouched.

### Work breakdown (MECE)

1. **Define per-operation tokens** (`bajutsu/drivers/base.py`). Replace the single `DEVICE_CONTROL`
   token with a token per operation. Where operations always ship together, one token per cohesive
   sub-group works instead (e.g. the clipboard read/write/clear trio). The grouping is the one
   design decision: split far enough that every backend's real support is expressible, no finer.
2. **Map each step to its token** (`bajutsu/capability_preflight.py`). The single `deviceControl`
   gate becomes a per-step lookup. An unsupported operation is then named individually in the
   aggregated preflight message that [BE-0128](../BE-0128-device-step-capability-preflight/BE-0128-device-step-capability-preflight.md) already emits.
3. **Declare support per backend**. idb advertises the full set (behavior byte-for-byte unchanged).
   Fake and the web backend are unchanged, since they declare none. This item adds no new backend
   support. It makes partial support *expressible*, nothing more.
4. **Preserve the runtime gate**. The per-step `_need_control` guard in the handlers still raises
   `UnsupportedAction` as the backstop. The change affects preflight precision alone and never
   regresses the behavior of a supported step.
5. **Validation**. Fast-gate tests cover two points. A backend advertising a subset passes
   preflight for a supported operation and fails fast for an unsupported one, with the offending
   step named. And idb's full-set behavior is unchanged.

This item is the enabler for the Android device control item. That item implements the
emulator-backed `setLocation` / clipboard operations against the tokens defined here, and it is
authored separately in this same batch.

## Alternatives considered

- **Keep the coarse token; let Android advertise nothing.** Rejected: it blocks `setLocation` and
  clipboard, which the emulator supports, so scenarios that would run are refused. This is the
  opposite failure, and it is still dishonest about the backend's real capability.
- **Try each operation at runtime and downgrade on failure.** Rejected: it violates determinism
  first ([BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md)'s whole point). The run would do partial device work before discovering that the
  step is unsupported.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Define per-operation tokens (`bajutsu/drivers/base.py`).
- [x] Map each device-control step to its token (`bajutsu/capability_preflight.py`).
- [x] Declare support per backend (idb full set; fake / web unchanged).
- [x] Preserve the runtime `_need_control` backstop.
- [x] Validation — fast-gate preflight tests over a subset-advertising backend.

Log:

- [#856](https://github.com/bajutsu-e2e/bajutsu/pull/856) — Split the coarse `DEVICE_CONTROL` token into six per-operation tokens
  (`deviceControl.setLocation` / `.clipboard` / `.push` / `.clearKeychain` / `.appLifecycle` /
  `.statusBar`, grouped by cohesive sub-group), mapped each device-control step to its token in the
  preflight, had idb / xcuitest advertise the full family via `DEVICE_CONTROL_ALL`, and added
  fast-gate tests for a subset-advertising backend. The `_need_control` runtime backstop is
  unchanged.

## References

[BE-0128 — Preflight-gate device-control steps by capability](../BE-0128-device-step-capability-preflight/BE-0128-device-step-capability-preflight.md),
[BE-0082 — Preflight capability check before a run](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md),
[BE-0007 — Android backend](../BE-0007-android-backend/BE-0007-android-backend.md),
`bajutsu/drivers/base.py`, `bajutsu/capability_preflight.py`
