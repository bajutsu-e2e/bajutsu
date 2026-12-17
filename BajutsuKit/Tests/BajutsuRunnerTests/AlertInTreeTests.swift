import XCTest

@testable import BajutsuRunner

/// The resolving read's in-tree step, for a prompt that is part of the app tree (BE-0461).
internal final class AlertInTreeTests: XCTestCase {
    private let harness: AlertHarness = .init()

    // MARK: - Step 3: in-tree

    internal func testInTreeModeSkipsTheSpringboardStep() async throws {
        self.harness.push([AlertHarness.notifications])
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        let reply: [String: Any] = try await self.harness.read(.inTree)
        XCTAssertEqual(self.harness.provider.systemAlertQueryCalls, 0)
        XCTAssertTrue(self.harness.provider.systemAlertTapCalls.isEmpty)
        XCTAssertEqual(reply["springboardChecked"] as? Bool, false)
    }

    internal func testAnInTreePromptIsTappedAfterAClearReCheckAndTheTreeIsReRead() async throws {
        self.harness.push([AlertHarness.savePassword])
        let sheet: [ElementSnapshot] = [self.harness.treeButton("Save Password"), self.harness.treeButton("Not Now")]
        self.harness.provider.elementsToReturn = sheet
        let after: [ElementSnapshot] = [self.harness.treeButton("Done", identifier: "done")]
        self.harness.provider.afterTap = { [provider = self.harness.provider] in provider.elementsToReturn = after }
        let reply: [String: Any] = try await self.harness.read()
        XCTAssertEqual(self.harness.provider.tapCalls.count, 1)
        XCTAssertIdentical(self.harness.provider.tapCalls[0].backingElement, sheet[1].backingElement)
        XCTAssertEqual(self.harness.provider.queryElementsCalls, 2)
        XCTAssertEqual(self.harness.provider.systemAlertQueryCalls, 2)
        XCTAssertEqual(reply["labels"] as? [String], ["Not Now"])
        XCTAssertEqual(reply["tappedSurfaces"] as? [String], ["inTree"])
        XCTAssertEqual((reply["elements"] as? [JSONObject])?.first?["label"] as? String, "Done")
        XCTAssertEqual(reply["springboardChecked"] as? Bool, true)
    }

    internal func testTheReCheckWithholdsTheInTreeTapWhileASpringboardAlertIsUp() async throws {
        self.harness.push([AlertHarness.savePassword])
        self.harness.provider.elementsToReturn = [
            self.harness.treeButton("Save Password"), self.harness.treeButton("Not Now"),
        ]
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Save", "Cancel"])
        let reply: [String: Any] = try await self.harness.read(.inTree)
        XCTAssertTrue(self.harness.provider.tapCalls.isEmpty)
        XCTAssertEqual(reply["labels"] as? [String], [])
        XCTAssertEqual(reply["springboardChecked"] as? Bool, false)
    }

    internal func testTheReCheckCountsTowardTheRateLimitOutsideARequestThatJustChecked() async throws {
        self.harness.push([AlertHarness.savePassword], pacing: AlertPacing(pollInterval: 1.0))
        _ = try await self.harness.read()
        XCTAssertEqual(self.harness.provider.systemAlertQueryCalls, 1)
        // The sheet arrives inside the rate limit: the in-tree pass leaves it for a later request
        // rather than querying SpringBoard again.
        self.harness.provider.elementsToReturn = [
            self.harness.treeButton("Save Password"), self.harness.treeButton("Not Now"),
        ]
        self.harness.clock.now += 0.2
        _ = try await self.harness.read(.inTree)
        XCTAssertEqual(self.harness.provider.systemAlertQueryCalls, 1)
        XCTAssertTrue(self.harness.provider.tapCalls.isEmpty)
        self.harness.clock.now += 0.9
        _ = try await self.harness.read(.inTree)
        XCTAssertEqual(self.harness.provider.systemAlertQueryCalls, 2)
        XCTAssertEqual(self.harness.provider.tapCalls.count, 1)
    }

    internal func testAnInTreeRuleHonorsItsExclusionsAndArrivalOrder() async throws {
        let wide = InterruptionRule(
            identify: ["Save Password", "Not Now", "Never"],
            tap: "Never",
            surface: .inTree
        )
        let excluded = InterruptionRule(
            identify: ["Save Password", "Not Now"],
            tap: "Save Password",
            exclude: ["Never"],
            surface: .inTree
        )
        self.harness.push([excluded, wide, AlertHarness.savePassword])
        self.harness.provider.elementsToReturn = [
            self.harness.treeButton("Save Password"), self.harness.treeButton("Not Now"),
            self.harness.treeButton("Never"),
        ]
        let reply: [String: Any] = try await self.harness.read(.inTree)
        XCTAssertEqual(reply["labels"] as? [String], ["Never"])
    }

    internal func testAButtonCarryingAnIdentifierIsNotAPromptButton() async throws {
        self.harness.push([AlertHarness.savePassword])
        self.harness.provider.elementsToReturn = [
            self.harness.treeButton("Save Password", identifier: "app.save"), self.harness.treeButton("Not Now"),
        ]
        _ = try await self.harness.read(.inTree)
        XCTAssertTrue(self.harness.provider.tapCalls.isEmpty)
    }

    internal func testTwoInTreeButtonsCarryingTheTapLabelArePressedNeitherAndGiveUpNothing() async throws {
        self.harness.provider.elementsToReturn = [
            self.harness.treeButton("Save Password"), self.harness.treeButton("Not Now"),
            self.harness.treeButton("Not Now"),
        ]
        // `Not Now` is an identifying label too, so the rule cannot match two of them; a rule whose
        // tap label is not identifying is what can.
        let loose = InterruptionRule(identify: ["Save Password"], tap: "Not Now", surface: .inTree)
        self.harness.push([loose])
        let reply: [String: Any] = try await self.harness.read(.inTree)
        XCTAssertTrue(self.harness.provider.tapCalls.isEmpty)
        XCTAssertEqual((reply["gaveUp"] as? [Any])?.count, 0)
    }

    internal func testAFadingSheetMatchingANarrowerSiblingIsNotReTappedInsideTheDelay() async throws {
        let wide = InterruptionRule(
            identify: ["Save Password", "Not Now", "Never for This Website"],
            tap: "Not Now",
            surface: .inTree
        )
        self.harness.push([wide, AlertHarness.savePassword], pacing: AlertPacing(pollInterval: 0))
        self.harness.provider.elementsToReturn = [
            self.harness.treeButton("Save Password"), self.harness.treeButton("Not Now"),
            self.harness.treeButton("Never for This Website"),
        ]
        let fading: [ElementSnapshot] = [self.harness.treeButton("Save Password"), self.harness.treeButton("Not Now")]
        self.harness.provider.afterTap = { [provider = self.harness.provider] in provider.elementsToReturn = fading }
        let first: [String: Any] = try await self.harness.read(.inTree)
        self.harness.clock.now += 0.3
        let second: [String: Any] = try await self.harness.read(.inTree)
        XCTAssertEqual(self.harness.provider.tapCalls.count, 1)
        XCTAssertEqual(first["labels"] as? [String], ["Not Now"])
        XCTAssertEqual(second["labels"] as? [String], [])
        XCTAssertEqual(second["withheld"] as? Bool, true)
    }

    internal func testALabelStillMatchingOnAChangedScreenIsDeclinedWithoutGivingUp() async throws {
        self.harness.push([AlertHarness.savePassword], pacing: AlertPacing(pollInterval: 0))
        self.harness.provider.elementsToReturn = [
            self.harness.treeButton("Save Password"), self.harness.treeButton("Not Now"),
        ]
        _ = try await self.harness.read(.inTree)
        self.harness.provider.elementsToReturn = [
            self.harness.treeButton("Save Password"), self.harness.treeButton("Not Now"),
            self.harness.treeButton("Edit", identifier: "edit"),
        ]
        self.harness.clock.now += 2
        let reply: [String: Any] = try await self.harness.read(.inTree)
        XCTAssertEqual(self.harness.provider.tapCalls.count, 1)
        XCTAssertEqual((reply["gaveUp"] as? [Any])?.count, 0)
    }

    internal func testAnInTreeShowingStillUpReachesTheCeilingAndRecordsGaveUpBesideItsAnswer() async throws {
        self.harness.push([AlertHarness.savePassword], pacing: AlertPacing(pollInterval: 0, maxTaps: 2))
        self.harness.provider.elementsToReturn = [
            self.harness.treeButton("Save Password"), self.harness.treeButton("Not Now"),
        ]
        var answered: [String] = []
        var gaveUp: [[String: Any]] = []
        for _ in 0..<4 {
            let reply: [String: Any] = try await self.harness.read(.inTree)
            answered += reply["labels"] as? [String] ?? []
            gaveUp += reply["gaveUp"] as? [JSONObject] ?? []
            self.harness.clock.now += 1
        }
        XCTAssertEqual(self.harness.provider.tapCalls.count, 2)
        XCTAssertEqual(answered, ["Not Now"])
        XCTAssertEqual(gaveUp.count, 1)
        XCTAssertEqual(gaveUp.first?["surface"] as? String, "inTree")
    }

    internal func testAnUnhittableInTreeButtonGivesUpPastTheBound() async throws {
        self.harness.push([AlertHarness.savePassword], pacing: AlertPacing(pollInterval: 0, giveUp: 2.0))
        self.harness.provider.elementsToReturn = [
            self.harness.treeButton("Save Password"), self.harness.treeButton("Not Now"),
        ]
        self.harness.provider.tapResult = .notHittable
        let first: [String: Any] = try await self.harness.read(.inTree)
        self.harness.clock.now += 1
        let early: [String: Any] = try await self.harness.read(.inTree)
        self.harness.clock.now += 1.5
        let late: [String: Any] = try await self.harness.read(.inTree)
        XCTAssertEqual((first["gaveUp"] as? [Any])?.count, 0)
        XCTAssertEqual((early["gaveUp"] as? [Any])?.count, 0)
        XCTAssertEqual((late["gaveUp"] as? [Any])?.count, 1)
        XCTAssertEqual(late["labels"] as? [String], [])
    }

    internal func testAnInTreeKeyReArmsWhenItsLabelLeavesTheTree() async throws {
        self.harness.push([AlertHarness.savePassword], pacing: AlertPacing(pollInterval: 0))
        self.harness.provider.elementsToReturn = [
            self.harness.treeButton("Save Password"), self.harness.treeButton("Not Now"),
        ]
        _ = try await self.harness.read(.inTree)
        self.harness.provider.elementsToReturn = []
        _ = try await self.harness.read(.inTree)
        self.harness.provider.elementsToReturn = [
            self.harness.treeButton("Save Password"), self.harness.treeButton("Not Now"),
        ]
        let again: [String: Any] = try await self.harness.read(.inTree)
        XCTAssertEqual(again["labels"] as? [String], ["Not Now"])
    }

    internal func testASheetReturningOverAnAppButtonWithTheSameLabelIsANewShowing() async throws {
        // The app's own identifier-less "Not Now" stays once the sheet closes; the key must still
        // re-arm, since no rule matches the tree without the sheet's identifying labels.
        self.harness.push([AlertHarness.savePassword], pacing: AlertPacing(pollInterval: 0))
        let sheet: [ElementSnapshot] = [self.harness.treeButton("Save Password"), self.harness.treeButton("Not Now")]
        let appOnly: [ElementSnapshot] = [self.harness.treeButton("Not Now")]
        self.harness.provider.elementsToReturn = sheet
        self.harness.provider.afterTap = { [provider = self.harness.provider] in provider.elementsToReturn = appOnly }
        let first: [String: Any] = try await self.harness.read(.inTree)
        self.harness.provider.afterTap = nil
        self.harness.provider.elementsToReturn = sheet
        let again: [String: Any] = try await self.harness.read(.inTree)
        XCTAssertEqual(first["labels"] as? [String], ["Not Now"])
        XCTAssertEqual(again["labels"] as? [String], ["Not Now"])
        XCTAssertEqual(self.harness.provider.tapCalls.count, 2)
    }

    internal func testAMonitorPressAfterAFailedResolvingPressIsRecordedAndSaysSo() async throws {
        self.harness.push([AlertHarness.notifications], pacing: AlertPacing(pollInterval: 0))
        self.harness.provider.systemAlertButtons = self.harness.alertButtons(["Allow", "Don’t Allow"])
        self.harness.provider.tapResult = .stale
        _ = try await self.harness.read()
        XCTAssertTrue(
            self.harness.store.recordMonitorPress(AlertHarness.notifications, alert: ["Allow", "Don’t Allow"])
        )
        XCTAssertEqual(self.harness.store.drain().tapped, ["Don’t Allow"])
    }

    internal func testNoActuationReArmsAnInTreeKey() async throws {
        self.harness.push([AlertHarness.savePassword], pacing: AlertPacing(pollInterval: 0))
        self.harness.provider.elementsToReturn = [
            self.harness.treeButton("Save Password"), self.harness.treeButton("Not Now"),
        ]
        _ = try await self.harness.read(.inTree)
        _ = try await self.harness.handler.swipe(.init(body: .json(.init(from: [0, 0], to: [0, 100]))))
        let again: [String: Any] = try await self.harness.read(.inTree)
        XCTAssertEqual(again["labels"] as? [String], [])
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
