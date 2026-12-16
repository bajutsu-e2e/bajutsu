import Foundation

/// A caught actuation's outcome and the id of the touch it synthesized, if it synthesized one
/// (BE-0462). One value rather than a pair, so the id crosses `caught`'s fallback together with the
/// result it belongs to.
internal struct Synthesized: Sendable {
    internal let result: TapResult
    internal let synthesisId: String?
}
