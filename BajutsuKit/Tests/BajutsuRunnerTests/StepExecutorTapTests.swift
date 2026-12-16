import XCTest

@testable import BajutsuRunner

/// The BE-0409 executor's taps over the fake provider.
internal final class StepExecutorTapTests: XCTestCase {
    private let provider: FakeElementProvider = .init()

    internal func testTapBySelectorActsOnTheResolvedElementAsTheHandlePathDoes() {
        let target: ElementSnapshot = stepElement("settings.open", frame: (10, 20, 100, 40))
        self.provider.elementsToReturn = [stepElement("other"), target]

        let outcomes: [StepOutcome] = directExecutor(self.provider).run([tapStep("settings.open")])

        XCTAssertEqual(outcomes.map(\.status), [.ok])
        XCTAssertEqual(self.provider.tapCalls.count, 1)
        XCTAssertIdentical(self.provider.tapCalls.first?.backingElement, target.backingElement)
        XCTAssertTrue(self.provider.tapPointCalls.isEmpty, "a tap never falls back to a coordinate")
        XCTAssertEqual(self.provider.queryElementsCalls, 1)
        XCTAssertEqual(outcomes[0].timing.polls, 1)
        XCTAssertEqual(outcomes[0].element?.identifier, "settings.open")
        XCTAssertEqual(outcomes[0].element?.frame, [10, 20, 100, 40])
        XCTAssertNil(outcomes[0].resolution)
    }

    internal func testATapResolvesAgainstTheFullTreeEvenUnderALeanTuning() {
        self.provider.elementsToReturn = [stepElement("full")]
        self.provider.resolvableElementsToReturn = [stepElement("lean")]

        let outcomes: [StepOutcome] =
            StepExecutor(actuators: .direct(self.provider, tuning: ExecutorTuning(mode: .hid)))
            .run([tapStep("full")])

        XCTAssertEqual(outcomes.map(\.status), [.ok])
        XCTAssertEqual(self.provider.queryResolvableElementsCalls, 0)
    }

    internal func testAnUnreachableElementIsNotHittableAndKeepsWhatItResolved() {
        self.provider.elementsToReturn = [stepElement("covered")]
        self.provider.tapResult = .notHittable

        let outcome: StepOutcome = directExecutor(self.provider).runOne(tapStep("covered"))

        XCTAssertEqual(outcome.status, .notHittable)
        XCTAssertEqual(outcome.element?.identifier, "covered")
    }

    internal func testTapOnAMissingElementIsNotFoundAndTapsNothing() {
        let outcomes: [StepOutcome] = directExecutor(self.provider).run([tapStep("absent")])

        XCTAssertEqual(outcomes.map(\.status), [.notFound])
        XCTAssertEqual(outcomes[0].resolution, .notFound("no match"))
        XCTAssertNil(outcomes[0].element)
        XCTAssertTrue(self.provider.tapCalls.isEmpty)
    }

    internal func testAnAmbiguousTapFailsWithItsCandidateCount() {
        // Distinct frames: identical duplicates collapse to one, as `resolve_unique` does.
        self.provider.elementsToReturn = [
            stepElement("row", frame: (0, 0, 10, 10)), stepElement("row", frame: (0, 50, 10, 10)),
        ]

        let outcomes: [StepOutcome] = directExecutor(self.provider).run([tapStep("row")])

        XCTAssertEqual(outcomes.map(\.status), [.failed])
        XCTAssertEqual(outcomes[0].resolution, .ambiguous(count: 2))
        XCTAssertTrue(self.provider.tapCalls.isEmpty)
    }

    internal func testTheReplyCarriesWhatTheHostRaisesFrom() {
        let resolved = ResolvableElement(
            identifier: "a",
            label: "A",
            value: nil,
            traits: ["button"],
            frame: [1, 2, 3, 4]
        )
        let reply: Components.Schemas.ScenarioReply = ScenarioEndpoint.reply(
            [
                StepOutcome(status: .ok, message: nil, timing: StepTiming(), element: resolved, synthesisId: "n/1"),
                StepOutcome(status: .failed, message: "x", timing: StepTiming(), resolution: .ambiguous(count: 3)),
            ],
            queueMs: 0,
            totalMs: 0
        )

        XCTAssertEqual(reply.results[0].element?.identifier, "a")
        XCTAssertEqual(reply.results[0].element?.frame, [1, 2, 3, 4])
        XCTAssertNil(reply.results[0].element?.value)
        XCTAssertEqual(reply.results[0].synthesisId, "n/1")
        XCTAssertEqual(reply.results[1].resolution?.kind, .ambiguous)
        XCTAssertEqual(reply.results[1].resolution?.candidates, 3)
        XCTAssertEqual(
            ScenarioEndpoint.wireResolution(.notFound("index 4 is out of range for 2 candidates")).message,
            "index 4 is out of range for 2 candidates"
        )
        XCTAssertEqual(ScenarioEndpoint.wireResolution(.invalidPattern("(")).kind, .invalidPattern)
        XCTAssertEqual(reply.labels, [])
        XCTAssertEqual(reply.unmatched, [])
    }

    internal func testADoubleTapAndALongPressReachTheProviderWithTheirCountAndHold() {
        self.provider.elementsToReturn = [stepElement("button")]

        let outcomes: [StepOutcome] = directExecutor(self.provider).run([
            .tap(selector: SelectorSpec(id: ["button"]), taps: 2, duration: 0),
            .tap(selector: SelectorSpec(id: ["button"]), taps: 1, duration: 0.8),
        ])

        XCTAssertEqual(outcomes.map(\.status), [.ok, .ok])
        XCTAssertEqual(self.provider.tapCalls.map(\.taps), [2, 1])
        XCTAssertEqual(self.provider.tapCalls.map(\.duration), [0, 0.8])
    }

    internal func testATapAlwaysReadsAfreshEvenRightAfterAWaitsRead() {
        self.provider.elementsToReturn = [stepElement("ready"), stepElement("next", frame: (0, 40, 20, 20))]
        let outcomes: [StepOutcome] = directExecutor(self.provider).run([
            waitStep(.for, "ready", timeoutMs: 1_000),
            tapStep("next"),
        ])

        XCTAssertEqual(outcomes.map(\.status), [.ok, .ok])
        XCTAssertEqual(self.provider.queryElementsCalls, 2)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
