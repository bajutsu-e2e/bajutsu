import Foundation
import XCTest

@testable import BajutsuRunner

/// The interruption-policy routes over the live server (BE-0406).
internal final class APIHandlerPolicyTests: XCTestCase {
    private let harness: TransportHarness = .init()

    override internal func setUpWithError() throws {
        try super.setUpWithError()
        try self.harness.start()
    }

    override internal func tearDown() {
        self.harness.stop()
        super.tearDown()
    }

    /// The policy the driver pushes decides which button an interrupting alert receives.
    internal func testInterruptionPolicyPairReplies() throws {
        let policy: JSONObject = [
            "rules": [["identify": ["Allow", "Don't Allow"], "tap": "Don't Allow"]],
            "governs": true,
        ]
        try self.harness.assertReply(
            try self.harness.wire("POST", "/interruptionPolicy", json: policy),
            200,
            ["status": "ok"]
        )
        // The push leaves earlier records in place, so drain once before reading the empty reply.
        _ = try self.harness.wire("POST", "/interruptionPolicy/drain", json: [:])
        let empty: [String] = []
        try self.harness.assertReply(
            try self.harness.wire("POST", "/interruptionPolicy/drain", json: [:]),
            200,
            [
                "labels": empty, "unmatched": empty, "banners": empty, "tappedAlerts": empty,
                "tappedSurfaces": empty, "unidentified": empty, "tappedSynthesisIds": empty,
                "bannerSynthesisIds": empty, "gaveUp": empty,
            ]
        )
    }

    /// `governs` decides whether a declined alert gets reported at all (BE-0406 Unit 2b), so a missing or mistyped
    /// value is rejected rather than defaulting to `false`.
    internal func testInterruptionPolicyWithoutABooleanGovernsIsRejected() throws {
        let rules: [JSONObject] = []
        for policy in [["rules": rules], ["rules": rules, "governs": "yes"]] as [JSONObject] {
            let reply: TransportHarness.Reply = try self.harness.wire("POST", "/interruptionPolicy", json: policy)
            XCTAssertEqual(reply.statusCode, 400)
        }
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
        // Each tap's matched alert travels beside its label, in the same order.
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
