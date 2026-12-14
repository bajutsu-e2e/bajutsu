import BajutsuRunner
import XCTest

/// Bridge XCTest's snapshot into the pure `SnapshotNode` the flatten walk consumes, so the whole tree
/// comes from a single `app.snapshot()` (BE-0105) with attributes normalized the same way the
/// per-element walk did. `XCUIElementSnapshot` is a protocol, not a concrete type, so it is wrapped
/// rather than conformed by extension.
internal struct SnapshotNodeAdapter: SnapshotNode {
    private let snapshot: any XCUIElementSnapshot

    internal var nodeIdentifier: String? { nonEmpty(snapshot.identifier) }
    internal var nodeLabel: String? { nonEmpty(snapshot.label) }
    internal var nodeValue: String? { snapshot.value as? String }
    internal var nodeTraits: [String] {
        traitTokens(
            elementType: snapshot.elementType,
            isEnabled: snapshot.isEnabled,
            isSelected: snapshot.isSelected
        )
    }
    internal var nodeFrame: ElementFrame { frameTuple(snapshot.frame) }
    internal var nodeChildren: [SnapshotNode] { snapshot.children.map(Self.init) }

    internal init(_ snapshot: any XCUIElementSnapshot) {
        self.snapshot = snapshot
    }
}
