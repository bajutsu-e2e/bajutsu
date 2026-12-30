import Foundation

/// One rule of the interruption policy: the prompt's identifying labels, and the label to tap on it.
///
/// The Python mirror is `ResolvedAlertRule` (`bajutsu/common/orchestrator/types/resolved_alert_rule.py`). Matching
/// requires the prompt's *full* label set, since a single shared label (e.g. "Allow") cannot tell
/// two covered prompts apart.
public struct InterruptionRule: Sendable, Equatable {
    /// The labels that together identify the prompt.
    public let identify: [String]
    /// The label of the button to press.
    public let tap: String
    /// Labels whose presence rules this rule out, as `excluded_labels` does on the Python side.
    ///
    /// The
    /// one real case: `notifications` excludes the Local Network prompt's title marker, since the
    /// two prompts share their buttons.
    public let exclude: [String]
    /// Where this rule's prompt shows.
    ///
    /// Only a `native` rule reaches the interruption monitor and the
    /// SpringBoard check; only an `inTree` one reaches a resolving read's in-tree pass (BE-0461).
    public let surface: AlertSurface

    /// Creates a rule.
    public init(
        identify: [String],
        tap: String,
        exclude: [String] = [],
        surface: AlertSurface = .native
    ) {
        self.identify = identify
        self.tap = tap
        self.exclude = exclude
        self.surface = surface
    }

    /// Whether every identifying label is among *labels* exactly once and no excluded one is.
    ///
    /// "Exactly once", not merely present, so a screen with two identically labelled buttons never
    /// resolves to whichever matched first (determinism first).
    internal func matches(_ labels: [String]) -> Bool {
        self.identify.allSatisfy { label in labels.filter { $0 == label }.count == 1 }
            && !self.exclude.contains(where: labels.contains)
    }
}
