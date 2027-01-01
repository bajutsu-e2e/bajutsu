**English** · [日本語](BE-0588-before-screenshot-reuse-under-interrupts-ja.md)

# BE-0588 — Reuse the previous after-image as the before-image when interrupts or an alert guard are declared

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0588](BE-0588-before-screenshot-reuse-under-interrupts.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **In progress** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0588%22) |
| Implementing PR | [#3284](https://github.com/bajutsu-e2e/bajutsu/pull/3284) (units 1, 3, 4), [#3465](https://github.com/bajutsu-e2e/bajutsu/pull/3465) (extends unit 3 to backends without `HANDLE_SYSTEM_ALERT`) |
| Topic | Driver & backend architecture |
| Related | [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md), [BE-0341](../BE-0341-pre-action-evidence-capture/BE-0341-pre-action-evidence-capture.md), [BE-0403](../BE-0403-screenshot-tree-pairing/BE-0403-screenshot-tree-pairing.md), [BE-0314](../BE-0314-scenario-interrupt-handlers/BE-0314-scenario-interrupt-handlers.md), [BE-0415](../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md), [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md), [BE-0409](../BE-0409-step-latency-ios-device-executor/BE-0409-step-latency-ios-device-executor.md), [BE-0461](../BE-0461-request-boundary-alert-resolution/BE-0461-request-boundary-alert-resolution.md), [BE-0399](../BE-0399-ios-system-alert-interruption-policy/BE-0399-ios-system-alert-interruption-policy.md) |
<!-- /BE-METADATA -->

## Introduction

A step can copy the previous step's `after.png` as its own `before.png`. That copy saves one device
screenshot ([BE-0407][be-0407], Unit 1). Today the runner switches the copy off for every scenario that declares
`interrupts`. It does the same for every run under an `alert_guard`.

This item replaces that blanket exclusion with a sound condition. The runner copies the image under two conditions.
The step's own pre-action read proves the screen stayed the same. The same read reports no interruption.

The condition adds no device call. It rides on a read that the step already makes before it acts.

## Motivation

The exclusion hits a common setup. An app-wide `interrupts` handler lives in the config.
One example dismisses the first-launch onboarding overlay. A handler in the config applies to every scenario of the
target. The showcase suite declares one, so each of its steps pays for a fresh screenshot.

A traced showcase run of 66 steps measured the cost on an iPhone 17 Pro Simulator. The run made
143 `GET /screenshot` calls at 91 ms each, 13.0 s across the run. Of 55 `before.png` files, 50 were
byte-identical to the previous `after.png`, checked by md5. Five differed.

The 50 redundant captures cost about 4.5 s plus the evidence writes. That is 4 to 6 s of a 94 s run.

A reader can later check the outcome on the same suite.

- At least 45 of the 55 `before.png` files come from a copy.
- The `GET /screenshot` count drops from 143 to about 95.
- Each `before.png` that differs from its predecessor still comes from a fresh capture.

The exclusion exists for a reason that this item keeps. An interstitial can appear asynchronously
between two steps. A stale `before.png` would predate the screen that the interrupt handler exists
to catch. A viewer would then see an image that the step never acted on. The condition below holds
one guarantee: `before.png` describes the screen the step acted on.

## Detailed design

### What a sound reuse must prove

Two facts make the copy safe. First, the app's accessibility tree equals the tree the previous
step read after it finished. Second, nothing outside the tree changed the screen since then. A
native system alert is the main example.

The tree already identifies the screen when evidence pairs a screenshot with a tree
([BE-0403][be-0403]). Tree equality gives the fidelity that the report already promises.

### Where the proof comes from

The proof reuses a read that the step makes anyway. It adds no read.

- **A scenario declaring `interrupts`** issues one `query()` before each bare action.
  The interrupt guard clears an interstitial with it. That read is the proof.
- **A selector step** reads the tree to resolve its target. The first resolve read is the proof.
- **A step that reads nothing before it acts**, such as `tapPoint` or `sleep`, has no proof. It
  keeps taking a fresh screenshot.

The runner today captures `before.png` first and reads second. The change reads first, compares,
and then captures. The capture still precedes any actuation.
A read that fails still captures a fresh `before.png` before the step fails.
The read can fail with `AppNotInFront`, a transport error, or an unresolved selector.
Every leaf step keeps the pre-step baseline that the report contract promises.
The image now follows the tree it pairs with, which also tightens the pairing.

### Tree equality

The runner compares the pre-action read with the previous step's post-step read (`prev_after`).
The comparison covers the fields that selector resolution consumes. A difference in any field, or
a missing previous tree, means a fresh capture. A ticking label, an animated value, or a spinner
declines the reuse on its own.

Equality misses a change in pixels alone, such as a video frame or a canvas.
This item accepts that limit. The evidence pipeline already treats the tree as the screen identity.
A suite that needs pixel exactness turns the reuse off with the switch below.

### System alerts and the alert guard

A native alert in SpringBoard does not appear in the app's tree, so tree equality cannot cover it.
The iOS runner answers such an alert inside a resolving `/elements` read ([BE-0461][be-0461]). Nothing polls
between two steps. The next read covers the gap.
That read rate-limits its SpringBoard probe, so it may skip the probe.

The reuse needs that read to report what the interruption policy did since the last
drain. A `/tap` reply already carries such a report ([BE-0407][be-0407], Unit 6). The rule has four cases.

- An empty report, an equal tree, and a read that probed SpringBoard permit the reuse.
  The resolving read reports whether it probed (`springboardChecked`).
  A read that skipped the probe leaves the step to capture fresh.
  Forcing a probe would spend the device time that the reuse saves.
  The step cadence bounds the reuse rate.
  A pre-action read within `pollInterval` (1 s by default) of the previous probing read captures fresh.
  Unit 5 measures the rate that a suite's own cadence yields.
  The counts above are a target, not a promise.
- A non-empty report means the runner answered an alert in the gap. The step captures fresh. The
  post-step drain still records the alert in the report, as today.
- A backend whose read cannot carry the report keeps today's behavior under an `alert_guard`.
- A run with no `alert_guard` in force, such as `--no-system-alert-handling`, answers no native alert.
  No read reports the gap, and an alert that arrived in it stays up unseen by the tree.
  A step with a screen `interrupts` entry in force captures fresh, as today.
  The screen entries of the scenario's own `interrupts` and of the target's `hooks.interrupts` count.
  A `systemAlert` entry does not, because it feeds the guard this run turned off.
  A `tipKit` entry does not either, for its own reason.
  The TipKit dismiss rides no guard, so it stays in force here.
  A tip appears in the app's own tree, as a screen entry's condition does.
  Tree equality declines the reuse on either one with no report.
  A screen entry still counts because this item keeps the shipped scope there.
  The reason is not that the tree misses it.
  A scenario with no screen entry in force keeps the reuse it gets today, untouched by this item.

A `handleSystemAlert` step and a recovery step keep their exclusion. Both exist to face a surprise
screen. Neither is the common case in the suites that pay the cost.

### Report and viewer

The viewer names the source of `before.png`, either `fresh` or `reused`.
A copied image differs from a fresh one when pixels alone changed, the limit above.
The step record and the driver trace ([BE-0415][be-0415]) carry the same field per step.
A declined candidate also records its reason.
The benchmark ([BE-0538][be-0538]) can then count the reuse rate directly.

### Config switch

Reuse is the default, because the condition is sound. A suite that needs pixel-exact before-images
sets `evidence.reuseBeforeScreenshot: never`. The behavior stays in config, so the runner stays
app-agnostic. Unit 4 settles the final key name. No AI call joins the run. Each input to the
decision is a tree comparison or an interruption report.

### Glossary

The config key is the one new term. Its glossary entry belongs to the implementing PR, on the
evidence reference page.

### Units

1. Read-then-capture ordering and the tree-equality predicate, with the reuse still declined.
   The decline covers this item's conditional reuse alone.
   Take a run with no `alert_guard`, and a scenario with no screen `interrupts` entry in force.
   Neither the scenario nor the target's `hooks.interrupts` declares a screen entry.
   That scenario keeps the copy it gets today.
   Every other scenario keeps today's fresh capture until Unit 2's report lands.
2. An interruption report folded into the resolving `/elements` reply.
   Other backends decline through a capability flag.
3. The reuse itself, gated on Unit 2, for both proof sources.
   One is a selector step's resolve read.
   The other is the `query()` before a bare action in a scenario declaring `interrupts`.
   Both apply under an `alert_guard`, where the report exists.
   A run with no `alert_guard` in force keeps today's behavior, with no change from this item.
4. The `evidence.reuseBeforeScreenshot` switch, the per-step source field, and the docs page.
5. A showcase measurement through the benchmark ([BE-0538][be-0538]), recorded in the Progress log.

## Alternatives considered

- **Rely on the post-step drain and the poll window.** The drain reports what the policy did.
  The guard answers alerts inside reads.
  Its 1.0 s interval rate-limits the SpringBoard probe inside every resolving read.
  A gap between two steps has no poll. An empty drain after the previous step says nothing
  about the gap. This item takes the report at the next read instead.
- **Check the interrupt conditions on `prev_after`.**
  That tree shows the moment before the gap. It misses what arrived later.
  The guard keeps evaluating conditions on the fresh read.
- **A runner-side change token.**
  It needs a new runner route.
  A fold into an existing reply avoids a round trip.
  Tree equality over an existing read gives the same proof with no new route.
- **An extra `/elements` read to prove equality.**
  A resolving read averages 185 ms in the traced run.
  A screenshot averages 91 ms.
  A dedicated read would cost more than it saves.
- **Reuse unconditionally.** This restores the stale-image risk that the exclusion prevents.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — read-then-capture ordering and tree-equality predicate
- [x] ~~Unit 2 — interruption report folded into the resolving read~~
  - No code: [BE-0461](../BE-0461-request-boundary-alert-resolution/BE-0461-request-boundary-alert-resolution.md)
    already folds the records and `springboardChecked` into every resolving reply.
- [x] Unit 3 — the reuse itself, for both proof sources, under an `alert_guard`
  - A selector step offers a proof only when its first read is a resolving one (`wait` with `for` or
    `gone`, and `scroll`). A handle-based action such as `tap` resolves inside a plain read
    ([BE-0461](../BE-0461-request-boundary-alert-resolution/BE-0461-request-boundary-alert-resolution.md)),
    so without an `interrupts` entry it keeps a fresh shot.
- [x] Unit 4 — config switch, per-step source field, docs
- [ ] Unit 5 — showcase measurement

Log:

- 2026-12-15 — Proposed. Issues #3091 to #3096 come from the same investigation and cover other costs.
- 2026-12-21 — [#3284](https://github.com/bajutsu-e2e/bajutsu/pull/3284): Units 1, 3, and 4 shipped, and Unit 2 closed without code. Unit 5 needs a Mac with a
  Simulator and stays open.
- 2027-01-01 — [#3465](https://github.com/bajutsu-e2e/bajutsu/pull/3465): Extended the reuse to a backend that cannot answer a native system alert
  (Playwright, adb, the live XCUITest grid), when no screen `interrupts` entry is in force. Unit 5 still needs a Mac with a Simulator and stays open.

## References

- [BE-0407][be-0407], Unit 1 and the stage notes: the reuse and its exclusion.
- [BE-0341][be-0341]: pre-action evidence capture.
- [BE-0403][be-0403]: screenshot and tree pairing.
- [BE-0314][be-0314]: `interrupts`.
- [BE-0461][be-0461]: alert resolution inside a read.
- [BE-0415][be-0415] and [BE-0538][be-0538]: the trace and the benchmark.

[be-0314]: ../BE-0314-scenario-interrupt-handlers/BE-0314-scenario-interrupt-handlers.md
[be-0341]: ../BE-0341-pre-action-evidence-capture/BE-0341-pre-action-evidence-capture.md
[be-0403]: ../BE-0403-screenshot-tree-pairing/BE-0403-screenshot-tree-pairing.md
[be-0407]: ../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md
[be-0415]: ../BE-0415-driver-call-trace-per-scenario/BE-0415-driver-call-trace-per-scenario.md
[be-0461]: ../BE-0461-request-boundary-alert-resolution/BE-0461-request-boundary-alert-resolution.md
[be-0538]: ../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md
