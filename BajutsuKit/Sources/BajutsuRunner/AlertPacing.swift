import Foundation

/// How often a resolving read checks SpringBoard, and how one showing is re-pressed and given up on.
///
/// Every value is pushed from the Python side (`AlertGuardConfig`), which owns the policy; these
/// defaults only cover a push that predates them.
public struct AlertPacing: Sendable, Equatable {
    /// The least time between two SpringBoard checks.
    public var pollInterval: TimeInterval
    /// The least time between two presses of one showing.
    public var retapDelay: TimeInterval
    /// The most presses one showing gets.
    public var maxTaps: Int
    /// How long an unhittable button is retried before the showing is given up on.
    public var giveUp: TimeInterval

    /// Creates a pacing.
    public init(
        pollInterval: TimeInterval = 1.0,
        retapDelay: TimeInterval = 1.0,
        maxTaps: Int = 3,
        giveUp: TimeInterval = 2.0
    ) {
        self.pollInterval = pollInterval
        self.retapDelay = retapDelay
        self.maxTaps = maxTaps
        self.giveUp = giveUp
    }
}
