import XCTest

@testable import BajutsuRunner

/// The executor's tuning per tap synthesis mode.
internal final class StepExecutorTuningTests: XCTestCase {
    private let provider: FakeElementProvider = .init()

    internal func testTheFastPollCadenceAppliesOnlyInsideItsWindowAfterAnActuation() {
        let fake: FakeElementProvider = self.provider
        fake.elementsToReturn = [stepElement("a")]
        fake.beforeQueryElements = {
            if fake.queryElementsCalls == 4 {
                fake.elementsToReturn = [stepElement("a"), stepElement("b")]
            }
        }
        var clock: UInt64 = 0
        var sleeps: [Double] = []
        var executor: StepExecutor = directExecutor(fake)
        executor.now = { clock }
        executor.sleep = { seconds in
            sleeps.append(seconds)
            clock += UInt64(seconds * 1e9)
        }
        executor.tuning.fastPollInterval = 0.005
        executor.tuning.fastPollWindowMs = 8

        let outcomes: [StepOutcome] = executor.run([tapStep("a"), waitStep(.for, "b", timeoutMs: 1_000)])

        XCTAssertEqual(outcomes.map(\.status), [.ok, .ok])
        // Two reads inside the 8 ms window poll at 5 ms; the next falls back to the 35 ms cadence.
        XCTAssertEqual(sleeps, [0.005, 0.005, 0.035])
    }

    internal func testPublicKeepsTodaysExecutorAndEveryOtherModeTunesTogether() {
        XCTAssertEqual(ExecutorTuning(mode: .public), ExecutorTuning())
        XCTAssertFalse(ExecutorTuning().leanRead)
        XCTAssertNil(ExecutorTuning().fastPollInterval)
        for mode in [TapSynthesisMode.hid, .inApp] {
            let tuning = ExecutorTuning(mode: mode)
            XCTAssertTrue(tuning.leanRead, "\(mode)")
            XCTAssertEqual(tuning.fastPollInterval, 0.005, "\(mode)")
            XCTAssertEqual(tuning.fastPollWindowMs, 1_000, "\(mode)")
        }
    }

    internal func testALeanTuningReadsTheResolvableTreeAndPublicReadsTheFullOne() {
        self.provider.elementsToReturn = [stepElement("a")]
        self.provider.resolvableElementsToReturn = [stepElement("lean")]

        let full: [StepOutcome] = directExecutor(self.provider).run([waitStep(.for, "a", timeoutMs: 100)])
        let lean: [StepOutcome] =
            StepExecutor(actuators: .direct(self.provider, tuning: ExecutorTuning(mode: .hid)))
            .run([waitStep(.for, "lean", timeoutMs: 100)])

        XCTAssertEqual(full.map(\.status), [.ok])
        XCTAssertEqual(lean.map(\.status), [.ok])
        XCTAssertEqual(self.provider.queryResolvableElementsCalls, 1)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
