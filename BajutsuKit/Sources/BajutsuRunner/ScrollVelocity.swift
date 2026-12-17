import Foundation

/// How fast a `scroll` drag traverses, in points per second, chosen from the drag's length (BE-0587).
///
/// The speed is the whole of what makes the gesture non-inertial (BE-0400). A drag traversed too
/// fast lifts with momentum, and the scroll view flings on past the requested distance. The safe
/// speed rises with the drag's length, so a long drag takes the faster band and a short one keeps
/// the speed that held at every length measured.
public struct ScrollVelocity: Equatable, Sendable {
    /// The error for a value that is not a positive, finite number.
    public struct Invalid: Error, CustomStringConvertible {
        /// The value the environment carried.
        public let value: String

        /// The message naming the bad value.
        public var description: String {
            "\(ScrollVelocity.environmentKey)=\(self.value) is not a positive number of points per second"
        }
    }

    /// The runner environment variable that pins one speed for every drag.
    public static let environmentKey: String = "BAJUTSU_SCROLL_VELOCITY"

    /// The shortest drag, in points, that takes `longDragSpeed`.
    ///
    /// 2.5 times the longest drag that flung at that speed: 60 points, on iOS 18.6, 26.5,
    /// and 27.3 Simulators. The driver conformance suite measures the steps on each side of it.
    public static let longDragLength: Double = 150

    /// The speed below `longDragLength`.
    ///
    /// No drag from 17 points up flung at it.
    public static let shortDragSpeed: Double = 200

    /// The speed from `longDragLength` up.
    ///
    /// Not the fastest speed a full-size step holds at: 400 flung a 420-point drag on an iPad, so no
    /// edge below a phone's full step keeps a margin there. Nor one step of a continuous function,
    /// since a speed can fling at lengths where its neighbours hold.
    public static let longDragSpeed: Double = 300

    /// The one speed `driver.runner.scrollVelocity` pins, or nil for the bands.
    public let pinned: Double?

    /// The bands: the speed choice when nothing pins one.
    public init() {
        self.pinned = nil
    }

    /// Private so that every pinned speed passes the check in `from(environment:)`.
    private init(pinned: Double) {
        self.pinned = pinned
    }

    /// The speed choice *environment* selects; the bands when it pins none.
    ///
    /// - Throws: `Invalid` for anything but a positive, finite number, rather than falling back to
    ///   the bands under a speed nobody asked for.
    public static func from(environment: [String: String]) throws -> Self {
        guard let raw = environment[Self.environmentKey] else {
            return .init()
        }
        guard let speed = Double(raw), speed.isFinite, speed > 0 else {
            throw Invalid(value: raw)
        }
        return .init(pinned: speed)
    }

    /// The speed for a drag between two points.
    public func pointsPerSecond(fromX: Double, fromY: Double, toX: Double, toY: Double) -> Double {
        if let pinned = self.pinned {
            return pinned
        }
        let length: Double = hypot(toX - fromX, toY - fromY)
        return length < Self.longDragLength ? Self.shortDragSpeed : Self.longDragSpeed
    }
}
