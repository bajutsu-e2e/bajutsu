import Foundation

/// The result of a tap attempt, or of an `isHittable` query reusing the same resolution outcomes.
public enum TapResult: Sendable {
    case notFound
    /// Resolved to a live element, but it is not reachable at its own point right now (covered by
    /// another on-screen element, or the platform's own hit-test refused it).
    case notHittable
    // Public case name: renaming it would break the API.
    case ok  // swiftlint:disable:this identifier_name
    case stale
    /// Resolved to a live element and acted on it, but the requested value never became the
    /// element's own value — a picker wheel with no such row (BE-0356). Its own case rather than a
    /// reuse of `.notFound`, whose "no actuatable element" meaning would misreport a wheel that
    /// resolved perfectly well and simply does not carry the value.
    case valueNotFound
}
