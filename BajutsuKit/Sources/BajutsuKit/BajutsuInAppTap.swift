import Foundation
#if canImport(UIKit)
import UIKit
#endif

/// A test-only surface: a loopback channel through which bajutsu's UI-test runner asks a Debug build
/// of the app to deliver a tap itself, so the touch skips the test daemon (BE-0409's `inApp` tap
/// synthesis). It exists only in Debug builds and starts only when the launch environment carries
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
#if DEBUG && canImport(UIKit)

public enum BajutsuInAppTap {
    static let portKey = "BAJUTSU_IN_APP_TAP_PORT"
    static let tokenKey = "BAJUTSU_IN_APP_TAP_TOKEN"
    /// Raised whenever a request's form or meaning changes; the runner refuses to serve on another.
    static let protocolVersion = 2

    private static var server: InAppTapLineServer?

    /// Starts the channel when the launch environment asks for it; a no-op otherwise. Call it once,
    /// early, from the app's entry point.
    public static func startIfRequested(environment: [String: String] = ProcessInfo.processInfo.environment) {
        guard server == nil, let raw = environment[portKey], let port = UInt16(raw),
              let token = environment[tokenKey], !token.isEmpty
        else { return }
        let s = InAppTapLineServer(token: token)
        do {
            try s.start(port: port) { line, interim in handle(line, interim: interim) }
            server = s
        } catch {
            NSLog("bajutsu: the in-app tap channel could not listen on 127.0.0.1:%d: %@", Int(port), "\(error)")
        }
    }

    /// Runs on the channel's queue. Each touch phase hops to main on its own, so the hold and the
    /// gap between taps pass with the main run loop free: a long-press or double-tap recognizer
    /// runs its timers there.
    static func handle(_ line: String, interim: (String) -> Void) -> String {
        let parts = line.split(separator: " ").map(String.init)
        switch parts.first {
        case "ping":
            return "ok \(protocolVersion)"
        case "tap":
            guard parts.count == 5, let x = Double(parts[1]), let y = Double(parts[2]),
                  let taps = Int(parts[3]), taps >= 1, let hold = Double(parts[4]), hold >= 0
            else { return "err usage: tap X Y TAPS HOLD" }
            return InAppTouchSynthesis.tap(at: CGPoint(x: x, y: y), taps: taps, hold: hold) { interim("sent") }
        default:
            return "err unknown request \(parts.first ?? "")"
        }
    }
}

// MARK: - In-app touch synthesis

/// Builds digitizer IOHIDEvents and hands them to UIKit's own HID event queue, addressed to the
/// window the touch lands in, so UIKit hit-tests and gathers gesture recognizers exactly as for a
/// touch from the system: a touch built as a `UITouch` and sent through `sendEvent` reaches
/// `UIControl`s but not the recognizers of a SwiftUI view or an alert action.
enum InAppTouchSynthesis {
    private typealias CreateHand = @convention(c) (
        CFAllocator?, UInt64, UInt32, UInt32, UInt32, UInt32, UInt32, Double, Double, Double, Double, Double,
        Bool, Bool, UInt32
    ) -> UnsafeMutableRawPointer?
    private typealias CreateFinger = @convention(c) (
        CFAllocator?, UInt64, UInt32, UInt32, UInt32, Double, Double, Double, Double, Double, Bool, Bool, UInt32
    ) -> UnsafeMutableRawPointer?
    private typealias Append = @convention(c) (UnsafeMutableRawPointer, UnsafeMutableRawPointer, UInt32) -> Void
    private typealias SetInt = @convention(c) (UnsafeMutableRawPointer, UInt32, Int) -> Void
    private typealias SetFloat = @convention(c) (UnsafeMutableRawPointer, UInt32, Double) -> Void
    private typealias SetSender = @convention(c) (UnsafeMutableRawPointer, UInt64) -> Void
    private typealias SetDigitizerInfo = @convention(c) (
        UnsafeMutableRawPointer, UInt32, Bool, Bool, CFString?, Double, Float
    ) -> Void

    private static func sym<T>(_ library: String, _ name: String, _: T.Type) -> T? {
        guard let h = dlopen(library, RTLD_NOW), let p = dlsym(h, name) else { return nil }
        return unsafeBitCast(p, to: T.self)
    }
    private static let iokit = "/System/Library/Frameworks/IOKit.framework/IOKit"
    private static let backboard = "/System/Library/PrivateFrameworks/BackBoardServices.framework/BackBoardServices"
    private static let createHand = sym(iokit, "IOHIDEventCreateDigitizerEvent", CreateHand.self)
    private static let createFinger = sym(iokit, "IOHIDEventCreateDigitizerFingerEvent", CreateFinger.self)
    private static let append = sym(iokit, "IOHIDEventAppendEvent", Append.self)
    private static let setInt = sym(iokit, "IOHIDEventSetIntegerValue", SetInt.self)
    private static let setFloat = sym(iokit, "IOHIDEventSetFloatValue", SetFloat.self)
    private static let setSender = sym(iokit, "IOHIDEventSetSenderID", SetSender.self)
    private static let setDigitizerInfo = sym(backboard, "BKSHIDEventSetDigitizerInfo", SetDigitizerInfo.self)

    private static let kTransducerHand: UInt32 = 3
    private static let kEventRange: UInt32 = 0x1
    private static let kEventTouch: UInt32 = 0x2
    private static let kFieldIsDisplayIntegrated: UInt32 = (11 << 16) | 25
    private static let kFieldMajorRadius: UInt32 = (11 << 16) | 20
    private static let kFieldMinorRadius: UInt32 = (11 << 16) | 21
    /// Any fixed id: UIKit keys a touch stream on it, and a system digitizer's id never reaches an app.
    private static let senderID: UInt64 = 0x0000_0000_BA70_7500

    /// What is missing for this route, or nil.
    static var missingSymbol: String? {
        let found: [(String, Bool)] = [
            ("IOHIDEventCreateDigitizerEvent", createHand != nil),
            ("IOHIDEventCreateDigitizerFingerEvent", createFinger != nil),
            ("IOHIDEventAppendEvent", append != nil), ("IOHIDEventSetIntegerValue", setInt != nil),
            ("IOHIDEventSetFloatValue", setFloat != nil), ("IOHIDEventSetSenderID", setSender != nil),
            ("BKSHIDEventSetDigitizerInfo", setDigitizerInfo != nil),
            ("-[UIApplication _enqueueHIDEvent:]",
             UIApplication.shared.responds(to: NSSelectorFromString("_enqueueHIDEvent:"))),
            ("-[UIWindow _contextId]", UIWindow.instancesRespond(to: NSSelectorFromString("_contextId"))),
        ]
        return found.first { !$0.1 }?.0
    }

    /// A retained digitizer event for one finger at *point*, screen points, touching or lifted,
    /// addressed to the window with *contextID*.
    private static func hidEvent(_ point: CGPoint, touching: Bool, contextID: UInt32) -> UnsafeMutableRawPointer? {
        guard let createHand, let createFinger, let append, let setInt, let setFloat, let setSender,
              let setDigitizerInfo else { return nil }
        let t = mach_absolute_time()
        let mask = kEventRange | kEventTouch
        guard let hand = createHand(kCFAllocatorDefault, t, kTransducerHand, 0, 0, mask, 0,
                                    Double(point.x), Double(point.y), 0, 0, 0, touching, touching, 0)
        else { return nil }
        setInt(hand, kFieldIsDisplayIntegrated, 1)
        setSender(hand, senderID)
        guard let finger = createFinger(kCFAllocatorDefault, t, 1, 2, mask,
                                        Double(point.x), Double(point.y), 0, touching ? 1 : 0, 0, touching, touching, 0)
        else {
            // A hand with no finger in it carries no touch; the caller reports the tap unsent.
            Unmanaged<AnyObject>.fromOpaque(hand).release()
            return nil
        }
        setFloat(finger, kFieldMajorRadius, 5)
        setFloat(finger, kFieldMinorRadius, 5)
        append(hand, finger, 0)
        Unmanaged<AnyObject>.fromOpaque(finger).release()
        setDigitizerInfo(hand, contextID, false, false, nil, 0, 0)
        return hand
    }

    /// Where a touch at *point* lands, the way the system picks it: the frontmost visible window
    /// of the app's foreground scenes that takes touches there, then that window's hit test.
    private static func target(at point: CGPoint) -> (window: UIWindow, view: UIView)? {
        let windows = UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }
            .filter { $0.activationState == .foregroundActive }
            .flatMap(\.windows)
            .filter { !$0.isHidden && $0.alpha > 0.01 && $0.isUserInteractionEnabled }
        // Higher level first; among equals, the later window is in front.
        let ordered = windows.enumerated()
            .sorted { ($0.element.windowLevel, $0.offset) > ($1.element.windowLevel, $1.offset) }
            .map(\.element)
        for window in ordered {
            let local = window.convert(point, from: nil)
            if let view = window.hitTest(local, with: nil) { return (window, view) }
        }
        return nil
    }

    /// Windows and views whose touches belong to another process or to the system's own input
    /// handling, matched by class name since none of them is public API.
    private static let foreignWindowMarkers = ["Keyboard", "TextEffects"]
    private static let foreignViewMarkers = ["_UIRemoteView", "_UILayerHostView", "_UISceneLayerHostContainerView", "WKContentView"]

    /// Why a touch on *view* in *window* would not reach a view this app draws, or nil when it would.
    static func foreignReason(window: UIWindow, view: UIView) -> String? {
        let windowClass = NSStringFromClass(type(of: window))
        if let marker = foreignWindowMarkers.first(where: { windowClass.contains($0) }) {
            return "the point is on a \(windowClass) (\(marker)), which the system draws"
        }
        var current: UIView? = view
        while let candidate = current, candidate !== window {
            let viewClass = NSStringFromClass(type(of: candidate))
            if foreignViewMarkers.contains(where: { viewClass.contains($0) }) {
                return "the point is on a \(viewClass), which another process draws"
            }
            current = candidate.superview
        }
        return nil
    }

    /// *taps* touches at screen *point*, each held *hold* seconds. Called off the main thread;
    /// *handedOver* runs just before the last lift goes to UIKit, which may dispatch it, and run
    /// the app's handler for it, before the enqueue returns.
    static func tap(at point: CGPoint, taps: Int, hold: TimeInterval, handedOver: () -> Void) -> String {
        if let missing = missingSymbol { return "err no \(missing)" }
        var decision = "err"
        var contextID: UInt32 = 0
        DispatchQueue.main.sync {
            // A system alert, or the switcher, makes the app inactive while it stays on screen; a
            // real touch would reach whatever is in front of it, never the app.
            guard UIApplication.shared.applicationState == .active else {
                decision = "out the app is not the active app"
                return
            }
            guard let (window, view) = target(at: point) else {
                decision = "out no window of the app takes a touch at the point"
                return
            }
            if let reason = foreignReason(window: window, view: view) {
                decision = "out \(reason)"
                return
            }
            contextID = (window.value(forKey: "_contextId") as? NSNumber)?.uint32Value ?? 0
            decision = contextID == 0 ? "err the window has no context id" : "ok"
        }
        guard decision == "ok" else { return decision }
        var answer = "ok"
        for index in 0..<taps {
            if index > 0 { Thread.sleep(forTimeInterval: multiTapGap) }
            // UIKit takes HID events off its queue in order, so the lift's dispatch proves both.
            let down = deliver(point, touching: true, contextID: contextID, awaitDispatch: false)
            guard down == "ok" else { return down }
            // The hold is the gesture itself, the press duration a step asks for, not a wait on state.
            if hold > 0 { Thread.sleep(forTimeInterval: hold) }
            let up = deliver(point, touching: false, contextID: contextID, awaitDispatch: true,
                             beforeEnqueue: index == taps - 1 ? handedOver : {})
            guard up.hasPrefix("ok") else { return up }
            // The last lift alone says whether the next read is ordered: its dispatch proves every
            // earlier event drained too.
            answer = up
        }
        return answer
    }

    /// The gap between the touches of a multi-tap, the runner's `multiTapGap`.
    private static let multiTapGap: TimeInterval = 0.06

    /// How long a lift waits for UIKit to take it off its queue.
    private static let deliveryTimeout: TimeInterval = 2

    /// How many waits in a row may end unconfirmed before later lifts stop waiting. One miss is a
    /// lift UIKit took too fast for the check; a run of them is a system the check cannot read, where
    /// every tap would pay the whole timeout for nothing.
    private static let unconfirmedLimit = 2
    private static let unconfirmedLock = NSLock()
    private static var unconfirmedInARow = 0

    private static func noteDispatch(confirmed: Bool) {
        unconfirmedLock.lock()
        unconfirmedInARow = confirmed ? 0 : unconfirmedInARow + 1
        unconfirmedLock.unlock()
    }

    private static var dispatchUnreadable: Bool {
        unconfirmedLock.lock()
        defer { unconfirmedLock.unlock() }
        return unconfirmedInARow >= unconfirmedLimit
    }

    /// Enqueues one phase and, with *awaitDispatch*, returns once UIKit has dispatched it: the app's
    /// touches event carries the event's own time once UIKit has handled it. The wait orders what
    /// follows after the touch; it is no proof the other way. A lift UIKit dispatched at once has
    /// missed it, so a wait that ends unconfirmed still answers `ok`, as `ok unconfirmed`: an `err`
    /// would have the tap sent again, on top of the one already in UIKit's queue. Once
    /// `unconfirmedLimit` waits in a row have ended that way, a lift answers `ok unwaited` at once.
    private static func deliver(
        _ point: CGPoint, touching: Bool, contextID: UInt32, awaitDispatch: Bool, beforeEnqueue: () -> Void = {}
    ) -> String {
        // Read before the event is stamped, so the event's own time is never earlier than this.
        let sent = mach_absolute_time()
        guard let hid = hidEvent(point, touching: touching, contextID: contextID) else {
            return "err the IOHIDEvent could not be built"
        }
        beforeEnqueue()
        DispatchQueue.main.sync {
            _ = UIApplication.shared.perform(NSSelectorFromString("_enqueueHIDEvent:"), with: Unmanaged<AnyObject>.fromOpaque(hid).takeUnretainedValue())
        }
        Unmanaged<AnyObject>.fromOpaque(hid).release()
        guard awaitDispatch else { return "ok" }
        guard !dispatchUnreadable else { return "ok unwaited" }
        let deadline = Date().addingTimeInterval(deliveryTimeout)
        while Date() < deadline {
            var handled = false
            DispatchQueue.main.sync { handled = lastTouchTime() >= machSeconds(sent) }
            if handled {
                noteDispatch(confirmed: true)
                return "ok"
            }
            // A bounded condition wait on UIKit's own queue, which runs on the main run loop.
            Thread.sleep(forTimeInterval: 0.002)
        }
        noteDispatch(confirmed: false)
        return "ok unconfirmed"
    }

    private static func lastTouchTime() -> TimeInterval {
        let app = UIApplication.shared as NSObject
        guard let event = app.perform(NSSelectorFromString("_touchesEvent"))?.takeUnretainedValue() as? UIEvent
        else { return 0 }
        return event.timestamp
    }

    private static func machSeconds(_ ticks: UInt64) -> TimeInterval {
        var base = mach_timebase_info_data_t()
        mach_timebase_info(&base)
        return Double(ticks) * Double(base.numer) / Double(base.denom) / 1_000_000_000
    }
}

// MARK: - Loopback line server

final class InAppTapLineServer {
    private var listenFD: Int32 = -1
    private let token: String
    private let queue = DispatchQueue(label: "bajutsu.in-app-tap", attributes: .concurrent)

    init(token: String) { self.token = token }

    /// *handler* answers one request line; the closure it is given writes an interim line first.
    func start(port: UInt16, handler: @escaping (String, (String) -> Void) -> String) throws {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { throw NSError(domain: "bajutsu.in-app-tap", code: Int(errno)) }
        var reuse: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &reuse, socklen_t(MemoryLayout<Int32>.size))
        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = port.bigEndian
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")
        let bound = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) { bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) }
        }
        guard bound == 0, listen(fd, 4) == 0 else {
            close(fd)
            throw NSError(domain: "bajutsu.in-app-tap", code: Int(errno))
        }
        listenFD = fd
        queue.async { [weak self] in
            while let self, self.listenFD >= 0 {
                let client = accept(fd, nil, nil)
                guard client >= 0 else { break }
                var one: Int32 = 1
                setsockopt(client, IPPROTO_TCP, TCP_NODELAY, &one, socklen_t(MemoryLayout<Int32>.size))
                let token = self.token
                self.queue.async { Self.serve(client, token: token, handler) }
            }
        }
    }

    /// Serves one persistent connection: newline-terminated requests, one reply line each, after a
    /// first line carrying the token. A wrong token closes the connection unanswered.
    private static func serve(_ fd: Int32, token: String, _ handler: (String, (String) -> Void) -> String) {
        defer { close(fd) }
        var authenticated = false
        var pending = Data()
        var buffer = [UInt8](repeating: 0, count: 512)
        while true {
            let n = read(fd, &buffer, buffer.count)
            guard n > 0 else { return }
            pending.append(contentsOf: buffer[0..<n])
            while let nl = pending.firstIndex(of: 0x0A) {
                let line = String(decoding: pending[pending.startIndex..<nl], as: UTF8.self)
                pending.removeSubrange(pending.startIndex...nl)
                let answer: String
                if authenticated {
                    answer = handler(line) { interim in _ = writeLine(fd, interim) }
                } else if line == "hello \(token)" {
                    authenticated = true
                    answer = "ok"
                } else {
                    return
                }
                guard writeLine(fd, answer) else { return }
            }
        }
    }

    private static func writeLine(_ fd: Int32, _ line: String) -> Bool {
        let bytes = Array((line + "\n").utf8)
        var sent = 0
        while sent < bytes.count {
            let w = bytes[sent...].withUnsafeBufferPointer { write(fd, $0.baseAddress, $0.count) }
            guard w > 0 else { return false }
            sent += w
        }
        return true
    }
}

#else

public enum BajutsuInAppTap {
    public static func startIfRequested(environment: [String: String] = ProcessInfo.processInfo.environment) {}
}

#endif
