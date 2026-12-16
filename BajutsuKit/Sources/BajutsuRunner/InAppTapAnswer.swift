import Foundation

/// How the runner reads the app's answer to one `inApp` tap (BE-0409).
///
/// The app says `sent` just before it hands the tap's last lift to UIKit's own event queue. From
/// then on the touch is UIKit's to deliver, and nothing the app says after it can unsend it: on an
/// iPad Pro 11-inch Simulator a lift UIKit dispatched 15 ms after the request still missed the app's
/// dispatch check, and the tap sent again flipped a toggle back. So a tap handed over counts as
/// delivered whatever follows, as one that crashes the app always has.
public struct InAppTapAnswer: Equatable, Sendable {
    /// What the runner takes the tap to have done.
    public let delivery: TapDelivery
    /// What the runner logs about the answer; nil for a plain `ok` or `out`.
    public let note: String?

    /// The delivery for the app's final *reply*, nil when none came.
    ///
    /// *requestSent* says whether the request reached a connection, *handedOver* whether the app
    /// said `sent` first, *peerClosed* whether its end of the channel closed, and *appRunning*
    /// whether it runs in the foreground, asked only when nothing was written.
    public static func read(
        reply: String?,
        requestSent: Bool,
        handedOver: Bool,
        peerClosed: Bool,
        appRunning: () -> Bool
    ) -> Self {
        if reply == "ok" {
            return Self(delivery: .delivered, note: nil)
        }
        // The lift is in UIKit's queue but the app did not see UIKit take it, so nothing orders the
        // caller's next read after the touch. The run's log is the one place that shows it.
        if reply == "ok unconfirmed" {
            return Self(
                delivery: .delivered,
                note: "the app did not see UIKit dispatch the tap's lift within its wait; "
                    + "a read right after this tap can see the screen from before it"
            )
        }
        if reply == "ok unwaited" {
            return Self(
                delivery: .delivered,
                note: "the app no longer waits for UIKit to dispatch a lift, since its earlier waits ended "
                    + "unconfirmed; a read right after this tap can see the screen from before it"
            )
        }
        if let reply, reply.hasPrefix("out ") {
            return Self(delivery: .outOfReach(String(reply.dropFirst("out ".count))), note: nil)
        }
        if handedOver {
            // A closed channel after the hand-over is the app's process ending: the touch crashed it,
            // as a tap on a crashing control does under `public`, whose tap has returned by then.
            let after: String = reply.map { "answered \"\($0)\"" } ?? (peerClosed ? "stopped" : "sent no answer")
            return Self(
                delivery: .delivered,
                note: "the app \(after) after the tap's last lift went to UIKit's queue; counted as delivered"
            )
        }
        if reply == nil, !requestSent, !appRunning() {
            // Nothing was written: the app is gone from the foreground (crashed, terminated), and
            // what a tap does then is XCUITest's to say, as under `public`.
            return Self(delivery: .outOfReach("the app is not running in the foreground"), note: nil)
        }
        let reason: String = "the app answered the tap with \(reply.map { "\"\($0)\"" } ?? "nothing")"
        return Self(delivery: .failed(reason), note: reason)
    }
}
