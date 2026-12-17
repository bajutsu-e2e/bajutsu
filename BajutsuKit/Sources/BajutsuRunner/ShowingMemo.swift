import Foundation

internal struct ShowingMemo {
    internal let rule: InterruptionRule
    internal var answered: Bool = false
    internal var taps: Int = 0
    internal var lastPress: TimeInterval?
    internal var gaveUp: Bool = false
    internal var declined: Bool = false
    /// The screen the last in-tree press saw; empty when none was recorded.
    internal var signature: [TreeSignatureEntry] = []
    internal var notHittableSince: TimeInterval?
    /// Where this showing's *answered* entry sits while it is still undrained.
    ///
    /// A re-press then lands
    /// its synthesis id on the same entry (BE-0462). Stamped with the drain generation it belongs
    /// to: once that drain has gone, a re-press has no entry left to extend.
    internal var entry: (generation: Int, index: Int)?
}
