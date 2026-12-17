import XCTest

@testable import BajutsuRunner

/// The `runner-hid` route pair (BE-0582 unit 4): the same reply shapes as `/posture`, handed to the provider's HID
/// methods, and the sweep that keeps a long jump from stranding the device.
internal final class PostureHIDTests: XCTestCase {
    internal func testSetPostureHIDReachesTheHIDProviderOnly() async throws {
        let provider = FakeElementProvider()
        let reply: Operations.setPostureHID.Output = try await APIHandler(provider: provider).setPostureHID(
            .init(body: .json(.init(angle: 128)))
        )
        guard case .ok(let success) = reply, case .json(let body) = success.body else {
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
            let reply: Operations.setPostureHID.Output = try await APIHandler(provider: provider).setPostureHID(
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
        let reply: Operations.getPostureHID.Output = try await APIHandler(provider: provider).getPostureHID(.init())
        guard case .ok(let success) = reply, case .json(let body) = success.body else {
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
        for (from, target) in [(0.0, 180.0), (180.0, 0.0), (0.0, 128.0)] {
            let angles: [Double] = HingeSweep.angles(from: from, to: target)
            XCTAssertEqual(angles.last, target)
            XCTAssertGreaterThanOrEqual(
                Double(angles.count - 1) * HingeSweep.stepInterval,
                HingeSweep.minimumSeconds - 1e-9
            )
            // Monotone toward the target, so the sweep never doubles back.
            let sign: Double = target > from ? 1.0 : -1.0
            XCTAssertTrue(zip(angles, angles.dropFirst()).allSatisfy { ($1 - $0) * sign >= 0 })
        }
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
