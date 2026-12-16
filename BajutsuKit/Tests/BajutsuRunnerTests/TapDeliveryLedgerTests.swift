import XCTest

@testable import BajutsuRunner

/// A fast route's ledger window (BE-0409 over BE-0462): the host judges a window with a fence as a
/// touch the system received, so only a touch the route actually sent may close with one.
internal final class TapDeliveryLedgerTests: XCTestCase {
    private func ledger() -> (SynthesisLedger, MarkerSink) {
        let sink = MarkerSink()
        return (SynthesisLedger(nonce: "n") { sink.write($0) }, sink)
    }

    internal func testADeliveredTapClosesItsWindowWithAFenceAndCountsAsTheActuation() {
        let (ledger, sink) = self.ledger()
        let (delivery, synthesisId) = ledger.collect { ledger.markDelivery { .delivered } }
        XCTAssertEqual(delivery, .delivered)
        XCTAssertEqual(synthesisId, "n/1")
        XCTAssertEqual(
            sink.lines,
            ["bajutsu.synthesis begin n/1", "bajutsu.synthesis end n/1", "bajutsu.synthesis fence n/1"]
        )
    }

    internal func testATapTheRouteDidNotSendClosesAsAbortedAndCountsAsNoActuation() {
        for refused: TapDelivery in [.outOfReach("a system alert is in front"), .failed("no event")] {
            let (ledger, sink) = self.ledger()
            let (delivery, synthesisId) = ledger.collect { ledger.markDelivery { refused } }
            XCTAssertEqual(delivery, refused)
            XCTAssertNil(synthesisId, "a refused tap must not be reported against a window")
            XCTAssertEqual(sink.lines, ["bajutsu.synthesis begin n/1", "bajutsu.synthesis abort n/1"])
        }
    }

    internal func testTheFallbackRouteAfterARefusalIsTheOneReported() {
        let (ledger, _) = self.ledger()
        let (_, synthesisId) = ledger.collect { () -> TapDelivery in
            _ = ledger.markDelivery { .outOfReach("keyboard") }
            return ledger.markDelivery { .delivered }
        }
        XCTAssertEqual(synthesisId, "n/2")
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
