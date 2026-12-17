import Foundation

/// The generated `APIProtocol` implemented against `ElementProviding`.
///
/// This is Unit 3 of the OpenAPI
/// migration. Its whole job is translating each operation's generated `Input`/`Output` to and from
/// the provider; the actuation logic itself is unchanged from `Router`, which this replaces
/// endpoint by endpoint.
///
/// The hand-rolled server carries two load-bearing invariants. `serialized(_:)` below preserves the
/// first — XCUITest operations never run concurrently (BE-0323) — now that handlers are `async`.
///
/// The second, BE-0287's cap of eight concurrently-handled connections, is **not** reimplemented
/// here, because nothing in this type accepts a connection: it is the transport's to enforce. Unit 4
/// discharged that obligation by construction rather than by carrying anything over — `RunnerServer`
/// serves these operations through `LegacyBackedTransport`, which accepts nothing of its own, so
/// `HTTPServer`'s `DispatchSemaphore(value: 8)` still bounds exactly what it always bounded. A
/// listener that accepts its own connections would have to re-establish the bound deliberately.
internal final class APIHandler: APIProtocol {
    /// The components of a `point`, `from`, or `to` coordinate pair.
    internal static let pairCount: Int = 2
    internal static let maxLatitude: Double = 90
    internal static let maxLongitude: Double = 180
    internal static let maxHingeAngle: Double = 180

    internal let provider: ElementProviding

    internal let store = SnapshotStore()

    /// A separate handle store for SpringBoard alert buttons (BE-0316), so their handles never
    /// collide with the app tree's and a `/systemAlert/query` never disturbs the app snapshot.
    internal let alertStore = SnapshotStore()

    /// A separate handle store for the notification banner (BE-0416), for the same reason —
    /// `/notificationBanner/query` mints handles nothing ever resolves back (Unit 3 dismisses by
    /// raw coordinate, not by handle), but it still shares no store with the app tree or the alert.
    internal let bannerStore = SnapshotStore()

    /// Serializes every XCUITest-touching operation, and absorbs the blocking main-thread hop.
    ///
    /// This one queue replaces `Router`'s `actuationLock` and carries the same guarantee, for the
    /// same reason: `app.snapshot()` / `app.screenshot()` / an `XCUIElement` interaction pumps the
    /// main run loop while it waits on the app over XPC, and that spin drains the main dispatch
    /// queue. Two operations dispatched to main concurrently would therefore re-enter — the second
    /// XCUITest call starting on the main thread *inside* the first — and XCUITest is not
    /// re-entrant, so the XCTest host aborts (BE-0323). Being serial, the queue means a second
    /// operation never even enqueues onto main while the first is in flight.
    ///
    /// It is a dedicated queue rather than a lock taken inline so that the `async` caller suspends
    /// instead of blocking. The caller is one of `HTTPServer`'s eight connection threads, which
    /// `LegacyBackedTransport` blocks for the life of the request either way, so the choice costs
    /// nothing on this stack. `health` below never touches this queue, so it answers during a long
    /// gesture, which is how the driver tells "runner busy" from "runner dead" (BE-0287).
    ///
    /// Internal rather than `private` so `APIHandlerConcurrencyTests` can assert the one property of
    /// this invariant that is observable in-process — that the queue admits a single operation at a
    /// time. A probe on the provider side cannot see it: the work runs inside
    /// `DispatchQueue.main.sync`, which serializes whether or not this queue does.
    internal let operations = DispatchQueue(label: "bajutsu.runner.operations", qos: .userInitiated)

    /// The interruption policy and its records.
    ///
    /// Injectable so a test can drive the pacing on its
    /// own clock; the runner uses the process-wide store the interruption monitor also reads.
    internal let policyStore: InterruptionPolicyStore

    /// The touch-synthesis markers (BE-0462).
    ///
    /// Injectable so a test can read the ids a request reports
    /// against the ones its fake provider marked; the runner uses the process-wide ledger its
    /// interruption monitor also marks into.
    internal let ledger: SynthesisLedger

    /// How the provider delivers taps, fixed at startup (BE-0409).
    internal let tapSynthesis: TapSynthesisMode

    internal init(
        provider: ElementProviding,
        policyStore: InterruptionPolicyStore,
        ledger: SynthesisLedger,
        tapSynthesis: TapSynthesisMode
    ) {
        self.provider = provider
        self.policyStore = policyStore
        self.ledger = ledger
        self.tapSynthesis = tapSynthesis
    }

    /// A `public` tap synthesis, with the caller's own policy store and ledger.
    internal convenience init(
        provider: ElementProviding,
        policyStore: InterruptionPolicyStore,
        ledger: SynthesisLedger
    ) {
        self.init(provider: provider, policyStore: policyStore, ledger: ledger, tapSynthesis: .public)
    }

    /// The runner's own wiring with the tap synthesis the provider was built for.
    internal convenience init(provider: ElementProviding, tapSynthesis: TapSynthesisMode) {
        self.init(provider: provider, policyStore: .shared, ledger: .shared, tapSynthesis: tapSynthesis)
    }

    /// A policy store of the caller's own, marking into the process-wide ledger.
    internal convenience init(provider: ElementProviding, policyStore: InterruptionPolicyStore) {
        self.init(provider: provider, policyStore: policyStore, ledger: .shared)
    }

    /// The runner's own wiring: the process-wide policy store and ledger.
    internal convenience init(provider: ElementProviding) {
        self.init(provider: provider, policyStore: .shared, ledger: .shared)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
