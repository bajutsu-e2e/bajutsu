import Foundation

/// The opaque `ElementSnapshot.backingElement` payload (BE-0105): where the element is (its position
/// path) plus what it was (the recorded attributes) so a re-derivation can be verified before acting.
public final class PositionPathBacking {
    /// The child indices from `root`.
    public let path: PositionPath
    /// The attributes to verify before acting.
    public let recorded: RecordedAttributes
    /// The application root `path` is relative to; `.app` for everything but a presented browser.
    public let root: ElementRoot
    /// Whether the snapshot held another element with this identity that is a different control.
    ///
    /// A different control differs in value or frame, unlike a duplicate registration. The flat-query
    /// fallback must not resolve such an element by identity alone: once either twin is gone the
    /// survivor still matches by identity, yet nothing can tell it from the twin that vanished.
    public let hasDistinctTwin: Bool

    /// Creates the backing for one snapshotted element.
    public init(
        path: PositionPath,
        recorded: RecordedAttributes,
        root: ElementRoot = .app,
        hasDistinctTwin: Bool = false
    ) {
        self.path = path
        self.recorded = recorded
        self.root = root
        self.hasDistinctTwin = hasDistinctTwin
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
