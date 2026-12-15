import XCTest
@testable import BajutsuRunner

private struct FakeNode: SnapshotNode {
    var nodeIdentifier: String?
    var nodeLabel: String?
    var nodeValue: String? { nil }
    var nodeTraits: [String] { ["button"] }
    var nodeFrame: (x: Double, y: Double, width: Double, height: Double) { (0, 0, 0, 0) }
    var nodeChildren: [SnapshotNode] = []
    var nodeIsBackButton = false
}

final class BackButtonTests: XCTestCase {
    private func flatten(_ children: [FakeNode]) -> [ElementSnapshot] {
        let root = FakeNode(nodeChildren: children)
        return normalizeBackButton(flattenSnapshot(root: root), root: root)
    }

    func testReadsTheBackButtonTraitFromTheRawMask() {
        // The masks measured on iOS 18.6: a back button, then an app's own bar button.
        XCTAssertTrue(BackButton.isMarked(rawTraits: 0x2_0800_0001))
        XCTAssertFalse(BackButton.isMarked(rawTraits: 0x2_0000_0001))
    }

    func testAnUnidentifiedBackButtonIsReportedUnderThePlatformID() {
        let out = flatten([FakeNode(nodeLabel: "Home", nodeIsBackButton: true)])

        XCTAssertEqual(out.map(\.identifier), [BackButton.identifier])
        XCTAssertEqual(out.map(\.label), ["Home"])
    }

    func testTheTapTimeRecordKeepsTheNativeIdentity() {
        let out = flatten([FakeNode(nodeLabel: "Home", nodeIsBackButton: true)])

        let backing = out.first?.backingElement as? PositionPathBacking
        XCTAssertNotNil(backing)
        XCTAssertNil(backing?.recorded.identifier)
    }

    func testALookalikeWithoutTheTraitStaysUnidentified() {
        let out = flatten([FakeNode(nodeLabel: "Back")])

        XCTAssertEqual(out.map(\.identifier), [nil])
    }

    func testAnIdentifierTheNodeAlreadyHasWins() {
        let out = flatten([FakeNode(nodeIdentifier: "app.back", nodeIsBackButton: true)])

        XCTAssertEqual(out.map(\.identifier), ["app.back"])
    }

    func testANestedBackButtonIsReportedAndItsSiblingsKeepTheirIdentity() {
        let bar = FakeNode(
            nodeIdentifier: "Detail",
            nodeChildren: [FakeNode(nodeIsBackButton: true), FakeNode(nodeLabel: "Back")]
        )

        XCTAssertEqual(flatten([bar]).map(\.identifier), ["Detail", BackButton.identifier, nil])
    }

    func testTwoBackButtonsStayTwoMatchesSoTheSelectorFailsAsAmbiguous() {
        let out = flatten([FakeNode(nodeIsBackButton: true), FakeNode(nodeIsBackButton: true)])

        XCTAssertEqual(out.filter { $0.identifier == BackButton.identifier }.count, 2)
    }
}
