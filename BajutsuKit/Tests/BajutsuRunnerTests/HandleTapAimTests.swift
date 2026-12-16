import XCTest

@testable import BajutsuRunner

/// Where a fast route aims a handle tap (BE-0409): at XCUITest's hit point off the element as it
/// resolved it from the whole tree, which can differ from the element's own snapshot.
internal final class HandleTapAimTests: XCTestCase {
    private let order: AimOrder = .init()

    private func aim(own: AimSnapshot, resolved: AimSnapshot?) -> HandleTapAim {
        self.aim(own: own, resolved: resolved, screen: AimScreen())
    }

    private func aim(own: AimSnapshot, resolved: AimSnapshot?, screen: AimScreen) -> HandleTapAim {
        let log: AimOrder = self.order
        return HandleTapAim.decide(
            own: own,
            resolved: {
                log.calls.append("resolved")
                return resolved
            },
            centerInApp: { _ in screen.centerInApp },
            isHittable: {
                log.calls.append("hittable")
                return screen.hittable
            },
            exists: {
                log.calls.append("exists")
                return screen.exists
            },
            inOwnFrame: { _, point in
                guard let frame = screen.frame else {
                    return true
                }
                return point.x >= frame.x && point.y >= frame.y
                    && point.x < frame.x + frame.width && point.y < frame.y + frame.height
            },
            hitPoint: { $0.hit }
        )
    }

    // Measured on an iPhone SE (3rd generation) iOS 18.6 Simulator: a list row whose frame is
    // (16, 606, 343, 44) sits half under the tab bar at y 619. Its own snapshot's hit point is the
    // frame center, on the tab bar; the resolved one is in the visible strip, where `tap()` aims.
    internal func testAimsAtTheResolvedHitPointNotTheOwnSnapshotsCenter() {
        let own = AimSnapshot(name: "own", hit: (187.5, 628.0))
        let resolved = AimSnapshot(name: "resolved", hit: (50.3, 610.4))
        XCTAssertEqual(self.aim(own: own, resolved: resolved), .at(x: 50.3, y: 610.4))
    }

    internal func testReadsTheResolvedSnapshotOnlyAfterTheHittableCheckResolvedIt() {
        _ = self.aim(own: AimSnapshot(name: "own", hit: nil), resolved: AimSnapshot(name: "resolved", hit: (1, 2)))
        XCTAssertEqual(self.order.calls, ["hittable", "resolved"])
    }

    internal func testRefusesAnElementPublicRefuses() {
        let snap = AimSnapshot(name: "s", hit: (10, 10))
        XCTAssertEqual(self.aim(own: snap, resolved: snap, screen: AimScreen(centerInApp: false)), .unreachable)
        XCTAssertEqual(self.aim(own: snap, resolved: snap, screen: AimScreen(hittable: false)), .unreachable)
    }

    // Measured on an iPhone SE (3rd generation) iOS 18.6 Simulator under `hid`: the edit menu came
    // up between the field's snapshot and its `isHittable`, so its position path reached nothing.
    // The host re-resolves a stale handle; a not-hittable one fails the step.
    internal func testAnElementThatNoLongerResolvesIsStaleNotCovered() {
        let snap = AimSnapshot(name: "s", hit: (10, 10))
        XCTAssertEqual(self.aim(own: snap, resolved: snap, screen: AimScreen(hittable: false, exists: false)), .gone)
        XCTAssertEqual(
            self.aim(own: snap, resolved: snap, screen: AimScreen(hittable: false, exists: true)),
            .unreachable
        )
    }

    internal func testExistenceIsAskedOnlyWhenTheHittableCheckRefused() {
        _ = self.aim(own: AimSnapshot(name: "own", hit: nil), resolved: AimSnapshot(name: "resolved", hit: (1, 2)))
        XCTAssertFalse(self.order.calls.contains("exists"))
        self.order.calls = []
        XCTAssertEqual(
            self.aim(
                own: AimSnapshot(name: "s", hit: nil),
                resolved: nil,
                screen: AimScreen(centerInApp: false, exists: false)
            ),
            .unreachable
        )
        XCTAssertEqual(self.order.calls, [])
    }

    // Measured on an iPhone SE (3rd generation) iOS 18.6 Simulator in landscape: a control framed
    // (588.5, 354.5, 78.5, 20.5) in the app's points had an own hit point of (627.75, 364.75) and a
    // resolved one of (10.25, 627.75), in the portrait screen's points. Aiming there tapped elsewhere.
    internal func testAResolvedPointOutsideTheElementsFrameGoesThroughXCUITest() {
        let own = AimSnapshot(name: "own", hit: (627.75, 364.75))
        let resolved = AimSnapshot(name: "resolved", hit: (10.25, 627.75))
        let screen = AimScreen(frame: (588.5, 354.5, 78.5, 20.5))
        guard case .unreadable = self.aim(own: own, resolved: resolved, screen: screen) else {
            XCTFail("aimed at a point in the portrait screen's space")
            return
        }
        // The portrait case the resolved point exists for still lies inside the row's frame.
        let row = AimScreen(frame: (16.0, 606.0, 343.0, 44.0))
        XCTAssertEqual(
            self.aim(
                own: AimSnapshot(name: "own", hit: (187.5, 628.0)),
                resolved: AimSnapshot(name: "resolved", hit: (50.3, 610.4)),
                screen: row
            ),
            .at(x: 50.3, y: 610.4)
        )
    }

    internal func testWithoutAResolvedPointTheTapGoesThroughXCUITest() {
        let own = AimSnapshot(name: "own", hit: (187.5, 628.0))
        guard case .unreadable = self.aim(own: own, resolved: nil) else {
            XCTFail("aimed without a resolved snapshot")
            return
        }
        guard case .unreadable = self.aim(own: own, resolved: AimSnapshot(name: "r", hit: nil)) else {
            XCTFail("aimed without a point")
            return
        }
        guard case .unreadable = self.aim(own: own, resolved: AimSnapshot(name: "r", hit: (0, 0))) else {
            XCTFail("aimed at zero")
            return
        }
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
