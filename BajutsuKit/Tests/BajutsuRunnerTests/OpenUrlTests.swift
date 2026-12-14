import XCTest

@testable import BajutsuRunner

/// `/app/openUrl` (BE-0487) exercised against a fake `ElementProviding` conformer: each provider outcome becomes its
/// own reply status, and a `not-opened` carries the provider's reason.
internal final class OpenUrlTests: XCTestCase {
    private enum UnexpectedShape: Error { case output }

    private func reply(_ output: Operations.openUrl.Output) throws -> [String: Any] {
        guard case .ok(let success) = output, case .json(let payload) = success.body else {
            XCTFail("unexpected openUrl output: \(output)")
            throw UnexpectedShape.output
        }
        return try XCTUnwrap(
            JSONSerialization.jsonObject(with: JSONEncoder().encode(payload)) as? JSONObject
        )
    }

    private func open(_ provider: FakeElementProvider, _ url: String) async throws -> [String: Any] {
        try self.reply(await APIHandler(provider: provider).openUrl(.init(body: .json(.init(url: url)))))
    }

    internal func testOpenUrlHandsTheUrlToTheProviderAndReportsOk() async throws {
        let provider = FakeElementProvider()
        let body: [String: Any] = try await self.open(provider, "myapp://orders/42?a=1&b=2")
        XCTAssertEqual(body["status"] as? String, "ok")
        XCTAssertNil(body["reason"])
        XCTAssertEqual(provider.openUrlCalls, ["myapp://orders/42?a=1&b=2"])
    }

    internal func testNotOpenedCarriesTheReason() async throws {
        let provider = FakeElementProvider()
        provider.openUrlResult = .notOpened("Failed to open myapp://x")
        let body: [String: Any] = try await self.open(provider, "myapp://x")
        XCTAssertEqual(body["status"] as? String, "not-opened")
        XCTAssertEqual(body["reason"] as? String, "Failed to open myapp://x")
    }

    internal func testNotForegroundAndUnsupportedKeepTheirOwnStatuses() async throws {
        let provider = FakeElementProvider()
        provider.openUrlResult = .notForeground
        let notForeground: [String: Any] = try await self.open(provider, "myapp://x")
        XCTAssertEqual(notForeground["status"] as? String, "not-foreground")
        provider.openUrlResult = .unsupported
        let unsupported: [String: Any] = try await self.open(provider, "myapp://x")
        XCTAssertEqual(unsupported["status"] as? String, "unsupported")
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
