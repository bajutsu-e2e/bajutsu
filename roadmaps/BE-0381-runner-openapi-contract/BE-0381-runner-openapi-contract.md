**English** · [日本語](BE-0381-runner-openapi-contract-ja.md)

# BE-0381 — Generate the XCUITest runner's HTTP server from an OpenAPI contract instead of hand-rolling it

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0381](BE-0381-runner-openapi-contract.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0381") |
| Implementing PR | [#1606](https://github.com/bajutsu-e2e/bajutsu/pull/1606) (Units 1–3), [#1686](https://github.com/bajutsu-e2e/bajutsu/pull/1686) (Unit 4), [#2812](https://github.com/bajutsu-e2e/bajutsu/pull/2812) (completion without Unit 5) |
| Topic | Platform support |
| Related | [BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend.md), [BE-0287](../BE-0287-xcuitest-runner-multitouch-resilience/BE-0287-xcuitest-runner-multitouch-resilience.md), [BE-0289](../BE-0289-xcuitest-stale-handle-reresolve/BE-0289-xcuitest-stale-handle-reresolve.md), [BE-0292](../BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner.md), [BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn.md), [BE-0362](../BE-0362-runner-http-queue-qos/BE-0362-runner-http-queue-qos.md) |
<!-- /BE-METADATA -->

## Introduction

> **Implemented without the Hummingbird cutover.** Units 1–4 shipped. On 2026-12-07 the maintainer
> reversed the choice of Unit 2 and dropped Unit 5. The runner keeps `HTTPServer` as its listener and
> serves the generated handlers through `LegacyBackedTransport`. The text below records the plan as it
> stood, including the earlier adoption of Hummingbird. Unit 5 gives the decision.

BajutsuKit has an XCUITest runner (`BajutsuKit/Sources/BajutsuRunner`). It answers the Python driver
through a small HTTP server. Every query and actuation goes through it. The runner hand-rolls that
server from raw Berkeley Software Distribution (BSD) sockets. The hand-rolled layer has four parts:

- a byte-by-byte request parser
- its own JSON encoding
- a routing switch over sixteen paths
- its own connection-lifecycle management

This item replaces the hand-rolled layer with one generated from a checked-in OpenAPI contract.

- An `openapi.yaml` document becomes the single source of truth for the HTTP surface of the runner.
- Swift OpenAPI Generator produces the Swift types and the server protocol from that document.
- A proof of concept (PoC) decides which HTTP framework fills the transport role beneath the protocol.

The adoption of the OpenAPI contract and its generated types is a settled choice. The framework that
carries the contract is open. The PoC of this item measures that choice instead of assuming it. Two
candidates compete:

- Hummingbird, brought over from server-side Swift, has an official OpenAPI adapter.
- FlyingFox is a zero-dependency socket library built for Apple platforms. It has no such adapter
  today.

The PoC confirmed that framing in part, and the record below says so. On size alone, the measurement
favored FlyingFox and would have ruled Hummingbird out. A platform floor ruled Hummingbird out in the
PoC, not a physical limit. The maintainer chose to raise the floor to iOS 18 and
also to adopt Hummingbird. The reason was its upstream-maintained adapter.

The measurement also showed that the OpenAPI layer costs more than the share of either
transport. That finding reopens the "fixed" half of the framing above. *Measured result* under Unit
2 gives the figures and the decision taken against them.

The runner binds to `127.0.0.1` alone. Its one peer is the Python driver on the same machine
(`bajutsu/drivers/xcuitest.py`). The runner never faces another device over a Local Area Network
(LAN). This item adapts a circulated migration proposal for the embedded HTTP server of an iOS app.
That proposal spends whole sections on LAN exposure, Bonjour discovery, and
bearer tokens. Those sections describe a different exposure surface than the one this runner has.
For that reason, this item scopes them out instead of
adopting them.

## Motivation

A real server framework would supply every low-level HTTP responsibility. Today the runner maintains
each of them by hand.

- `HTTPServer.swift` reads a request one byte at a time into a header buffer. A hardcoded 8,192-byte
  cap limits the buffer.
- `HTTPServer.swift` frames the response body with a manually written `Content-Length` header.
- `HTTPServer.swift` writes its own status text for four hardcoded status codes.
- `Router.swift` dispatches on a `switch` over the method and path of the request.
- `Router.swift` builds every JSON reply by hand, as a `[String: Any]` dictionary passed to
  `JSONSerialization`.

None of this work is Bajutsu's own value. The work follows a protocol and handles errors, with no
product-specific meaning. It still needs continuous upkeep as the surface it serves grows.

The history of this repository shows that the upkeep is real, not hypothetical.

- [BE-0287](../BE-0287-xcuitest-runner-multitouch-resilience/BE-0287-xcuitest-runner-multitouch-resilience.md)
  raised the listen backlog from 1 to 16 and added an eight-handler semaphore. A burst of driver and
  health-poll connections had exhausted the original backlog outright.
- [BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn.md)
  added a main-thread serialization lock (`actuationLock`). XCUITest is not re-entrant. Two
  concurrent XCUITest operations on the main thread re-enter it and abort the test process.
- [BE-0362](../BE-0362-runner-http-queue-qos/BE-0362-runner-http-queue-qos.md) is a still-open
  proposal. It would declare an explicit quality of service (QoS) on the dispatch queues of the
  server. Neither queue declares one today. The correct priority is a coincidence of which thread
  happens to start the accept loop.

An HTTP framework settles the first and third concerns by construction. Those concerns are
connection backpressure and scheduling priority. The second concern is different. The serialization
of XCUITest operations is an invariant specific to this runner. It survives any transport, and Unit 3
below carries it over.

[BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn.md) instead shows that the hand-rolled transport has implicit concurrency semantics. The
crashing interaction existed because nothing documented the guarantees of the connection layer. A
framework at least runs the same invariant on a defined, documented concurrency model.

The same hand-maintenance shows up as a second, distinct cost. No compiler checks the contract
between the Swift server and the Python driver.

- `Router.swift` writes reply bodies as literal string values: `"ok"`, `"stale"`, `"not-found"`,
  `"not-hittable"`, and `"value-not-found"`.
- `bajutsu/drivers/xcuitest.py` matches the same five literals against its own constants. The
  constants are:

  - `_OK`, `_STALE`, and `_NOT_FOUND`
  - `_NOT_HITTABLE` and `_VALUE_NOT_FOUND`

  The Python side declares them independently.

A change to the literal on either side compiles cleanly. It can stop matching the other side with no
warning. Nothing shared enforces agreement. A contract with no source of truth invites this
Application Programming Interface (API) drift.

[BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend.md) introduced this channel. It chose
not to pay for a framework, and the choice was a conscious one. In its words, it built "the minimal
runner-side server". It built that server in `BajutsuKit` "rather than adopting a large external
dependency". The stated aim was "keeping the channel under the project's control". That choice was
right for the surface it served then. The surface was a handful of endpoints, newly introduced to
unblock XCUITest as a second actuator.

The choice is worth revisiting now, for two reasons:

- The surface has tripled to sixteen endpoints. They span these areas:
  - handle-based element addressing
    ([BE-0289](../BE-0289-xcuitest-stale-handle-reresolve/BE-0289-xcuitest-stale-handle-reresolve.md))
  - multi-touch gestures, SpringBoard system-alert routing, and screenshots
- Three further items have each patched a transport concern that the original design left
  implicit.

"Keeping the channel under the project's control" does not require hand-rolling sockets. This item
keeps the app-specific `APIHandler` layer entirely inside `BajutsuKit`. This project controls that
layer. This item delegates the socket, parsing, and framing layer beneath to an outside library.
[BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend.md) drew the same separation. It kept
the driver-facing contract in-house. It did not hand-roll the actuation engine beneath it (XCUITest).

## Detailed design

The design keeps the entire public interface of `RunnerServer` unchanged.

- `BajutsuKit/Runner/Sources/RunnerUITest.swift` consumes the interface through
  `startFromEnvironment()` / `stop()` and the forwarded-launch statics.
- The Python environment couples to the runner through environment variables alone. One example is
  `BAJUTSU_RUNNER_PORT`. The file is `bajutsu/platform_lifecycle/environments/xcuitest.py`.

Every change below is internal to `BajutsuKit/Sources/BajutsuRunner`. The work splits into five units.
Units 1 and 2 must land in order. The PoC in Unit 2 measures candidates built against the contract
that Unit 1 defines. Units 3 through 5 are the endpoint-migration work that follows once Unit 2
picks a transport.

### Unit 1 — Author the OpenAPI contract, independent of transport

Write `openapi.yaml`. It describes the sixteen existing paths and methods of the runner. It serves as
the single source of truth for the HTTP surface of the runner. The sixteen break down as follows:

- reads: `GET /health`, `GET /elements`, `GET /screen`, and `GET /screenshot`
- actuation:
  - `POST /tap`, `POST /isHittable`, and `POST /gesture`
  - `POST /swipe`, `POST /scroll`, and `POST /setPickerValue`
- text editing: `POST /type`, `POST /deleteText`, `POST /selectAll`, and `POST /copy`
- system alerts: `POST /systemAlert/query` and `POST /systemAlert/tap`

`POST /setPickerValue` and its `value-not-found` status
([BE-0356](../BE-0356-xcuitest-picker-wheel-adjust/BE-0356-xcuitest-picker-wheel-adjust.md)) reached
`main` during work on this item. This item absorbed them. The merge was textually clean and
still broke the build. That is the useful part of the story. `main` added a `TapResult` case, and this
branch added the first exhaustive `switch` over that enum. The compiler alone saw the conflict.

The schema must preserve the exact wire values that the Python driver already matches:

- the five status strings from Motivation
- the element shape that `/elements` and `/systemAlert/query` already share, with these fields:
  `identifier`, `label`, `value`, `traits`, `frame`, `handle`

Today's behavior is the source of the contract, not a redesign. That choice makes the migration of
Unit 4 a behavior-preserving port, not a rewrite.

Add the build plugin of Swift OpenAPI Generator to a `BajutsuRunner`-adjacent target. `Types.swift`
and a server protocol then regenerate from `openapi.yaml` at every build. The repository does not
check them in. As a result, they cannot drift from their source contract.

Swift OpenAPI Generator and Swift OpenAPI Runtime both declare `swift-tools-version:6.1`. That is
above the current `5.9` of `BajutsuKit/Package.swift`. Whichever Unit 2 transport wins, the
declaration raises the `BajutsuKit` toolchain floor to Swift 6.1. The floor comes from the OpenAPI
tooling itself, not from Hummingbird or FlyingFox. It does not by itself raise the tools version
that the package declares. A `5.9` manifest may depend on packages that declare `6.1`.

This unit must decide two questions and record the answers here:

- whether the manifest of `BajutsuKit` also moves to `6.1`
- if it does, the language mode of `BajutsuRunner`:
  - the Swift 6 mode with its strict concurrency checking
  - the Swift 5 mode for now

This item makes both decisions on purpose. It does not let them fall out of whichever transport
candidate happens to require one.

**Decided, and measured**. `BajutsuKit/Package.swift` **stays at `swift-tools-version:5.9`**. Its
setting is `platforms: [.iOS(.v15), .macOS(.v11)]`. `BajutsuRunner` stays in the Swift 5 language
mode. A `5.9` manifest resolves, runs the plugin, and builds against the `6.1`-tools OpenAPI
packages. A real build verified that, not inference. The OpenAPI tooling forces neither the manifest
bump nor a floor change. The Hummingbird dependency would force both. It would have arrived with Unit 5, not
here (see *Measured result* below). Hence the floor question travels with it.

That ordering is not tidiness. An intermediate revision raised the floor to iOS 18 and declared
Hummingbird in this unit. The iOS end-to-end gate turned the revision down. The showcase apps
declare `iOS: "17.0"`. They cannot link an iOS 18 `BajutsuKit`, and the build reported this error:

> `compiling for iOS 17.0, but module 'BajutsuKit' has a minimum deployment target of iOS 18.0`

A dependency's floor is worth paying when something uses the dependency. iOS 17 is that floor, the
actual lowest version of the adapter and not a release beyond it.

**The plugin is attached to the shipped `BajutsuRunner` library**. That satisfies the sketch above
("a `BajutsuRunner`-adjacent target"). The generated code is `internal` to the module that uses it.
A separate library target would buy a `public` boundary that no second consumer needs. The
`APIHandler` of Unit 3 lives in the same module and implements the generated `APIProtocol`. That
makes this the placement the production code needs.

The plugin landed briefly on the test target instead, while Units 3 to 5 awaited a decision. With no
production consumer, the runner bundle then paid nothing for a runtime of the tests.

That placement carries one integration cost. `xcodebuild` stops the runner build outright. The
message is `Validate plug-in "OpenAPIGenerator" in package "swift-openapi-generator"`. Xcode gates
an unapproved package plugin behind a trust prompt. It cannot show that prompt non-interactively.
For that reason, two build targets pass `-skipPackagePluginValidation`. They are `runner-build` and
`runner-build-device` in [`demos/showcase/Makefile`](../../demos/showcase/Makefile).

One reason makes the suppressed supply-chain prompt defensible: the plugin version cannot move.

- Both OpenAPI packages use an `exact:` pin rather than `from:`.
- The repository commits `Package.resolved` alongside.
- The `exact:` pin governs the `xcodebuild` path in particular. A script regenerates the
  `.xcodeproj` of the runner, and Git ignores it. Thus the project file carries no resolution of its
  own.

This unit hit one further issue that Unit 3 will re-enter, and the issue is worth recording.
**`swift build` alone would not have caught the plugin-validation error**. The Swift gate
([`swift.yml`](../../.github/workflows/swift.yml)) runs `swift build` and `swift test`. Both honor a
plugin with no trust gate at all. The `xcodebuild` path alone breaks, and the required iOS
end-to-end gate depends on that path. A change that moves the plugin back onto the shipped library
passes the Swift gate. It still breaks the runner build.

### Unit 2 — Run the transport PoC and decide Hummingbird vs. FlyingFox by measurement

Two candidates carry the contract from Unit 1. This item assumes no winner before the PoC runs.

- **Candidate H — Hummingbird 2.x with the official `swift-openapi-hummingbird` adapter.**
  - This is the simplest integration. An upstream-maintained `ServerTransport` conformance needs no
    code from this project.
  - This candidate is also the heaviest. The `Package.swift` of Hummingbird declares fifteen
    external dependencies:
    - SwiftNIO, NIOSSL, and NIOHTTP2
    - NIOTransportServices and AsyncHTTPClient
    - ten more
  - Most serve concerns that this runner does not have:
    - Transport Layer Security (TLS) and HTTP/2
    - distributed tracing and an outbound HTTP client
  - The risk section of the source proposal warns of this graph for a SwiftNIO-based stack. Here the
    graph is countable, not hypothetical.
- **Candidate F — FlyingFox with a Bajutsu-authored `ServerTransport` conformance**. FlyingFox is
  architecturally the closer relative of today's `HTTPServer.swift`. It uses raw BSD sockets, but
  wraps them in the `async`/`await` of Swift Concurrency. Today's server runs a blocking `recv()`
  loop on a `DispatchQueue`. It declares zero external dependencies. It carries no official OpenAPI
  transport adapter, so the cost of this candidate is authoring one.
  - `OpenAPIRuntime.ServerTransport` requires one method: `register(_:method:path:)`.
  - The adapter is a bounded piece of glue. It maps a FlyingFox `HTTPRoute` registration
    onto that one call. It translates between the request and response types of FlyingFox and the
    `HTTPRequest`, `HTTPResponse`, and `HTTPBody` of the runtime.
  - The candidate swaps an upstream-maintained adapter for a small, self-owned one of known size. In exchange, the dependency graph has one package instead of fifteen.

Build the same minimal server under both candidates. It serves the generated `GET /health` operation
alone, inside the real runner process. Measure the axes that the performance-verification section of
the source proposal names:

- `.ipa` (iOS App Store Package) and binary size delta
- clean and incremental build time delta
- idle and active memory

Add one axis that the source proposal does not carry. The goal of this item is reliability, not
modernization for its own sake. That axis is the health-poll latency under CI-host contention.
[BE-0362](../BE-0362-runner-http-queue-qos/BE-0362-runner-http-queue-qos.md) is already chasing it.

Run every measurement on real Simulator-hosted end-to-end (E2E) jobs, not a synthetic benchmark. The
source proposal writes its Go criteria against a contended GitHub-hosted macOS CI runner. An idle
developer machine is not the reference.

Apply the Go/No-Go criteria of the source proposal to each candidate independently. Do not apply
them to "adopt an OpenAPI-generated Hummingbird server" as a single bet. A No-Go candidate drops
out, and the contract work of Unit 1 stays valid. If both candidates are No-Go, this item stops with
the OpenAPI contract of Unit 1 in hand. The transport question then reopens. It does not default to
whichever framework a circulated proposal happened to name first.

#### Measured result: Candidate H is adopted against the measurement, and the OpenAPI layer costs more than either transport

The team built both PoCs inside the real runner. `nm` confirmed that each binary linked its transport
(Hummingbird 10,415 symbols; FlyingFox 8,056). No figure below is an unlinked dead-code
artifact.

The product measured is `BajutsuRunnerUITests.xctest`. It comes from the command that `runner-build`
uses, shown here:

> `xcodebuild build-for-testing -destination 'generic/platform=iOS Simulator'`

[BE-0292](../BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner.md) bundles this artifact
into the wheel. The bundling actually ships the Debug configuration.

| Variant | Clean build | `.xctest` bundle | Platform floor |
|---|---:|---:|---|
| Baseline (`main`, hand-rolled server) | 12.15s | **840 KB** | iOS 15 / macOS 11 |
| Unit 1 only (generated types, no transport) | 46.86s | 10,612 KB | iOS 15 / macOS 11 |
| Unit 1 only, Release configuration | 63.67s | 4,892 KB | iOS 15 / macOS 11 |
| Candidate H — Hummingbird 2.26 + official adapter | 85.44s | **62,272 KB** | **iOS 17 / macOS 14** |
| Candidate F — FlyingFox 0.27.1 + a 70-line transport | 40.61s | **15,648 KB** | iOS 15 / macOS 11 |

**Candidate H is No-Go, on a criterion that the proposal above did not list**. `OpenAPIHummingbird`
declares a floor of **iOS 17** (and macOS 14), against iOS 15 for the runner. Its adoption raises
the floor of the runner that Bajutsu ships. Bajutsu exists to drive whatever Simulator a user
targets. The loss of iOS 15 and 16 is a capability loss, not a housekeeping detail. A platform floor
propagates to every consumer, so no `LocalHTTPServer`-style isolation contains it. The 60.8 MB
bundle, 74 times the baseline, independently misses the size criterion.

**Decided: Candidate H, adopted against the measurement**. The maintainer accepted a higher platform
floor, which clears the criterion that H missed. The maintainer chose H for its upstream-maintained
adapter.

A second measurement of both candidates at the raised floor changed nothing else. H stayed at 62,272
KB and F at 15,648 KB. The bulk of H is the static linkage of SwiftNIO, which the deployment target
does not govern. The choice gains an upstream-maintained adapter in place of a self-maintained one.
It trades away two assets for that gain:

- about 46 MB of runner bundle
- the Simulator versions below the new floor

That call belongs to the maintainer. This item records it as made, alongside the measurement that
argued the other way.

**The dependency itself belonged to Unit 5, not here**. `swift-openapi-hummingbird` has an iOS 17 floor
of its own. Nothing imports Hummingbird until the *listener* moves onto it, and Unit 4 does not move
the listener. Unit 4 serves the generated handlers over the socket layer that already exists. An
earlier declaration would link SwiftNIO into the wheel-bundled runner for uncalled code. It would
also raise the floor of the package for the same nothing.

The plan had Unit 5 add the dependency and raise the floor to iOS 17 along with it. That is the actual lowest
version of the adapter, not a release beyond it. Unit 5 would have paid the 62,272 KB at the point where the
runner serves through the adapter. Two consequences follow there, and the version number hides both:

- iOS 18 would not be expressible below `swift-tools-version:6.0`.
- Tools 6.0 defaults every target to the Swift 6 language mode. The strict concurrency checking of
  that mode refuses the main-thread hop of the runner. The error is
  `sending 'result' risks causing data races`. That step needs `swiftLanguageMode(.v5)`. The setting
  keeps the concurrency migration a conscious step, not a platform-bump side effect.

**Candidate F stays the smaller transport**. F is a quarter of the size of H and needs no
platform-floor change. Its `ServerTransport` conformance came to about 70 lines. That confirms the
proposal's estimate: the missing adapter amounts to a bounded piece of glue. Two costs of F stay
visible in the comparison:

- FlyingFox is pre-1.0 (0.27.1), so its API carries no stability guarantee.
- F still multiplies the runner bundle 18-fold.

**The finding that outranks the comparison is the cost of Unit 1 alone**. It costs 10,612 KB against
an 840 KB baseline. The OpenAPI runtime and the generated types cause a 12.6-fold increase before
any transport enters. The proposal above treated the OpenAPI layer as the settled decision. It
treated the transport as the part worth measuring. The measurement inverts that. Of the 15,648 KB of
Candidate F, about two thirds arrives with the contract, not with FlyingFox.

[BE-0292](../BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner.md) ships this artifact
inside the Python wheel. Every install pays the increase, even one that never runs on a device. A
Release build of the bundled runner cuts it to about half (4,892 KB). That is worth pursuing on its
own merits, but it does not change the order of the increase.

A contract that removes the Swift/Python drift risk costs about ten megabytes of wheel. The value of
that trade is a judgment about the product. The PoC does not settle it as a fact. The maintainer
took that call together with the transport call. The adoption of Hummingbird accepts both the
OpenAPI layer cost and the transport cost on top. As a result, Units 3 onward proceed instead of
waiting. The figures stay recorded here because the maintainer decided against them with full
knowledge.

### Unit 3 — Implement `APIHandler` against the winning candidate

Write the generated server protocol against the transport of the winning candidate. Translate the
generated `Input`/`Output` types of each operation to and from the existing logic. That logic sits in
`Router.swift` and rests on `ElementProviding`.

Preserve two invariants. Comments in `Router.swift` and `HTTPServer.swift` document them as
load-bearing, not incidental:

- **Serialization through `actuationLock`**. A second XCUITest operation must not enqueue onto the
  main thread prematurely. The first may still be pumping the run loop. Without the lock, the
  non-reentrancy of XCUITest aborts the test process, per
  [BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn.md).
- **A bounded concurrent-handler count**. During a long gesture, a burst of driver and health-poll
  connections must not pile up. The source is
  [BE-0287](../BE-0287-xcuitest-runner-multitouch-resilience/BE-0287-xcuitest-runner-multitouch-resilience.md).

Whichever candidate Unit 2 picks exposes its own concurrency construct for this. The construct can
be an `actor`, a lock, or a bounded task group. It replaces `NSLock` and `DispatchSemaphore`. The
invariant itself carries over unchanged. One XCUITest operation is in flight at a time. The server
handles at most eight requests concurrently. This item does not revisit the reasoning behind either
bound. It revisits the mechanism that enforces the bound, and nothing else.

The two invariants land in different places, which a reader can miss. Serialization belongs to the
handler, and Unit 3 preserves it. The handler bound belongs to whatever accepts connections, so it
stays with the transport. `APIHandler` never sees a connection. `HTTPServer` still applies its own
semaphore for as long as that server runs. Unit 4 is where the new router must restate the bound. A
router configured with no bound would drop it with no error.

### Unit 4 — Migrate the sixteen endpoints behind a comparison harness

Port the endpoints from the `Router.swift` switch to the generated server protocol. Use four
groups, not one step. Both stacks share one port throughout.

- A transitional `ServerTransport` conformance sits on top of the legacy `HTTPServer`. It registers
  the generated handler of each migrated operation into the existing dispatch.
- The behavior of an endpoint migrates server-side, and the Python driver never changes.
- `BajutsuRunnerTests` already has `IntegrationTests` and `RouterTests`. Extend them to run the
  generated handler of each ported endpoint. Use the same requests that those suites already
  exercise for the legacy path.
- Confirm an identical response shape, including the exact status-string vocabulary from Motivation.
  Do this before the generated handler replaces the legacy case in the dispatch.

The groups go in this order:

1. `/health` comes first, since Unit 2 already builds it.
2. The handle-addressed endpoints come next, as one group:
   - `/elements`, `/tap`, `/isHittable`, and `/gesture`
   - These endpoints share the `SnapshotStore` handle contract that
     [BE-0289](../BE-0289-xcuitest-stale-handle-reresolve/BE-0289-xcuitest-stale-handle-reresolve.md)
     depends on.
3. `/systemAlert/query` and `/systemAlert/tap` form their own group. They read a separate
   `alertStore`, not the app-tree `store`
   ([BE-0316](../BE-0316-ios-permission-alert-step/BE-0316-ios-permission-alert-step.md)).
4. The remaining single-purpose endpoints come last:
   - `/screen`, `/swipe`, and `/scroll`
     ([BE-0326](../BE-0326-scroll-to-element/BE-0326-scroll-to-element.md))
   - `/type`, `/deleteText`, and `/selectAll`
   - `/copy` and `/screenshot`

#### Delivered: the staging moved from the dispatch into the tests

`LegacyBackedTransport` is the transitional `ServerTransport` that the plan above describes.
`HTTPServer` still accepts, parses, and frames. Every route it dispatches is now a generated handler.

The four groups did not survive contact with the generated API. Registration is a single call:
`registerHandlers(on:)` covers all sixteen operations at once. A server for a subset would have
needed an allowlist of paths. Its one purpose was its own later deletion. It would not have given
anything downstream a rollback point. All sixteen migrate together.

The groups are still paid for, in the comparison instead of the dispatch.

- `APIHandlerParityTests` (Unit 3) compares the two implementations in isolation.
- `TransportParityTests` compares them over a live socket, endpoint by endpoint. Both see the same
  provider state. It compares the status code, the content type, and every field of the reply. The
  comparison spans the whole five-status vocabulary.

**The eight-handler bound of [BE-0287](../BE-0287-xcuitest-runner-multitouch-resilience/BE-0287-xcuitest-runner-multitouch-resilience.md) survives by construction**. This answers the warning that Unit
3 left here. No new router accepts connections. So the `DispatchSemaphore(value: 8)` of `HTTPServer`
still bounds what it always bounded. The generated handlers are `async`. The transport blocks its
connection thread until the task finishes. That costs the bound nothing. The synchronous `Router`
already held a slot for the whole life of a request. A live-server test now pins one behavior:
`/health` stays answerable during a main-thread operation. The pin no longer rests on separate
reasoning in `APIHandler` and the transport.

**The serialization of [BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn.md) is pinned by occupancy, not by the overlap count of a provider**.
Unit 4 takes `Router` out of production. `APIHandler.operations` is then the sole holder of the
invariant. The regression worth catching is an operation that stops routing through that queue. A
queue that someone declares concurrent is a different case.

`APIHandlerConcurrencyTests` takes three steps:

1. It holds one operation on the main thread.
2. It dispatches a probe onto the queue.
3. It requires the probe *not* to run until the operation returns.

That condition holds while the operation occupies the queue, and no longer.

The test goes red against both regressions, as measured. A read that calls the provider inline leaves
the case of that read red and the other families green. A concurrent queue turns all three red.

The provider-side probe that `RouterConcurrencyTests` uses cannot substitute for this test. A
measurement on this stack shows the gap. That probe reports no overlap while a concurrent queue
genuinely runs two operations at once. The reason is that libdispatch does not run a second
main-queue block while the first is executing. Whatever serialized the two, the second
`DispatchQueue.main.sync` waits for the first main block.

That explains two facts:

- The abort behind the [BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn.md) report surfaced under the XCUITest run loop and nowhere else.
- The counterpart assertion in `RouterConcurrencyTests` passed even without
  `Router.actuationLock`.

These assertions cannot detect a listener swap.
After one, re-point them at whatever serializes there.
Do not delete them with the `Router` comparisons.

**The declaration of [BE-0362](../BE-0362-runner-http-queue-qos/BE-0362-runner-http-queue-qos.md) reaches the one hop that this transport adds**. The task that carries
each reply declares `.userInitiated` instead of inheriting it. The work inside that task never passes
through `operations` and its `qos:`. That work is the generated decode of the request and the encode
of the reply. The encode includes the Portable Network Graphics (PNG) image of a screenshot.

A test drives that hop from a `.utility` caller. Inheritance looks identical while `HTTPServer`'s own
`.userInitiated` queue is the caller. A lower-priority caller, such as an event loop, would
change that.

**The deliberate wire differences**. The generated serializer sends
`application/json; charset=utf-8`. `Router` sent a bare `application/json`.

- The driver never reads the header. `_decode` in `bajutsu/drivers/xcuitest.py` takes the status
  code and the body, and nothing else.
- `/screenshot` is the one reply that the driver branches on by path, not by header. The difference
  does not affect it.
- A test pins the difference, so it stays a recorded decision instead of a surprise.

Two smaller differences ride along. This section records them because the tests that
pin them would go if the harness did.

- A 400 raised by the generated decoder carries the generic reason phrase of the status. `Router`
  used per-route text. A 400 that the handler derives itself keeps that text, which
  `APIHandlerRejectionTests` pins field for field.
- The decoder refuses these bodies that `Router` tolerated:
  - a non-integer `taps` or `count`
  - a malformed `point` beside a valid `handle`
  - a non-conforming body on the three operations that require none

  The decoder answers 400 without actuating. `Router` coerced the value or ignored the body.

The driver sends none of these shapes, and `_decode` reads `status` alone.

`Router` outlived Unit 4 unused by production, because the migration checked itself *against* it.
The parity suites compared against the shipped behavior that they read off `Router`. The reply-side
half of `ContractConformanceTests` did the same. The dropped Unit 5 held the deletion of `Router` and
of those suites. Both went later, without the cutover (see the log under *Progress*).
`APIHandlerReplyTests` now pins the reply side as fixed expectations.
One test had to survive that deletion.

That test is `testGeneratedRequestTypesDecodeTheDriversBodies` in `ContractConformanceTests`. It
constructs no `Router` at all. It takes the literal bodies from `bajutsu/drivers/xcuitest.py`. It
decodes them into the generated request types. No other fast-suite guard covers the *request* half
of the contract against the shipping driver.

Unit 4 makes that half load-bearing, because the generated decoder now answers the driver. Suppose a
regenerated schema tightened `taps` or renamed `from`/`to`. Without the test, that change would reach
a device instead of breaking `swift test`.

`TransportParityTests` had two assertions of the same kind, with fixed expectations. Both live on:

- `testAMalformedBodyIsRejectedAsAJSONError` in `APIHandlerRejectionTests`
- `testScreenshotServesRawPNG` in `APIHandlerReplyTests`

### Unit 5 — Cut over and remove the legacy transport

**Dropped on 2026-12-07: the runner does not move to Hummingbird**. The maintainer reversed the Unit
2 choice. Its measurement is the cost that the cutover would have paid. The bundle would be 62,272
KB against 10,612 KB for the generated types alone. The floor would also rise from iOS 15 to the iOS
17 level. The OpenAPI contract closes the Swift/Python drift. The contract is already in service
without the cutover.

The following stays:

- `HTTPServer.swift` and `LegacyBackedTransport` are the production transport, not a transitional one.
- `BajutsuKit` keeps iOS 15 as its floor and takes no Hummingbird or SwiftNIO dependency.
- Fixed expectations pin the wire contract, in `APIHandlerReplyTests` and in the request half of
  `ContractConformanceTests`.
- `Router.swift` and the parity suites did not stay (see the 2026-12-30 log line).

The plan below stays as the record of what the project did not do.

Wait until a generated handler serves every endpoint that `bajutsu/drivers/xcuitest.py` calls. Then
swap the listener from `LegacyBackedTransport` to the one of the winning candidate. At that point,
declare the Hummingbird dependency and raise the floor to iOS 17 (see Unit 2). Then delete:

- the raw-socket accept loop and the byte-by-byte parser of `HTTPServer.swift`
- the hand-written switch and the JSON construction of `Router.swift`

Re-point the queue assertion of `APIHandlerConcurrencyTests` at whatever serializes there. That
assertion is the one guard on [BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn.md) that survives the deletion of the `Router` comparisons. It
cannot detect a fault in the listener swap itself.

Every handler is already the generated one by this point. The cutover swaps the socket layer beneath
them and nothing else. The wire contract stays the same throughout, and the Python driver needs no
change at any stage.

## Alternatives considered

- **Keep the hand-rolled server and continue patching individual concerns as they surface**. The
  queued [BE-0362](../BE-0362-runner-http-queue-qos/BE-0362-runner-http-queue-qos.md) fix would be
  the next one. This is the status quo, and the status quo has a price. Motivation traces three
  items that already paid for this choice, and nothing bounds a fourth. Rejected for two reasons:
  - The pattern is a continuing tax, not a one-time cost.
  - It leaves the Swift/Python contract with no shared schema.
- **Invest in the hand-rolled server proactively: harden it up front instead of patching it
  reactively**. This is the strongest form of the status quo. It deserves a real hearing, because its
  case is genuinely good.
  - The requirements of the runner are small and stable:
    - HTTP/1.1 with `Connection: close`
    - one known client on loopback and bounded bodies
    - no TLS, HTTP/2, keep-alive, or streaming

    This runner has no use for most of what a framework carries.
  - The current implementation is about 230 lines. It has its own parsing and concurrency test
    suites:
    - `HTTPParsingTests`
    - `HTTPServerConcurrencyTests`
    - `RouterConcurrencyTests`
  - A planned hardening pass costs no new dependency, no tools-version bump, and no PoC. The pass
    covers explicit QoS and socket timeouts. It also swaps `[String: Any]` for `Codable` reply types.

  Rejected on two grounds.
  - First, the hardening list above matches the list of problems this project has already met. A
    maintained library does not buy those fixes. It buys the fixes for the problems this project has
    *not* met yet. Examples are the slow-read, partial-write, `EINTR`, and descriptor-lifecycle edge
    cases. A widely used server has a large user base that has already debugged it against those
    cases. A single-client in-house server discovers them one CI flake at a time. The bet would be
    that [BE-0287](../BE-0287-xcuitest-runner-multitouch-resilience/BE-0287-xcuitest-runner-multitouch-resilience.md), [BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn.md), and [BE-0362](../BE-0362-runner-http-queue-qos/BE-0362-runner-http-queue-qos.md) exhausted the list.
    [BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend.md) originally made the same bet,
    three problems ago.
  - Second, transport hardening does nothing for the contract. Convention couples the Swift and
    Python literals, not a compiler. The gap closes with the OpenAPI contract and generated types.
    The project needs both regardless. The hand-rolled transport beneath them is then the
    custom-`ServerTransport`-on-raw-sockets path. A later bullet below evaluates that path and turns
    it down in favor of measuring FlyingFox.
- **Commit to Hummingbird outright without a comparative PoC**. The circulated source proposal
  recommends this. Rejected for this item. Hummingbird brings fifteen external packages, most
  unrelated to a localhost JSON API. The risk section of the source proposal says this class of cost
  needs measuring before committing. A comparison against a real alternative makes the measurement
  meaningful. Without one, the measurement becomes a pass/fail check against an assumption.
- **Adopt FlyingFox outright, skipping the comparison**. The case rests on its zero-dependency
  footprint. It also rests on its architectural kinship with today's implementation. Rejected
  symmetrically. FlyingFox carries no official OpenAPI transport adapter. The cost of this path is a
  self-maintained `ServerTransport` conformance. That cost deserves the same measurement discipline as the Hummingbird dependency cost. An
  opposite assumption is no substitute.
- **Write a custom `ServerTransport` directly on raw BSD sockets**. This keeps today's transport
  layer and adds the OpenAPI contract on top. The source proposal names this its Telegraph-based
  fallback. Rejected in favor of evaluating FlyingFox instead.
  - The history of `HTTPServer.swift` shows the cost of an in-house socket-and-parsing layer. That
    history is the backlog, semaphore, and QoS patches that Motivation traces.
  - FlyingFox already carries that maintenance elsewhere. It also has the lightweight,
    Apple-platform-first profile of a from-scratch design.
- **Migrate all sixteen endpoints in one step, skipping the comparison harness of Unit 4.**
  Rejected. Motivation and Unit 3 cite a string of items ([BE-0287](../BE-0287-xcuitest-runner-multitouch-resilience/BE-0287-xcuitest-runner-multitouch-resilience.md), [BE-0289](../BE-0289-xcuitest-stale-handle-reresolve/BE-0289-xcuitest-stale-handle-reresolve.md), [BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn.md)). They record a
  channel that has broken in production more than once, in narrow and specific ways. A single-step
  replacement of the entire HTTP transport reopens that whole surface at once. If one generated path
  disagrees with the legacy one, no staged point exists for a rollback.

  What Unit 4 delivered is not this alternative. The transport beneath the handlers did not change.
  The comparison harness grew instead of disappearing. The endpoints moved together because
  registration is a single generated call. The team did not drop the comparison. See *Delivered*
  under Unit 4.
- **Extend Bonjour discovery, LAN exposure, and bearer-token authentication**. The general sections
  of the source proposal cover those topics. Out of scope for this item. As the Introduction states,
  the resident runner serves localhost alone today. A real-device or remote-driver use case could
  need LAN exposure. If the project adopts one, a future item should propose these separately.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — author `openapi.yaml` for the sixteen existing endpoints. Wire Swift OpenAPI
      Generator's build plugin into `BajutsuKit`. Record the swift-tools-version and language-mode
      decision. Both stay put (tools 5.9, iOS 15, Swift 5 mode), and the OpenAPI tooling forces
      neither. The Hummingbird dependency alone would force them. That dependency belonged to Unit 5, which
      the project dropped. The plugin sits on the shipped library. That costs `-skipPackagePluginValidation` on
      both runner builds. The `exact:` pins plus a committed `Package.resolved` make that prompt
      suppression defensible.
- [x] Unit 2 — build the PoC that serves `/health` alone under both Hummingbird and FlyingFox.
      Record the Go/No-Go outcome for each candidate.

      - **F is the smaller transport** at 15.6 MB with no floor change.
      - **H costs 60.8 MB and an iOS 17 floor**. The maintainer cleared that with a floor raise to
        iOS 18, and adopted H for its upstream-maintained adapter.

      The team measured size and platform floors. The on-device memory and CI-contention health-poll
      latency axes still need a real E2E job. The build times are single unrepeated runs carrying
      visible variance.
- [x] Unit 3 — write `APIHandler` against the winning candidate. The `actuationLock` serialization
      carries over as one serial `operations` queue. That queue also absorbs the blocking
      main-thread hop. Hence a future event loop never waits on it. `/health` alone never touches
      the queue and stays answerable during a long gesture. **[BE-0287](../BE-0287-xcuitest-runner-multitouch-resilience/BE-0287-xcuitest-runner-multitouch-resilience.md)'s eight-handler bound does not
      carry over here.** Nothing in `APIHandler` accepts a connection. Thus the bound belongs to the
      transport, and `HTTPServer`'s semaphore still enforces it. Unit 4 must carry it onto whatever
      router it builds. A server with no bound would drop it with no warning. Parity tests compare
      each generated reply with the legacy `Router` reply for the same input. Mutation testing confirms that a drifted status string or lost optional field turns them red.
- [x] Unit 4 — serve every endpoint through the generated handlers. `LegacyBackedTransport` carries
      them over `HTTPServer`'s socket layer. The wire contract holds, and the Python driver does not
      change. All sixteen migrate at once. Registration is one generated call. An allowlist of paths
      would have been machinery built for deletion alone. **[BE-0287](../BE-0287-xcuitest-runner-multitouch-resilience/BE-0287-xcuitest-runner-multitouch-resilience.md)'s bound survives by
      construction**, because nothing new accepts connections. `TransportParityTests` compares every
      endpoint against the legacy `Router` over a live socket. `APIHandlerConcurrencyTests` pins
      [BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn.md) by occupancy. A held operation must keep a probe off `APIHandler.operations`. A test
      with a lower-QoS caller pins the reply task's declared `.userInitiated` ([BE-0362](../BE-0362-runner-http-queue-qos/BE-0362-runner-http-queue-qos.md)). Three wire
      differences are on record, and the driver can observe none of them.

      - JSON replies carry `charset=utf-8`.
      - A 400 that the generated decoder raises carries the generic reason phrase. The handler's own
        400s keep `Router`'s per-route text.
      - That decoder refuses some malformed-body shapes that `Router` used to tolerate.
- [ ] Unit 5 (dropped, see the log below) — swap the listener onto Hummingbird. Declare the
      dependency and raise the floor to iOS 17 there. Remove `LegacyBackedTransport`,
      `HTTPServer.swift`, and `Router.swift`, together with the parity suites that compare against
      them. Keep these assertions, which pin the contract rather than `Router`:
      - `ContractConformanceTests`' `testGeneratedRequestTypesDecodeTheDriversBodies`
      - `APIHandlerReplyTests`, which pins the replies as fixed fixtures, and
        `APIHandlerRejectionTests`, which pins the refusals

- 2026-12-07 — The maintainer decided not to move to Hummingbird. This decision drops Unit 5, and
  Units 1–4 complete the item.
- 2026-12-30 — Deleted `Router.swift` and the parity suites without the Hummingbird cutover
  ([#3400](https://github.com/bajutsu-e2e/bajutsu/pull/3400)).

  `APIHandlerReplyTests` now guards the replies. `ContractConformanceTests` guards the requests.

## References

- [BE-0019](../BE-0019-xcuitest-backend/BE-0019-xcuitest-backend.md) — introduced this channel and the
  "keep it under the project's control" rationale. This item revisits that rationale under a surface
  three times larger.
- [BE-0287](../BE-0287-xcuitest-runner-multitouch-resilience/BE-0287-xcuitest-runner-multitouch-resilience.md)
  — the backlog and semaphore patch. This item's Motivation cites it as recurring transport upkeep.
- [BE-0289](../BE-0289-xcuitest-stale-handle-reresolve/BE-0289-xcuitest-stale-handle-reresolve.md) —
  the handle-based addressing contract. Unit 1's schema and Unit 4's migration grouping must preserve
  it.
- [BE-0292](../BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner.md) — bundles the
  runner this item changes as a prebuilt wheel artifact. The new transport ships through the same
  pipeline.
- [BE-0316](../BE-0316-ios-permission-alert-step/BE-0316-ios-permission-alert-step.md) — introduced
  the `alertStore` / `/systemAlert` endpoints. Unit 4 migrates them as their own group.
- [BE-0323](../BE-0323-xcuitest-readiness-crash-respawn/BE-0323-xcuitest-readiness-crash-respawn.md) —
  introduced the `actuationLock` invariant Unit 3 must preserve.
- [BE-0326](../BE-0326-scroll-to-element/BE-0326-scroll-to-element.md) — introduced the `/scroll`
  endpoint. Unit 4 migrates it with the other single-purpose endpoints.
- [BE-0362](../BE-0362-runner-http-queue-qos/BE-0362-runner-http-queue-qos.md) — a still-open proposal
  patching the same transport layer this item replaces. Its health-poll-latency concern is one of
  Unit 2's measured PoC axes.
- [swift-openapi-generator](https://github.com/apple/swift-openapi-generator) and
  [swift-openapi-runtime](https://github.com/apple/swift-openapi-runtime) — produce the Swift types
  and server protocol that Unit 1 wires into the build. They also set the `swift-tools-version:6.1`
  floor.
- [Hummingbird](https://github.com/hummingbird-project/hummingbird) and
  [swift-openapi-hummingbird](https://github.com/hummingbird-project/swift-openapi-hummingbird) —
  Candidate H in Unit 2.
- [FlyingFox](https://github.com/swhitty/FlyingFox) — Candidate F in Unit 2.
