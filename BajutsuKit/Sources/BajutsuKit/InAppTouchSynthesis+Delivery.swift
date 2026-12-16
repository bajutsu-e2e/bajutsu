#if DEBUG && canImport(UIKit)
    import Foundation
    import UIKit

    extension InAppTouchSynthesis {
        /// How long a lift waits for UIKit to take it off its queue.
        private static let deliveryTimeout: TimeInterval = 2

        /// How long the wait for a dispatch pauses between two checks.
        private static let deliveryPollInterval: TimeInterval = 0.002

        /// How many waits in a row may end unconfirmed before later lifts stop waiting.
        ///
        /// One miss is a
        /// lift UIKit took too fast for the check; a run of them is a system the check cannot read, where
        /// every tap would pay the whole timeout for nothing.
        private static let unconfirmedLimit: Int = 2
        private static let unconfirmedLock: NSLock = .init()
        private static var unconfirmedInARow: Int = 0

        private static let nanosecondsPerSecond: Double = 1_000_000_000

        private static var dispatchUnreadable: Bool {
            unconfirmedLock.lock()
            defer { unconfirmedLock.unlock() }
            return unconfirmedInARow >= unconfirmedLimit
        }

        /// Enqueues one phase and, with `awaitDispatch`, returns once UIKit has dispatched it: the app's
        /// touches event carries the event's own time once UIKit has handled it.
        ///
        /// The wait orders what
        /// follows after the touch; it is no proof the other way. A lift UIKit dispatched at once has
        /// missed it, so a wait that ends unconfirmed still answers `ok`, as `ok unconfirmed`: an `err`
        /// would have the tap sent again, on top of the one already in UIKit's queue. Once
        /// `unconfirmedLimit` waits in a row have ended that way, a lift answers `ok unwaited` at once.
        internal static func deliver(
            _ point: CGPoint,
            touching: Bool,
            contextID: UInt32,
            awaitDispatch: Bool,
            beforeEnqueue: () -> Void
        ) -> String {
            // Read before the event is stamped, so the event's own time is never earlier than this.
            let sent: UInt64 = mach_absolute_time()
            guard let hid = hidEvent(point, touching: touching, contextID: contextID) else {
                return "err the IOHIDEvent could not be built"
            }
            beforeEnqueue()
            DispatchQueue.main.sync {
                _ = UIApplication.shared.perform(
                    NSSelectorFromString("_enqueueHIDEvent:"),
                    with: Unmanaged<AnyObject>.fromOpaque(hid).takeUnretainedValue()
                )
            }
            Unmanaged<AnyObject>.fromOpaque(hid).release()
            guard awaitDispatch else {
                return "ok"
            }
            guard !dispatchUnreadable else {
                return "ok unwaited"
            }
            let deadline: Date = .init().addingTimeInterval(deliveryTimeout)
            while Date() < deadline {
                var handled: Bool = false
                DispatchQueue.main.sync { handled = lastTouchTime() >= machSeconds(sent) }
                if handled {
                    noteDispatch(confirmed: true)
                    return "ok"
                }
                // A bounded condition wait on UIKit's own queue, which runs on the main run loop.
                Thread.sleep(forTimeInterval: deliveryPollInterval)
            }
            noteDispatch(confirmed: false)
            return "ok unconfirmed"
        }

        private static func noteDispatch(confirmed: Bool) {
            unconfirmedLock.lock()
            unconfirmedInARow = confirmed ? 0 : unconfirmedInARow + 1
            unconfirmedLock.unlock()
        }

        private static func lastTouchTime() -> TimeInterval {
            let app: NSObject = UIApplication.shared
            guard
                let event = app.perform(NSSelectorFromString("_touchesEvent"))?.takeUnretainedValue() as? UIEvent
            else {
                return 0
            }
            return event.timestamp
        }

        private static func machSeconds(_ ticks: UInt64) -> TimeInterval {
            var base: mach_timebase_info_data_t = .init()
            mach_timebase_info(&base)
            return Double(ticks) * Double(base.numer) / Double(base.denom) / nanosecondsPerSecond
        }
    }
#endif
