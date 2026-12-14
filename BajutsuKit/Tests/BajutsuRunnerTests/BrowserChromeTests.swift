import XCTest

@testable import BajutsuRunner

private func button(label: String, id: String? = nil) -> BrowserChromeFakeNode {
    BrowserChromeFakeNode(id: id, label: label, traits: ["button"])
}

/// The iOS 18 top bar: the dismiss control carries no identifier, only the localized label.
private func iOS18Tree() -> BrowserChromeFakeNode {
    BrowserChromeFakeNode(children: [
        BrowserChromeFakeNode(
            id: "BrowserView?IsPageLoaded=true",
            children: [
                BrowserChromeFakeNode(
                    id: "TopBrowserBar",
                    children: [
                        button(label: "Done"),
                        button(label: "Address", id: "URL"),
                    ]
                )
            ]
        )
    ])
}

/// The iOS 26 top bar: the platform identifies the dismiss control itself.
private func iOS26Tree() -> BrowserChromeFakeNode {
    BrowserChromeFakeNode(children: [
        BrowserChromeFakeNode(
            id: "BrowserView?IsPageLoaded=true",
            children: [
                BrowserChromeFakeNode(
                    id: "TopBrowserBar",
                    children: [
                        button(label: "Close", id: "Close"),
                        button(label: "Address", id: "URL"),
                    ]
                )
            ]
        )
    ])
}

internal final class BrowserChromeTests: XCTestCase {
    private func normalized(_ tree: BrowserChromeFakeNode) -> [ElementSnapshot] {
        normalizeBrowserChrome(
            flattenSnapshot(root: tree, in: .safariViewService),
            root: tree
        )
    }

    private func dismissControls(_ elements: [ElementSnapshot]) -> [ElementSnapshot] {
        elements.filter { $0.identifier == BrowserChrome.dismissIdentifier }
    }

    internal func testUnidentifiedDismissControlIsReportedUnderThePlatformIdentifier() {
        let elements: [ElementSnapshot] = self.normalized(iOS18Tree())

        XCTAssertEqual(self.dismissControls(elements).count, 1)
        // The localized label is left as the screen actually announces it.
        XCTAssertEqual(self.dismissControls(elements).first?.label, "Done")
    }

    internal func testTheSameSelectorAddressesTheDismissControlOnBothVersions() {
        // The point of the repair: one `id: Close` selector, two iOS versions.
        for tree in [iOS18Tree(), iOS26Tree()] {
            XCTAssertEqual(self.dismissControls(self.normalized(tree)).count, 1)
        }
    }

    internal func testAnAlreadyIdentifiedTreeIsPassedThroughUnchanged() {
        let flat: [ElementSnapshot] = flattenSnapshot(root: iOS26Tree(), in: .safariViewService)

        let out = normalizeBrowserChrome(flat, root: iOS26Tree())

        XCTAssertEqual(out.map(\.identifier), flat.map(\.identifier))
        XCTAssertEqual(out.map(\.label), flat.map(\.label))
    }

    internal func testTheRepairKeepsTheElementsOwnBackingAndEveryOtherField() {
        // Only the reported identifier moves: actuation still re-derives the control by what the
        // platform says about it, through the untouched backing.
        let tree: BrowserChromeFakeNode = iOS18Tree()
        let flat: [ElementSnapshot] = flattenSnapshot(root: tree, in: .safariViewService)
        let before: ElementSnapshot? = flat.first { $0.label == "Done" && $0.traits.contains("button") }

        let after: ElementSnapshot? = self.dismissControls(normalizeBrowserChrome(flat, root: tree)).first

        XCTAssertNotNil(before)
        XCTAssertNotNil(after)
        XCTAssertIdentical(after?.backingElement, before?.backingElement)
        XCTAssertEqual(after?.traits, before?.traits)
        XCTAssertEqual(after?.value, before?.value)
        XCTAssertNil((before?.backingElement as? PositionPathBacking)?.recorded.identifier)
    }

    internal func testASecondUnidentifiedButtonInTheBarLeavesEverythingAlone() {
        // A later iOS adding another unidentified button there must not get one of them renamed
        // into the control a scenario taps to leave the browser.
        let tree = BrowserChromeFakeNode(children: [
            BrowserChromeFakeNode(
                id: "TopBrowserBar",
                children: [
                    button(label: "Done"),
                    button(label: "Something New"),
                    button(label: "Address", id: "URL"),
                ]
            )
        ])

        XCTAssertTrue(self.dismissControls(self.normalized(tree)).isEmpty)
    }

    internal func testAnUnidentifiedNonButtonIsNotMistakenForTheDismissControl() {
        let tree = BrowserChromeFakeNode(children: [
            BrowserChromeFakeNode(
                id: "TopBrowserBar",
                children: [
                    BrowserChromeFakeNode(label: "decoration"),
                    button(label: "Address", id: "URL"),
                ]
            )
        ])

        XCTAssertTrue(self.dismissControls(self.normalized(tree)).isEmpty)
    }

    internal func testATreeWithoutATopBarIsPassedThroughUnchanged() {
        let tree = BrowserChromeFakeNode(children: [button(label: "Done")])

        XCTAssertTrue(self.dismissControls(self.normalized(tree)).isEmpty)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
