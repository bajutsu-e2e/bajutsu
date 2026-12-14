import Foundation

/// Where a fast tap route aims a tap on an element handle (BE-0409), decided before any touch.
public enum HandleTapAim: Equatable, Sendable {
    /// XCUITest's own hit point, in the app window's points.
    case at(x: Double, y: Double)
    /// Refused as not hittable, as `public` refuses it.
    case unreachable
    /// XCUITest gave no point to aim at, so the tap goes through XCUITest; logged with *reason*.
    case unreadable(String)

    /// The aim for an element read as *own*, its own `snapshot()`, and as *resolved*, the snapshot
    /// XCUITest last resolved it to from the app's whole tree (nil when there is none). *resolved*
    /// is read after *isHittable*, which resolves the element afresh.
    ///
    /// The frame-center rule is `isReachable`'s, read off *own*, and *isHittable* is XCUITest's own
    /// occlusion check. The hit point is read off *resolved*, the snapshot `tap()` aims from. *own*
    /// knows no ancestors, so its hit point is the frame center even where an ancestor clips that
    /// center away: measured on an iPhone SE (3rd generation) iOS 18.6 Simulator, a list row half
    /// under the tab bar then aimed at the tab bar.
    public static func decide<Snapshot>(
        own: Snapshot,
        resolved: () -> Snapshot?,
        centerInApp: (Snapshot) -> Bool,
        isHittable: () -> Bool,
        hitPoint: (Snapshot) -> (x: Double, y: Double)?
    ) -> HandleTapAim {
        guard centerInApp(own), isHittable() else { return .unreachable }
        guard let resolved = resolved() else { return .unreadable("XCUITest resolved no snapshot") }
        guard let point = hitPoint(resolved), point != (0, 0) else { return .unreadable("no hit point") }
        return .at(x: point.x, y: point.y)
    }
}
