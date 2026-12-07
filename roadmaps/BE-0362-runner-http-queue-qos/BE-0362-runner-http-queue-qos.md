**English** · [日本語](BE-0362-runner-http-queue-qos-ja.md)

# BE-0362 — Give the runner's HTTP server queues an explicit quality of service

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0362](BE-0362-runner-http-queue-qos.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0362") |
| Implementing PR | [#1594](https://github.com/bajutsu-e2e/bajutsu/pull/1594), [#1688](https://github.com/bajutsu-e2e/bajutsu/pull/1688), [#2607](https://github.com/bajutsu-e2e/bajutsu/pull/2607) (unit 1), [#2810](https://github.com/bajutsu-e2e/bajutsu/pull/2810) |
| Topic | Platform support |
| Related | [BE-0287](../BE-0287-xcuitest-runner-multitouch-resilience/BE-0287-xcuitest-runner-multitouch-resilience.md), [BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn.md), [BE-0292](../BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner.md) |
<!-- /BE-METADATA -->

## Introduction

Bajutsu's iOS backend talks to a small HTTP server that runs inside the Simulator, hosted by an XCUITest process. The server dispatches its work onto two queues built with Apple's Dispatch library:

- a serial queue that runs the socket accept loop
- a concurrent queue that handles each accepted connection

Neither queue declares a quality of service (QoS). QoS is the priority class that Dispatch uses to decide how the system schedules that work against everything else running.

This item declares one. A queue built without a QoS does not run at a fixed low priority. Dispatch propagates the submitting thread's QoS through `async` onto such a queue, capped at `.userInitiated`. The omission costs a guarantee, not priority. The priority of the whole request path is inherited from whichever context happened to start the accept loop. It stays correct only as long as that submission chain does.

Declaring `.userInitiated` on both queues pins the priority of the channel that the [driver](../../docs/glossary.md#driver-backend-actuator-platform)'s readiness and health probes travel. Without the declaration, anyone who later moves where the server is started would silently re-derive the priority, possibly to a different value.

## Motivation

Today's priority is a consequence rather than a decision, and the chain that produces it is long enough to be fragile:

1. The server is started from an XCUITest test method on the main thread, which runs at a high QoS.
2. The accept loop is submitted with `async` onto the unspecified-QoS serial queue. It inherits that QoS, capped at `.userInitiated`.
3. Each connection is submitted with `async` from the accept loop onto the unspecified-QoS concurrent queue. It inherits in turn.

The effective priority is probably already `.userInitiated`, which is the value this item proposes to write down. Nothing in the code says so, so nothing preserves it. Suppose someone starts the server from a background helper, hops the submission through another queue, or adopts a Swift concurrency context with a different QoS. Every handler's priority then moves, with no diagnostic and no test failure.

The path this governs decides whether the runner is alive. The driver's readiness wait polls `GET /health` until the runner answers. Its mid-run crash recovery polls the same endpoint against a deadline. When the deadline passes, both conclude that the runner has stopped serving. A scheduling delay on that path is not merely slow. On a contended host, it is indistinguishable from a dead runner.

Bajutsu's iOS jobs run on GitHub-hosted macOS runners. Their Simulator resource pressure under Xcode 26 is a documented and still-open upstream problem, so contention is the expected condition rather than the exceptional one.

The connection path also blocks in two places, which makes its priority worth pinning rather than merely tidy:

- A connection handler waits on a counting semaphore that bounds concurrent handlers to eight ([BE-0287](../BE-0287-xcuitest-runner-multitouch-resilience/BE-0287-xcuitest-runner-multitouch-resilience.md)).
- An XCUITest operation takes a mutual-exclusion lock before hopping to the main thread. It holds the lock until the main-thread work returns ([BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn.md)).

Apple's Thread Performance Checker reports a blocking wait as a priority inversion when the holder runs below its waiter. Both waits take that shape whenever the inherited priorities of two handlers differ.

Whether such an inversion has actually fired here is not settled, and this item does not pretend otherwise. During an earlier investigation, a Thread Performance Checker report naming the accept loop was observed in a failing job's captured output. That run was not recorded and cannot now be produced. Searching the 12 most recent failing `ios-e2e` runs found no such warning. Every failure between 2026-08-09 and 2026-08-12 reported a mid-run crash-recovery timeout instead.

Deriving the inversion from the code alone does not close the gap either. The only threads that wait on the semaphore or the lock are other connection handlers. They inherit their QoS from the same accept loop, so they normally match. Re-establishing that baseline is the first step of the work below, not a premise of it.

The change is justified without that baseline on narrower grounds, which still suffice:

- An explicit QoS is the correct declaration for work a caller is blocked on.
- Apple's tooling recommends it for a queue on a latency-sensitive path.
- It converts an inherited property into a stated one at a cost of two lines, with no behavioural surface beyond scheduling.

This item claims no measured reduction in flake rate, and it would be wrong to imply one.

## Detailed design

The work has two units. Unit 1 is a measurement that unit 2 does not depend on, so either may land first.

1. **Re-establish the Thread Performance Checker baseline.** Determine whether the runner still provokes a priority-inversion report, and if so, what the report's stacks name.

   The fault-injection and visual jobs already upload the runner's captured output as a job artifact. Searching that capture settles nothing while the checker stays silent. The checker writes a report to standard error only when the runner process's environment carries `PERFC_LOG_REPORTS_TO_STDERR`. The `.xctestrun` that those two jobs run omits the variable.

   Forward the variable into the runner process, run those jobs, and search the capture. Record the finding in this item, including a negative one, which is the outcome the reasoning above expects. A report that does fire names the waiting and holding threads. That would turn the inversion from a shape the code permits into a mechanism worth describing.

   Do not close such a report as already handled by unit 2. Unit 2 addresses only one of the two shapes the report could take:

   - Declaring one level on both queues removes a *divergence*: two handlers submitted from contexts at different QoS. Inheritance permits that, and a declared value forbids it.
   - Every handler then equals every other, so the declaration cannot remove a differential between a handler and a waiter outside the handler pool.

   The accept loop's own listen-descriptor lock is that second shape. `stop()` takes it from the test method's thread, above whatever the accept loop inherits. `.userInitiated` on the accept-loop queue still sits below a `.userInteractive` caller.

   Nothing in the code makes that hold long enough to matter today, so this item does not act on it. A report that named it would call for raising the holder to the waiter's class or removing the wait. Unit 2 does neither.

2. **Declare `.userInitiated` on both queues.** Pass `qos: .userInitiated` when constructing the serial accept-loop queue and the concurrent connection queue in the runner's HTTP server. Every request the server handles exists because the driver is blocked on its reply, which is what user-initiated denotes.

   Add a comment recording that the level is declared to pin what QoS propagation supplies implicitly today. A later reader then neither reads the explicit value as decoration nor assumes it changed the priority the code runs at today.

   Use `.userInitiated` rather than `.userInteractive`, on two grounds:

   - `.userInteractive` is the main thread's own class. It is reserved for work that must complete within a frame to keep a user interface responsive. Socket reading and request parsing are not that, and labelling them so misdescribes the requirement.
   - Up to eight handlers run concurrently. Their unblocked work, reading bytes off a socket and parsing them, would then contend at equal priority with the main-thread work those same handlers later wait for. `.userInitiated` sits directly below the main thread's class and above the default, which is the relationship this path wants.

   The change is confined to two constructor calls and touches no request handling. The runner's behaviour is unchanged apart from scheduling. The Swift package builds as part of the iOS toolchain that the end-to-end jobs already run. Those jobs' first step depends on the runner answering `/health` at all, so a mistake here fails loudly and immediately rather than subtly.

## Alternatives considered

- **Leave both queues undeclared and rely on QoS propagation.** This is the status quo, and defensible on today's code, since propagation from a main-thread start already yields `.userInitiated`. Rejected because propagation makes the priority a property of the call site rather than of the server. It holds until someone moves the start, and it fails silently when they do. Two lines buy a guarantee in place of a coincidence.
- **Remove the blocking waits instead of declaring a priority for the threads that hold them.** This is the deeper fix, since an inversion cannot happen where nothing blocks. Rejected as a much larger change against deliberate design. The semaphore bounds concurrent handlers, so health polls cannot pile up during a long gesture. The lock serialises XCUITest operations before they reach the main thread, because the re-entrancy it prevents aborts the test host outright. This item does not reopen the reasons for either.
- **Declare `.userInteractive` to put the handlers at the top class.** This is tempting on a starved host, where more priority looks strictly better. Rejected on the two grounds given in unit 2. The class misdescribes socket handling as frame-deadline work. Eight handlers competing at the main thread's own priority would also contend with the main-thread work they depend on.
- **Wait for a reproducible inversion before changing anything.** This is the strictest reading of the evidence, and the reason unit 1 exists as its own unit. Rejected as the whole of the item, because the case for declaring a QoS does not rest on the inversion. An inherited priority on the liveness-deciding path is worth pinning even where it has yet to cost a run.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — forward `PERFC_LOG_REPORTS_TO_STDERR` into the runner process, search the
      fault-injection and visual jobs' runner captures for a Thread Performance Checker report, and
      record the finding here, including a negative one.
- [x] Unit 2 — pass `qos: .userInitiated` to both of the runner HTTP server's queue constructors, with
      a comment recording that the level pins what propagation supplies implicitly.

Log:

- Unit 1 is still open, but one route to it has closed. The `fault-injection` and `visual` jobs of
  the 2026-08-12 `main` run (31578885972) both passed, and a search of their complete job logs
  matched nothing: neither `Thread Performance Checker` nor `priority inversion` appears, and the
  bare words *thread* and *checker* never appear either. That answers a weaker question than the
  item's, because the runner's captured output goes to `runs/runner-logs/`, and the console sees only
  a 20-line tail of it — set by
  [`_RUNNER_LOG_TAIL_LINES`](../../bajutsu/platform_lifecycle/environments/xcuitest.py) — and only
  when a run goes wrong. On a passing job the capture lives inside the uploaded artifact and nowhere
  else, so the measurement needs that artifact, and this unit stays open for whoever can download
  one.
- 2026-08-12 — Unit 2 ([#1594](https://github.com/bajutsu-e2e/bajutsu/pull/1594)). Both queues now
  declare `.userInitiated`. Two tests pin the declaration. One reads each queue's QoS back. A
  handler keeps `.userInitiated` as long as either queue declares it. Losing one declaration alone
  escapes a behavioural check. The other test starts the server from a `.utility` context. It then
  asserts that a handler still runs at `.userInitiated`. Nothing else in the runner changes. The
  priority the code runs at is the one propagation already supplied.
- 2026-08-22 — Unit 1 searched the uploaded artifacts and found nothing, but the search measures the
  reporting path rather than the scheduling. We downloaded the artifacts the `fault-injection` and
  `visual` jobs of nine runs between 2026-08-18 and 2026-08-21 uploaded, and searched all 1,144
  files, among them the 28 XCUITest diagnostic logs the two jobs' result bundles carry — the
  fullest record either job keeps. Neither `Thread Performance Checker` nor `priority inversion`
  nor `Higher QoS thread blocked` appears in any of the 1,144 files. Querying the one intact bundle
  with `xcresulttool` adds only the `kill` the fault-injection job sends on purpose, with no
  runtime issue beside it. What that silence reflects is the checker's configuration. The
  `.xctestrun` the end-to-end jobs run, read out of the same runs' `ios-build` artifact, inserts
  the checker's library (`/usr/lib/libRPAC.dylib`) into the runner process and leaves
  `PERFC_DISABLE_PRIORITY_INVERSIONS` unset, so the checker does run and does look for inversions.
  Printing is what it does not do: the same file sets `PERFC_SUPPRESS_SYSTEM_REPORTS` to 1 and sets
  neither `PERFC_LOG_REPORTS_TO_STDERR` nor `PERFC_LOG_REPORTS_TO_OSLOG`, both of which the
  library's own strings show to be opt-in switches, so a report reaches no file either job uploads.
  That configuration also reframes the observation the Motivation records, of a checker report seen
  in a failing job's captured output during an earlier investigation: no report could have reached
  the capture under the configuration measured here, so these jobs as they run today cannot
  reproduce whatever produced that one, be it a different toolchain, a different reporting route,
  or a misremembered observation. Closing this unit needs one measurement run carrying
  `PERFC_LOG_REPORTS_TO_STDERR=1` in the runner process's environment. The per-spawn `.xctestrun`
  patch already has a place for it: the patch merges a forwarded environment into
  `TestingEnvironmentVariables`, the runner process's own environment
  ([`_patch_xctestrun_env`](../../bajutsu/platform_lifecycle/environments/xcuitest.py)). Until such
  a run exists, whether the runner provokes an inversion report stays unmeasured, and this unit
  stays open.
- 2026-11-28: Unit 1 ([#2607](https://github.com/bajutsu-e2e/bajutsu/pull/2607)) adds the
  measurement route the previous entry asked for. A host variable named
  `BAJUTSU_XCUITEST_RUNNER_PROCESS_ENV_<NAME>` now reaches the runner process as `<NAME>`. A name in
  the `BAJUTSU_` namespace is refused, so the passthrough cannot set any of Bajutsu's own variables. The `fault-injection` and `visual` jobs use it
  to set `PERFC_LOG_REPORTS_TO_STDERR=1`. A step that never fails the job then counts any Thread
  Performance Checker report in the captured runner logs into the job summary. The finding from the
  first run carrying the variable is recorded in the next entry.
- 2026-12-07: Unit 1 ([#2810](https://github.com/bajutsu-e2e/bajutsu/pull/2810)) closes with a negative finding: no Thread Performance Checker report appears.
  The first run carrying the variable is #2607's own pull request run (46028519761), whose
  `fault-injection` and `visual` jobs both passed. The diagnostic logs of its four runner sessions
  show `PERFC_LOG_REPORTS_TO_STDERR` set to 1 and `/usr/lib/libRPAC.dylib` inserted, with
  `PERFC_DISABLE_PRIORITY_INVERSIONS` unset. `PERFC_SUPPRESS_SYSTEM_REPORTS` stays at 1. The
  uploaded artifacts include the runner process's standard error, and neither
  `Thread Performance Checker` nor `priority inversion` nor `Higher QoS thread blocked` appears
  anywhere in them. A sample of seven later runs between 2026-12-03 and 2026-12-07 matches nothing
  either, across 684 files, 17 runner logs, and 20 session logs showing the variable. Two of those seven
  carried no `fault-injection` artifact, so only their `visual` capture was searched. The finding has three
  limits. Every run searched already carried unit 2, so it says nothing about the priorities before
  the declaration. No run provoked an inversion on purpose, so the silence is not checked against a
  known positive. `PERFC_SUPPRESS_SYSTEM_REPORTS` stayed at 1, which by its name filters reports
  attributed to system code, so the silence may not cover those. This item leaves that third
  limit unmeasured on purpose: unit 1 asks only for the stderr switch, and the case for declaring
  the QoS does not rest on finding an inversion. A later measurement can lift the filter by
  forwarding `PERFC_SUPPRESS_SYSTEM_REPORTS` as 0 through the same passthrough. No report names a
  waiting or holding thread, so this item takes no further action.
  The search step stays in both jobs and keeps writing its count to each job summary.

## References

- [BE-0287](../BE-0287-xcuitest-runner-multitouch-resilience/BE-0287-xcuitest-runner-multitouch-resilience.md)
  — introduced the concurrent connection queue and the handler semaphore, two of the pieces whose
  scheduling this item declares.
- [BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn.md)
  — introduced the main-thread serialisation lock (`Router.actuationLock`), the second blocking wait
  on the connection path.
- [BE-0292](../BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner.md) — bundles the
  runner that carries this server, so the change ships through the same build the end-to-end jobs use.
