import Foundation

/// A showing the runner stopped pressing (BE-0461): the rule's identifying labels, its surface, and
/// the button it chose but could not clear the alert with.
public struct GaveUpRecord: Sendable, Equatable {
    /// The labels that identified the prompt.
    public let identify: [String]
    /// The surface of the rule.
    public let surface: AlertSurface
    /// The button the rule chose.
    public let tap: String
}
