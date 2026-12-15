import XCTest
@testable import BajutsuRunner

/// Where a fast route aims a handle tap (BE-0409): at XCUITest's hit point off the element as it
/// resolved it from the whole tree, which can differ from the element's own snapshot.
final class HandleTapAimTests: XCTestCase {
    /// A snapshot that answers its own hit point; `own` stands for `el.snapshot()`.
    private struct Snap: Equatable {
        let name: String
        let hit: (x: Double, y: Double)?
        static func == (a: Snap, b: Snap) -> Bool { a.name == b.name }
    }

    private final class Order { var calls: [String] = [] }

    private func aim(
        own: Snap, resolved: Snap?, centerInApp: Bool = true, hittable: Bool = true,
        exists: Bool = true, frame: (x: Double, y: Double, w: Double, h: Double)? = nil, order: Order? = nil
    ) -> HandleTapAim {
        HandleTapAim.decide(
            own: own,
            resolved: { order?.calls.append("resolved"); return resolved },
            centerInApp: { _ in centerInApp },
            isHittable: { order?.calls.append("hittable"); return hittable },
            exists: { order?.calls.append("exists"); return exists },
            inOwnFrame: { _, p in
                guard let f = frame else { return true }
                return p.x >= f.x && p.y >= f.y && p.x < f.x + f.w && p.y < f.y + f.h
            },
            hitPoint: { $0.hit }
        )
    }

    // Measured on an iPhone SE (3rd generation) iOS 18.6 Simulator: a list row whose frame is
    // (16, 606, 343, 44) sits half under the tab bar at y 619. Its own snapshot's hit point is the
    // frame center, on the tab bar; the resolved one is in the visible strip, where `tap()` aims.
    func testAimsAtTheResolvedHitPointNotTheOwnSnapshotsCenter() {
        let own = Snap(name: "own", hit: (187.5, 628.0))
        let resolved = Snap(name: "resolved", hit: (50.3, 610.4))
        XCTAssertEqual(aim(own: own, resolved: resolved), .at(x: 50.3, y: 610.4))
    }

    func testReadsTheResolvedSnapshotOnlyAfterTheHittableCheckResolvedIt() {
        let order = Order()
        _ = aim(own: Snap(name: "own", hit: nil), resolved: Snap(name: "resolved", hit: (1, 2)), order: order)
        XCTAssertEqual(order.calls, ["hittable", "resolved"])
    }

    func testRefusesAnElementPublicRefuses() {
        let snap = Snap(name: "s", hit: (10, 10))
        XCTAssertEqual(aim(own: snap, resolved: snap, centerInApp: false), .unreachable)
        XCTAssertEqual(aim(own: snap, resolved: snap, hittable: false), .unreachable)
    }

    // Measured on an iPhone SE (3rd generation) iOS 18.6 Simulator under `hid`: the edit menu came
    // up between the field's snapshot and its `isHittable`, so its position path reached nothing.
    // The host re-resolves a stale handle; a not-hittable one fails the step.
    func testAnElementThatNoLongerResolvesIsStaleNotCovered() {
        let snap = Snap(name: "s", hit: (10, 10))
        XCTAssertEqual(aim(own: snap, resolved: snap, hittable: false, exists: false), .gone)
        XCTAssertEqual(aim(own: snap, resolved: snap, hittable: false, exists: true), .unreachable)
    }

    func testExistenceIsAskedOnlyWhenTheHittableCheckRefused() {
        let order = Order()
        _ = aim(own: Snap(name: "own", hit: nil), resolved: Snap(name: "resolved", hit: (1, 2)), order: order)
        XCTAssertFalse(order.calls.contains("exists"))
        let refused = Order()
        XCTAssertEqual(aim(own: Snap(name: "s", hit: nil), resolved: nil, centerInApp: false, exists: false, order: refused), .unreachable)
        XCTAssertEqual(refused.calls, [])
    }

    // Measured on an iPhone SE (3rd generation) iOS 18.6 Simulator in landscape: a control framed
    // (588.5, 354.5, 78.5, 20.5) in the app's points had an own hit point of (627.75, 364.75) and a
    // resolved one of (10.25, 627.75), in the portrait screen's points. Aiming there tapped elsewhere.
    func testAResolvedPointOutsideTheElementsFrameGoesThroughXCUITest() {
        let own = Snap(name: "own", hit: (627.75, 364.75))
        let resolved = Snap(name: "resolved", hit: (10.25, 627.75))
        let frame = (x: 588.5, y: 354.5, w: 78.5, h: 20.5)
        guard case .unreadable = aim(own: own, resolved: resolved, frame: frame) else {
            return XCTFail("aimed at a point in the portrait screen's space")
        }
        // The portrait case the resolved point exists for still lies inside the row's frame.
        let row = (x: 16.0, y: 606.0, w: 343.0, h: 44.0)
        XCTAssertEqual(
            aim(own: Snap(name: "own", hit: (187.5, 628.0)), resolved: Snap(name: "resolved", hit: (50.3, 610.4)), frame: row),
            .at(x: 50.3, y: 610.4)
        )
    }

    func testWithoutAResolvedPointTheTapGoesThroughXCUITest() {
        let own = Snap(name: "own", hit: (187.5, 628.0))
        guard case .unreadable = aim(own: own, resolved: nil) else { return XCTFail("aimed without a resolved snapshot") }
        guard case .unreadable = aim(own: own, resolved: Snap(name: "r", hit: nil)) else { return XCTFail("aimed without a point") }
        guard case .unreadable = aim(own: own, resolved: Snap(name: "r", hit: (0, 0))) else { return XCTFail("aimed at zero") }
    }
}
