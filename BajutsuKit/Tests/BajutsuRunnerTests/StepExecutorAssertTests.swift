import XCTest

@testable import BajutsuRunner

/// The BE-0409 executor's assertions and its stop-at-first-failure rule.
internal final class StepExecutorAssertTests: XCTestCase {
    private let provider: FakeElementProvider = .init()

    private func check(_ cases: [(AssertSpec, StepStatus)]) {
        for (spec, expected) in cases {
            XCTAssertEqual(directExecutor(self.provider).runOne(.assert(spec)).status, expected, "\(spec)")
        }
    }

    internal func testExecutionStopsAtTheFirstStepThatIsNotOk() {
        self.provider.elementsToReturn = [stepElement("present")]

        let outcomes: [StepOutcome] = directExecutor(self.provider).run([
            .assert(AssertSpec(kind: .exists, selector: SelectorSpec(id: ["present"]))),
            .assert(AssertSpec(kind: .exists, selector: SelectorSpec(id: ["absent"]))),
            .type(text: "never typed"),
        ])

        XCTAssertEqual(outcomes.map(\.status), [.ok, .failed])
        XCTAssertEqual(outcomes[1].message, "expected present but was absent")
        XCTAssertTrue(self.provider.typeCalls.isEmpty)
    }

    internal func testAssertKinds() {
        self.provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "status",
                label: "Signed in",
                value: "signed-in",
                traits: ["staticText", "notEnabled"],
                frame: (0, 0, 1, 1),
                backingElement: NSObject()
            ),
            stepElement("row.1"), stepElement("row.2"),
        ]
        let status = SelectorSpec(id: ["status"])
        let rows = SelectorSpec(idMatches: ["row.*"])
        let gone = SelectorSpec(id: ["gone"])
        self.check([
            (AssertSpec(kind: .value, selector: status, text: .equals("signed-in")), .ok),
            (AssertSpec(kind: .value, selector: status, text: .equals("signed-out")), .failed),
            (AssertSpec(kind: .label, selector: status, text: .contains("Signed")), .ok),
            (AssertSpec(kind: .label, selector: status, text: .matches("^Sig.*in$")), .ok),
            (AssertSpec(kind: .count, selector: rows, count: .atLeast(2)), .ok),
            (AssertSpec(kind: .count, selector: rows, count: .equals(3)), .failed),
            (AssertSpec(kind: .disabled, selector: status), .ok),
            (AssertSpec(kind: .enabled, selector: status), .failed),
            (AssertSpec(kind: .selected, selector: status), .failed),
            (AssertSpec(kind: .exists, selector: gone, negate: true), .ok),
            (AssertSpec(kind: .value, selector: gone, text: .equals("x")), .notFound),
        ])
    }

    internal func testTextAssertionsCompareCodePointsAsTheHostDoes() {
        // An NFC "é" and an NFD "e\u{301}" are canonically equal in Swift and different on the host.
        let nfc: String = "caf\u{E9}"
        let nfd: String = "cafe\u{301}"
        self.provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "menu",
                label: "Le \(nfc) du coin",
                value: nfc,
                traits: ["staticText"],
                frame: (0, 0, 1, 1),
                backingElement: NSObject()
            )
        ]
        let menu = SelectorSpec(id: ["menu"])
        self.check([
            (AssertSpec(kind: .value, selector: menu, text: .equals(nfc)), .ok),
            (AssertSpec(kind: .value, selector: menu, text: .equals(nfd)), .failed),
            (AssertSpec(kind: .label, selector: menu, text: .contains(nfc)), .ok),
            (AssertSpec(kind: .label, selector: menu, text: .contains(nfd)), .failed),
            (AssertSpec(kind: .label, selector: menu, text: .contains("")), .ok),
        ])
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
