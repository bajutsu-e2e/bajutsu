import XCTest

@testable import BajutsuRunner

/// `/posture` (BE-0582) exercised against a fake `ElementProviding` conformer: each provider outcome becomes its own
/// reply status, and an out-of-range angle answers 400 without reaching it.
internal final class PostureTests: XCTestCase {
    private enum UnexpectedShape: Error { case output }

    private func object(_ reply: Components.Schemas.PostureReply) throws -> JSONObject {
        let data: Data = try JSONEncoder().encode(reply)
        return (try JSONSerialization.jsonObject(with: data) as? JSONObject) ?? [:]
    }

    private func set(_ provider: FakeElementProvider, _ angle: Double) async throws
        -> Operations.setPosture.Output
    {
        try await APIHandler(provider: provider).setPosture(.init(body: .json(.init(angle: angle))))
    }

    internal func testSetPostureHandsTheAngleToTheProviderAndReportsTheReadBack() async throws {
        let provider = FakeElementProvider()
        guard case .ok(let success) = try await self.set(provider, 128), case .json(let body) = success.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        let reply: JSONObject = try self.object(body)
        XCTAssertEqual(reply["status"] as? String, "ok")
        XCTAssertEqual(reply["angle"] as? Double, 128)
        XCTAssertEqual(provider.postureCalls, [128])
    }

    internal func testUnsupportedCarriesItsReasonOnBothVerbs() async throws {
        let provider = FakeElementProvider()
        provider.postureResult = .unsupported("the device has no hinge")
        guard case .ok(let setOk) = try await self.set(provider, 0), case .json(let setBody) = setOk.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        let setReply: JSONObject = try self.object(setBody)
        XCTAssertEqual(setReply["status"] as? String, "unsupported")
        XCTAssertEqual(setReply["reason"] as? String, "the device has no hinge")
        let read: Operations.getPosture.Output = try await APIHandler(provider: provider).getPosture(.init())
        guard case .ok(let readOk) = read, case .json(let readBody) = readOk.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        XCTAssertEqual(try self.object(readBody)["status"] as? String, "unsupported")
    }

    internal func testARaisedCallIsAnErrorRatherThanUnsupported() async throws {
        let provider = FakeElementProvider()
        provider.postureResult = .failed("boom")
        guard case .ok(let success) = try await self.set(provider, 90), case .json(let body) = success.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        XCTAssertEqual(try self.object(body)["status"] as? String, "error")
    }

    internal func testAnAngleOutsideTheSweepAnswersBadRequestWithoutReachingTheProvider() async throws {
        let provider = FakeElementProvider()
        for angle in [-1.0, 180.5] {
            guard case .badRequest = try await self.set(provider, angle) else {
                XCTFail("expected 400 for \(angle)")
                continue
            }
        }
        XCTAssertEqual(provider.postureCalls, [])
    }

    internal func testGetPostureReportsTheCurrentAngle() async throws {
        let provider = FakeElementProvider()
        provider.postureResult = .ok(angle: 180)
        let read: Operations.getPosture.Output = try await APIHandler(provider: provider).getPosture(.init())
        guard case .ok(let success) = read, case .json(let body) = success.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        XCTAssertEqual(try self.object(body)["angle"] as? Double, 180)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
