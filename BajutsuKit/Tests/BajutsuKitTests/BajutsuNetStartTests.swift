import Foundation
import XCTest

@testable import BajutsuKit

/// The features `startIfEnabled()` starts guard their install with unsynchronized flags, so the
/// calls must not overlap.
internal final class BajutsuNetStartTests: XCTestCase {
    internal func testStartWaitsForAnOverlappingStart() {
        let finished: DispatchSemaphore = .init(value: 0)
        XCTAssertTrue(BajutsuMocks.shared.rules.isEmpty, "a leftover rule would install the swizzle below")
        XCTAssertFalse(BajutsuNet.resolution.isExpected, "a leftover collector would install it below")
        let started: DispatchSemaphore = .init(value: 0)
        BajutsuNet.startLock.lock()
        DispatchQueue.global().async {
            started.signal()
            // An empty environment installs nothing, which leaves the install test its clean slate.
            BajutsuNet.startIfEnabled(environment: [:])
            finished.signal()
        }
        XCTAssertEqual(started.wait(timeout: .now() + .seconds(5)), .success, "the start never ran")
        XCTAssertEqual(finished.wait(timeout: .now() + .milliseconds(200)), .timedOut)
        BajutsuNet.startLock.unlock()
        XCTAssertEqual(finished.wait(timeout: .now() + .seconds(5)), .success)
    }

    deinit {
        // XCTest requires no teardown of the instance itself.
    }
}
