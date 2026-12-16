import Foundation

@testable import BajutsuRunner

/// A plain in-memory `SnapshotNode` so the flatten walk is tested without XCTest's snapshot types.
internal struct PositionPathFakeNode: SnapshotNode {
    internal var nodeIdentifier: String?
    internal var nodeLabel: String?
    internal var nodeValue: String?
    internal var nodeTraits: [String]
    internal var nodeFrame: ElementFrame
    private let kids: [Self]
    internal var nodeChildren: [SnapshotNode] { self.kids }
    internal var nodeIsBackButton: Bool { false }

    internal init() {
        self.init(id: nil, children: [])
    }

    internal init(id: String?) {
        self.init(id: id, children: [])
    }

    internal init(children: [Self]) {
        self.init(id: nil, children: children)
    }

    internal init(id: String?, children: [Self]) {
        self.nodeIdentifier = id
        self.nodeLabel = nil
        self.nodeValue = nil
        self.nodeTraits = []
        self.nodeFrame = (0, 0, 0, 0)
        self.kids = children
    }

    internal init(id: String?, label: String?, value: String?, traits: [String], frame: ElementFrame) {
        self.nodeIdentifier = id
        self.nodeLabel = label
        self.nodeValue = value
        self.nodeTraits = traits
        self.nodeFrame = frame
        self.kids = []
    }
}
