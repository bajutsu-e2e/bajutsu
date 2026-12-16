import Foundation

@testable import BajutsuRunner

/// A plain in-memory `SnapshotNode` for the back-button repair.
internal struct BackButtonFakeNode: SnapshotNode {
    internal var nodeIdentifier: String?
    internal var nodeLabel: String?
    internal var nodeValue: String? { nil }
    internal var nodeTraits: [String] { ["button"] }
    internal var nodeFrame: ElementFrame { (0, 0, 0, 0) }
    internal var nodeChildren: [SnapshotNode] = []
    internal var nodeIsBackButton: Bool = false
}
