import Foundation

#if DEBUG && canImport(UIKit)
    import UIKit

    /// A test-only surface: a loopback channel through which bajutsu's UI-test runner asks a Debug build
    /// of the app to deliver a tap itself, so the touch skips the test daemon (BE-0409's `inApp` tap
    /// synthesis).
    ///
    /// It exists only in Debug builds and starts only when the launch environment carries
    /// the port and token bajutsu sets for that mode; a Release build compiles to the no-op below.
    ///
    /// Line protocol, one request and one final reply line per round trip, on a connection that must
    /// first send `hello <token>`, since any app on the device can reach the loopback port:
    ///
    /// - `ping`: `ok <version>`, so the runner knows the channel is up, and speaks its dialect, before
    ///   it serves.
    /// - `tap X Y TAPS HOLD`: TAPS touches at screen point (X, Y), each held HOLD seconds, delivered on
    ///   through UIKit's own HID event queue. `sent` once every press is in UIKit's queue, just before the
    ///   last lift goes there, then `ok` once UIKit has dispatched the lift. `ok unconfirmed` when the
    ///   bounded wait for that ended first, and `ok unwaited` when the lift did not wait because earlier
    ///   waits kept ending that way, since an event in UIKit's queue is UIKit's to deliver: an app that exits
    ///   between the two died handling the touch, as a tap on a control that crashes the app does. `out
    ///   <reason>` when nothing was delivered because the touch would not reach a view this app draws:
    ///   the app is not the active app (a system alert is up), or the point falls on a window or view
    ///   the system or another process draws (the keyboard, a remote view). The runner sends such a tap
    ///   through XCUITest instead.
    public enum BajutsuInAppTap {
        internal static let portKey: String = "BAJUTSU_IN_APP_TAP_PORT"
        internal static let tokenKey: String = "BAJUTSU_IN_APP_TAP_TOKEN"
        /// Raised whenever a request's form or meaning changes; the runner refuses to serve on another.
        internal static let protocolVersion: Int = 2

        private static let tapFieldCount: Int = 5
        private static let horizontalField: Int = 1
        private static let verticalField: Int = 2
        private static let tapsField: Int = 3
        private static let holdField: Int = 4

        private static var server: InAppTapLineServer?

        /// Starts the channel when the launch environment asks for it; a no-op otherwise.
        ///
        /// Call it once, early, from the app's entry point.
        public static func startIfRequested(
            environment: [String: String] = ProcessInfo.processInfo.environment
        ) {
            guard server == nil, let raw = environment[portKey], let port = UInt16(raw),
                let token = environment[tokenKey], !token.isEmpty
            else {
                return
            }
            let lineServer: InAppTapLineServer = .init(token: token)
            do {
                try lineServer.start(port: port) { line, interim in handle(line, interim: interim) }
                server = lineServer
            } catch {
                NSLog(
                    "bajutsu: the in-app tap channel could not listen on 127.0.0.1:%d: %@",
                    Int(port),
                    "\(error)"
                )
            }
        }

        /// Runs on the channel's queue.
        ///
        /// Each touch phase hops to main on its own, so the hold and the
        /// gap between taps pass with the main run loop free: a long-press or double-tap recognizer
        /// runs its timers there.
        internal static func handle(_ line: String, interim: (String) -> Void) -> String {
            let parts: [String] = line.split(separator: " ").map(String.init)
            switch parts.first {
            case "ping":
                return "ok \(protocolVersion)"

            case "tap":
                guard parts.count == tapFieldCount, let horizontal = Double(parts[horizontalField]),
                    let vertical = Double(parts[verticalField]), let taps = Int(parts[tapsField]), taps >= 1,
                    let hold = Double(parts[holdField]), hold >= 0
                else {
                    return "err usage: tap X Y TAPS HOLD"
                }
                return InAppTouchSynthesis.tap(
                    at: CGPoint(x: horizontal, y: vertical),
                    taps: taps,
                    hold: hold
                ) { interim("sent") }

            default:
                return "err unknown request \(parts.first ?? "")"
            }
        }
    }
#endif
