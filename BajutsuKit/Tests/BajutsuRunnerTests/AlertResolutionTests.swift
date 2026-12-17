import XCTest

@testable import BajutsuRunner

/// `GET /elements?resolveAlerts=…` (BE-0461 Unit 2): the runner answers the alert the policy names inside the read that
/// looks at the screen, and the reply carries what it recorded.
///
/// Driven through `APIHandler` against `FakeElementProvider`, with a store of its own on a manual
/// clock.
internal final class AlertResolutionTests: XCTestCase {
    private let harness: AlertHarness = .init()

    // MARK: - Plain read

    internal func testAPlainReadStaysAPureReadAndCarriesNoRecordFields() async throws {
        self.harness.push([AlertHarness.notifications])
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        let reply: [String: Any] = try await self.harness.read(nil)
        XCTAssertEqual(self.harness.provider.systemAlertQueryCalls, 0)
        XCTAssertTrue(self.harness.provider.systemAlertTapCalls.isEmpty)
        XCTAssertNil(reply["labels"])
        XCTAssertNil(reply["springboardChecked"])
    }

    internal func testAResolvingReplyAlwaysCarriesTheRecordFieldsEvenWhenEmpty() async throws {
        self.harness.push([AlertHarness.notifications])
        let reply: [String: Any] = try await self.harness.read()
        XCTAssertEqual(reply["labels"] as? [String], [])
        XCTAssertEqual((reply["unmatched"] as? [Any])?.count, 0)
        XCTAssertEqual((reply["unidentified"] as? [Any])?.count, 0)
        XCTAssertEqual((reply["gaveUp"] as? [Any])?.count, 0)
        XCTAssertEqual(reply["withheld"] as? Bool, false)
    }

    // MARK: - Step 1: SpringBoard

    internal func testANativeAlertIsAnsweredBeforeTheSnapshotAndRecordedWithItsSurface() async throws {
        self.harness.push([AlertHarness.notifications])
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        var orderSeen: [String] = []
        self.harness.provider.afterSystemAlertTap = { orderSeen.append("press") }
        self.harness.provider.beforeQueryElements = { orderSeen.append("snapshot") }
        let reply: [String: Any] = try await self.harness.read()
        XCTAssertEqual(orderSeen, ["press", "snapshot"])
        XCTAssertEqual(self.harness.provider.systemAlertTapCalls.count, 1)
        XCTAssertEqual(reply["labels"] as? [String], ["Don’t Allow"])
        XCTAssertEqual(reply["tappedSurfaces"] as? [String], ["native"])
        XCTAssertEqual(reply["springboardChecked"] as? Bool, false)
    }

    internal func testAnAlertTitleJoinsTheMatchedLabelsAsAMarker() async throws {
        let localNetwork = InterruptionRule(
            identify: ["Allow", "Don’t Allow"],
            tap: "Allow",
            exclude: [alertTitleMarker("“App” Would Like to Send You Notifications")]
        )
        self.harness.push([localNetwork, AlertHarness.notifications])
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(
            ["Allow", "Don’t Allow"],
            title: "“Showcase” Would Like to Send You Notifications"
        )
        let reply: [String: Any] = try await self.harness.read()
        XCTAssertEqual(reply["labels"] as? [String], ["Don’t Allow"])
    }

    internal func testEveryAlertTitleJoinsTheMatchedLabels() async throws {
        // With notifications and Local Network both up, the Local Network title must reach the
        // match even when it is not the first, or the notifications rule would answer it.
        let localNetworkTitle: String = "“Showcase” Would Like to Find and Connect to Devices on Your Local Network"
        let notificationsRule = InterruptionRule(
            identify: ["Allow", "Don’t Allow"],
            tap: "Don’t Allow",
            exclude: [alertTitleMarker(localNetworkTitle)]
        )
        self.harness.push([notificationsRule])
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(
            ["Allow", "Don’t Allow"],
            titles: ["“Showcase” Would Like to Send You Notifications", localNetworkTitle]
        )
        let reply: [String: Any] = try await self.harness.read()
        XCTAssertTrue(self.harness.provider.systemAlertTapCalls.isEmpty)
        XCTAssertEqual(reply["labels"] as? [String], [])
    }

    internal func testNoAlertSetsSpringboardChecked() async throws {
        self.harness.push([AlertHarness.notifications])
        let reply: [String: Any] = try await self.harness.read()
        XCTAssertEqual(self.harness.provider.systemAlertQueryCalls, 1)
        XCTAssertEqual(reply["springboardChecked"] as? Bool, true)
    }

    internal func testTheCheckIsRateLimitedToThePushedPollInterval() async throws {
        self.harness.push([AlertHarness.notifications], pacing: AlertPacing(pollInterval: 1.0))
        _ = try await self.harness.read()
        self.harness.clock.now += 0.5
        let second: [String: Any] = try await self.harness.read()
        XCTAssertEqual(self.harness.provider.systemAlertQueryCalls, 1)
        XCTAssertEqual(second["springboardChecked"] as? Bool, false)
        self.harness.clock.now += 0.5
        _ = try await self.harness.read()
        XCTAssertEqual(self.harness.provider.systemAlertQueryCalls, 2)
    }

    internal func testForceCheckSkipsTheRateLimit() async throws {
        self.harness.push([AlertHarness.notifications])
        _ = try await self.harness.read()
        let forced: [String: Any] = try await self.harness.read(force: true)
        XCTAssertEqual(self.harness.provider.systemAlertQueryCalls, 2)
        XCTAssertEqual(forced["springboardChecked"] as? Bool, true)
    }

    internal func testAnAlertNoRuleIdentifiesIsRecordedUnidentifiedOnEveryCheckAndNeverPressed() async throws {
        self.harness.push([AlertHarness.notifications])
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Save", "Cancel"])
        let first: [String: Any] = try await self.harness.read()
        self.harness.clock.now += 1
        let second: [String: Any] = try await self.harness.read()
        XCTAssertTrue(self.harness.provider.systemAlertTapCalls.isEmpty)
        XCTAssertEqual(first["unidentified"] as? [[String]], [["Save", "Cancel"]])
        XCTAssertEqual(second["unidentified"] as? [[String]], [["Save", "Cancel"]])
        XCTAssertEqual(first["springboardChecked"] as? Bool, false)
    }

    internal func testAnInTreeRuleNeverAnswersASpringboardAlert() async throws {
        let inTreeTwin = InterruptionRule(
            identify: ["Allow", "Don’t Allow"],
            tap: "Allow",
            surface: .inTree
        )
        self.harness.push([inTreeTwin])
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        let reply: [String: Any] = try await self.harness.read()
        XCTAssertTrue(self.harness.provider.systemAlertTapCalls.isEmpty)
        XCTAssertEqual(reply["unidentified"] as? [[String]], [["Allow", "Don’t Allow"]])
    }

    internal func testANativeShowingIsAnsweredOnceThenWithheldInsideTheRetapDelay() async throws {
        self.harness.push([AlertHarness.notifications], pacing: AlertPacing(pollInterval: 0, retapDelay: 1.0))
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        _ = try await self.harness.read()
        self.harness.clock.now += 0.5
        let withheld: [String: Any] = try await self.harness.read()
        XCTAssertEqual(self.harness.provider.systemAlertTapCalls.count, 1)
        XCTAssertEqual(withheld["withheld"] as? Bool, true)
        XCTAssertEqual(withheld["labels"] as? [String], [])
    }

    internal func testAShowingStillUpIsRePressedUpToTheCeilingThenGivenUpOnce() async throws {
        self.harness.push(
            [AlertHarness.notifications],
            pacing: AlertPacing(pollInterval: 0, retapDelay: 1.0, maxTaps: 3)
        )
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        var answered: [String] = []
        var gaveUp: [[String: Any]] = []
        for _ in 0..<6 {
            let reply: [String: Any] = try await self.harness.read()
            answered += reply["labels"] as? [String] ?? []
            gaveUp += reply["gaveUp"] as? [JSONObject] ?? []
            self.harness.clock.now += 1
        }
        XCTAssertEqual(self.harness.provider.systemAlertTapCalls.count, 3)
        XCTAssertEqual(answered, ["Don’t Allow"])
        XCTAssertEqual(gaveUp.count, 1)
        XCTAssertEqual(gaveUp.first?["tap"] as? String, "Don’t Allow")
        XCTAssertEqual(gaveUp.first?["surface"] as? String, "native")
    }

    internal func testAPressThatKeepsFailingCountsTowardTheCeilingAndRecordsNoAnswer() async throws {
        self.harness.push(
            [AlertHarness.notifications],
            pacing: AlertPacing(pollInterval: 0, retapDelay: 1.0, maxTaps: 2)
        )
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        self.harness.provider.tapResult = .stale
        var answered: [String] = []
        var gaveUp: Int = 0
        for _ in 0..<4 {
            let reply: [String: Any] = try await self.harness.read()
            answered += reply["labels"] as? [String] ?? []
            gaveUp += (reply["gaveUp"] as? [Any])?.count ?? 0
            self.harness.clock.now += 1
        }
        XCTAssertEqual(self.harness.provider.systemAlertTapCalls.count, 2)
        XCTAssertEqual(answered, [])
        XCTAssertEqual(gaveUp, 1)
    }

    internal func testAnAlertWhoseLabelsAllReadEmptyIsNeitherRecordedNorAClearScreen() async throws {
        // The alert lost the race with its own dismissal between the existence check and the reads.
        self.harness.push([AlertHarness.notifications])
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["", ""])
        let reply: [String: Any] = try await self.harness.read()
        XCTAssertTrue(self.harness.provider.systemAlertTapCalls.isEmpty)
        XCTAssertEqual((reply["unidentified"] as? [Any])?.count, 0)
        XCTAssertEqual(reply["springboardChecked"] as? Bool, false)
    }

    internal func testATapLabelOnTheAlertTwiceGivesUpRatherThanPressingTheFirst() async throws {
        let rule = InterruptionRule(identify: ["Allow"], tap: "OK")
        self.harness.push([rule])
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "OK", "OK"])
        let reply: [String: Any] = try await self.harness.read()
        XCTAssertTrue(self.harness.provider.systemAlertTapCalls.isEmpty)
        XCTAssertEqual((reply["gaveUp"] as? [Any])?.count, 1)
    }

    internal func testAKeyReArmsOnceACheckNoLongerFindsTheAlert() async throws {
        self.harness.push([AlertHarness.notifications], pacing: AlertPacing(pollInterval: 0))
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        _ = try await self.harness.read()
        self.harness.provider.systemAlertButtons = []
        _ = try await self.harness.read()
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        let again: [String: Any] = try await self.harness.read()
        XCTAssertEqual(again["labels"] as? [String], ["Don’t Allow"])
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
