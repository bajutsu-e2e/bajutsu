import XCTest

@testable import BajutsuRunner

internal final class PhaseLogTests: XCTestCase {
    /// A clock that advances by a millisecond each time it is read.
    private final class Ticks: @unchecked Sendable {
        private var value: UInt64 = 0

        func next() -> UInt64 {
            self.value += 1_000_000
            return self.value
        }

        deinit {
            // Declared for `required_deinit`; there is nothing to release by hand.
        }
    }

    internal func testCollectReportsEachPhaseAndTheRemainder() {
        let ticks = Ticks()
        let log = PhaseLog { ticks.next() }
        let report = PhaseReport()

        log.collect(into: report, remainder: "resolve") {
            log.measure("synthesis", noTouch)
        }

        XCTAssertEqual(report.phases, ["synthesis": 1, "resolve": 2])
        XCTAssertEqual(report.headerValue, "resolve=2.000,synthesis=1.000")
    }

    internal func testACollectionDropsPhasesMeasuredBeforeIt() {
        let log = PhaseLog()
        let report = PhaseReport()
        log.measure("stray", noTouch)

        log.collect(into: report, remainder: nil, noTouch)

        XCTAssertNil(report.headerValue)
    }

    internal func testANestedCollectionLeavesTheOuterPhases() {
        let ticks = Ticks()
        let log = PhaseLog { ticks.next() }
        let outer = PhaseReport()
        let inner = PhaseReport()

        log.collect(into: outer, remainder: nil) {
            log.measure("synthesis", noTouch)
            log.collect(into: inner, remainder: nil, noTouch)
        }

        XCTAssertEqual(outer.phases, ["synthesis": 1])
    }

    internal func testAScreenshotReplyCarriesThePhaseHeader() throws {
        let transport = LegacyBackedTransport()
        try APIHandler(provider: FakeElementProvider()).registerHandlers(on: transport)

        let response: HTTPResponse? = self.reply(
            from: transport,
            to: HTTPRequest(method: "GET", path: "/screenshot", body: nil)
        )

        let header: String = response?.headers[PhaseReport.headerName] ?? ""
        XCTAssertTrue(header.contains("grab="), header)
    }

    internal func testATapReplyCarriesThePhaseHeader() throws {
        let provider = FakeElementProvider()
        provider.ledger = .shared
        let transport = LegacyBackedTransport()
        try APIHandler(provider: provider).registerHandlers(on: transport)

        let response: HTTPResponse? = self.reply(
            from: transport,
            to: HTTPRequest(method: "POST", path: "/tap", body: Data(#"{"point":[1,2]}"#.utf8))
        )

        XCTAssertEqual(response?.statusCode, HTTPStatusCode.success)
        let header: String = response?.headers[PhaseReport.headerName] ?? ""
        for phase in ["ledger_log=", "resolve=", "synthesis="] {
            XCTAssertTrue(header.contains(phase), header)
        }
    }

    internal func testAPressInsideATouchAddsNoPhaseOfItsOwn() {
        let ledger = SynthesisLedger(nonce: "n") { _ in
            // The marker lines are not under test.
        }
        let report = PhaseReport()

        PhaseLog.shared.collect(into: report, remainder: nil) {
            _ = ledger.mark(actuation: false, noTouch)
        }

        XCTAssertNil(report.headerValue)
    }

    /// Asks off the main thread, which has to spin for the operation's `DispatchQueue.main.sync`.
    private func reply(from transport: LegacyBackedTransport, to request: HTTPRequest) -> HTTPResponse? {
        let replied = XCTestExpectation(description: "the request was answered")
        var response: HTTPResponse?
        DispatchQueue.global().async {
            response = transport.respond(to: request)
            replied.fulfill()
        }
        self.wait(for: [replied], timeout: 10)
        return response
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
