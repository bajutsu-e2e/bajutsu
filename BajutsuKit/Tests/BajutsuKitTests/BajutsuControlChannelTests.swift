import Foundation
import XCTest

@testable import BajutsuKit

// Selected by the same compilation condition as the channel itself, so the unflagged `swift test`
// in CI still compiles this file — to nothing, which is what proves the compile-out is clean.
#if BAJUTSU_ENABLE_CONTROL_CHANNEL

    /// Unit tests for the app side of the in-app control channel (BE-0365 unit 2) — the decoding,
    /// dispatch, and acknowledgement shaping, which are pure Foundation and need no Simulator (so they
    /// run in `swift test` on a plain macOS runner, like the mock-matching tests beside them).
    internal final class BajutsuControlChannelTests: XCTestCase {
        private static let collector: URL = BajutsuControlChannelTests.fixtureURL("http://127.0.0.1:1")

        private static func fixtureURL(_ text: String) -> URL {
            guard let url = URL(string: text) else {
                preconditionFailure("not a URL: \(text)")
            }
            return url
        }

        override internal func setUp() {
            super.setUp()
            // A loop an earlier test class left running would drain this one's commands.
            BajutsuControlChannel.stop()
        }

        override internal func tearDown() {
            BajutsuControlChannel.stop()
            BajutsuTouch.setMarkersVisible(true)
            BajutsuMocks.shared.replace(with: [])
            super.tearDown()
        }

        private func drained(_ json: String) -> [BajutsuAppCommand] {
            BajutsuControlChannel.commands(from: Data(json.utf8))
        }

        private func command(
            id: String = "c1",
            capability: String = "touch_visualization",
            state: [String: Any] = ["enabled": true]
        ) -> BajutsuAppCommand {
            var payload: [String: Any] = state
            payload["id"] = id
            payload["capability"] = capability
            return BajutsuAppCommand(id: id, capability: capability, payload: payload)
        }

        // --- decoding ---

        internal func testDecodesEveryCommandInTheOrderBajutsuQueuedThem() {
            let commands: [BajutsuAppCommand] = self.drained(
                """
                [{"id": "c1", "capability": "touch_visualization", "enabled": false},
                 {"id": "c2", "capability": "touch_visualization", "enabled": true}]
                """
            )
            XCTAssertEqual(commands.map(\.id), ["c1", "c2"])
            XCTAssertEqual(commands.map(\.capability), ["touch_visualization", "touch_visualization"])
            XCTAssertEqual(commands.first?.payload["enabled"] as? Bool, false)
        }

        internal func testAnEmptyDrainDecodesToNothing() {
            XCTAssertTrue(self.drained("[]").isEmpty)
        }

        internal func testACommandWithoutAnIdIsDropped() {
            // Nothing ties it to a wait, so there is no acknowledgement to send for it; the neighbour
            // that does carry an id still arrives.
            let commands: [BajutsuAppCommand] = self.drained(
                """
                [{"capability": "touch_visualization", "enabled": true},
                 {"id": "", "capability": "touch_visualization", "enabled": true},
                 {"id": "c9", "capability": "touch_visualization", "enabled": true}]
                """
            )
            XCTAssertEqual(commands.map(\.id), ["c9"])
        }

        internal func testAResponseThatIsNotAnArrayDecodesToNothing() {
            XCTAssertTrue(self.drained(#"{"id": "c1", "capability": "touch_visualization"}"#).isEmpty)
        }

        internal func testMalformedJSONDecodesToNothing() {
            XCTAssertTrue(self.drained("not json at all").isEmpty)
        }

        internal func testACommandInAShapeThisBuildPredatesSurvivesDecoding() {
            // A capability newer than this build, in a shape carrying no `enabled`. Decoding keeps it so
            // `apply` can refuse it by name; dropping it here would leave bajutsu's wait timing out blind.
            let commands: [BajutsuAppCommand] = self.drained(
                #"[{"id": "c1", "capability": "request_stubs", "rules": []}]"#
            )
            XCTAssertEqual(commands.map(\.capability), ["request_stubs"])
        }

        // --- dispatch ---

        internal func testTouchVisualizationCommandTogglesTheMarkers() {
            XCTAssertTrue(BajutsuControlChannel.apply(self.command(state: ["enabled": false])).applied)
            XCTAssertFalse(BajutsuTouch.markersVisible)

            XCTAssertTrue(BajutsuControlChannel.apply(self.command(state: ["enabled": true])).applied)
            XCTAssertTrue(BajutsuTouch.markersVisible)
        }

        internal func testAnUnsupportedCapabilityIsRefusedByNameRatherThanIgnored() {
            let outcome: BajutsuCommandOutcome = BajutsuControlChannel.apply(self.command(capability: "request_stubs"))
            XCTAssertFalse(outcome.applied)
            XCTAssertTrue(
                outcome.reason.contains("request_stubs"),
                "the reason has to name the capability bajutsu asked for, got: \(outcome.reason)"
            )
        }

        internal func testACommandNamingNoCapabilityIsRefusedWithItsOwnReason() {
            let outcome: BajutsuCommandOutcome = BajutsuControlChannel.apply(self.command(capability: ""))
            XCTAssertFalse(outcome.applied)
            XCTAssertFalse(outcome.reason.isEmpty)
        }

        internal func testATouchVisualizationCommandWithoutAStateIsRefused() {
            BajutsuTouch.setMarkersVisible(false)
            let outcome: BajutsuCommandOutcome = BajutsuControlChannel.apply(self.command(state: [:]))
            XCTAssertFalse(outcome.applied)
            XCTAssertFalse(outcome.reason.isEmpty)
            XCTAssertFalse(BajutsuTouch.markersVisible, "a refused command must change nothing")
        }

        internal func testAStubTableCommandReplacesTheWholeSharedTable() {
            BajutsuMocks.shared.replace(with: [["match": ["path": "/old"], "respond": ["status": 200]]])
            let table: [[String: Any]] = [["match": ["path": "/me"], "respond": ["status": 500]]]
            let swap: BajutsuAppCommand = .init(
                id: "c2",
                capability: "stub_table",
                payload: ["id": "c2", "capability": "stub_table", "mocks": table]
            )
            XCTAssertTrue(BajutsuControlChannel.apply(swap).applied)
            XCTAssertEqual(BajutsuMocks.shared.rules.map(\.path), ["/me"], "replaced, never merged")

            let clear: BajutsuAppCommand = .init(
                id: "c3",
                capability: "stub_table",
                payload: ["id": "c3", "capability": "stub_table", "mocks": [[String: Any]]()]
            )
            XCTAssertTrue(BajutsuControlChannel.apply(clear).applied)
            XCTAssertTrue(BajutsuMocks.shared.rules.isEmpty, "an empty table removes every stub")
        }

        internal func testAStubTableCommandWithoutAnArrayOfObjectsIsRefusedAndChangesNothing() {
            BajutsuMocks.shared.replace(with: [["match": ["path": "/kept"]]])
            for payload: [String: Any] in [
                ["id": "c1", "capability": "stub_table"],
                ["id": "c1", "capability": "stub_table", "mocks": ["not an object"]],
            ] {
                let outcome: BajutsuCommandOutcome = BajutsuControlChannel.apply(
                    BajutsuAppCommand(id: "c1", capability: "stub_table", payload: payload)
                )
                XCTAssertFalse(outcome.applied)
                XCTAssertTrue(outcome.reason.contains("mocks"), "got: \(outcome.reason)")
            }
            XCTAssertEqual(BajutsuMocks.shared.rules.map(\.path), ["/kept"])
        }

        internal func testAStubTableWithAnyRuleTheAppCannotInstallAsWrittenIsRefusedWhole() {
            BajutsuMocks.shared.replace(with: [["match": ["path": "/kept"]]])
            let bad: [(Any, String)] = [
                ([["respond": ["status": 500]]], "mocks[0]: no 'match' object"),
                ([["match": ["path": "/ok"]], ["match": ["pathMatches": "("]]], "mocks[1]: match.pathMatches"),
                ([["match": ["path": 7]]], "match.path is not a string"),
                ([["match": ["path": "/a"], "respond": ["status": "500"]]], "respond.status"),
            ]
            for (mocks, expected) in bad {
                let outcome: BajutsuCommandOutcome = BajutsuControlChannel.apply(
                    BajutsuAppCommand(
                        id: "c1",
                        capability: "stub_table",
                        payload: ["id": "c1", "capability": "stub_table", "mocks": mocks]
                    )
                )
                XCTAssertFalse(outcome.applied)
                XCTAssertTrue(outcome.reason.contains(expected), "got: \(outcome.reason)")
            }
            XCTAssertEqual(BajutsuMocks.shared.rules.map(\.path), ["/kept"], "no partial install")
        }

        // --- the acknowledgement ---

        internal func testTheReportCarriesTheThreeFieldsTheCollectorReads() {
            let refused: [String: Any] = BajutsuControlChannel.report(
                for: self.command(),
                outcome: .refused("no such thing")
            )
            XCTAssertEqual(refused["id"] as? String, "c1")
            XCTAssertEqual(refused["applied"] as? Bool, false)
            XCTAssertEqual(refused["reason"] as? String, "no such thing")

            let accepted: [String: Any] = BajutsuControlChannel.report(for: self.command(), outcome: .accepted)
            XCTAssertEqual(accepted["applied"] as? Bool, true)
            XCTAssertEqual(accepted["reason"] as? String, "")
        }

        internal func testTheEndpointsSitUnderTheCollectorRoot() throws {
            let endpoint: BajutsuControlChannel.Endpoint = BajutsuControlChannel.endpoints(
                collector: try XCTUnwrap(URL(string: "http://127.0.0.1:6801")),
                credential: .bearer("t")
            )
            XCTAssertEqual(endpoint.commands.absoluteString, "http://127.0.0.1:6801/commands")
            XCTAssertEqual(endpoint.acknowledge.absoluteString, "http://127.0.0.1:6801/commands/ack")
        }

        // --- activation ---

        internal func testTheChannelIsInertWithoutItsLaunchEnvKey() {
            BajutsuControlChannel.startIfEnabled(
                environment: [:],
                collector: Self.collector,
                credential: .bearer("t")
            )
            XCTAssertFalse(BajutsuControlChannel.isRunning)

            BajutsuControlChannel.startIfEnabled(
                environment: [BajutsuControlChannel.activationKey: "0"],
                collector: Self.collector,
                credential: .bearer("t")
            )
            XCTAssertFalse(BajutsuControlChannel.isRunning)
        }

        internal func testTheChannelIsInertWithoutACollectorToPoll() {
            let enabled: [String: String] = [BajutsuControlChannel.activationKey: "1"]
            BajutsuControlChannel.startIfEnabled(
                environment: enabled,
                collector: nil,
                credential: .bearer("t")
            )
            XCTAssertFalse(BajutsuControlChannel.isRunning)

            BajutsuControlChannel.startIfEnabled(
                environment: enabled,
                collector: Self.collector,
                credential: nil
            )
            XCTAssertFalse(BajutsuControlChannel.isRunning)
        }

        internal func testARejectedTokenOrAnUnservedPathReadsAsTerminal() {
            // Neither answer can be retried into a working channel, and a loop that kept asking would
            // leave a timer running inside the app under test for the rest of its life.
            XCTAssertTrue(BajutsuControlChannel.isTerminal(status: 401))
            XCTAssertTrue(BajutsuControlChannel.isTerminal(status: 404))
            // A busy or restarting collector is weather, not misconfiguration, so polling continues.
            XCTAssertFalse(BajutsuControlChannel.isTerminal(status: 200))
            // A copy of the poll that arrived first (BE-0459) says nothing about the next one.
            XCTAssertFalse(BajutsuControlChannel.isTerminal(status: 409))
            XCTAssertFalse(BajutsuControlChannel.isTerminal(status: 503))
            XCTAssertFalse(BajutsuControlChannel.isTerminal(status: nil))
        }

        internal func testTheChannelStartsWhenBothGuardsAreSatisfiedAndStopsOnRequest() {
            BajutsuControlChannel.startIfEnabled(
                environment: [BajutsuControlChannel.activationKey: "1"],
                collector: Self.collector,
                credential: .bearer("t")
            )
            XCTAssertTrue(BajutsuControlChannel.isRunning)

            BajutsuControlChannel.stop()
            XCTAssertFalse(BajutsuControlChannel.isRunning)
        }

        deinit {
            // XCTest requires no teardown of the instance itself.
        }
    }

#endif
