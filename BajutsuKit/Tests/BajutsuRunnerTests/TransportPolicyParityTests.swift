import Foundation
import XCTest

@testable import BajutsuRunner

/// The interruption-policy routes over the live server (BE-0406).
internal final class TransportPolicyParityTests: XCTestCase {
    private let harness: TransportHarness = .init()

    override internal func setUpWithError() throws {
        try super.setUpWithError()
        try self.harness.start()
    }

    override internal func tearDown() {
        self.harness.stop()
        super.tearDown()
    }

    internal func testInterruptionPolicyPairServesIdenticallyOverTheWire() throws {
        // The `Router` half of this pair is hand-written rather than generated, so nothing else
        // holds the two stacks to the same answer for it. The policy the driver pushes decides
        // which button an interrupting alert receives, and a stack that quietly disagreed would
        // hand the next prompt back to XCUITest's own default handler.
        let policy: [String: Any] = [
            "rules": [["identify": ["Allow", "Don't Allow"], "tap": "Don't Allow"]],
            "governs": true,
        ]
        try self.harness.assertSame(
            try self.harness.wire("POST", "/interruptionPolicy", json: policy),
            try self.harness.reference("POST", "/interruptionPolicy", json: policy),
            "/interruptionPolicy"
        )
        try self.harness.assertSame(
            try self.harness.wire("POST", "/interruptionPolicy/drain", json: [:]),
            try self.harness.reference("POST", "/interruptionPolicy/drain", json: [:]),
            "/interruptionPolicy/drain"
        )
    }

    internal func testInterruptionPolicyDrainReportsWhatTheMonitorTapped() throws {
        // The drain is the only way a prompt answered at interruption time reaches the report, so an
        // empty drain and a lost one look alike from the driver — this pins that what the monitor
        // records comes back, once, and that a second drain is empty.
        InterruptionPolicyStore.shared.setPolicy(InterruptionPolicy(governs: true))
        InterruptionPolicyStore.shared.record("Not Now")
        let reply: TransportHarness.Reply = try self.harness.wire("POST", "/interruptionPolicy/drain", json: [:])
        let json: [String: Any] = try XCTUnwrap(JSONSerialization.jsonObject(with: reply.body) as? JSONObject)
        XCTAssertEqual(json["labels"] as? [String], ["Not Now"])
        XCTAssertEqual(json["unmatched"] as? [[String]], [])
        let second: TransportHarness.Reply = try self.harness.wire("POST", "/interruptionPolicy/drain", json: [:])
        let secondJSON: [String: Any] = try XCTUnwrap(
            JSONSerialization.jsonObject(with: second.body) as? JSONObject
        )
        XCTAssertEqual(secondJSON["labels"] as? [String], [])
    }

    internal func testInterruptionPolicyDrainReportsWhatTheMonitorDeclined() throws {
        // A decline is not a dismissal — nothing answered it — so it comes back through the separate
        // `unmatched` field, one button list per declined alert, letting the driver fail the step or
        // `expect` that met it by name instead of continuing as if nothing had happened (BE-0406
        // Unit 2b).
        InterruptionPolicyStore.shared.setPolicy(InterruptionPolicy(governs: true))
        InterruptionPolicyStore.shared.recordDeclined(["Save", "Not Now"])
        let reply: TransportHarness.Reply = try self.harness.wire("POST", "/interruptionPolicy/drain", json: [:])
        let json: [String: Any] = try XCTUnwrap(JSONSerialization.jsonObject(with: reply.body) as? JSONObject)
        XCTAssertEqual(json["labels"] as? [String], [])
        XCTAssertEqual(json["unmatched"] as? [[String]], [["Save", "Not Now"]])
        let second: TransportHarness.Reply = try self.harness.wire("POST", "/interruptionPolicy/drain", json: [:])
        let secondJSON: [String: Any] = try XCTUnwrap(
            JSONSerialization.jsonObject(with: second.body) as? JSONObject
        )
        XCTAssertEqual(secondJSON["unmatched"] as? [[String]], [])
    }

    internal func testInterruptionPolicyDrainReportsBannersApartFromTappedLabels() throws {
        // A swiped banner is a dismissal, but not one any rule chose, so it comes back through its
        // own field rather than joining `labels` — where it would reach the report as a button that
        // was never pressed (BE-0416). It is reported whether or not the policy governs: a banner
        // offers nothing for a rule to identify, so nothing about it is the scenario's to declare.
        InterruptionPolicyStore.shared.setPolicy(InterruptionPolicy(governs: false))
        InterruptionPolicyStore.shared.recordBanner("Ready for Apple Intelligence")
        let reply: TransportHarness.Reply = try self.harness.wire("POST", "/interruptionPolicy/drain", json: [:])
        let json: [String: Any] = try XCTUnwrap(JSONSerialization.jsonObject(with: reply.body) as? JSONObject)
        XCTAssertEqual(json["banners"] as? [String], ["Ready for Apple Intelligence"])
        XCTAssertEqual(json["labels"] as? [String], [])
        XCTAssertEqual(json["unmatched"] as? [[String]], [])
        let second: TransportHarness.Reply = try self.harness.wire("POST", "/interruptionPolicy/drain", json: [:])
        let secondJSON: [String: Any] = try XCTUnwrap(
            JSONSerialization.jsonObject(with: second.body) as? JSONObject
        )
        XCTAssertEqual(secondJSON["banners"] as? [String], [])
    }

    internal func testInterruptionPolicyDrainReportsTheAlertEachTapAnswered() throws {
        // Both transports carry each tap's matched alert beside its label, in the same order.
        InterruptionPolicyStore.shared.setPolicy(InterruptionPolicy(governs: true))
        let alert: [String] = ["Don’t Allow", "Allow", "title: Allow “%@” to find devices on local networks?"]
        InterruptionPolicyStore.shared.record("Allow", alert: alert)
        let reply: TransportHarness.Reply = try self.harness.wire("POST", "/interruptionPolicy/drain", json: [:])
        let json: [String: Any] = try XCTUnwrap(JSONSerialization.jsonObject(with: reply.body) as? JSONObject)
        XCTAssertEqual(json["labels"] as? [String], ["Allow"])
        XCTAssertEqual(json["tappedAlerts"] as? [[String]], [alert])
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
