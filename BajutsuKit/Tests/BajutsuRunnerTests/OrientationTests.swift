import XCTest
@testable import BajutsuRunner

/// `/orientation` (BE-0585) exercised against a fake `ElementProviding` conformer: the requested
/// name reaches the provider, and each outcome becomes its own reply status.
final class OrientationTests: XCTestCase {
    private enum UnexpectedShape: Error { case output }

    private func object(_ reply: Components.Schemas.OrientationReply) throws -> [String: Any] {
        let data = try JSONEncoder().encode(reply)
        return (try JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
    }

    func testTheReplyCarriesTheInterfaceOrientation() async throws {
        let provider = FakeElementProvider()
        provider.orientationResult = .ok(
            orientation: "portraitUpsideDown", width: 834, height: 1210, foldable: false,
            interface: "portraitUpsideDown", turnsUpsideDown: true)
        let output = try await APIHandler(provider: provider).getOrientation(.init())
        guard case .ok(let ok) = output, case .json(let body) = ok.body else {
            return XCTFail("expected a JSON reply")
        }
        let reply = try object(body)
        XCTAssertEqual(reply["interfaceOrientation"] as? String, "portraitUpsideDown")
        XCTAssertEqual(reply["turnsUpsideDown"] as? Bool, true)
    }

    func testSetOrientationHandsTheNameToTheProviderAndReportsTheReadBack() async throws {
        let provider = FakeElementProvider()
        provider.orientationResult = .ok(orientation: "landscapeLeft", width: 844, height: 390, foldable: false)
        let output = try await APIHandler(provider: provider)
            .setOrientation(.init(body: .json(.init(orientation: .landscapeLeft))))
        guard case .ok(let ok) = output, case .json(let body) = ok.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        let reply = try object(body)
        XCTAssertEqual(reply["status"] as? String, "ok")
        XCTAssertEqual(reply["orientation"] as? String, "landscapeLeft")
        XCTAssertEqual(reply["width"] as? Double, 844)
        XCTAssertEqual(provider.orientationCalls, [.landscapeLeft])
    }

    func testARaisedCallIsAnErrorWithItsReason() async throws {
        let provider = FakeElementProvider()
        provider.orientationResult = .failed("boom")
        let output = try await APIHandler(provider: provider).getOrientation(.init())
        guard case .ok(let ok) = output, case .json(let body) = ok.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        let reply = try object(body)
        XCTAssertEqual(reply["status"] as? String, "error")
        XCTAssertEqual(reply["reason"] as? String, "boom")
    }
}
