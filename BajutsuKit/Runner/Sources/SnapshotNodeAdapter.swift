import BajutsuRunner
import XCTest

/// Bridge XCTest's snapshot into the pure `SnapshotNode` the flatten walk consumes, so the whole tree
/// comes from a single `app.snapshot()` (BE-0105) with attributes normalized the same way the
/// per-element walk did. `XCUIElementSnapshot` is a protocol, not a concrete type, so it is wrapped
/// rather than conformed by extension.
internal struct SnapshotNodeAdapter: SnapshotNode {
    private let snapshot: any XCUIElementSnapshot

    internal var nodeIdentifier: String? { nonEmpty(self.snapshot.identifier) }
    internal var nodeLabel: String? { nonEmpty(self.snapshot.label) }
    internal var nodeValue: String? { self.snapshot.value as? String }
    internal var nodeTraits: [String] {
        traitTokens(
            elementType: self.snapshot.elementType,
            isEnabled: self.snapshot.isEnabled,
            isSelected: self.snapshot.isSelected
        )
    }
    internal var nodeFrame: ElementFrame { frameTuple(self.snapshot.frame) }
    internal var nodeChildren: [SnapshotNode] { self.snapshot.children.map(Self.init) }
    // The public snapshot protocol has no raw trait mask. The concrete XCTest class does, already
    // fetched with the tree, so reading it costs no round trip.
    internal var nodeIsBackButton: Bool {
        (self.snapshot as AnyObject as? NSObject).map(isMarkedBackButton) ?? false
    }

    internal init(_ snapshot: any XCUIElementSnapshot) {
        self.snapshot = snapshot
    }
}
