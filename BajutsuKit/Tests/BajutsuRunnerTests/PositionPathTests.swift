import XCTest

@testable import BajutsuRunner

internal final class PositionPathTests: XCTestCase {
    private func backing(_ snapshot: ElementSnapshot) -> PositionPathBacking {
        guard let found = snapshot.backingElement as? PositionPathBacking else {
            fatalError("expected PositionPathBacking, got \(snapshot.backingElement)")
        }
        return found
    }

    internal func testFlattenIsPreOrderWithRootRelativePaths() {
        // root -> [A -> [A1], B]; the root itself is excluded, matching descendants(matching:.any).
        let tree = PositionPathFakeNode(children: [
            PositionPathFakeNode(id: "A", children: [PositionPathFakeNode(id: "A1")]),
            PositionPathFakeNode(id: "B"),
        ])

        let flat: [ElementSnapshot] = flattenSnapshot(root: tree)

        XCTAssertEqual(flat.map(\.identifier), ["A", "A1", "B"])
        XCTAssertEqual(flat.map { self.backing($0).path }, [[0], [0, 0], [1]])
    }

    internal func testFlattenCopiesNormalizedFieldsAndRecordsThem() {
        let tree = PositionPathFakeNode(children: [
            PositionPathFakeNode(id: "id", label: "Label", value: "v", traits: ["button"], frame: (1, 2, 3, 4))
        ])

        let element: ElementSnapshot = flattenSnapshot(root: tree)[0]

        XCTAssertEqual(element.identifier, "id")
        XCTAssertEqual(element.label, "Label")
        XCTAssertEqual(element.value, "v")
        XCTAssertEqual(element.traits, ["button"])
        XCTAssertEqual(element.frame.x, 1)
        XCTAssertEqual(element.frame.height, 4)

        let recorded: RecordedAttributes = self.backing(element).recorded
        XCTAssertEqual(recorded.identifier, "id")
        XCTAssertEqual(recorded.label, "Label")
        XCTAssertEqual(recorded.value, "v")
        XCTAssertEqual(recorded.traits, ["button"])
        XCTAssertEqual(recorded.frame.width, 3)
    }

    internal func testFlattenMarksElementsWithADistinctTwin() {
        // Two identical "Delete" rows at different frames are two controls: neither may be recovered by
        // identity once the other is gone.
        let tree = PositionPathFakeNode(children: [
            PositionPathFakeNode(id: "d", label: "Delete", value: nil, traits: ["button"], frame: (0, 0, 10, 10)),
            PositionPathFakeNode(id: "d", label: "Delete", value: nil, traits: ["button"], frame: (0, 50, 10, 10)),
            PositionPathFakeNode(id: "solo", label: "Solo", value: nil, traits: ["button"], frame: (0, 90, 10, 10)),
        ])

        let flat: [ElementSnapshot] = flattenSnapshot(root: tree)

        XCTAssertEqual(flat.map { self.backing($0).hasDistinctTwin }, [true, true, false])
    }

    internal func testFlattenTreatsADuplicateRegistrationAsNoTwin() {
        // One control reported twice at one frame (an alert button) is recoverable by identity.
        let tree = PositionPathFakeNode(children: [
            PositionPathFakeNode(id: "ok", label: "OK", value: nil, traits: ["button"], frame: (0, 0, 10, 10)),
            PositionPathFakeNode(id: "ok", label: "OK", value: nil, traits: ["button"], frame: (0, 0, 10, 10)),
        ])

        let flat: [ElementSnapshot] = flattenSnapshot(root: tree)

        XCTAssertEqual(flat.map { self.backing($0).hasDistinctTwin }, [false, false])
    }

    internal func testFlattenMarksATwinThatDisagreesOnValue() {
        // One frame, two values: `resolvableMatchingIndex` reads that disagreement as two controls, so
        // the flag follows value as well as frame.
        let tree = PositionPathFakeNode(children: [
            PositionPathFakeNode(id: "f", label: "Amount", value: "1", traits: ["textField"], frame: (0, 0, 10, 10)),
            PositionPathFakeNode(id: "f", label: "Amount", value: "2", traits: ["textField"], frame: (0, 0, 10, 10)),
        ])

        let flat: [ElementSnapshot] = flattenSnapshot(root: tree)

        XCTAssertEqual(flat.map { self.backing($0).hasDistinctTwin }, [true, true])
    }

    internal func testFlattenMarksTwinsWhoseFramesDifferByUnderAPoint() {
        // Both frames come from one snapshot, so a sub-point gap is two places, not one control.
        let tree = PositionPathFakeNode(children: [
            PositionPathFakeNode(id: "d", label: "Delete", value: nil, traits: ["button"], frame: (0, 0, 10, 10)),
            PositionPathFakeNode(id: "d", label: "Delete", value: nil, traits: ["button"], frame: (0, 0.5, 10, 10)),
        ])

        let flat: [ElementSnapshot] = flattenSnapshot(root: tree)

        XCTAssertEqual(flat.map { self.backing($0).hasDistinctTwin }, [true, true])
    }

    internal func testFlattenDefaultsEveryBackingToTheAppRoot() {
        let tree = PositionPathFakeNode(children: [
            PositionPathFakeNode(id: "A", children: [PositionPathFakeNode(id: "A1")])
        ])

        let flat: [ElementSnapshot] = flattenSnapshot(root: tree)

        XCTAssertTrue(flat.allSatisfy { self.backing($0).root == .app })
    }

    internal func testFlattenRecordsTheRootTheTreeWasReadFrom() {
        // The browser's tree comes from com.apple.SafariViewService, and every element off it has to
        // say so — actuation re-derives the path against that same handle (BE-0396).
        let tree = PositionPathFakeNode(children: [
            PositionPathFakeNode(id: "Close", children: [PositionPathFakeNode(id: "URL")])
        ])

        let flat: [ElementSnapshot] = flattenSnapshot(root: tree, in: .safariViewService)

        XCTAssertEqual(flat.map(\.identifier), ["Close", "URL"])
        XCTAssertTrue(flat.allSatisfy { self.backing($0).root == .safariViewService })
    }

    internal func testFlattenPrunesTheMatchedNodeAndItsDescendants() {
        // The app's own snapshot mirrors the browser subtree through iOS 18; it is pruned there so
        // the copy read from the service root is the only one reported (BE-0396).
        let tree = PositionPathFakeNode(children: [
            PositionPathFakeNode(id: "A"),
            PositionPathFakeNode(id: "BrowserView?IsPageLoaded=true", children: [PositionPathFakeNode(id: "Close")]),
            PositionPathFakeNode(id: "B"),
        ])

        let flat: [ElementSnapshot] = flattenSnapshot(root: tree) { ($0.nodeIdentifier ?? "").hasPrefix("BrowserView") }

        XCTAssertEqual(flat.map(\.identifier), ["A", "B"])
    }

    internal func testPruningLeavesSurvivingSiblingsOnTheirOriginalPaths() {
        // A pruned child still consumes its index, so a live re-derivation of a later sibling
        // descends the same child indices the untouched tree would have given it.
        let tree = PositionPathFakeNode(children: [
            PositionPathFakeNode(id: "A"),
            PositionPathFakeNode(id: "drop", children: [PositionPathFakeNode(id: "dropped")]),
            PositionPathFakeNode(id: "B", children: [PositionPathFakeNode(id: "B1")]),
        ])

        let flat: [ElementSnapshot] = flattenSnapshot(root: tree) { $0.nodeIdentifier == "drop" }

        XCTAssertEqual(flat.map(\.identifier), ["A", "B", "B1"])
        XCTAssertEqual(flat.map { self.backing($0).path }, [[0], [2], [2, 0]])
    }

    internal func testEmptyTreeFlattensToNothing() {
        XCTAssertTrue(flattenSnapshot(root: PositionPathFakeNode()).isEmpty)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
