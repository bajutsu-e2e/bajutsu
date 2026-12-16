import Foundation

// The state behind bajutsu's in-app touch visualization, with no UIKit in it. `BajutsuTouch` owns
// the `UIWindow.sendEvent(_:)` hook and the layers; this model owns the question of *what* should be
// on screen after each event. The Swift lane builds the package for macOS, where UIKit does not
// exist, so anything importing UIKit is invisible to `swift test` — keeping the rule here is what
// makes it testable at all.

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

    /// True while at least one touch has not yet lifted.
    public var hasActiveTouch: Bool {
        self.marks.values.contains(where: \.isActive)
    }

    /// Every mark that should currently be on screen, oldest contact first.
    public var visibleMarks: [(id: ID, mark: BajutsuTouchMark)] {
        self.order.compactMap { id in self.marks[id].map { (id, $0) } }
    }

    /// Creates a model with no marks.
    public init() {
        // Every property has its initial value already.
    }

    /// The mark for the touch `id`, or nil when none is on screen.
    public func mark(for id: ID) -> BajutsuTouchMark? {
        self.marks[id]
    }

    /// Fold one touch into the model, returning the identities whose marks the caller must now remove from
    /// the screen.
    ///
    /// The return is non-empty only when a new gesture displaced an old one, so a renderer can treat it as
    /// its complete removal list.
    @discardableResult
    public mutating func apply(
        id: ID,
        phase: BajutsuTouchPhase,
        at point: BajutsuTouchPoint
    ) -> [ID] {
        switch phase {
        case .began:
            let cleared: [ID] = self.hasActiveTouch ? [] : self.clearAll()
            if self.marks[id] == nil {
                self.order.append(id)
            }
            self.marks[id] = BajutsuTouchMark(point: point, trail: [point], isActive: true)
            return cleared

        case .moved:
            guard var mark = self.marks[id] else {
                return []
            }
            mark.point = point
            self.append(point, to: &mark)
            self.marks[id] = mark
            return []

        case .stationary:
            return []

        case .ended, .cancelled:
            guard var mark = self.marks[id] else {
                return []
            }
            mark.point = point
            self.append(point, to: &mark)
            mark.isActive = false
            self.marks[id] = mark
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
        let stale: [ID] = self.marks.filter { $0.value.isActive && !present.contains($0.key) }.map(\.key)
        for id in stale {
            self.marks[id]?.isActive = false
        }
    }

    /// Drop every mark, as a teardown would.
    ///
    /// Returns what the renderer must remove.
    @discardableResult
    public mutating func clearAll() -> [ID] {
        let cleared: [ID] = self.order
        self.marks.removeAll()
        self.order.removeAll()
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
