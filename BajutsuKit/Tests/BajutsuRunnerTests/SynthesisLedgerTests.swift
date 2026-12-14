import ObjCExceptionCatcher
import XCTest

@testable import BajutsuRunner

/// The touch-synthesis markers and the ids the runner reports against them (BE-0462 Unit 2): the host can only
/// attribute a dropped touch to the request that made it if every reply names the window its touch was marked in, and
/// no other.
internal final class SynthesisLedgerTests: XCTestCase {
    private static let notifications = InterruptionRule(
        identify: ["Allow", "Don’t Allow"],
        tap: "Don’t Allow",
        surface: .native
    )

    private let sink: MarkerSink = .init()
    private lazy var ledger: SynthesisLedger = .init(nonce: "n0") { [sink] in sink.write($0) }

    // MARK: - Markers

    internal func testEachSynthesisIsBracketedByBeginEndAndFenceUnderItsOwnId() {
        let first: (value: (), id: String) = ledger.mark { sink.write("touch") }
        let second: (value: (), id: String) = ledger.mark(noTouch)
        XCTAssertEqual(first.id, "n0/1")
        XCTAssertEqual(second.id, "n0/2")
        XCTAssertEqual(
            sink.lines,
            [
                "bajutsu.synthesis begin n0/1", "touch",
                "bajutsu.synthesis end n0/1", "bajutsu.synthesis fence n0/1",
                "bajutsu.synthesis begin n0/2",
                "bajutsu.synthesis end n0/2", "bajutsu.synthesis fence n0/2",
            ]
        )
    }

    internal func testTheServingMarkerCarriesTheNonce() {
        ledger.announceServing()
        XCTAssertEqual(sink.lines, ["bajutsu.synthesis serving n0"])
    }

    internal func testTwoRunnersDrawDifferentNoncesSoTheirIdsNeverCollide() {
        // A respawned runner restarts its counter at 1 in the same device session's stream.
        let ids: [String] = (0..<8).map { _ in SynthesisLedger { _ in _ = () }.mark(noTouch).id }
        XCTAssertEqual(Set(ids).count, ids.count)
        XCTAssertTrue(ids.allSatisfy { $0.hasSuffix("/1") })
    }

    internal func testASwiftThrowClosesItsOwnWindowWithAnAbort() {
        struct Refused: Error {}
        XCTAssertThrowsError(try ledger.mark { throw Refused() })
        XCTAssertNil(ledger.collect(noTouch).synthesisId)
        ledger.abandonOpenWindows()
        XCTAssertEqual(sink.lines, ["bajutsu.synthesis begin n0/1", "bajutsu.synthesis abort n0/1"])
    }

    internal func testATouchCutShortByARaiseIsClosedWithAnAbortInnermostFirst() {
        try? ObjCExceptionCatcher.catchException {
            ledger.mark {
                ledger.mark(actuation: false) {
                    NSException(name: .genericException, reason: "No matches found").raise()
                }
            }
        }
        ledger.abandonOpenWindows()
        XCTAssertEqual(
            sink.lines,
            [
                "bajutsu.synthesis begin n0/1", "bajutsu.synthesis begin n0/2",
                "bajutsu.synthesis abort n0/2", "bajutsu.synthesis abort n0/1",
            ]
        )
        // Nothing is left open to abort twice, and a completed window is never aborted.
        ledger.mark(noTouch)
        ledger.abandonOpenWindows()
        XCTAssertFalse(sink.lines.dropFirst(4).contains { $0.contains("abort") })
    }

    // MARK: - Collection

    internal func testCollectReportsTheLastActuationAndNilWhenNoneRan() {
        XCTAssertNil(ledger.collect(noTouch).synthesisId)
        let retried: (value: (), synthesisId: String?) = ledger.collect {
            ledger.mark(noTouch)
            ledger.mark(noTouch)
        }
        XCTAssertEqual(retried.synthesisId, "n0/2")
    }

    internal func testAMonitorTouchInsideARequestIsNeverTheRequestsOwnSynthesis() {
        let outcome: (value: (value: (value: (), id: String), id: String), synthesisId: String?) = ledger.collect {
            ledger.mark {
                ledger.mark(actuation: false, noTouch)
            }
        }
        XCTAssertEqual(outcome.synthesisId, "n0/1")
        let alone: (value: (value: (), id: String), synthesisId: String?) = ledger.collect {
            ledger.mark(actuation: false, noTouch)
        }
        XCTAssertNil(alone.synthesisId)
    }

    internal func testANestedCollectionLeavesTheOuterOneAsItFoundIt() {
        let outer: (value: String?, synthesisId: String?) = ledger.collect { () -> String? in
            ledger.mark(noTouch)
            return ledger.collect { ledger.mark(noTouch) }.synthesisId
        }
        XCTAssertEqual(outer.value, "n0/2")
        XCTAssertEqual(outer.synthesisId, "n0/1")
    }

    // MARK: - Interruption records

    internal func testAnAnsweredShowingCarriesTheIdOfEveryPressBeforeTheDrain() {
        let store = InterruptionPolicyStore()
        store.recordMonitorPress(Self.notifications, alert: ["Allow"], synthesisId: "n0/1")
        store.recordMonitorPress(Self.notifications, alert: ["Allow"], synthesisId: "n0/2")
        let drained: InterruptionRecords = store.drain()
        XCTAssertEqual(drained.tapped, ["Don’t Allow"])
        XCTAssertEqual(drained.tappedSynthesisIds, [["n0/1", "n0/2"]])

        // The entry left with the drain, so a later re-press has nothing to extend and adds nothing.
        store.recordMonitorPress(Self.notifications, alert: ["Allow"], synthesisId: "n0/3")
        XCTAssertEqual(store.drain(), InterruptionRecords())
    }

    internal func testAPolicyPushInsideAScenarioLeavesARePressNoStaleEntryToExtend() {
        let store = InterruptionPolicyStore()
        let policy = InterruptionPolicy(rules: [Self.notifications], governs: true)
        store.recordMonitorPress(Self.notifications, alert: ["Allow"], synthesisId: "n0/1")
        // Replaces the records but keeps the memo, whose entry index now points into nothing.
        store.setPolicy(policy, scenarioStart: false)
        store.record("Not Now", synthesisIds: ["n0/2"])
        store.recordMonitorPress(Self.notifications, alert: ["Allow"], synthesisId: "n0/3")
        XCTAssertEqual(store.drain().tappedSynthesisIds, [["n0/2"]])

        // A scenario-start push clears the memo, so the showing is a new answer with its own entry.
        store.recordMonitorPress(Self.notifications, alert: ["Allow"], synthesisId: "n0/4")
        store.setPolicy(policy, scenarioStart: true)
        store.recordMonitorPress(Self.notifications, alert: ["Allow"], synthesisId: "n0/5")
        let drained: InterruptionRecords = store.drain()
        XCTAssertEqual(drained.tapped, ["Don’t Allow"])
        XCTAssertEqual(drained.tappedSynthesisIds, [["n0/5"]])
    }

    internal func testTheIdArraysStayParallelToTheEntriesTheyDescribe() {
        let store = InterruptionPolicyStore()
        store.record("Not Now")
        store.recordMonitorPress(Self.notifications, alert: ["Allow"], synthesisId: "n0/4")
        store.recordBanner("Reminder", synthesisIds: ["n0/5"])
        store.recordBanner("Went by itself")
        let drained: InterruptionRecords = store.drain()
        XCTAssertEqual(drained.tappedSynthesisIds, [[], ["n0/4"]])
        XCTAssertEqual(drained.banners, ["Reminder", "Went by itself"])
        XCTAssertEqual(drained.bannerSynthesisIds, [["n0/5"], []])
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
