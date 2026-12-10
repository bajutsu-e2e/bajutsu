**English** · [日本語](BE-0282-real-backend-network-coverage-ja.md)

# BE-0282 — Real-backend network capture, mock, and assertion coverage in CI

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0282](BE-0282-real-backend-network-coverage.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0282") |
| Implementing PR | [#1183](https://github.com/bajutsu-e2e/bajutsu/pull/1183) (web slice), [#1267](https://github.com/bajutsu-e2e/bajutsu/pull/1267) (promote web job to gate), [#1701](https://github.com/bajutsu-e2e/bajutsu/pull/1701) (web over-redaction rule), [#1693](https://github.com/bajutsu-e2e/bajutsu/pull/1693) (iOS slice) |
| Topic | Verification & coverage |
| Related | [BE-0020](../BE-0020-multi-backend-evidence-fallback/BE-0020-multi-backend-evidence-fallback.md), [BE-0027](../BE-0027-mock-server-external/BE-0027-mock-server-external.md), [BE-0003](../BE-0003-m3-codegen-traces-network-ci/BE-0003-m3-codegen-traces-network-ci.md) |
<!-- /BE-METADATA -->

## Introduction

The network path covers capture, request and response mocking, and the request, event, sequence, and
response-schema assertions. The path is fully modeled and unit-tested as pure logic, and its runtime
is wired for two [backends](../../docs/reference/glossary.md):

- iOS captures out-of-process: the app POSTs each exchange to the `NetworkCollector` on loopback.
- Web captures in-process: the Playwright driver hooks `requestfinished` and fulfils mocks through
  `page.route`.

No CI lane drives that runtime against a real device or browser. Both web jobs pass `--no-network`,
and no Makefile target or workflow references the iOS network demo scenarios (`network_live.yaml`,
`network_mock.yaml`). This item wires the real network path into CI, web first (cheap on Linux) and
then iOS.

## Motivation

The network path is the project's single largest untested real-path surface. Unit tests cover the
pure matchers, the one-to-one request assignment, the response-schema validation, and the sequence
matching. An in-process self-loop exercises the collector's HTTP receiver and token authentication.
No test observes the real boundary:

- the app-side sender (the BajutsuKit POST)
- the `page.route` interception
- the `requestfinished` timing relative to a step
- the `mocked` provenance flag as recorded from a real stub, and not from a model default

Redaction of real network [evidence](../../docs/reference/glossary.md) is the sharpest instance. The redaction algorithms are thoroughly
unit-tested, but every input is a hand-built exchange dict or a hand-written log file. Nothing
proves that a secret in a *really captured* header or body is masked in the persisted evidence,
because no lane produces such evidence. A regression that leaked a captured credential would pass
the whole suite.

The scenarios that would exercise the real path already exist for iOS, and nothing runs them. The
web side needs only that the existing jobs stop opting out with `--no-network`. The cost is mostly
wiring and not new authoring.

Android is a separate matter and stays out of scope. Android has no native network monitor
(`observes_network_via_driver` is false and the adb driver declares no `NETWORK` capability), so
there is nothing to actuate there yet. This item records the Android gap explicitly and does not skip
it silently.

## Detailed design

This section works at proposal altitude. The work divides into the units below. They are mutually
exclusive and collectively exhaustive (MECE).

- **Web network smoke.** Author (or adapt) a `demos/web` scenario with a request mock and a request
  assertion, and run it without `--no-network`. The scenario asserts three things: `page.route`
  intercepts the request, `requestfinished` capture records the exchange, and the mocked exchange is
  recorded with `mocked` set.
- **Web redaction of real evidence.** Extend that scenario so a captured exchange carries a secret in
  a header and body, and assert that the persisted evidence masks the secret. This closes the
  "redaction of real network evidence" gap on the cheap Linux lane.
- **iOS collector real path.** Connect `network_mock.yaml` and `network_live.yaml` as a non-gating
  `ios-e2e` job, so the chain from the BajutsuKit loopback POST through the assertion and redaction
  runs on a real Simulator.
- **Record the Android gap.** Note explicitly, in the workflow and the coverage narrative, that
  Android network capture is out of scope pending a native monitor. The absence then reads as a
  deliberate boundary and not an oversight.
- **Start non-gating.** Land the new jobs as a signal (not required checks) first, following the
  golden and visual precedent, and promote them to required only once they prove stable.

## Alternatives considered

- **Keep `--no-network` everywhere and rely on unit tests.** Rejected. The unit tests prove the pure
  logic and the collector's receiver, but never the app-side sender, the browser interception, or
  the redaction of really captured evidence. The largest real-path gap would stay unobserved.
- **Use an external mock server ([BE-0027](../BE-0027-mock-server-external/BE-0027-mock-server-external.md))
  instead of driver-level interception.** Rejected as a replacement. An external mock server works at
  a different layer (a standalone stub that the app talks to) and complements this item. It would
  not exercise the `page.route` and collector path that this item targets.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Web network smoke: mock + request assert without `--no-network`, asserting interception, capture, and the `mocked` flag.
- [x] Web redaction of real captured evidence (secret in header/body masked in persisted evidence).
- [x] iOS collector real path: connect `network_mock.yaml` / `network_live.yaml` as a non-gating job.
- [x] Record the Android network gap explicitly (out of scope pending a native monitor).
- [x] Land as signal first; promote to required only after it proves stable. (Web `network (playwright)` job promoted into the `E2E (web)` gate after proving stable in CI; the iOS `network (xcuitest)` job landed as signal and awaits the same stability record.)

Log:

- [#1183](https://github.com/bajutsu-e2e/bajutsu/pull/1183) — web slice: added a Sync request to the demo app, `demos/web/scenarios/network.yaml` (mocked, captured `POST /api/sync` carrying a secret), a `fields: [password]` redact policy, `demos/web/network/assert_redaction.py`, the `make -C demos/web e2e-network` target, and the non-gating `network (playwright)` CI job. Android gap recorded in the workflow and `docs/architecture.md`. iOS collector real path deferred to a follow-up.
- [#1267](https://github.com/bajutsu-e2e/bajutsu/pull/1267) — promoted the `network (playwright)` job from signal into the required `E2E (web)` gate after it proved stable in CI (0 failures over the last 50 runs), the web twin of android-e2e.yml's already-gating `network (adb)`. Updated the docs that describe the job in step — `docs/architecture.md`, `docs/ci.md`, `demos/web/README.md`, and each one's Japanese mirror — to drop the "non-gating / signal first" wording.
- [#1701](https://github.com/bajutsu-e2e/bajutsu/pull/1701) — closed the web redaction check's over-redaction blind spot: a body replaced wholesale by the placeholder, or one whose every value was masked, satisfied all of its body rules, so the check now requires the Sync request's non-secret `account` key and value to survive. Added the tests that execute the checker itself — `assert_redaction.py`'s `main` ran in no gate test at all, and the browser lane only ever hands it correctly masked evidence, so its rules passed whether or not they still said anything.
- [#1693](https://github.com/bajutsu-e2e/bajutsu/pull/1693) — iOS slice, the last unit: a `redact: { fields: [password] }` policy on `showcase-swiftui`, `demos/showcase/network/assert_network_evidence.py`, the `make -C demos/showcase e2e-network` target running `network_mock.yaml` + `network_live.yaml` into a throwaway runs dir, and the non-gating `network (xcuitest)` CI job. The redaction check also asserts the unstubbed exchange carries `mocked` false, so an over-broad mock matcher cannot claim traffic nothing stubbed — a check the web twin, holding only mocked traffic, cannot make. `scripts/e2e_changes.py` keys the job on its Makefile-declared scenarios ([BE-0338](../BE-0338-codegen-visual-scenario-keyed/BE-0338-codegen-visual-scenario-keyed.md)), and `tests/test_showcase_network_demo.py` pins the scenarios, the policy, and the app's secret literals on the fast gate. Verified on a booted iPhone 17 Pro Simulator: both scenarios PASS, the captured `POST /post` is recorded `mocked: true` with status 201 and both secrets masked to `[REDACTED]`, and the observed `GET /horses` is recorded `mocked: false`.

## References

- [BE-0020 — Multi-backend evidence fallback](../BE-0020-multi-backend-evidence-fallback/BE-0020-multi-backend-evidence-fallback.md)
- [BE-0027 — External mock server](../BE-0027-mock-server-external/BE-0027-mock-server-external.md)
- [BE-0003 — codegen, traces, network & CI (M3)](../BE-0003-m3-codegen-traces-network-ci/BE-0003-m3-codegen-traces-network-ci.md)
- `bajutsu/evidence/network.py`, `bajutsu/web_network.py`, `demos/showcase/scenarios/network_live.yaml`, `demos/showcase/scenarios/network_mock.yaml`
