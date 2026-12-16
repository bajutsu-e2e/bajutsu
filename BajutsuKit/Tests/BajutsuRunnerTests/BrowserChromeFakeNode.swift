import Foundation

@testable import BajutsuRunner

/// A plain in-memory `SnapshotNode`, so the browser-chrome repair is tested without XCTest's snapshot types.
///
/// The trees below are the shapes measured off `SFSafariViewController` on iOS 18.6 and iOS 26.5.
internal struct BrowserChromeFakeNode: SnapshotNode {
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

    internal init(label: String) {
        self.init(id: nil, label: label, traits: ["other"])
    }

    internal init(children: [Self]) {
        self.init(id: nil, children: children)
    }

    internal init(id: String?, children: [Self]) {
        self.nodeIdentifier = id
        self.nodeLabel = nil
        self.nodeValue = nil
        self.nodeTraits = ["other"]
        self.nodeFrame = (0, 0, 0, 0)
        self.kids = children
    }

    internal init(id: String?, label: String, traits: [String]) {
        self.nodeIdentifier = id
        self.nodeLabel = label
        self.nodeValue = nil
        self.nodeTraits = traits
        self.nodeFrame = (0, 0, 0, 0)
        self.kids = []
    }
}
