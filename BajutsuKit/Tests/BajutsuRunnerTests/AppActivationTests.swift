import XCTest

@testable import BajutsuRunner

/// The app activation routes, checked directly against a fake provider.
///
/// `/app/enter` and `/app/leave` are new — there is no legacy `Router` twin to keep in parity, the way
/// `TapDrainFoldTests` explains for `/tap`'s interruption-drain fold — so these assertions exercise `APIHandler`
/// directly against a fake `ElementProviding` conformer, no XCUITest or Simulator involved.
internal final class AppActivationTests: XCTestCase {
    private enum UnexpectedShape: Error { case output }

    private func statusJSON(_ output: Operations.enterApp.Output) throws -> String {
        guard case .ok(let success) = output, case .json(let payload) = success.body else {
            XCTFail("unexpected enterApp output: \(output)")
            throw UnexpectedShape.output
        }
        return try XCTUnwrap(
            JSONSerialization.jsonObject(
                with: JSONEncoder().encode(payload)
            ) as? JSONObject
        )["status"] as? String ?? "missing"
    }

    private func statusJSON(_ output: Operations.leaveApp.Output) throws -> String {
        guard case .ok(let success) = output, case .json(let payload) = success.body else {
            XCTFail("unexpected leaveApp output: \(output)")
            throw UnexpectedShape.output
        }
        return try XCTUnwrap(
            JSONSerialization.jsonObject(
                with: JSONEncoder().encode(payload)
            ) as? JSONObject
        )["status"] as? String ?? "missing"
    }

    internal func testEnterAppSendsTheBundleIdToTheProviderAndReportsOk() async throws {
        let provider = FakeElementProvider()
        let handler = APIHandler(provider: provider)

        let output: Operations.enterApp.Output = try await handler.enterApp(
            .init(body: .json(.init(bundleId: "com.apple.mobilesafari")))
        )

        XCTAssertEqual(try self.statusJSON(output), "ok")
        XCTAssertEqual(provider.enterAppCalls, ["com.apple.mobilesafari"])
    }

    internal func testEnterAppReportsNotForegroundWhenActivationNeverReachesTheForeground() async throws {
        let provider = FakeElementProvider()
        provider.enterAppResult = .notForeground
        let handler = APIHandler(provider: provider)

        let output: Operations.enterApp.Output = try await handler.enterApp(
            .init(body: .json(.init(bundleId: "com.example.uninstalled")))
        )

        XCTAssertEqual(try self.statusJSON(output), "not-foreground")
    }

    internal func testLeaveAppCallsTheProviderAndReportsOk() async throws {
        let provider = FakeElementProvider()
        let handler = APIHandler(provider: provider)

        let output: Operations.leaveApp.Output = try await handler.leaveApp(.init(body: .json(.init())))

        XCTAssertEqual(try self.statusJSON(output), "ok")
        XCTAssertEqual(provider.leaveAppCalls, 1)
    }

    internal func testLeaveAppReportsNotForegroundWhenReactivationNeverReachesTheForeground() async throws {
        let provider = FakeElementProvider()
        provider.leaveAppResult = .notForeground
        let handler = APIHandler(provider: provider)

        let output: Operations.leaveApp.Output = try await handler.leaveApp(.init(body: .json(.init())))

        XCTAssertEqual(try self.statusJSON(output), "not-foreground")
    }

    private func statusJSON(_ output: Operations.targetApp.Output) throws -> String {
        guard case .ok(let success) = output, case .json(let payload) = success.body else {
            XCTFail("unexpected targetApp output: \(output)")
            throw UnexpectedShape.output
        }
        return try XCTUnwrap(
            JSONSerialization.jsonObject(
                with: JSONEncoder().encode(payload)
            ) as? JSONObject
        )["status"] as? String ?? "missing"
    }

    /// BE-0447: a device-group member retargets the shared runner to its own app; the route only hands the bundle id to
    /// the provider, which activates nothing.
    internal func testTargetAppSendsTheBundleIdToTheProviderAndReportsOk() async throws {
        let provider = FakeElementProvider()
        let handler = APIHandler(provider: provider)

        let output: Operations.targetApp.Output = try await handler.targetApp(
            .init(body: .json(.init(bundleId: "com.example.authenticator")))
        )

        XCTAssertEqual(try self.statusJSON(output), "ok")
        XCTAssertEqual(provider.targetAppCalls, ["com.example.authenticator"])
        XCTAssertEqual(provider.enterAppCalls, [])
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
