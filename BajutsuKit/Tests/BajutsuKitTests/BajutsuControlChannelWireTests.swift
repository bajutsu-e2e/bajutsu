import Foundation
import XCTest

@testable import BajutsuKit

#if BAJUTSU_ENABLE_CONTROL_CHANNEL

    /// The control channel's poll round over a real socket, against `LoopbackCollectorStub`.
    internal final class BajutsuControlChannelWireTests: XCTestCase {
        private static let signed: CollectorCredential = .init(token: "run-token", signs: true)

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

        // --- the round trip ---

        internal func testAQueuedCommandIsDrainedAppliedAndAcknowledgedOverTheWire() throws {
            // The pure pieces above check the shapes; this checks that the poll round actually sends
            // them — the method, path, and bearer token of the drain, and the report that follows it —
            // for a host that announced no signed scheme (BE-0459's bearer fallback).
            let collector: LoopbackCollectorStub = .init()
            let acknowledged: XCTestExpectation = self.expectation(description: "the app reported on the command")
            // Both set before the listener exists, so the serving thread never races the test's own.
            collector.onAcknowledge = { acknowledged.fulfill() }
            collector.enqueue(#"[{"id": "c7", "capability": "touch_visualization", "enabled": false}]"#)
            let port: UInt16 = try collector.start()
            defer { collector.stop() }

            BajutsuControlChannel.startIfEnabled(
                environment: [BajutsuControlChannel.activationKey: "1"],
                collector: try XCTUnwrap(URL(string: "http://127.0.0.1:\(port)")),
                credential: .bearer("run-token")
            )
            self.wait(for: [acknowledged], timeout: 10)

            let drain: LoopbackCollectorStub.Request = try XCTUnwrap(
                collector.requests.first { $0.path == "/commands" }
            )
            XCTAssertEqual(drain.method, "GET")
            XCTAssertEqual(drain.authorization, "Bearer run-token")

            let report: LoopbackCollectorStub.Request = try XCTUnwrap(
                collector.requests.first { $0.path == "/commands/ack" }
            )
            XCTAssertEqual(report.method, "POST")
            XCTAssertEqual(report.authorization, "Bearer run-token")
            let body: [String: Any] = try XCTUnwrap(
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
            let collector: LoopbackCollectorStub = .init()
            let port: UInt16 = try collector.start()
            defer { collector.stop() }

            BajutsuControlChannel.startIfEnabled(
                environment: [BajutsuControlChannel.activationKey: "1"],
                // The stub 404s every path but `/commands`, the same way unit 1's `do_GET` does, so a
                // root carrying an extra segment stands in for a version-skewed poll.
                collector: try XCTUnwrap(URL(string: "http://127.0.0.1:\(port)/skewed")),
                credential: .bearer("run-token")
            )

            // A condition wait, not a duration: nothing else clears `endpoint`, so the loop going quiet
            // is the terminal branch having fired.
            self.wait(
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

        /// Start the channel against `collector` with the signed credential, on its bare root.
        private func startSigned(_ collector: LoopbackCollectorStub) throws {
            let port: UInt16 = try collector.start()
            BajutsuControlChannel.startIfEnabled(
                environment: [BajutsuControlChannel.activationKey: "1"],
                collector: try XCTUnwrap(URL(string: "http://127.0.0.1:\(port)")),
                credential: Self.signed
            )
        }

        /// Wait until the stub has recorded `count` drains — the loop's own progress, not a duration.
        private func waitForDrains(_ collector: LoopbackCollectorStub, _ count: Int) {
            self.wait(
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
            let collector: LoopbackCollectorStub = .init()
            let acknowledged: XCTestExpectation = self.expectation(description: "the app reported on the command")
            collector.onAcknowledge = { acknowledged.fulfill() }
            collector.signingToken = "run-token"
            collector.enqueue(#"[{"id": "c8", "capability": "touch_visualization", "enabled": false}]"#)
            try self.startSigned(collector)
            defer { collector.stop() }
            self.wait(for: [acknowledged], timeout: 10)

            for request in collector.requests {
                let nonce: String = try XCTUnwrap(LoopbackCollectorStub.nonce(in: request.authorization))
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
            let nonces: [String] = collector.requests.compactMap { LoopbackCollectorStub.nonce(in: $0.authorization) }
            XCTAssertEqual(Set(nonces).count, nonces.count, "every request carries a fresh nonce")
            XCTAssertFalse(BajutsuTouch.markersVisible)
        }

        internal func testADrainWhoseAnswerFailsVerificationAppliesNothing() throws {
            // Signed with a token other than the app's: an answer rewritten on the route.
            let collector: LoopbackCollectorStub = .init()
            collector.signingToken = "not-the-run-token"
            try self.assertNothingApplied(by: collector)
        }

        internal func testAnUnsignedDrainAnswerAppliesNothing() throws {
            try self.assertNothingApplied(by: LoopbackCollectorStub())
        }

        internal func testADrainAnswerSignedForAnEarlierPollAppliesNothing() throws {
            // Genuinely the collector's signature, over another request's nonce: a replayed answer.
            let collector: LoopbackCollectorStub = .init()
            collector.signingToken = "run-token"
            collector.staleNonce = CollectorSigning.newNonce()
            try self.assertNothingApplied(by: collector)
        }

        /// Serve one queued command through `collector`, and check the app neither applied nor
        /// acknowledged it while polling on.
        private func assertNothingApplied(by collector: LoopbackCollectorStub) throws {
            collector.enqueue(#"[{"id": "c9", "capability": "touch_visualization", "enabled": false}]"#)
            try self.startSigned(collector)
            defer { collector.stop() }

            // Two drains: the forged answer was handled, and polling went on rather than ending.
            self.waitForDrains(collector, 2)
            XCTAssertTrue(BajutsuTouch.markersVisible, "a forged answer must not be applied")
            XCTAssertFalse(collector.requests.contains { $0.path == "/commands/ack" })
            XCTAssertTrue(BajutsuControlChannel.isRunning)
        }

        internal func testTheChannelKeepsPollingAfterA409() throws {
            let collector: LoopbackCollectorStub = .init()
            let acknowledged: XCTestExpectation = self.expectation(description: "the app reported on the command")
            collector.onAcknowledge = { acknowledged.fulfill() }
            collector.signingToken = "run-token"
            collector.drainStatuses = [409, 409]
            collector.enqueue(#"[{"id": "c10", "capability": "touch_visualization", "enabled": false}]"#)
            try self.startSigned(collector)
            defer { collector.stop() }

            self.wait(for: [acknowledged], timeout: 10)
            XCTAssertGreaterThanOrEqual(collector.requests.filter { $0.path == "/commands" }.count, 3)
            XCTAssertTrue(BajutsuControlChannel.isRunning)
        }

        internal func testTheChannelStopsAfterA401() throws {
            let collector: LoopbackCollectorStub = .init()
            collector.drainStatuses = [401]
            try self.startSigned(collector)
            defer { collector.stop() }

            self.wait(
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

        deinit {
            // XCTest requires no teardown of the instance itself.
        }
    }

#endif
