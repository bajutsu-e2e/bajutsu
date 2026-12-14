import XCTest

@testable import BajutsuRunner

/// `/posture` (BE-0582) exercised against a fake `ElementProviding` conformer: each provider outcome
/// becomes its own reply status, and an out-of-range angle answers 400 without reaching it.
internal final class PostureTests: XCTestCase {
    private enum UnexpectedShape: Error { case output }

    private func object(_ reply: Components.Schemas.PostureReply) throws -> [String: Any] {
        let data = try JSONEncoder().encode(reply)
        return (try JSONSerialization.jsonObject(with: data) as? [String: Any]) ?? [:]
    }

    private func set(_ provider: FakeElementProvider, _ angle: Double) async throws
        -> Operations.setPosture.Output
    {
        try await APIHandler(provider: provider).setPosture(.init(body: .json(.init(angle: angle))))
    }

    internal func testSetPostureHandsTheAngleToTheProviderAndReportsTheReadBack() async throws {
        let provider = FakeElementProvider()
        guard case .ok(let ok) = try await set(provider, 128), case .json(let body) = ok.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        let reply = try object(body)
        XCTAssertEqual(reply["status"] as? String, "ok")
        XCTAssertEqual(reply["angle"] as? Double, 128)
        XCTAssertEqual(provider.postureCalls, [128])
    }

    internal func testUnsupportedCarriesItsReasonOnBothVerbs() async throws {
        let provider = FakeElementProvider()
        provider.postureResult = .unsupported("the device has no hinge")
        guard case .ok(let setOk) = try await set(provider, 0), case .json(let setBody) = setOk.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        let setReply = try object(setBody)
        XCTAssertEqual(setReply["status"] as? String, "unsupported")
        XCTAssertEqual(setReply["reason"] as? String, "the device has no hinge")
        let read = try await APIHandler(provider: provider).getPosture(.init())
        guard case .ok(let readOk) = read, case .json(let readBody) = readOk.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        XCTAssertEqual(try object(readBody)["status"] as? String, "unsupported")
    }

    internal func testARaisedCallIsAnErrorRatherThanUnsupported() async throws {
        let provider = FakeElementProvider()
        provider.postureResult = .failed("boom")
        guard case .ok(let ok) = try await set(provider, 90), case .json(let body) = ok.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        XCTAssertEqual(try object(body)["status"] as? String, "error")
    }

    internal func testAnAngleOutsideTheSweepAnswersBadRequestWithoutReachingTheProvider() async throws {
        let provider = FakeElementProvider()
        for angle in [-1.0, 180.5] {
            guard case .badRequest = try await set(provider, angle) else {
                XCTFail("expected 400 for \(angle)")
                continue
            }
        }
        XCTAssertEqual(provider.postureCalls, [])
    }

    internal func testGetPostureReportsTheCurrentAngle() async throws {
        let provider = FakeElementProvider()
        provider.postureResult = .ok(angle: 180)
        let read = try await APIHandler(provider: provider).getPosture(.init())
        guard case .ok(let ok) = read, case .json(let body) = ok.body else {
            XCTFail("expected a 200 reply")
            throw UnexpectedShape.output
        }
        XCTAssertEqual(try object(body)["angle"] as? Double, 180)
    }
}

/// The `runner-hid` route pair (BE-0582 unit 4): the same reply shapes as `/posture`, handed to the
/// provider's HID methods, and the sweep that keeps a long jump from stranding the device.
internal final class PostureHIDTests: XCTestCase {
    internal func testSetPostureHIDReachesTheHIDProviderOnly() async throws {
        let provider = FakeElementProvider()
        let reply = try await APIHandler(provider: provider).setPostureHID(
            .init(body: .json(.init(angle: 128)))
        )
        guard case .ok(let ok) = reply, case .json(let body) = ok.body else {
            XCTFail("expected a 200 reply")
            return
        }
        XCTAssertEqual(body.angle, 128)
        XCTAssertEqual(provider.postureHIDCalls, [128])
        XCTAssertEqual(provider.postureCalls, [])
    }

    internal func testAnAngleOutsideTheSweepAnswersBadRequest() async throws {
        let provider = FakeElementProvider()
        for angle in [-1.0, 181.0] {
            let reply = try await APIHandler(provider: provider).setPostureHID(
                .init(body: .json(.init(angle: angle)))
            )
            guard case .badRequest = reply else {
                XCTFail("expected 400 for \(angle)")
                return
            }
        }
        XCTAssertEqual(provider.postureHIDCalls, [])
    }

    internal func testGetPostureHIDCarriesAnUnsupportedReason() async throws {
        let provider = FakeElementProvider()
        provider.postureResult = .unsupported("the runtime has no CMAngleManager")
        let reply = try await APIHandler(provider: provider).getPostureHID(.init())
        guard case .ok(let ok) = reply, case .json(let body) = ok.body else {
            XCTFail("expected a 200 reply")
            return
        }
        XCTAssertEqual(body.status, .unsupported)
        XCTAssertEqual(body.reason, "the runtime has no CMAngleManager")
    }

    internal func testAShortMoveIsOneEvent() {
        XCTAssertEqual(HingeSweep.angles(from: 90, to: 128), [128])
        XCTAssertEqual(HingeSweep.angles(from: 0, to: 90), [90])
    }

    internal func testALongMoveSweepsForAtLeastTheMinimumAndLandsOnTheTarget() {
        for (from, to) in [(0.0, 180.0), (180.0, 0.0), (0.0, 128.0)] {
            let angles = HingeSweep.angles(from: from, to: to)
            XCTAssertEqual(angles.last, to)
            XCTAssertGreaterThanOrEqual(
                Double(angles.count - 1) * HingeSweep.stepInterval,
                HingeSweep.minimumSeconds - 1e-9
            )
            // Monotone toward the target, so the sweep never doubles back.
            let sign: Double = to > from ? 1.0 : -1.0
            XCTAssertTrue(zip(angles, angles.dropFirst()).allSatisfy { ($1 - $0) * sign >= 0 })
        }
    }
}
