import Foundation

/// Where a fast tap route aims a tap on an element handle (BE-0409), decided before any touch.
public enum HandleTapAim: Equatable, Sendable {
    // The case and label names are public API the Runner switches over.
    // swiftlint:disable identifier_name
    /// XCUITest's own hit point, in the app window's points.
    case at(x: Double, y: Double)
    // swiftlint:enable identifier_name
    /// The element no longer resolves where it was read, so the handle is stale, not covered.
    case gone
    /// Refused as not hittable, as `public` refuses it.
    case unreachable
    /// XCUITest gave no point to aim at, so the tap goes through XCUITest; logged with *reason*.
    case unreadable(String)

    // The signature the Runner calls; each closure is one deferred XCUITest query.
    /// The aim for an element read as *own*, its own `snapshot()`, and as *resolved*.
    ///
    /// *resolved* is the snapshot
    /// XCUITest last resolved it to from the app's whole tree (nil when there is none). *resolved*
    /// is read after *isHittable*, which resolves the element afresh.
    ///
    /// The frame-center rule is `isReachable`'s, read off *own*, and *isHittable* is XCUITest's own
    /// occlusion check. The hit point is read off *resolved*, the snapshot `tap()` aims from. *own*
    /// knows no ancestors, so its hit point is the frame center even where an ancestor clips that
    /// center away: measured on an iPhone SE (3rd generation) iOS 18.6 Simulator, a list row half
    /// under the tab bar then aimed at the tab bar.
    ///
    /// *exists* is asked only when *isHittable* refused: an element whose query no longer resolves
    /// is stale, which the host re-resolves, never covered. A `hid` tap returns before the app takes
    /// the touch, so the screen can change under the next tap's read: measured on the same
    /// Simulator, the edit menu a Select All tap raised came up between a text field's snapshot and
    /// its `isHittable`, the field's position path then reached nothing, and the copy step failed
    /// as not hittable where `public` passed.
    ///
    /// *inOwnFrame* says whether a point lies in *own*'s frame, in the app's points the fast routes
    /// take. The resolved snapshot's hit point can be in the portrait screen's points instead:
    /// measured on the same Simulator turned to landscape, a control whose own hit point was
    /// (627.75, 364.75) had a resolved one of (10.25, 627.75), with both frames alike. A hit point
    /// outside the element's own frame sends the tap through XCUITest.
    public static func decide<Snapshot>(  // swiftlint:disable:this function_parameter_count
        own: Snapshot,
        resolved: () -> Snapshot?,
        centerInApp: (Snapshot) -> Bool,
        isHittable: () -> Bool,
        exists: () -> Bool,
        inOwnFrame: (_ own: Snapshot, _ point: (x: Double, y: Double)) -> Bool,
        hitPoint: (Snapshot) -> (x: Double, y: Double)?
    ) -> Self {
        guard centerInApp(own) else {
            return .unreachable
        }
        guard isHittable() else {
            return exists() ? .unreachable : .gone
        }
        guard let snapshot = resolved() else {
            return .unreadable("XCUITest resolved no snapshot")
        }
        guard let point = hitPoint(snapshot), point != (0, 0) else {
            return .unreadable("no hit point")
        }
        guard inOwnFrame(own, point) else {
            return .unreadable("the hit point \(point) is outside the element's frame")
        }
        return .at(x: point.x, y: point.y)
    }
}
