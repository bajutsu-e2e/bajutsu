import Foundation

/// One node of an element tree, normalized so the flatten walk needs no XCTest.
///
/// `XcuitestElementProvider` conforms `XCUIElementSnapshot` to this over a single `app.snapshot()`;
/// tests supply a plain in-memory tree. Fields are already normalized (traits mapped, empty strings
/// dropped) so this file stays pure Foundation and testable on the `swift test` gate.
public protocol SnapshotNode {
    /// The accessibility identifier, nil when empty.
    var nodeIdentifier: String? { get }
    /// The accessibility label, nil when empty.
    var nodeLabel: String? { get }
    /// The accessibility value, nil when empty.
    var nodeValue: String? { get }
    /// The normalized trait names.
    var nodeTraits: [String] { get }
    /// The frame in screen points.
    var nodeFrame: ElementFrame { get }
    /// The direct children, in tree order.
    var nodeChildren: [SnapshotNode] { get }
    /// Whether the platform marks this node as the navigation bar's back button (`BackButton`).
    var nodeIsBackButton: Bool { get }
}
