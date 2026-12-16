import XCTest

@testable import BajutsuRunner

/// `/orientation` (BE-0585) exercised against a fake `ElementProviding` conformer: the requested name reaches the
/// provider, and each outcome becomes its own reply status.
internal final class OrientationTests: XCTestCase {
    private enum UnexpectedShape: Error { case output }

    private func object(_ reply: Components.Schemas.OrientationReply) throws -> [String: Any] {
        let data: Data = try JSONEncoder().encode(reply)
        return (try JSONSerialization.jsonObject(with: data) as? JSONObject) ?? [:]
    }

    internal func testTheReplyCarriesTheInterfaceOrientation() async throws {
        let provider = FakeElementProvider()
        provider.orientationResult = .ok(
            orientation: "portraitUpsideDown",
            width: 834,
            height: 1_210,
            foldable: false,
            interface: "portraitUpsideDown",
            turnsUpsideDown: true
        )
        let output: Operations.getOrientation.Output = try await APIHandler(provider: provider).getOrientation(.init())
        guard case .ok(let success) = output, case .json(let body) = success.body else {
            XCTFail("expected a JSON reply")
            return
        }
        let reply: JSONObject = try self.object(body)
        XCTAssertEqual(reply["interfaceOrientation"] as? String, "portraitUpsideDown")
        XCTAssertEqual(reply["turnsUpsideDown"] as? Bool, true)
    }

    internal func testSetOrientationHandsTheNameToTheProviderAndReportsTheReadBack() async throws {
        let provider = FakeElementProvider()
        provider.orientationResult = .ok(orientation: "landscapeLeft", width: 844, height: 390, foldable: false)
        let output: Operations.setOrientation.Output = try await APIHandler(provider: provider)
            .setOrientation(.init(body: .json(.init(orientation: .landscapeLeft))))
        guard case .ok(let success) = output, case .json(let body) = success.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        let reply: [String: Any] = try self.object(body)
        XCTAssertEqual(reply["status"] as? String, "ok")
        XCTAssertEqual(reply["orientation"] as? String, "landscapeLeft")
        XCTAssertEqual(reply["width"] as? Double, 844)
        XCTAssertEqual(provider.orientationCalls, [.landscapeLeft])
    }

    internal func testARaisedCallIsAnErrorWithItsReason() async throws {
        let provider = FakeElementProvider()
        provider.orientationResult = .failed("boom")
        let output: Operations.getOrientation.Output = try await APIHandler(provider: provider).getOrientation(.init())
        guard case .ok(let success) = output, case .json(let body) = success.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        let reply: [String: Any] = try self.object(body)
        XCTAssertEqual(reply["status"] as? String, "error")
        XCTAssertEqual(reply["reason"] as? String, "boom")
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
