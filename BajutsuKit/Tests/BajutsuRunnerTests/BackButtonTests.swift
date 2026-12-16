import XCTest

@testable import BajutsuRunner

internal final class BackButtonTests: XCTestCase {
    private func flatten(_ children: [BackButtonFakeNode]) -> [ElementSnapshot] {
        let root = BackButtonFakeNode(nodeChildren: children)
        return normalizeBackButton(flattenSnapshot(root: root), root: root)
    }

    internal func testReadsTheBackButtonTraitFromTheRawMask() {
        // The masks measured on iOS 18.6: a back button, then an app's own bar button.
        XCTAssertTrue(BackButton.isMarked(rawTraits: 0x2_0800_0001))
        XCTAssertFalse(BackButton.isMarked(rawTraits: 0x2_0000_0001))
    }

    internal func testAnUnidentifiedBackButtonIsReportedUnderThePlatformID() {
        let out: [ElementSnapshot] = self.flatten([BackButtonFakeNode(nodeLabel: "Home", nodeIsBackButton: true)])

        XCTAssertEqual(out.map(\.identifier), [BackButton.identifier])
        XCTAssertEqual(out.map(\.label), ["Home"])
    }

    internal func testTheTapTimeRecordKeepsTheNativeIdentity() {
        let out: [ElementSnapshot] = self.flatten([BackButtonFakeNode(nodeLabel: "Home", nodeIsBackButton: true)])

        let backing: PositionPathBacking? = out.first?.backingElement as? PositionPathBacking
        XCTAssertNotNil(backing)
        XCTAssertNil(backing?.recorded.identifier)
    }

    internal func testALookalikeWithoutTheTraitStaysUnidentified() {
        let out: [ElementSnapshot] = self.flatten([BackButtonFakeNode(nodeLabel: "Back")])

        XCTAssertEqual(out.map(\.identifier), [nil])
    }

    internal func testAnIdentifierTheNodeAlreadyHasWins() {
        let out: [ElementSnapshot] = self.flatten([
            BackButtonFakeNode(nodeIdentifier: "app.back", nodeIsBackButton: true)
        ])

        XCTAssertEqual(out.map(\.identifier), ["app.back"])
    }

    internal func testANestedBackButtonIsReportedAndItsSiblingsKeepTheirIdentity() {
        let bar = BackButtonFakeNode(
            nodeIdentifier: "Detail",
            nodeChildren: [BackButtonFakeNode(nodeIsBackButton: true), BackButtonFakeNode(nodeLabel: "Back")]
        )

        XCTAssertEqual(self.flatten([bar]).map(\.identifier), ["Detail", BackButton.identifier, nil])
    }

    internal func testTwoBackButtonsStayTwoMatchesSoTheSelectorFailsAsAmbiguous() {
        let out: [ElementSnapshot] = self.flatten([
            BackButtonFakeNode(nodeIsBackButton: true), BackButtonFakeNode(nodeIsBackButton: true),
        ])

        XCTAssertEqual(out.filter { $0.identifier == BackButton.identifier }.count, 2)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
