import XCTest
@testable import BajutsuRunner

/// A fast route's ledger window (BE-0409 over BE-0462): the host judges a window with a fence as a
/// touch the system received, so only a touch the route actually sent may close with one.
final class TapDeliveryLedgerTests: XCTestCase {
    private final class Lines: @unchecked Sendable {
        private let lock = NSLock()
        private var _all: [String] = []
        var all: [String] {
            lock.lock()
            defer { lock.unlock() }
            return _all
        }
        func append(_ line: String) {
            lock.lock()
            _all.append(line)
            lock.unlock()
        }
    }

    private func ledger() -> (SynthesisLedger, Lines) {
        let lines = Lines()
        return (SynthesisLedger(nonce: "n", sink: { lines.append($0) }), lines)
    }

    func testADeliveredTapClosesItsWindowWithAFenceAndCountsAsTheActuation() {
        let (ledger, lines) = ledger()
        let (delivery, id) = ledger.collect { ledger.markDelivery { .delivered } }
        XCTAssertEqual(delivery, .delivered)
        XCTAssertEqual(id, "n/1")
        XCTAssertEqual(lines.all, ["bajutsu.synthesis begin n/1", "bajutsu.synthesis end n/1", "bajutsu.synthesis fence n/1"])
    }

    func testATapTheRouteDidNotSendClosesAsAbortedAndCountsAsNoActuation() {
        for refused: TapDelivery in [.outOfReach("a system alert is in front"), .failed("no event")] {
            let (ledger, lines) = ledger()
            let (delivery, id) = ledger.collect { ledger.markDelivery { refused } }
            XCTAssertEqual(delivery, refused)
            XCTAssertNil(id, "a refused tap must not be reported against a window")
            XCTAssertEqual(lines.all, ["bajutsu.synthesis begin n/1", "bajutsu.synthesis abort n/1"])
        }
    }

    func testTheFallbackRouteAfterARefusalIsTheOneReported() {
        let (ledger, _) = ledger()
        let (_, id) = ledger.collect { () -> TapDelivery in
            _ = ledger.markDelivery { .outOfReach("keyboard") }
            return ledger.markDelivery { .delivered }
        }
        XCTAssertEqual(id, "n/2")
    }
}
