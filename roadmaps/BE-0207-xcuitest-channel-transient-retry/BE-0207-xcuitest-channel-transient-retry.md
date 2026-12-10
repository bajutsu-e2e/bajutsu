**English** · [日本語](BE-0207-xcuitest-channel-transient-retry-ja.md)

# BE-0207 — Make the XCUITest runner channel robust to transient timeouts

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0207](BE-0207-xcuitest-channel-transient-retry.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0207") |
| Implementing PR | [#824](https://github.com/bajutsu-e2e/bajutsu/pull/824) |
| Topic | Platform support |
| Related | [BE-0218](../BE-0218-e2e-simulator-flaky-readiness-actuation/BE-0218-e2e-simulator-flaky-readiness-actuation.md) |
<!-- /BE-METADATA -->

## Introduction

The XCUITest runner channel (`bajutsu/drivers/xcuitest.py`) talks to the on-device runner over a
tiny HTTP loopback server, with one request per driver call (`GET /elements`, `POST /gesture`, `GET
/screenshot`, …). Each call is a **single** `http.client` request bounded by a 15-second socket
timeout. Any transport-level `OSError`, including a socket timeout, becomes a fatal
`XcuitestChannelError` immediately, and nothing retries. This item makes the channel tolerate a
*transient* transport hiccup by retrying with backoff and then failing loudly. The on-device E2E
gate then stops flaking, and its verdict is not weakened: real element outcomes and exhausted
retries still fail hard.

## Motivation

The heaviest gesture scenario, `demos/showcase/scenarios/gestures_multitouch.yaml`, fails
intermittently on CI with:

```
XcuitestChannelError: runner channel POST /gesture failed: timed out
XcuitestChannelError: runner channel GET /screenshot failed: timed out
```

The failure appeared twice in a row on one PR (#808, where it surfaced incidentally: that PR was a
pure run-id refactor unrelated to gestures) and on the most recent `E2E (Simulator)` run on `main`.
The timeout lands on a *different* channel call each time (`/gesture` in one run, `/screenshot` in
the next). That pattern is the signature of a transient runner-channel stall on a loaded CI host:
the runner is briefly slow to answer, the single 15-second window elapses, and the **whole E2E job
fails**.

The cause is transport fragility, not a determinism defect in the scenario or the code under test.
A single dropped or slow channel response should not sink a run, just as a single dropped TCP
segment does not sink a connection. Today such a response does sink the run, because
`_http_transport` gives each call exactly one attempt. The
cost is a flaky gate: contributors re-run jobs by hand, and a red E2E check carries no signal about
whether anything is actually wrong.

The fix must respect **determinism first** (prime directive 2): tolerance applies *only* to
transport failure, never to a real result. `not-found` and `stale` are decoded outcomes
(`_decode`), not transport errors, and must never be retried. Retrying them would be exactly the
"tolerate flakiness by absorption" stance that Bajutsu rejects and that
[BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md) was
written to expose. The goal is the opposite: keep every real failure loud, and stop a recoverable
transport blip from masquerading as one.

## Detailed design

1. **Classify channel failures by idempotency.** Reads are safe to re-issue: `GET /elements`,
   `GET /screenshot`, `GET /health`. Side-effecting writes are not blindly safe: re-sending a
   `POST /gesture` / `POST /tap` / `POST /swipe` / `POST /type` after a *response* timeout could
   double-apply the action. The two failure points differ:
   - **Connect or send failed, no request delivered** (for example `ConnectionRefusedError` or a
     connect timeout): retrying is safe for *any* method, because the runner never acted.
   - **Request delivered, response timed out**: retrying is safe only for idempotent reads. A
     write fails loudly rather than risking a double actuation.
2. **Add a bounded retry with backoff to `_http_transport`** honoring that classification: a small
   fixed number of attempts (e.g. 3) with short exponential backoff, retrying only the
   retry-eligible failures from (1). On exhaustion, raise the same `XcuitestChannelError` as today.
   The loud, deterministic failure is preserved, and only recoverable blips are absorbed.
3. **Keep the socket timeout bounded and named.** `_SOCKET_TIMEOUT_SECONDS` stays the per-attempt
   window, so a wedged runner still fails fast per attempt. The retry count and backoff become named
   constants beside it. Do not paper over the flake by inflating the timeout, which would make a
   genuinely wedged runner hang far longer.
4. **Emit a diagnostic on each retry** (which method/path, attempt N of M, the transient error) so
   a retried-then-passed run is visible in the log and a real regression in channel reliability is
   still discoverable. The retry is never silent.
5. **Unit-test the transport policy off-device.** `_http_transport`'s socket path is
   `# pragma: no cover` (on-device only), but the retry/classification logic can be lifted behind
   the existing `TransportFn` seam and tested with a fake transport: a transient-then-success read
   retries and succeeds; a write that times out *after* delivery fails without re-sending; a
   persistent failure exhausts attempts and raises; a `not-found`/`stale` reply is never retried.

## Alternatives considered

- **Just raise `_SOCKET_TIMEOUT_SECONDS`.** This trades one flake for a slower failure. A
  genuinely wedged runner then hangs the job for the inflated window every time, and a transient
  stall longer than the new bound still fails. Bounded retry targets the actual failure mode (a
  brief stall) without lengthening the wedged-runner path.
- **Retry every call unconditionally, including writes.** This is simpler, but it can double-apply
  a gesture whose response merely timed out, silently corrupting the determinism the gate exists to
  protect. Rejected: the idempotency split in (1) is the point.
- **Mark the scenario `retry`-tolerant at the scenario layer (Maestro-style).** This is absorption
  at the wrong altitude. It hides *scenario* flakiness, which Bajutsu deliberately refuses
  ([BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md)). The fix belongs in the transport, not the verdict.
- **Do nothing and re-run by hand.** This is the status quo: a red check that carries no signal,
  and wasted contributor time. The flake recurs on `main`, so it is not specific to one PR.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Failure classification (connect-vs-response, read-vs-write idempotency) defined
- [x] Bounded retry + backoff added to `_http_transport`, respecting the classification
- [x] Per-attempt socket timeout kept bounded; retry knobs named beside it
- [x] Retry diagnostic logged (never silent)
- [x] Off-device unit tests for the transport policy (transient-then-success, write-after-delivery, exhaustion, never-retry-outcomes)

### Log

- [#824](https://github.com/bajutsu-e2e/bajutsu/pull/824) — Split `_http_transport` into a single-attempt `_raw_http_transport` (tagging each
  failure with a `delivered` flag) and a `_with_retry` wrapper that re-issues only retry-eligible
  `_TransportFailure`s (`_is_retry_eligible`: any method when the request never reached the runner,
  idempotent `GET` reads once delivered), bounded by `_MAX_ATTEMPTS` with `_BACKOFF_BASE_SECONDS`
  exponential backoff, logging each retry and raising the same `XcuitestChannelError` on exhaustion.
  Decoded `stale` / `not-found` outcomes are `_Reply`s, never retried. Covered by off-device unit
  tests against a fake transport.

## References

- [`bajutsu/drivers/xcuitest.py`](../../bajutsu/common/drivers/xcuitest) — `_http_transport`, `_SOCKET_TIMEOUT_SECONDS`, `_decode`, `TransportFn`
- [`demos/showcase/scenarios/gestures_multitouch.yaml`](../../demos/showcase/scenarios/gestures_multitouch.yaml) — the scenario that surfaces the flake
- `.github/workflows/e2e.yml` — the `E2E (Simulator)` gate this stabilizes
- [BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend.md) — the XCUITest backend this channel belongs to
- [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md) — the determinism-audit stance this item stays consistent with (tolerate transport, never a verdict)
