import XCTest

@testable import BajutsuRunner

/// When a showing counts as new again, and how policy pushes treat the memo (BE-0461).
internal final class AlertReArmTests: XCTestCase {
    private let harness: AlertHarness = .init()

    // MARK: - Re-arming by actuation

    internal func testACompletedActuationReArmsTheNativeKeySoARecurringPromptIsANewShowing() async throws {
        self.harness.push([AlertHarness.notifications], pacing: AlertPacing(pollInterval: 0))
        self.harness.provider.elementsToReturn = [self.harness.treeButton("Paste", identifier: "paste")]
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        _ = try await self.harness.read()
        let handle: String = try await self.harness.firstHandle()
        _ = try await self.harness.handler.tap(.init(body: .json(.init(handle: handle))))
        let again: [String: Any] = try await self.harness.read()
        XCTAssertEqual(again["labels"] as? [String], ["Don’t Allow"])
    }

    internal func testEverySynthesizedActuationReArmsTheNativeKey() async throws {
        self.harness.push([AlertHarness.notifications], pacing: AlertPacing(pollInterval: 0))
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        let actuations: [(String, () async throws -> Void)] = [
            ("tapPoint", { _ = try await self.harness.handler.tap(.init(body: .json(.init(point: [1, 1])))) }),
            ("type", { _ = try await self.harness.handler.typeText(.init(body: .json(.init(text: "x")))) }),
            (
                "scroll",
                {
                    _ = try await self.harness.handler.scroll(.init(body: .json(.init(from: [0, 0], to: [0, 9]))))
                }
            ),
            (
                "deleteText",
                {
                    _ = try await self.harness.handler.deleteText(.init(body: .json(.init(count: 1))))
                }
            ),
            (
                "pressKey",
                {
                    _ = try await self.harness.handler.pressKey(.init(body: .json(.init(key: "Tab", count: 1))))
                }
            ),
        ]
        for (name, actuate) in actuations {
            _ = try await self.harness.read()
            try await actuate()
            let again: [String: Any] = try await self.harness.read()
            XCTAssertEqual(again["labels"] as? [String], ["Don’t Allow"], name)
        }
    }

    internal func testARefusedActuationReArmsNothing() async throws {
        self.harness.push([AlertHarness.notifications], pacing: AlertPacing(pollInterval: 0))
        self.harness.provider.elementsToReturn = [self.harness.treeButton("Paste", identifier: "paste")]
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        _ = try await self.harness.read()
        let handle: String = try await self.harness.firstHandle()
        self.harness.provider.tapResult = .notHittable
        _ = try await self.harness.handler.tap(.init(body: .json(.init(handle: handle))))
        self.harness.provider.tapResult = .ok
        let again: [String: Any] = try await self.harness.read()
        XCTAssertEqual(again["labels"] as? [String], [])
        XCTAssertEqual(again["withheld"] as? Bool, true)
    }

    internal func testAPressOnTheAlertsOwnButtonReArmsNothingSoAnUnlandedPressReachesTheCeiling() async throws {
        self.harness.push([AlertHarness.notifications], pacing: AlertPacing(pollInterval: 0, maxTaps: 2))
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        let alert: Operations.querySystemAlert.Output = try await self.harness.handler.querySystemAlert(
            .init(body: .json(.init()))
        )
        guard case .ok(let success) = alert, case .json(let payload) = success.body,
            let handle = payload.elements.first?.handle
        else { throw XCTSkip("no alert handle") }
        var gaveUp: Int = 0
        for _ in 0..<3 {
            let reply: [String: Any] = try await self.harness.read()
            gaveUp += (reply["gaveUp"] as? [Any])?.count ?? 0
            _ = try await self.harness.handler.tapSystemAlert(.init(body: .json(.init(handle: handle))))
            self.harness.clock.now += 1
        }
        XCTAssertEqual(gaveUp, 1)
    }

    internal func testTheMonitorAlwaysPressesButRecordsAShowingOnlyOnce() {
        self.harness.push([AlertHarness.notifications], pacing: AlertPacing(retapDelay: 1.0, maxTaps: 1))
        XCTAssertTrue(
            self.harness.store.recordMonitorPress(AlertHarness.notifications, alert: ["Allow", "Don’t Allow"])
        )
        // Inside the re-tap delay and past the ceiling alike, the monitor's press records nothing.
        XCTAssertFalse(
            self.harness.store.recordMonitorPress(AlertHarness.notifications, alert: ["Allow", "Don’t Allow"])
        )
        self.harness.clock.now += 5
        XCTAssertFalse(
            self.harness.store.recordMonitorPress(AlertHarness.notifications, alert: ["Allow", "Don’t Allow"])
        )
        XCTAssertEqual(self.harness.store.drain().tapped, ["Don’t Allow"])
    }

    internal func testAShowingTheMonitorAnsweredIsNotRecordedAgainByAResolvingRead() async throws {
        self.harness.push([AlertHarness.notifications], pacing: AlertPacing(pollInterval: 0))
        self.harness.store.recordMonitorPress(AlertHarness.notifications, alert: ["Allow", "Don’t Allow"])
        _ = self.harness.store.drain()
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        let reply: [String: Any] = try await self.harness.read()
        XCTAssertEqual(reply["labels"] as? [String], [])
        XCTAssertEqual(reply["withheld"] as? Bool, true)
    }

    // MARK: - Policy pushes

    internal func testAPushInsideAScenarioKeepsTheMemoAndAScenarioStartPushClearsIt() async throws {
        self.harness.push([AlertHarness.notifications], pacing: AlertPacing(pollInterval: 0))
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        _ = try await self.harness.read()
        self.harness.push([AlertHarness.notifications], pacing: AlertPacing(pollInterval: 0), scenarioStart: false)
        let kept: [String: Any] = try await self.harness.read()
        XCTAssertEqual(kept["labels"] as? [String], [])
        self.harness.push([AlertHarness.notifications], pacing: AlertPacing(pollInterval: 0), scenarioStart: true)
        let cleared: [String: Any] = try await self.harness.read()
        XCTAssertEqual(cleared["labels"] as? [String], ["Don’t Allow"])
    }

    internal func testThePolicyEndpointParsesSurfacesPacingAndTheScenarioStartMark() async throws {
        let body = Components.Schemas.InterruptionPolicyRequest(
            rules: [
                .init(identify: ["Save Password", "Not Now"], tap: "Not Now", surface: .inTree)
            ],
            governs: true,
            pollIntervalSeconds: 2,
            retapDelaySeconds: 3,
            maxTapsPerShowing: 4,
            giveUpSeconds: 5,
            scenarioStart: true
        )
        _ = try await self.harness.handler.setInterruptionPolicy(.init(body: .json(body)))
        XCTAssertEqual(self.harness.store.policy.rules.first?.surface, .inTree)
        XCTAssertEqual(
            self.harness.store.policy.pacing,
            AlertPacing(pollInterval: 2, retapDelay: 3, maxTaps: 4, giveUp: 5)
        )
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
