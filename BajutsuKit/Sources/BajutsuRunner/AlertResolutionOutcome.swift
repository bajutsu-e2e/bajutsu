import Foundation

// `ElementSnapshot` holds an opaque `AnyObject` backing that is only ever touched on the main
// thread, inside the one serialized operation that minted it.
/// What a resolving read returns besides the records it drains.
internal struct AlertResolutionOutcome: @unchecked Sendable {
    internal var elements: [ElementSnapshot]
    /// This request's own SpringBoard check ran and found no alert, and the in-tree pass's re-check,
    /// when it ran, found none either.
    internal var springboardChecked: Bool = false
    /// The pacing memo kept this request from pressing a showing that already holds a key.
    internal var withheld: Bool = false
}
