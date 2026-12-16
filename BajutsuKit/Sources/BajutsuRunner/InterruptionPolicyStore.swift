import Foundation

/// The live interruption policy, plus what the monitor and the resolving reads have answered,
/// declined and swiped away since the last drain, and the per-showing pacing memo they share.
///
/// A shared store rather than a value threaded through `ElementProviding`, because the two sides
/// that need it never meet: the policy arrives on a server thread (`POST /interruptionPolicy`),
/// while the monitor that reads it runs on XCTest's own thread whenever an interaction is
/// interrupted. Every access is under one lock for that reason.
///
/// The drained tapped labels are what lets the Python side report an interruption-time dismissal as
/// an `AlertEvent`, so a prompt answered here is not silently missing from the run's report. The
/// drained declined button lists do the same for an alert nothing answered on the scenario's behalf
/// (BE-0406 Unit 2b), and the drained banners do it for a foreground notification banner swiped away
/// (BE-0416): the failure mode this whole mechanism exists to end covers all three.
///
/// The memo is what keeps one showing to at most one *answered* and at most one *gave up* record on
/// every path that presses it (BE-0461 Unit 2).
public final class InterruptionPolicyStore: @unchecked Sendable {
    /// The process-wide store the runner and its interruption monitor share.
    public static let shared = InterruptionPolicyStore()

    internal let lock = NSLock()
    internal let now: @Sendable () -> TimeInterval
    internal var storedPolicy = InterruptionPolicy()
    internal var records = InterruptionRecords()
    internal var memos: [ShowingKey: ShowingMemo] = [:]
    internal var lastSpringboardCheck: TimeInterval?
    /// Bumped whenever `records` is replaced, so a memo's `entry` from an earlier drain is never
    /// mistaken for an index into the current one.
    internal var generation: Int = 0

    /// The policy in force.
    public var policy: InterruptionPolicy {
        self.lock.lock()
        defer { self.lock.unlock() }
        return self.storedPolicy
    }

    /// *now* is injectable so the pacing can be tested without sleeping; the runner uses uptime,
    /// which a wall-clock change cannot move.
    @preconcurrency
    public init(now: @escaping @Sendable () -> TimeInterval = { ProcessInfo.processInfo.systemUptime }) {
        self.now = now
    }

    /// Replaces the policy.
    ///
    /// Also clears the pending drain: what's queued belongs to whichever
    /// scenario set the policy it happened under, so carrying it into the next one would misreport
    /// it.
    ///
    /// Only the push at scenario start (*scenarioStart*) clears the memo and the check clock, so
    /// nothing a previous scenario answered or declined suppresses the same prompt after a
    /// relaunch. A push inside a scenario keeps them, so a showing spanning it is neither re-pressed
    /// early nor recorded twice.
    public func setPolicy(_ policy: InterruptionPolicy, scenarioStart: Bool = false) {
        self.lock.lock()
        defer { self.lock.unlock() }
        self.storedPolicy = policy
        self.records = InterruptionRecords()
        self.generation += 1
        if scenarioStart {
            self.memos = [:]
            self.lastSpringboardCheck = nil
        }
    }

    /// Records an answered alert.
    public func record(
        _ label: String,
        alert: [String] = [],
        surface: AlertSurface = .native,
        synthesisIds: [String] = []
    ) {
        self.lock.lock()
        defer { self.lock.unlock() }
        self.appendAnswered(label, alert: alert, surface: surface, synthesisIds: synthesisIds)
    }

    /// Records the buttons of an alert `governs` covered but no rule identified, before declining.
    public func recordDeclined(_ buttons: [String]) {
        self.lock.lock()
        defer { self.lock.unlock() }
        self.records.declined.append(buttons)
    }

    /// Records a notification banner the monitor cleared, by the notification's own text.
    ///
    /// Cleared, not necessarily swiped away: the monitor also claims a banner that went by its own
    /// auto-dismissal, before or after a swipe that missed. The runner's stderr log says which path
    /// cleared it.
    ///
    /// Separate from `record` because the two are not the same event: `record` names the *button*
    /// the policy chose, while a banner has none and is identified by its content. The Python side
    /// keeps them apart in the report for the same reason (BE-0416).
    ///
    /// *synthesisIds* names the swipe the monitor synthesized for it (BE-0462), empty when it made
    /// none.
    public func recordBanner(_ label: String, synthesisIds: [String] = []) {
        self.lock.lock()
        defer { self.lock.unlock() }
        self.records.banners.append(label)
        self.records.bannerSynthesisIds.append(synthesisIds)
    }

    /// Records a SpringBoard alert a resolving read found and no rule identified — on every check,
    /// since it is what keeps the blocked-screen note alive on the Python side.
    internal func recordUnidentified(_ buttons: [String]) {
        self.lock.lock()
        defer { self.lock.unlock() }
        self.records.unidentified.append(buttons)
    }

    /// The monitor's entry point: it has just pressed *rule*'s button, and this decides whether that
    /// press is recorded.
    ///
    /// The monitor always presses — a declined interruption hands the alert to XCUITest's default
    /// button — so the memo cannot withhold it, inside the re-tap delay and past the ceiling alike.
    /// It can only keep a showing that already holds a key from being recorded *answered* twice.
    /// Returns whether the press was recorded.
    @discardableResult
    public func recordMonitorPress(
        _ rule: InterruptionRule,
        alert: [String],
        synthesisId: String? = nil
    ) -> Bool {
        self.lock.lock()
        defer { self.lock.unlock() }
        let key = ShowingKey.of(rule)
        let first: Bool = !(self.memos[key]?.answered ?? false)
        self.notePressLocked(key, rule: rule, alert: alert, signature: [], synthesisId: synthesisId)
        return first
    }

    /// Returns everything recorded since the last drain, and clears it.
    public func drain() -> InterruptionRecords {
        self.lock.lock()
        defer { self.lock.unlock() }
        let drained: InterruptionRecords = self.records
        self.records = InterruptionRecords()
        self.generation += 1
        return drained
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
