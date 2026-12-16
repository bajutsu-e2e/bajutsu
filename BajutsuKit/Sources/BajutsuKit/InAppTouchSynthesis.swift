#if DEBUG && canImport(UIKit)
    import Foundation
    import UIKit

    /// Builds digitizer IOHIDEvents and hands them to UIKit's own HID event queue, addressed to the
    /// window the touch lands in, so UIKit hit-tests and gathers gesture recognizers exactly as for a
    /// touch from the system: a touch built as a `UITouch` and sent through `sendEvent` reaches
    /// `UIControl`s but not the recognizers of a SwiftUI view or an alert action.
    internal enum InAppTouchSynthesis {
        /// The gap between the touches of a multi-tap, the runner's `multiTapGap`.
        private static let multiTapGap: TimeInterval = 0.06

        private static let minimumVisibleAlpha: CGFloat = 0.01

        /// Windows and views whose touches belong to another process or to the system's own input
        /// handling, matched by class name since none of them is public API.
        private static let foreignWindowMarkers: [String] = ["Keyboard", "TextEffects"]
        private static let foreignViewMarkers: [String] = [
            "_UIRemoteView", "_UILayerHostView", "_UISceneLayerHostContainerView", "WKContentView",
        ]

        /// Why a touch on `view` in `window` would not reach a view this app draws, or nil when it would.
        internal static func foreignReason(window: UIWindow, view: UIView) -> String? {
            let windowClass: String = NSStringFromClass(type(of: window))
            if let marker = foreignWindowMarkers.first(where: { windowClass.contains($0) }) {
                return "the point is on a \(windowClass) (\(marker)), which the system draws"
            }
            var current: UIView? = view
            while let candidate = current, candidate !== window {
                let viewClass: String = NSStringFromClass(type(of: candidate))
                if foreignViewMarkers.contains(where: { viewClass.contains($0) }) {
                    return "the point is on a \(viewClass), which another process draws"
                }
                current = candidate.superview
            }
            return nil
        }

        /// `taps` touches at screen `point`, each held `hold` seconds.
        ///
        /// Called off the main thread;
        /// `handedOver` runs just before the last lift goes to UIKit, which may dispatch it, and run
        /// the app's handler for it, before the enqueue returns.
        internal static func tap(at point: CGPoint, taps: Int, hold: TimeInterval, handedOver: () -> Void) -> String {
            if let missing = missingSymbol {
                return "err no \(missing)"
            }
            let (decision, contextID) = DispatchQueue.main.sync { destination(for: point) }
            guard decision == "ok" else {
                return decision
            }
            var answer: String = "ok"
            for index in 0..<taps {
                if index > 0 {
                    Thread.sleep(forTimeInterval: multiTapGap)
                }
                // UIKit takes HID events off its queue in order, so the lift's dispatch proves both.
                let down: String = deliver(point, touching: true, contextID: contextID, awaitDispatch: false) {
                    // Only the last lift is announced.
                }
                guard down == "ok" else {
                    return down
                }
                // The hold is the gesture itself, the press duration a step asks for, not a wait on state.
                if hold > 0 {
                    Thread.sleep(forTimeInterval: hold)
                }
                let lift: String = deliver(point, touching: false, contextID: contextID, awaitDispatch: true) {
                    if index == taps - 1 {
                        handedOver()
                    }
                }
                guard lift.hasPrefix("ok") else {
                    return lift
                }
                // The last lift alone says whether the next read is ordered: its dispatch proves every
                // earlier event drained too.
                answer = lift
            }
            return answer
        }

        /// Whether a touch at `point` can be delivered, and the context id of the window it goes to.
        private static func destination(for point: CGPoint) -> (decision: String, contextID: UInt32) {
            // A system alert, or the switcher, makes the app inactive while it stays on screen; a
            // real touch would reach whatever is in front of it, never the app.
            guard UIApplication.shared.applicationState == .active else {
                return ("out the app is not the active app", 0)
            }
            guard let (window, view) = target(at: point) else {
                return ("out no window of the app takes a touch at the point", 0)
            }
            if let reason = foreignReason(window: window, view: view) {
                return ("out \(reason)", 0)
            }
            // `value(forKey:)` boxes the private `_contextId` in an `NSNumber`.
            // swiftlint:disable:next legacy_objc_type
            let contextID: UInt32 = (window.value(forKey: "_contextId") as? NSNumber)?.uint32Value ?? 0
            return (contextID == 0 ? "err the window has no context id" : "ok", contextID)
        }

        /// Where a touch at `point` lands, the way the system picks it: the frontmost visible window
        /// of the app's foreground scenes that takes touches there, then that window's hit test.
        private static func target(at point: CGPoint) -> (window: UIWindow, view: UIView)? {
            let windows: [UIWindow] = UIApplication.shared.connectedScenes
                .compactMap { $0 as? UIWindowScene }
                .filter { $0.activationState == .foregroundActive }
                .flatMap(\.windows)
                .filter { !$0.isHidden && $0.alpha > minimumVisibleAlpha && $0.isUserInteractionEnabled }
            // Higher level first; among equals, the later window is in front.
            let ordered: [UIWindow] = windows.enumerated()
                .sorted { ($0.element.windowLevel, $0.offset) > ($1.element.windowLevel, $1.offset) }
                .map(\.element)
            for window in ordered {
                let local: CGPoint = window.convert(point, from: nil)
                if let view = window.hitTest(local, with: nil) {
                    return (window, view)
                }
            }
            return nil
        }
    }
#endif
