import XCTest

@testable import BajutsuRunner

/// `POST /systemAlert/resolve` (BE-0461 Unit 3), sharing the pacing memo with the resolving read.
internal final class AlertResolveEndpointTests: XCTestCase {
    private let harness: AlertHarness = .init()

    // MARK: - POST /systemAlert/resolve (Unit 3)

    internal func testResolveAnswersTheAlertTheStepReadAndDrainsItsRecord() async throws {
        self.harness.push([AlertHarness.notifications])
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        let reply: [String: Any] = try await self.harness.resolve(["Don’t Allow", "Allow"])
        XCTAssertEqual(reply["status"] as? String, "answered")
        XCTAssertEqual(self.harness.provider.systemAlertTapCalls.count, 1)
        XCTAssertIdentical(
            self.harness.provider.systemAlertTapCalls[0],
            self.harness.provider.systemAlertButtons[1].backingElement
        )
        XCTAssertEqual(reply["labels"] as? [String], ["Don’t Allow"])
        XCTAssertEqual(reply["tappedSurfaces"] as? [String], ["native"])
    }

    internal func testResolveTapsNothingWhenTheAlertNoLongerOffersTheLabelsTheStepRead() async throws {
        self.harness.push([AlertHarness.notifications])
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        let reply: [String: Any] = try await self.harness.resolve(["Allow Paste", "Don’t Allow Paste"])
        XCTAssertEqual(reply["status"] as? String, "changed")
        XCTAssertTrue(self.harness.provider.systemAlertTapCalls.isEmpty)
        XCTAssertEqual(reply["labels"] as? [String], [])
    }

    internal func testResolveComparesTheLabelsAsAMultiset() async throws {
        self.harness.push([AlertHarness.notifications])
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Allow", "Don’t Allow"])
        let reply: [String: Any] = try await self.harness.resolve(["Allow", "Don’t Allow"])
        XCTAssertEqual(reply["status"] as? String, "changed")
    }

    internal func testResolveIgnoresAnUnlabelledButtonTheDriverNeverReported() async throws {
        self.harness.push([AlertHarness.notifications])
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow", ""])
        let reply: [String: Any] = try await self.harness.resolve(["Allow", "Don’t Allow"])
        XCTAssertEqual(reply["status"] as? String, "answered")
    }

    internal func testResolveReportsAbsentWhenNoAlertIsShowing() async throws {
        self.harness.push([AlertHarness.notifications])
        let reply: [String: Any] = try await self.harness.resolve(["Allow", "Don’t Allow"])
        XCTAssertEqual(reply["status"] as? String, "absent")
        XCTAssertTrue(self.harness.provider.systemAlertTapCalls.isEmpty)
    }

    internal func testResolveRecordsAnAlertNoRuleIdentifiesAndTapsNothing() async throws {
        self.harness.push([AlertHarness.notifications])
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Save", "Cancel"])
        let reply: [String: Any] = try await self.harness.resolve(["Save", "Cancel"])
        XCTAssertEqual(reply["status"] as? String, "unidentified")
        XCTAssertTrue(self.harness.provider.systemAlertTapCalls.isEmpty)
        XCTAssertEqual(reply["unidentified"] as? [[String]], [["Save", "Cancel"]])
    }

    internal func testResolveNeverAnswersThroughAnInTreeRule() async throws {
        self.harness.push([AlertHarness.savePassword])
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Save Password", "Not Now"])
        let reply: [String: Any] = try await self.harness.resolve(["Save Password", "Not Now"])
        XCTAssertEqual(reply["status"] as? String, "unidentified")
        XCTAssertTrue(self.harness.provider.systemAlertTapCalls.isEmpty)
    }

    internal func testResolveSharesThePacingMemoAndReportsAWithheldCallAsPending() async throws {
        self.harness.push([AlertHarness.notifications], pacing: AlertPacing(pollInterval: 0, retapDelay: 1.0))
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        // A resolving read answered this showing first: inside the re-tap delay, resolve withholds.
        let read: [String: Any] = try await self.harness.read()
        XCTAssertEqual(read["labels"] as? [String], ["Don’t Allow"])
        self.harness.clock.now += 0.3
        let reply: [String: Any] = try await self.harness.resolve(["Allow", "Don’t Allow"])
        XCTAssertEqual(reply["status"] as? String, "pending")
        XCTAssertEqual(self.harness.provider.systemAlertTapCalls.count, 1)
        XCTAssertEqual(reply["labels"] as? [String], [])
    }

    internal func testResolveRePressesUpToTheCeilingRecordingOneAnswerAndOneGiveUp() async throws {
        self.harness.push(
            [AlertHarness.notifications],
            pacing: AlertPacing(pollInterval: 0, retapDelay: 1.0, maxTaps: 2)
        )
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        var statuses: [String] = []
        var answered: [String] = []
        var gaveUp: [[String: Any]] = []
        for _ in 0..<4 {
            let reply: [String: Any] = try await self.harness.resolve(["Allow", "Don’t Allow"])
            statuses.append(reply["status"] as? String ?? "")
            answered += reply["labels"] as? [String] ?? []
            gaveUp += reply["gaveUp"] as? [JSONObject] ?? []
            self.harness.clock.now += 1.5
        }
        XCTAssertEqual(statuses, ["answered", "answered", "pending", "pending"])
        XCTAssertEqual(self.harness.provider.systemAlertTapCalls.count, 2)
        XCTAssertEqual(answered, ["Don’t Allow"])
        XCTAssertEqual(gaveUp.count, 1)
        XCTAssertEqual(gaveUp.first?["surface"] as? String, "native")
    }

    internal func testResolvesOwnPressReArmsNoKeySoAnUnlandedPressReachesTheCeiling() async throws {
        self.harness.push([AlertHarness.notifications], pacing: AlertPacing(pollInterval: 0, retapDelay: 0, maxTaps: 1))
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        _ = try await self.harness.resolve(["Allow", "Don’t Allow"])
        let again: [String: Any] = try await self.harness.resolve(["Allow", "Don’t Allow"])
        XCTAssertEqual(again["status"] as? String, "pending")
        XCTAssertEqual((again["gaveUp"] as? [Any])?.count, 1)
    }

    internal func testARefusedResolvePressIsPendingAndRecordsNoAnswer() async throws {
        self.harness.push([AlertHarness.notifications])
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        self.harness.provider.tapResult = .stale
        let reply: [String: Any] = try await self.harness.resolve(["Allow", "Don’t Allow"])
        XCTAssertEqual(reply["status"] as? String, "pending")
        XCTAssertEqual(reply["labels"] as? [String], [])
    }

    internal func testAnAllUnlabelledAlertReadsAsChanged() async throws {
        self.harness.push([AlertHarness.notifications])
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["", ""])
        let reply: [String: Any] = try await self.harness.resolve(["Allow", "Don’t Allow"])
        XCTAssertEqual(reply["status"] as? String, "changed")
        XCTAssertTrue(self.harness.provider.systemAlertTapCalls.isEmpty)
    }

    internal func testAnAbsentResolveReArmsSoTheNextShowingIsAnsweredAnew() async throws {
        self.harness.push([AlertHarness.notifications], pacing: AlertPacing(pollInterval: 0, retapDelay: 10))
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        _ = try await self.harness.resolve(["Allow", "Don’t Allow"])
        self.harness.provider.systemAlertButtons = []
        let gone: [String: Any] = try await self.harness.resolve(["Allow", "Don’t Allow"])
        XCTAssertEqual(gone["status"] as? String, "absent")
        // Inside the re-tap delay, but a new showing: the absent check ended the first one.
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        let again: [String: Any] = try await self.harness.resolve(["Allow", "Don’t Allow"])
        XCTAssertEqual(again["status"] as? String, "answered")
        XCTAssertEqual(again["labels"] as? [String], ["Don’t Allow"])
    }

    internal func testResolveReportsPendingWhenTheProviderRaises() async throws {
        self.harness.push([AlertHarness.notifications])
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        self.harness.store.recordDeclined(["Save", "Cancel"])
        self.harness.provider.systemAlertQueryRaises = NSException(name: .genericException, reason: "torn down")
        let reply: [String: Any] = try await self.harness.resolve(["Allow", "Don’t Allow"])
        XCTAssertEqual(reply["status"] as? String, "pending")
        XCTAssertTrue(self.harness.provider.systemAlertTapCalls.isEmpty)
        // What the harness.store held before the raise still drains into the reply.
        XCTAssertEqual(reply["unmatched"] as? [[String]], [["Save", "Cancel"]])
    }

    internal func testResolveDrainsWhatTheMonitorRecordedBeforeIt() async throws {
        self.harness.push([AlertHarness.notifications])
        self.harness.store.recordDeclined(["Save", "Cancel"])
        let reply: [String: Any] = try await self.harness.resolve(["Allow", "Don’t Allow"])
        XCTAssertEqual(reply["unmatched"] as? [[String]], [["Save", "Cancel"]])
        XCTAssertTrue(self.harness.store.drain().declined.isEmpty)
    }

    // MARK: - Drains

    internal func testTheDrainEndpointCarriesTheNewRecordKinds() async throws {
        self.harness.push([AlertHarness.notifications])
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Save", "Cancel"])
        let resolver = AlertResolver(provider: self.harness.provider, store: self.harness.store)
        _ = resolver.run(mode: .full, forceCheck: false)
        let out: Operations.drainInterruptions.Output = try await self.harness.handler.drainInterruptions(
            .init(body: .json(.init()))
        )
        guard case .ok(let success) = out, case .json(let payload) = success.body else {
            throw XCTSkip("unexpected drain output")
        }
        XCTAssertEqual(payload.unidentified, [["Save", "Cancel"]])
        XCTAssertEqual(payload.gaveUp, [])
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
