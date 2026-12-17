import XCTest

@testable import BajutsuRunner

/// The BE-0409 executor's waits over the fake provider.
internal final class StepExecutorWaitTests: XCTestCase {
    private let provider: FakeElementProvider = .init()

    internal func testWaitForSucceedsOnThePollTheElementAppears() {
        let fake: FakeElementProvider = self.provider
        fake.beforeQueryElements = {
            // `queryElementsCalls` counts after this hook, so the third read is the one it sees at 2.
            if fake.queryElementsCalls == 2 {
                fake.elementsToReturn = [stepElement("ready")]
            }
        }

        var sleeps: [Double] = []
        var executor: StepExecutor = directExecutor(fake)
        executor.sleep = { sleeps.append($0) }

        let outcomes: [StepOutcome] = executor.run([waitStep(.for, "ready", timeoutMs: 5_000)])

        XCTAssertEqual(outcomes.map(\.status), [.ok])
        XCTAssertEqual(outcomes[0].timing.polls, 3)
        // Only the cadence's remainder after each read is slept, and never after the deciding read.
        XCTAssertEqual(sleeps.count, 2)
        XCTAssertTrue(sleeps.allSatisfy { $0 > 0 && $0 <= 0.035 }, "\(sleeps)")
    }

    internal func testWaitForTimesOutAtItsOwnDeadline() {
        let outcomes: [StepOutcome] = directExecutor(self.provider).run([waitStep(.for, "never", timeoutMs: 120)])

        XCTAssertEqual(outcomes.map(\.status), [.timeout])
        XCTAssertEqual(outcomes[0].message, "wait timeout: for id=never (0.12s)")
        XCTAssertGreaterThanOrEqual(outcomes[0].timing.totalMs, 120)
        XCTAssertGreaterThan(outcomes[0].timing.polls, 1)
    }

    internal func testWaitGoneHoldsOnceTheElementLeaves() {
        self.provider.elementsToReturn = [stepElement("spinner")]
        let fake: FakeElementProvider = self.provider
        fake.beforeQueryElements = {
            if fake.queryElementsCalls == 1 {
                fake.elementsToReturn = []
            }
        }

        XCTAssertEqual(
            directExecutor(fake).run([waitStep(.gone, "spinner", timeoutMs: 2_000)]).map(\.status),
            [.ok]
        )
    }

    internal func testScreenChangedComparesAgainstTheTreeAtWaitStart() {
        self.provider.elementsToReturn = [stepElement("a")]
        let fake: FakeElementProvider = self.provider
        fake.beforeQueryElements = {
            if fake.queryElementsCalls == 2 {
                fake.elementsToReturn = [stepElement("b")]
            }
        }

        let outcomes: [StepOutcome] = directExecutor(fake).run([waitStep(.screenChanged, timeoutMs: 2_000)])

        XCTAssertEqual(outcomes.map(\.status), [.ok])
        XCTAssertEqual(outcomes[0].timing.polls, 3)
    }

    internal func testSettledNeedsTwoUnchangedReadsAndPassesAtItsDeadline() {
        self.provider.elementsToReturn = [stepElement("a")]
        let settled: [StepOutcome] = directExecutor(self.provider).run([waitStep(.settled, timeoutMs: 2_000)])
        XCTAssertEqual(settled.map(\.status), [.ok])
        XCTAssertEqual(settled[0].timing.polls, 3)

        // An empty tree never settles, and a settle that runs out its deadline still passes (host rule).
        self.provider.elementsToReturn = []
        XCTAssertEqual(
            directExecutor(self.provider).run([waitStep(.settled, timeoutMs: 100)]).map(\.status),
            [.ok]
        )
    }

    internal func testScreenChangedSeesAnNFDRespellingAsAChange() {
        let spellings: [ElementSnapshot] = ["caf\u{E9}", "cafe\u{301}"].map { label in
            ElementSnapshot(
                identifier: "t",
                label: label,
                value: nil,
                traits: [],
                frame: (0, 0, 1, 1),
                backingElement: NSObject()
            )
        }
        self.provider.elementsToReturn = [spellings[0]]
        var reads: Int = 0
        let fake: FakeElementProvider = self.provider
        fake.beforeQueryElements = {
            reads += 1
            if reads > 1 {
                fake.elementsToReturn = [spellings[1]]
            }
        }

        let outcomes: [StepOutcome] = directExecutor(fake).run([waitStep(.screenChanged, timeoutMs: 500)])

        XCTAssertEqual(outcomes.map(\.status), [.ok])
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
