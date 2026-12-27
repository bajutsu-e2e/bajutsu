import Foundation

#if canImport(os)
    import os
#endif

/// Brackets every touch the runner synthesizes with unified-log markers, so the host can tell a
/// touch the Simulator dropped from one it delivered (BE-0462).
///
/// XCUITest reports a synthesized touch as delivered even when `backboardd` discards it, and the
/// only per-touch evidence of the drop is `backboardd`'s own log lines. A begin/end window around
/// each synthesis, in the same log stream, lets the host attribute those lines to the touch that
/// caused them. The verdict is the host's to draw (BE-0462 Unit 3); the runner only marks.
///
/// Each marker carries `<nonce>/<id>`: the id is unique for the life of this process, and the nonce,
/// drawn once at startup, keeps a respawned runner's ids from colliding with its predecessor's in
/// the same device session's stream.
public final class SynthesisLedger: @unchecked Sendable {
    /// The process-wide ledger.
    public static let shared = SynthesisLedger()

    /// The unified-log subsystem and category the markers go to, which the host's `log stream`
    /// predicate selects.
    public static let subsystem: String = "bajutsu.runner"

    /// The unified-log category of the markers.
    public static let category: String = "synthesis"

    /// Writes a marker at `.notice`, not `.debug`.
    ///
    /// A notice is persisted, so the markers survive into a later
    /// `log show` extract (the CI diagnostics) as well as a live `log stream`. Public, because the
    /// unified log redacts an interpolated string by default and the host must read the id.
    private static let unifiedLog: @Sendable (String) -> Void = {
        #if canImport(os)
            let logger = Logger(subsystem: subsystem, category: category)
            return { message in logger.notice("\(message, privacy: .public)") }
        #else
            return { _ in
                // Without `os` there is no unified log to write to.
            }
        #endif
    }()

    /// The per-process prefix of every marker id.
    public let nonce: String

    private let lock = NSLock()
    private let sink: @Sendable (String) -> Void
    private var counter: Int = 0
    private var lastActuation: String?
    /// Windows whose touch has begun and not yet returned, innermost last.
    private var openWindows: [String] = []

    /// *nonce* and *sink* are injectable so the markers can be asserted without a unified log; the
    /// runner draws a random nonce and writes to `os_log`.
    @preconcurrency
    public init(
        nonce: String = String(format: "%08x", UInt32.random(in: .min ... .max)),
        sink: (@Sendable (String) -> Void)? = nil
    ) {
        self.nonce = nonce
        self.sink = sink ?? Self.unifiedLog
    }

    /// Marks that the runner has begun serving.
    ///
    /// The host waits for this marker to prove its log
    /// stream sees the runner at all, so a dead stream fails the run instead of leaving every touch
    /// unverified.
    public func announceServing() {
        self.sink("bajutsu.synthesis serving \(self.nonce)")
    }

    /// Runs *touch*, one touch synthesis, between a begin and an end marker, and returns the id it
    /// was marked with.
    ///
    /// *actuation* is false for the interruption monitor's press or banner swipe, which fires inside
    /// whatever touch it interrupted and is reported against the record it produced, never as the
    /// request's own synthesis. A resolving read's press stays an ordinary actuation: it goes through
    /// the provider like any other, and the read's own nested `collect` keeps it apart from the
    /// request.
    ///
    /// A fence follows the end marker so the stream always holds a line stamped after the window:
    /// the host needs one to know no drop line for the window is still in flight.
    @discardableResult
    public func mark<T>(actuation: Bool = true, _ touch: () throws -> T) rethrows -> (value: T, id: String) {
        let id: String = self.nextID()
        self.lock.lock()
        self.openWindows.append(id)
        self.lock.unlock()
        self.timed("ledger_log", actuation) { self.sink("bajutsu.synthesis begin \(id)") }
        let value: T
        do {
            value = try self.timed("synthesis", actuation, touch)
        } catch {
            // A Swift throw unwinds past the end marker too, and no `caught` boundary sees it.
            self.lock.lock()
            self.openWindows.removeAll { $0 == id }
            self.lock.unlock()
            self.sink("bajutsu.synthesis abort \(id)")
            throw error
        }
        self.timed("ledger_log", actuation) {
            self.sink("bajutsu.synthesis end \(id)")
            self.sink("bajutsu.synthesis fence \(id)")
        }
        self.lock.lock()
        self.openWindows.removeAll { $0 == id }
        if actuation { self.lastActuation = id }
        self.lock.unlock()
        return (value, id)
    }

    /// Runs *work* as the phase *name* of the request's own tap (BE-0590).
    ///
    /// The interruption monitor's press fires inside a touch already being timed, so it is not
    /// counted twice.
    private func timed<T>(_ name: String, _ actuation: Bool, _ work: () throws -> T) rethrows -> T {
        guard actuation else {
            return try work()
        }
        return try PhaseLog.shared.measure(name, work)
    }

    /// Runs *work* and returns the id of the last actuation it synthesized, nil when it synthesized
    /// none (a stale handle, a refused element, an endpoint that types rather than touches).
    ///
    /// The last one, not every one: `gesture`'s opt-in retry synthesizes once per attempt, and only
    /// its final attempt's verdict describes what the endpoint answered (BE-0462). Nests: a resolving
    /// read collecting its own press inside a request that is collecting another leaves the outer
    /// collection as it found it.
    public func collect<T>(_ work: () throws -> T) rethrows -> (value: T, synthesisId: String?) {
        self.lock.lock()
        let outer: String? = self.lastActuation
        self.lastActuation = nil
        self.lock.unlock()
        defer {
            self.lock.lock()
            self.lastActuation = outer
            self.lock.unlock()
        }
        let value: T = try work()
        self.lock.lock()
        let id: String? = self.lastActuation
        self.lock.unlock()
        return (value, id)
    }

    /// Closes every window whose touch never returned, innermost first, with an `abort` marker.
    ///
    /// An XCUITest interaction that raises an `NSException` mid-touch unwinds past `mark` without
    /// running any Swift cleanup, so neither its end marker nor a `defer` would ever run. The
    /// handler that catches the raise calls this instead, so the stream never holds a window left
    /// open for good, which the host could otherwise read as swallowing every later drop line.
    public func abandonOpenWindows() {
        self.lock.lock()
        let open: [String] = self.openWindows
        self.openWindows = []
        self.lock.unlock()
        for id in open.reversed() { self.sink("bajutsu.synthesis abort \(id)") }
    }

    private func nextID() -> String {
        self.lock.lock()
        defer { self.lock.unlock() }
        self.counter += 1
        return "\(self.nonce)/\(self.counter)"
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
