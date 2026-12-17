import Foundation
import XCTest

@testable import BajutsuRunner

/// Unit 4 flips the driver from the hand-rolled `Router` to the generated path endpoint by endpoint.
///
/// These tests are the evidence that flip is safe: each drives **both** implementations from the
/// same provider state and the same request, then compares the JSON they produce. A difference in
/// any field, status string, or optional-versus-absent key fails here rather than on a device.
///
/// The comparison is on decoded JSON rather than raw bytes because `JSONSerialization` (the legacy
/// path) and `JSONEncoder` (the generated path) do not agree on key order, which is not part of the
/// contract. Everything that *is* part of the contract — which keys exist, and what they hold — is
/// compared exactly.
internal final class APIHandlerParityTests: XCTestCase {
    // MARK: - Reads

    internal func testHealthParity() async throws {
        let provider = FakeElementProvider()
        let new: Operations.health.Output = try await APIHandler(provider: provider).health(.init())
        guard case .ok(let success) = new, case .json(let payload) = success.body else {
            XCTFail("unexpected health output")
            return
        }
        // `tapSynthesis` and `stepExecutor` (BE-0409) are the generated reply's alone; `Router` never
        // gains them.
        var reply: JSONObject = try generated(payload)
        XCTAssertEqual(reply.removeValue(forKey: "tapSynthesis") as? String, "public")
        XCTAssertEqual(reply.removeValue(forKey: "stepExecutor") as? Int, StepExecutor.revision)
        assertSame(try legacy("GET", "/health", provider: provider), reply, "/health")
    }

    internal func testHealthReportsTheTapSynthesisTheRunnerStartedWith() async throws {
        for mode in TapSynthesisMode.allCases {
            let handler = APIHandler(provider: FakeElementProvider(), tapSynthesis: mode)
            let new: Operations.health.Output = try await handler.health(.init())
            guard case .ok(let success) = new, case .json(let payload) = success.body else {
                XCTFail("unexpected health output")
                return
            }
            XCTAssertEqual(try generated(payload)["tapSynthesis"] as? String, mode.rawValue)
        }
    }

    internal func testScreenParity() async throws {
        let provider = FakeElementProvider()
        provider.screenSizeValue = (width: 393, height: 852)
        let new: Operations.screen.Output = try await APIHandler(provider: provider).screen(.init())
        guard case .ok(let success) = new, case .json(let payload) = success.body else {
            XCTFail("unexpected screen output")
            return
        }
        // Also pins that neither side invents a `status` key here.
        assertSame(try legacy("GET", "/screen", provider: provider), try generated(payload), "/screen")
    }

    internal func testElementsParity() async throws {
        for (name, snapshots) in [
            ("populated", [ParityFixtures.sample]),
            ("optional fields absent", [ParityFixtures.bare]),
            ("empty", []),
        ] as [(String, [ElementSnapshot])] {
            let new: Operations.queryElements.Output = try await APIHandler(provider: elementProvider(snapshots))
                .queryElements(.init())
            guard case .ok(let success) = new, case .json(let payload) = success.body else {
                XCTFail("unexpected elements output")
                return
            }
            assertSame(
                try legacy("GET", "/elements", provider: elementProvider(snapshots)),
                try generated(payload),
                "/elements (\(name))"
            )
        }
    }

    internal func testSystemAlertQueryParity() async throws {
        let provider = FakeElementProvider()
        provider.systemAlertButtons = [ParityFixtures.sample]
        let other = FakeElementProvider()
        other.systemAlertButtons = [ParityFixtures.sample]
        let new: Operations.querySystemAlert.Output = try await APIHandler(provider: provider).querySystemAlert(
            .init(body: .json(.init()))
        )
        guard case .ok(let success) = new, case .json(let payload) = success.body else {
            XCTFail("unexpected systemAlert/query output")
            return
        }
        assertSame(
            try legacy("POST", "/systemAlert/query", provider: other, body: [:]),
            try generated(payload),
            "/systemAlert/query"
        )
    }

    internal func testNotificationBannerQueryParity() async throws {
        let provider = FakeElementProvider()
        provider.notificationBanner = [ParityFixtures.sample]
        let other = FakeElementProvider()
        other.notificationBanner = [ParityFixtures.sample]
        let new: Operations.queryNotificationBanner.Output = try await APIHandler(provider: provider)
            .queryNotificationBanner(.init(body: .json(.init())))
        guard case .ok(let success) = new, case .json(let payload) = success.body else {
            XCTFail("unexpected notificationBanner/query output")
            return
        }
        assertSame(
            try legacy("POST", "/notificationBanner/query", provider: other, body: [:]),
            try generated(payload),
            "/notificationBanner/query"
        )
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
