import Foundation

/// How the `runner-hid` route walks the hinge from its current angle to a requested one (BE-0582).
///
/// The HID event sets the hinge absolutely, and reports say an instant jump between the ends
/// strands the simulator on one screen on iOS 27.1. A long jump therefore becomes a sweep of small
/// steps. The sweep is the motion itself, not a pause that waits for something: the host still
/// settles on a condition after the route returns.
public enum HingeSweep {
    /// The shortest sweep. Reports have a jump survive at 0.4 seconds and strand the device below it.
    public static let minimumSeconds: Double = 0.4
    /// Events per second while sweeping, the rate the Device Hub slider drags at.
    public static let eventsPerSecond: Double = 60.0
    /// A jump of at most this many degrees is sent as one event; the end-to-end travel is 180.
    public static let directJumpDegrees: Double = 90.0

    /// The angles to send, in order, to move from *from* to *to*.
    ///
    /// A move within `directJumpDegrees` is one event. A longer move is eased over at least
    /// `minimumSeconds`, and its last step lands exactly on *to*.
    public static func angles(from: Double, to: Double) -> [Double] {
        guard abs(to - from) > directJumpDegrees else { return [to] }
        // n events span n - 1 intervals, so one more event than the floor's own count.
        let steps: Int = max(2, Int((minimumSeconds * eventsPerSecond).rounded(.up)) + 1)
        return (1...steps).map { step in
            let t: Double = Double(step) / Double(steps)
            let eased: Double = t * t * (3 - 2 * t)
            return step == steps ? to : from + (to - from) * eased
        }
    }

    /// The seconds between two events of a sweep.
    public static var stepInterval: TimeInterval { 1 / eventsPerSecond }
}
