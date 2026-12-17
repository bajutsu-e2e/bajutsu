import XCTest

@testable import BajutsuRunner

/// Which speed a scroll drag takes (BE-0587): by its length, unless the environment pins one.
internal final class ScrollVelocityTests: XCTestCase {
    private func speed(_ velocity: ScrollVelocity, length: Double) -> Double {
        velocity.pointsPerSecond(fromX: 200, fromY: 800, toX: 200, toY: 800 - length)
    }

    internal func testTheSpeedChangesAtTheBandEdge() {
        let bands: ScrollVelocity = .init()
        XCTAssertEqual(self.speed(bands, length: 17), 200)
        XCTAssertEqual(self.speed(bands, length: 149), 200)
        XCTAssertEqual(self.speed(bands, length: 150), 300)
        XCTAssertEqual(self.speed(bands, length: 524), 300)
    }

    internal func testTheLengthIsTheSameInEveryDirection() {
        let bands: ScrollVelocity = .init()
        XCTAssertEqual(bands.pointsPerSecond(fromX: 200, fromY: 100, toX: 200, toY: 400), 300)
        XCTAssertEqual(bands.pointsPerSecond(fromX: 350, fromY: 400, toX: 50, toY: 400), 300)
        XCTAssertEqual(bands.pointsPerSecond(fromX: 50, fromY: 400, toX: 150, toY: 400), 200)
    }

    internal func testAPinnedSpeedSkipsTheBands() throws {
        let pinned: ScrollVelocity = try .from(environment: ["BAJUTSU_SCROLL_VELOCITY": "250.0"])
        XCTAssertEqual(self.speed(pinned, length: 17), 250)
        XCTAssertEqual(self.speed(pinned, length: 524), 250)
    }

    internal func testAnUnsetVariableLeavesTheBands() throws {
        XCTAssertEqual(try ScrollVelocity.from(environment: [:]), .init())
    }

    internal func testAValueThatIsNotAPositiveNumberIsRefusedByName() {
        for raw in ["", "fast", "0", "-200", "inf", "nan"] {
            XCTAssertThrowsError(try ScrollVelocity.from(environment: ["BAJUTSU_SCROLL_VELOCITY": raw])) { error in
                XCTAssertTrue("\(error)".contains("BAJUTSU_SCROLL_VELOCITY=\(raw) is not a positive"), "\(error)")
            }
        }
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
