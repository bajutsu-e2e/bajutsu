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
            enabled: Bool? = true
        ) -> BajutsuAppCommand {
            var payload: [String: Any] = ["id": id, "capability": capability]
            if let enabled { payload["enabled"] = enabled }
            return BajutsuAppCommand(id: id, capability: capability, payload: payload)
        }

        // --- decoding ---

        internal func testDecodesEveryCommandInTheOrderBajutsuQueuedThem() {
            let commands = drained(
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
            XCTAssertTrue(drained("[]").isEmpty)
        }

        internal func testACommandWithoutAnIdIsDropped() {
            // Nothing ties it to a wait, so there is no acknowledgement to send for it; the neighbour
            // that does carry an id still arrives.
            let commands = drained(
                """
                [{"capability": "touch_visualization", "enabled": true},
                 {"id": "", "capability": "touch_visualization", "enabled": true},
                 {"id": "c9", "capability": "touch_visualization", "enabled": true}]
                """
            )
            XCTAssertEqual(commands.map(\.id), ["c9"])
        }

        internal func testAResponseThatIsNotAnArrayDecodesToNothing() {
            XCTAssertTrue(drained(#"{"id": "c1", "capability": "touch_visualization"}"#).isEmpty)
        }

        internal func testMalformedJSONDecodesToNothing() {
            XCTAssertTrue(drained("not json at all").isEmpty)
        }

        internal func testACommandInAShapeThisBuildPredatesSurvivesDecoding() {
            // A capability newer than this build, in a shape carrying no `enabled`. Decoding keeps it so
            // `apply` can refuse it by name; dropping it here would leave bajutsu's wait timing out blind.
            let commands = drained(#"[{"id": "c1", "capability": "request_stubs", "rules": []}]"#)
            XCTAssertEqual(commands.map(\.capability), ["request_stubs"])
        }

        // --- dispatch ---

        internal func testTouchVisualizationCommandTogglesTheMarkers() {
            XCTAssertTrue(BajutsuControlChannel.apply(command(enabled: false)).applied)
            XCTAssertFalse(BajutsuTouch.markersVisible)

            XCTAssertTrue(BajutsuControlChannel.apply(command(enabled: true)).applied)
            XCTAssertTrue(BajutsuTouch.markersVisible)
        }

        internal func testAnUnsupportedCapabilityIsRefusedByNameRatherThanIgnored() {
            let outcome = BajutsuControlChannel.apply(command(capability: "request_stubs"))
            XCTAssertFalse(outcome.applied)
            XCTAssertTrue(
                outcome.reason.contains("request_stubs"),
                "the reason has to name the capability bajutsu asked for, got: \(outcome.reason)"
            )
        }

        internal func testACommandNamingNoCapabilityIsRefusedWithItsOwnReason() {
            let outcome = BajutsuControlChannel.apply(command(capability: ""))
            XCTAssertFalse(outcome.applied)
            XCTAssertFalse(outcome.reason.isEmpty)
        }

        internal func testATouchVisualizationCommandWithoutAStateIsRefused() {
            BajutsuTouch.setMarkersVisible(false)
            let outcome = BajutsuControlChannel.apply(command(enabled: nil))
            XCTAssertFalse(outcome.applied)
            XCTAssertFalse(outcome.reason.isEmpty)
            XCTAssertFalse(BajutsuTouch.markersVisible, "a refused command must change nothing")
        }

        internal func testAStubTableCommandReplacesTheWholeSharedTable() {
            BajutsuMocks.shared.replace(with: [["match": ["path": "/old"], "respond": ["status": 200]]])
            let table: [[String: Any]] = [["match": ["path": "/me"], "respond": ["status": 500]]]
            let swap = BajutsuAppCommand(
                id: "c2",
                capability: "stub_table",
                payload: ["id": "c2", "capability": "stub_table", "mocks": table]
            )
            XCTAssertTrue(BajutsuControlChannel.apply(swap).applied)
            XCTAssertEqual(BajutsuMocks.shared.rules.map(\.path), ["/me"], "replaced, never merged")

            let clear = BajutsuAppCommand(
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
                let outcome = BajutsuControlChannel.apply(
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
                let outcome = BajutsuControlChannel.apply(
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
            let refused = BajutsuControlChannel.report(
                for: command(),
                outcome: .refused("no such thing")
            )
            XCTAssertEqual(refused["id"] as? String, "c1")
            XCTAssertEqual(refused["applied"] as? Bool, false)
            XCTAssertEqual(refused["reason"] as? String, "no such thing")

            let accepted = BajutsuControlChannel.report(for: command(), outcome: .accepted)
            XCTAssertEqual(accepted["applied"] as? Bool, true)
            XCTAssertEqual(accepted["reason"] as? String, "")
        }

        internal func testTheEndpointsSitUnderTheCollectorRoot() {
            let endpoint = BajutsuControlChannel.endpoints(
                collector: URL(string: "http://127.0.0.1:6801")!,
                credential: .bearer("t")
            )
            XCTAssertEqual(endpoint.commands.absoluteString, "http://127.0.0.1:6801/commands")
            XCTAssertEqual(endpoint.acknowledge.absoluteString, "http://127.0.0.1:6801/commands/ack")
        }

        // --- activation ---

        private static let collector = URL(string: "http://127.0.0.1:1")!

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
            let enabled = [BajutsuControlChannel.activationKey: "1"]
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

        // --- the round trip ---

        internal func testAQueuedCommandIsDrainedAppliedAndAcknowledgedOverTheWire() throws {
            // The pure pieces above check the shapes; this checks that the poll round actually sends
            // them — the method, path, and bearer token of the drain, and the report that follows it —
            // for a host that announced no signed scheme (BE-0459's bearer fallback).
            let collector = LoopbackCollectorStub()
            let acknowledged = expectation(description: "the app reported on the command")
            // Both set before the listener exists, so the serving thread never races the test's own.
            collector.onAcknowledge = { acknowledged.fulfill() }
            collector.enqueue(#"[{"id": "c7", "capability": "touch_visualization", "enabled": false}]"#)
            let port = try collector.start()
            defer { collector.stop() }

            BajutsuControlChannel.startIfEnabled(
                environment: [BajutsuControlChannel.activationKey: "1"],
                collector: URL(string: "http://127.0.0.1:\(port)")!,
                credential: .bearer("run-token")
            )
            wait(for: [acknowledged], timeout: 10)

            let drain = try XCTUnwrap(collector.requests.first { $0.path == "/commands" })
            XCTAssertEqual(drain.method, "GET")
            XCTAssertEqual(drain.authorization, "Bearer run-token")

            let report = try XCTUnwrap(collector.requests.first { $0.path == "/commands/ack" })
            XCTAssertEqual(report.method, "POST")
            XCTAssertEqual(report.authorization, "Bearer run-token")
            let body = try XCTUnwrap(
                try JSONSerialization.jsonObject(with: report.body) as? [String: Any]
            )
            XCTAssertEqual(body["id"] as? String, "c7")
            XCTAssertEqual(body["applied"] as? Bool, true)

            XCTAssertFalse(BajutsuTouch.markersVisible, "the command's state has to have taken effect")
        }

        internal func testAnUnservedPathActuallyEndsThePollLoop() throws {
            // The predicate above says a 404 is terminal; this says the poll round acts on it, so that
            // dropping `poll`'s terminal branch fails a test instead of silently leaving a 150 ms timer
            // inside the app for the rest of the process's life.
            let collector = LoopbackCollectorStub()
            let port = try collector.start()
            defer { collector.stop() }

            BajutsuControlChannel.startIfEnabled(
                environment: [BajutsuControlChannel.activationKey: "1"],
                // The stub 404s every path but `/commands`, the same way unit 1's `do_GET` does, so a
                // root carrying an extra segment stands in for a version-skewed poll.
                collector: URL(string: "http://127.0.0.1:\(port)/skewed")!,
                credential: .bearer("run-token")
            )

            // A condition wait, not a duration: nothing else clears `endpoint`, so the loop going quiet
            // is the terminal branch having fired.
            wait(
                for: [
                    XCTNSPredicateExpectation(
                        predicate: NSPredicate { _, _ in !BajutsuControlChannel.isRunning },
                        object: nil
                    )
                ],
                timeout: 10
            )
            // Asserted after the wait rather than before it, where a 404 answered faster than the test
            // thread resumes would make it flaky. A recorded drain is what rules out the loop having
            // never started, which is the other way the wait above could be satisfied.
            XCTAssertEqual(collector.requests.map(\.path), ["/skewed/commands"])
        }

        // --- the signed scheme (BE-0459) ---

        private static let signed = CollectorCredential(token: "run-token", signs: true)

        /// Start the channel against `collector` with the signed credential, on its bare root.
        private func startSigned(_ collector: LoopbackCollectorStub) throws {
            let port = try collector.start()
            BajutsuControlChannel.startIfEnabled(
                environment: [BajutsuControlChannel.activationKey: "1"],
                collector: URL(string: "http://127.0.0.1:\(port)")!,
                credential: Self.signed
            )
        }

        /// Wait until the stub has recorded `count` drains — the loop's own progress, not a duration.
        private func waitForDrains(_ collector: LoopbackCollectorStub, _ count: Int) {
            wait(
                for: [
                    XCTNSPredicateExpectation(
                        predicate: NSPredicate { _, _ in
                            collector.requests.filter { $0.path == "/commands" }.count >= count
                        },
                        object: nil
                    )
                ],
                timeout: 10
            )
        }

        internal func testASignedDrainAndItsAcknowledgementCarryVerifiableSignatures() throws {
            let collector = LoopbackCollectorStub()
            let acknowledged = expectation(description: "the app reported on the command")
            collector.onAcknowledge = { acknowledged.fulfill() }
            collector.signingToken = "run-token"
            collector.enqueue(#"[{"id": "c8", "capability": "touch_visualization", "enabled": false}]"#)
            try startSigned(collector)
            defer { collector.stop() }
            wait(for: [acknowledged], timeout: 10)

            for request in collector.requests {
                let nonce = try XCTUnwrap(LoopbackCollectorStub.nonce(in: request.authorization))
                XCTAssertEqual(
                    request.authorization,
                    CollectorSigning.authorization(
                        token: "run-token",
                        method: request.method,
                        path: request.path,
                        nonce: nonce,
                        body: request.body
                    )
                )
                XCTAssertFalse(request.authorization.contains("run-token"), "the token stays off the wire")
            }
            let nonces = collector.requests.compactMap { LoopbackCollectorStub.nonce(in: $0.authorization) }
            XCTAssertEqual(Set(nonces).count, nonces.count, "every request carries a fresh nonce")
            XCTAssertFalse(BajutsuTouch.markersVisible)
        }

        internal func testADrainWhoseAnswerFailsVerificationAppliesNothing() throws {
            // Signed with a token other than the app's: an answer rewritten on the route.
            let collector = LoopbackCollectorStub()
            collector.signingToken = "not-the-run-token"
            try assertNothingApplied(by: collector)
        }

        internal func testAnUnsignedDrainAnswerAppliesNothing() throws {
            try assertNothingApplied(by: LoopbackCollectorStub())
        }

        internal func testADrainAnswerSignedForAnEarlierPollAppliesNothing() throws {
            // Genuinely the collector's signature, over another request's nonce: a replayed answer.
            let collector = LoopbackCollectorStub()
            collector.signingToken = "run-token"
            collector.staleNonce = CollectorSigning.newNonce()
            try assertNothingApplied(by: collector)
        }

        /// Serve one queued command through `collector`, and check the app neither applied nor
        /// acknowledged it while polling on.
        private func assertNothingApplied(by collector: LoopbackCollectorStub) throws {
            collector.enqueue(#"[{"id": "c9", "capability": "touch_visualization", "enabled": false}]"#)
            try startSigned(collector)
            defer { collector.stop() }

            // Two drains: the forged answer was handled, and polling went on rather than ending.
            waitForDrains(collector, 2)
            XCTAssertTrue(BajutsuTouch.markersVisible, "a forged answer must not be applied")
            XCTAssertFalse(collector.requests.contains { $0.path == "/commands/ack" })
            XCTAssertTrue(BajutsuControlChannel.isRunning)
        }

        internal func testTheChannelKeepsPollingAfterA409() throws {
            let collector = LoopbackCollectorStub()
            let acknowledged = expectation(description: "the app reported on the command")
            collector.onAcknowledge = { acknowledged.fulfill() }
            collector.signingToken = "run-token"
            collector.drainStatuses = [409, 409]
            collector.enqueue(#"[{"id": "c10", "capability": "touch_visualization", "enabled": false}]"#)
            try startSigned(collector)
            defer { collector.stop() }

            wait(for: [acknowledged], timeout: 10)
            XCTAssertGreaterThanOrEqual(collector.requests.filter { $0.path == "/commands" }.count, 3)
            XCTAssertTrue(BajutsuControlChannel.isRunning)
        }

        internal func testTheChannelStopsAfterA401() throws {
            let collector = LoopbackCollectorStub()
            collector.drainStatuses = [401]
            try startSigned(collector)
            defer { collector.stop() }

            wait(
                for: [
                    XCTNSPredicateExpectation(
                        predicate: NSPredicate { _, _ in !BajutsuControlChannel.isRunning },
                        object: nil
                    )
                ],
                timeout: 10
            )
            XCTAssertEqual(collector.requests.map(\.path), ["/commands"])
        }
    }

#endif
