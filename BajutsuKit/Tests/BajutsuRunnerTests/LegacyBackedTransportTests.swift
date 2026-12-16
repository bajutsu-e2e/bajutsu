import Foundation
import XCTest

@testable import BajutsuRunner

/// The transport is what Unit 4 inserts between the runner's socket and the generated handlers (BE-0381).
///
/// `TransportParityTests` checks that each endpoint still answers what it always did; this suite
/// checks the properties of the transport itself, which no per-endpoint comparison would notice:
/// that every operation the contract declares actually registered, and that BE-0287's guarantee —
/// `/health` stays answerable — survives the hop through `async` handlers.
///
/// The hand-rolled server's other concurrency guarantee — BE-0323's "no two XCUITest operations run
/// or *re-enter* concurrently", now held by `APIHandler.operations` — is pinned by
/// `APIHandlerConcurrencyTests` instead, which asserts the queue's serialness directly. It does not
/// belong to a live-server test: measured on this stack, a provider probe counting its own overlap
/// reports 1 even with that queue made `attributes: .concurrent` and genuinely running two
/// operations at once, because the second operation's `DispatchQueue.main.sync` cannot be drained
/// while the first's main block is executing. That suite's docstring carries the measurement.
internal final class LegacyBackedTransportTests: XCTestCase {
    /// Registration is one generated call covering every operation in the contract, so an operation dropped from
    /// `openapi.yaml` — or a path renamed in it — would leave the driver with a 404 discovered only on a device.
    ///
    /// Pinning the table against the contract's own paths catches it here. `/app/enter`,
    /// `/app/leave`, `/app/openUrl` (BE-0487), `/location` (BE-0475), `/orientation` (BE-0585),
    /// `/posture` and `/posture/hid` (BE-0582), `/systemAlert/resolve` (BE-0461), and `/scenario`
    /// (BE-0409) are new to the generated path, with no legacy `Router` twin — see
    /// `AppActivationTests`'s own doc comment for why.
    internal func testEveryContractOperationRegisters() throws {
        let transport = LegacyBackedTransport()
        try APIHandler(provider: FakeElementProvider()).registerHandlers(on: transport)

        XCTAssertEqual(
            transport.registeredRoutes,
            [
                "GET /health", "GET /elements", "GET /screen", "GET /screenshot",
                "GET /render-grid", "GET /clock",
                "POST /tap", "POST /isHittable", "POST /gesture", "POST /swipe", "POST /scroll",
                "POST /setPickerValue",
                "POST /type", "POST /deleteText", "POST /pressKey",
                "POST /systemAlert/query", "POST /systemAlert/tap", "POST /systemAlert/resolve",
                "POST /notificationBanner/query",
                "POST /interruptionPolicy", "POST /interruptionPolicy/drain",
                "POST /app/state",
                "POST /app/enter", "POST /app/leave", "POST /app/target", "POST /app/openUrl",
                "POST /location", "DELETE /location",
                "POST /orientation", "GET /orientation",
                "POST /posture", "GET /posture",
                "POST /posture/hid", "GET /posture/hid",
                "POST /scenario",
            ]
        )
    }

    /// BE-0362's invariant on the one hop this transport adds: the task that produces every reply runs at
    /// `.userInitiated` because it *declares* it, not because of who called.
    ///
    /// The declaration is what a test has to check rather than assume. On this stack the caller is
    /// `HTTPServer`'s `connections` queue, which declares `.userInitiated` itself, so deleting the
    /// declaration changes nothing observable. A caller at a lower band would then silently drop the
    /// decode of the request and the encode of the reply with it, the "scheduling delay
    /// indistinguishable from a dead runner" BE-0362 exists for. Driving `blocking` from a `.utility`
    /// queue is what tells the two apart.
    internal func testTheReplyTaskDeclaresUserInitiatedRatherThanInheriting() {
        let transport = LegacyBackedTransport()
        final class Box: @unchecked Sendable {
            var priority: TaskPriority?

            deinit {
                // Declared for `required_deinit`; there is nothing to release by hand.
            }
        }
        let box = Box()
        let replied = XCTestExpectation(description: "the reply task ran")

        DispatchQueue.global(qos: .utility).async {
            _ = transport.blocking {
                box.priority = Task.currentPriority
                return .error(200, "probe")
            }
            replied.fulfill()
        }
        self.wait(for: [replied], timeout: 10)

        XCTAssertEqual(
            box.priority,
            .userInitiated,
            "the reply task must declare its priority, not inherit the caller's (BE-0362)"
        )
    }

    /// A query string is the operation's input, not part of its route (BE-0461): matching the full path left `GET
    /// /elements?resolveAlerts=true` a 404 on a live runner, which the handler-level tests could not see.
    internal func testAQueryStringReachesTheOperationOverTheWire() throws {
        let provider = FakeElementProvider()
        // The public server reads the process-wide store; a scenario-start push leaves it clean.
        InterruptionPolicyStore.shared.setPolicy(InterruptionPolicy(), scenarioStart: true)
        let server = RunnerServer(provider: provider, token: HTTPTestClient.token)
        let port: UInt16 = try server.start()
        defer { server.stop() }

        // Off the main thread, which has to spin for the operation's `DispatchQueue.main.sync`.
        let replied = XCTestExpectation(description: "the resolving read answered")
        var reply: (status: Int?, data: Data?) = (nil, nil)
        DispatchQueue.global().async {
            reply = HTTPTestClient.get(port: port, path: "/elements?resolveAlerts=true&forceCheck=true")
            replied.fulfill()
        }
        self.wait(for: [replied], timeout: 10)
        XCTAssertEqual(reply.status, 200)
        let body: [String: Any] = try XCTUnwrap(
            JSONSerialization.jsonObject(with: XCTUnwrap(reply.data)) as? JSONObject
        )
        XCTAssertNotNil(body["labels"], "the resolving read must carry its records")
        XCTAssertEqual(provider.systemAlertQueryCalls, 1)
    }

    /// BE-0287's invariant, restated on the stack Unit 4 builds: `/health` reports whether the runner is serving, so it
    /// has to stay answerable while a long operation holds the main thread — that is what lets the driver tell "runner
    /// busy" from "runner dead".
    ///
    /// The migration could have lost this in two places at once. `APIHandler` routes every other
    /// operation through one serial queue and deliberately keeps `/health` off it; the transport
    /// blocks a connection thread per request, so it must not serialize them. Only a live server
    /// exercises both together.
    internal func testHealthIsAnsweredWhileAnOperationHoldsTheMainThread() throws {
        let provider = FakeElementProvider()
        let server = RunnerServer(provider: provider, token: HTTPTestClient.token)
        let port: UInt16 = try server.start()
        defer { server.stop() }

        let mainThreadHeld = DispatchSemaphore(value: 0)
        let releaseMainThread = DispatchSemaphore(value: 0)
        provider.beforeQueryElements = {
            mainThreadHeld.signal()
            // Bounded so a broken assumption fails this test instead of hanging the run: the main
            // thread is parked here inside `DispatchQueue.main.sync`, so `wait(for:)` below cannot
            // fire its own timeout while this waits.
            _ = releaseMainThread.wait(timeout: .now() + 10)
        }

        // Both requests run off the main thread, because the main thread's job here is to spin the
        // run loop: that is what lets `/elements` reach it and then stay stuck there.
        let probed = XCTestExpectation(description: "health probed during the held operation")
        var healthStatus: Int?
        DispatchQueue.global().async { _ = HTTPTestClient.get(port: port, path: "/elements") }
        DispatchQueue.global().async {
            // Bounded for the same reason, milder here: off-main, an unbounded wait would leave this
            // thread blocked for the rest of the run rather than stall the suite.
            _ = mainThreadHeld.wait(timeout: .now() + 10)
            healthStatus = HTTPTestClient.get(port: port, path: "/health").status
            releaseMainThread.signal()
            probed.fulfill()
        }

        self.wait(for: [probed], timeout: 10)
        XCTAssertEqual(healthStatus, 200, "/health must answer while an operation holds the main thread")
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
