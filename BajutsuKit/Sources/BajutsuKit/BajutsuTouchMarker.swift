import Foundation

// The state behind bajutsu's in-app touch visualization, with no UIKit in it. `BajutsuTouch` owns
// the `UIWindow.sendEvent(_:)` hook and the layers; this file owns the question of *what* should be
// on screen after each event. The Swift lane builds the package for macOS, where UIKit does not
// exist, so anything importing UIKit is invisible to `swift test` — keeping the rule here is what
// makes it testable at all.

/// A touch phase, mirroring the `UITouch.Phase` cases the visualization reacts to.
public enum BajutsuTouchPhase {
    case began
    case moved
    case stationary
    case ended
    case cancelled
}

/// A contact point in the window's coordinate space, in points.
public struct BajutsuTouchPoint: Equatable {
    public var x: Double
    public var y: Double

    public init(x: Double, y: Double) {
        self.x = x
        self.y = y
    }

    func distance(to other: BajutsuTouchPoint) -> Double {
        ((x - other.x) * (x - other.x) + (y - other.y) * (y - other.y)).squareRoot()
    }
}

/// One touch's visible marks: where its contact is now, and the route it has travelled.
public struct BajutsuTouchMark: Equatable {
    /// The contact's current location, which is also its final location once it has lifted.
    public var point: BajutsuTouchPoint
    /// Every recorded location in order, starting at the contact's first. A swipe's trail is what
    /// matches the movement path Android's `pointer_location` setting draws.
    public var trail: [BajutsuTouchPoint]
    /// False once the touch has lifted. The mark stays visible either way, until a new gesture
    /// clears it.
    public var isActive: Bool
}

/// Tuning shared by the model and the renderer.
public enum BajutsuTouchMarker {
    /// Radius of the contact circle, in points. Deliberately small: the marker has to say where the
    /// touch landed without covering the control it landed on, and the frames it appears in are the
    /// app's own screenshots, which a reader is looking at for the app rather than for the marker.
    public static let radius: Double = 4
    /// A `.moved` this close to the previous trail point records nothing. UIKit delivers moves far
    /// more finely than a drawn route needs, so the filter bounds a trail's density without
    /// shortening the route it shows.
    static let minimumTrailSpacing: Double = 2
    /// Hard ceiling on one trail, past which the oldest point is dropped. No real gesture comes
    /// near it; the ceiling exists because the hook also runs under the crawl and a long session,
    /// where an unbounded trail would grow without limit.
    static let maximumTrailPoints = 2048

    /// The window a touch's marks are drawn in: its scene's key window, and the touched window only
    /// when the scene has none. UIKit draws the edit menu in a window of its own above the app's,
    /// and on iOS 27 a layer added to that window stops the menu's Paste item from proving to the
    /// pasteboard that a person tapped it: a paste from another app then needs a consent the run
    /// never sees, and pastes nothing. Drawn in the key window, the mark of a menu tap sits under
    /// the menu and shows once the menu closes.
    ///
    /// The keyboard's marks stayed on its keys in a Simulator on iOS 26.5 and on iOS 27.3: its taps
    /// reached a window that is not the app's key window, and that window's scene reported no key
    /// window, so the touched window hosted them. UIKit does not promise this; if a later release
    /// gives the keyboard's scene a key window, its marks move under the keyboard. A window an app
    /// adds to its scene above the key window loses its marks the same way, the price of not
    /// naming UIKit's private menu window.
    static func hostWindow<Window: AnyObject>(touched: Window, sceneKey: Window?) -> Window {
        sceneKey ?? touched
    }

    /// Whether marks parented in `parent` must move to `host`, the host this event chose.
    static func needsReparenting<Layer: AnyObject>(parent: Layer?, host: Layer) -> Bool {
        parent !== host
    }
}

/// Tracks each touch's marks and decides when a new gesture clears the previous one's.
///
/// A gesture's marks are cleared by the next gesture and by nothing else: no timer, no fade, no
/// duration constant, so the visualization has no timing behavior that could differ between a fast
/// workstation and a loaded CI runner. A `.began` arriving while no other touch is active starts a
/// new gesture and clears the previous one's marks; a `.began` arriving while a touch is still down
/// joins the gesture in progress and clears nothing, which is what keeps a pinch's second finger
/// from erasing the first. The marks of the gesture a step performed are therefore still on screen
/// when the step ends, which is what puts them in that step's screenshot.
///
/// Generic over the touch identity so the model stays free of UIKit: the hook instantiates it with
/// `ObjectIdentifier`, taken from the `UITouch`, and a test instantiates it with anything `Hashable`.
public struct BajutsuTouchModel<ID: Hashable> {
    private var marks: [ID: BajutsuTouchMark] = [:]
    /// Identities in the order their touches began, so the renderer and the tests both see a
    /// deterministic order rather than a dictionary's.
    private var order: [ID] = []

    public init() {}

    /// True while at least one touch has not yet lifted.
    public var hasActiveTouch: Bool {
        marks.values.contains { $0.isActive }
    }

    /// Every mark that should currently be on screen, oldest contact first.
    public var visibleMarks: [(id: ID, mark: BajutsuTouchMark)] {
        order.compactMap { id in marks[id].map { (id, $0) } }
    }

    public func mark(for id: ID) -> BajutsuTouchMark? {
        marks[id]
    }

    /// Fold one touch into the model, returning the identities whose marks the caller must now
    /// remove from the screen. The return is non-empty only when a new gesture displaced an old
    /// one, so a renderer can treat it as its complete removal list.
    @discardableResult
    public mutating func apply(
        id: ID, phase: BajutsuTouchPhase, at point: BajutsuTouchPoint
    ) -> [ID] {
        switch phase {
        case .began:
            let cleared = hasActiveTouch ? [] : clearAll()
            if marks[id] == nil {
                order.append(id)
            }
            marks[id] = BajutsuTouchMark(point: point, trail: [point], isActive: true)
            return cleared
        case .moved:
            guard var mark = marks[id] else { return [] }
            mark.point = point
            append(point, to: &mark)
            marks[id] = mark
            return []
        case .stationary:
            return []
        case .ended, .cancelled:
            guard var mark = marks[id] else { return [] }
            mark.point = point
            append(point, to: &mark)
            mark.isActive = false
            marks[id] = mark
            return []
        }
    }

    /// End any tracked touch the current event no longer carries.
    ///
    /// The clearing rule keys on `hasActiveTouch`, so a touch whose `.ended` never arrives would
    /// latch it true and stop every later gesture from clearing: marks would accumulate for the
    /// rest of the process, and a step's screenshot would show every historic touch instead of its
    /// own. A window torn down mid-gesture never sees another `sendEvent`, so the lost end is a
    /// real case rather than a hypothetical one. UIKit carries every touch of the current sequence
    /// in one event, so a mark still marked active while its touch is absent from the event has
    /// certainly ended, and the model recovers by ending it here.
    public mutating func endTouchesMissing(from present: Set<ID>) {
        let stale = marks.filter { $0.value.isActive && !present.contains($0.key) }.map(\.key)
        for id in stale {
            marks[id]?.isActive = false
        }
    }

    /// Drop every mark, as a teardown would. Returns what the renderer must remove.
    @discardableResult
    public mutating func clearAll() -> [ID] {
        let cleared = order
        marks.removeAll()
        order.removeAll()
        return cleared
    }

    private func append(_ point: BajutsuTouchPoint, to mark: inout BajutsuTouchMark) {
        if let last = mark.trail.last, last.distance(to: point) < BajutsuTouchMarker.minimumTrailSpacing {
            return
        }
        mark.trail.append(point)
        if mark.trail.count > BajutsuTouchMarker.maximumTrailPoints {
            mark.trail.removeFirst(mark.trail.count - BajutsuTouchMarker.maximumTrailPoints)
        }
    }
}
