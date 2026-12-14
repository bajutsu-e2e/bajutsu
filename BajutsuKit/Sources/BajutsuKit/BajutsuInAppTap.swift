import Foundation
#if canImport(UIKit)
import UIKit
#endif

/// A test-only surface: a loopback channel through which bajutsu's UI-test runner asks a Debug build
/// of the app to deliver a tap itself, so the touch skips the test daemon (BE-0409's `inApp` tap
/// synthesis). It exists only in Debug builds and starts only when the launch environment carries
/// the port and token bajutsu sets for that mode; a Release build compiles to the no-op below.
///
/// Line protocol, one request and one reply line per round trip, on a connection that must first
/// send `hello <token>`, since any app on the device can reach the loopback port:
///
/// - `ping`: `ok`, so the runner knows the channel is up before it serves.
/// - `tap X Y`: a touch down and up at screen point (X, Y), delivered on the main thread; `ok`
///   once `UIApplication.sendEvent` has returned for both.
#if DEBUG && canImport(UIKit)

public enum BajutsuInAppTap {
    static let portKey = "BAJUTSU_IN_APP_TAP_PORT"
    static let tokenKey = "BAJUTSU_IN_APP_TAP_TOKEN"

    private static var server: InAppTapLineServer?

    /// Starts the channel when the launch environment asks for it; a no-op otherwise. Call it once,
    /// early, from the app's entry point.
    public static func startIfRequested(environment: [String: String] = ProcessInfo.processInfo.environment) {
        guard server == nil, let raw = environment[portKey], let port = UInt16(raw),
              let token = environment[tokenKey], !token.isEmpty
        else { return }
        let s = InAppTapLineServer(token: token)
        do {
            try s.start(port: port) { line in handle(line) }
            server = s
        } catch {
            NSLog("bajutsu: the in-app tap channel could not listen on 127.0.0.1:%d: %@", Int(port), "\(error)")
        }
    }

    /// Runs on the channel's queue; the touch hops to main synchronously so `ok` means delivered.
    static func handle(_ line: String) -> String {
        let parts = line.split(separator: " ").map(String.init)
        switch parts.first {
        case "ping":
            return "ok"
        case "tap":
            guard parts.count == 3, let x = Double(parts[1]), let y = Double(parts[2]) else {
                return "err usage: tap X Y"
            }
            var reply = "err"
            DispatchQueue.main.sync { reply = InAppTouchSynthesis.tap(at: CGPoint(x: x, y: y)) }
            return reply
        default:
            return "err unknown request \(parts.first ?? "")"
        }
    }
}

// MARK: - In-app touch synthesis

/// Builds a UITouch and a digitizer IOHIDEvent the way in-process UI-test libraries do and hands
/// them to `UIApplication.sendEvent`, so hit testing and gesture recognizers run as for a real tap.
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

    private static let iokit = dlopen("/System/Library/Frameworks/IOKit.framework/IOKit", RTLD_NOW)
    private static func sym<T>(_ name: String, _: T.Type) -> T? {
        guard let h = iokit, let p = dlsym(h, name) else { return nil }
        return unsafeBitCast(p, to: T.self)
    }
    private static let createHand = sym("IOHIDEventCreateDigitizerEvent", CreateHand.self)
    private static let createFinger = sym("IOHIDEventCreateDigitizerFingerEvent", CreateFinger.self)
    private static let append = sym("IOHIDEventAppendEvent", Append.self)
    private static let setInt = sym("IOHIDEventSetIntegerValue", SetInt.self)

    private static let kTransducerHand: UInt32 = 3
    private static let kEventRange: UInt32 = 0x1
    private static let kEventTouch: UInt32 = 0x2
    private static let kFieldIsDisplayIntegrated: UInt32 = (11 << 16) | 25

    /// A retained IOHIDEventRef for one finger at *point*, touching or lifted.
    private static func hidEvent(_ point: CGPoint, touching: Bool) -> UnsafeMutableRawPointer? {
        guard let createHand, let createFinger, let append, let setInt else { return nil }
        let t = mach_absolute_time()
        guard let hand = createHand(kCFAllocatorDefault, t, kTransducerHand, 0, 0, kEventTouch, 0, 0, 0, 0, 0, 0,
                                    false, false, 0) else { return nil }
        setInt(hand, kFieldIsDisplayIntegrated, 1)
        guard let finger = createFinger(kCFAllocatorDefault, t, 1, 2, kEventRange | kEventTouch,
                                        Double(point.x), Double(point.y), 0, 0, 0, touching, touching, 0)
        else { return hand }
        append(hand, finger, 0)
        Unmanaged<AnyObject>.fromOpaque(finger).release()
        return hand
    }

    private static func call(_ target: NSObject, _ name: String) -> Bool {
        let sel = NSSelectorFromString(name)
        guard target.responds(to: sel) else { return false }
        _ = target.perform(sel)
        return true
    }

    private static func call(_ target: NSObject, _ name: String, _ arg: AnyObject?) -> Bool {
        let sel = NSSelectorFromString(name)
        guard target.responds(to: sel) else { return false }
        _ = target.perform(sel, with: arg)
        return true
    }

    private static func callInt(_ target: NSObject, _ name: String, _ arg: Int) -> Bool {
        let sel = NSSelectorFromString(name)
        guard target.responds(to: sel) else { return false }
        typealias F = @convention(c) (NSObject, Selector, Int) -> Void
        unsafeBitCast(target.method(for: sel), to: F.self)(target, sel, arg)
        return true
    }

    private static func callBool(_ target: NSObject, _ name: String, _ arg: Bool) -> Bool {
        let sel = NSSelectorFromString(name)
        guard target.responds(to: sel) else { return false }
        typealias F = @convention(c) (NSObject, Selector, Bool) -> Void
        unsafeBitCast(target.method(for: sel), to: F.self)(target, sel, arg)
        return true
    }

    private static func callDouble(_ target: NSObject, _ name: String, _ arg: Double) -> Bool {
        let sel = NSSelectorFromString(name)
        guard target.responds(to: sel) else { return false }
        typealias F = @convention(c) (NSObject, Selector, Double) -> Void
        unsafeBitCast(target.method(for: sel), to: F.self)(target, sel, arg)
        return true
    }

    private static func callPointBool(_ target: NSObject, _ name: String, _ p: CGPoint, _ b: Bool) -> Bool {
        let sel = NSSelectorFromString(name)
        guard target.responds(to: sel) else { return false }
        typealias F = @convention(c) (NSObject, Selector, CGPoint, Bool) -> Void
        unsafeBitCast(target.method(for: sel), to: F.self)(target, sel, p, b)
        return true
    }

    private static func callObjBool(_ target: NSObject, _ name: String, _ o: AnyObject, _ b: Bool) -> Bool {
        let sel = NSSelectorFromString(name)
        guard target.responds(to: sel) else { return false }
        typealias F = @convention(c) (NSObject, Selector, AnyObject, Bool) -> Void
        unsafeBitCast(target.method(for: sel), to: F.self)(target, sel, o, b)
        return true
    }

    private static func callPtr(_ target: NSObject, _ name: String, _ p: UnsafeMutableRawPointer) -> Bool {
        let sel = NSSelectorFromString(name)
        guard target.responds(to: sel) else { return false }
        typealias F = @convention(c) (NSObject, Selector, UnsafeMutableRawPointer) -> Void
        unsafeBitCast(target.method(for: sel), to: F.self)(target, sel, p)
        return true
    }

    private static func keyWindow() -> UIWindow? {
        UIApplication.shared.connectedScenes
            .compactMap { $0 as? UIWindowScene }
            .flatMap(\.windows)
            .first { $0.isKeyWindow }
    }

    static func tap(at point: CGPoint) -> String {
        guard let window = keyWindow() else { return "err no key window" }
        let app = UIApplication.shared as NSObject
        let eventSel = NSSelectorFromString("_touchesEvent")
        guard app.responds(to: eventSel), let event = app.perform(eventSel)?.takeUnretainedValue() as? NSObject else {
            return "err no _touchesEvent"
        }
        let windowPoint = window.convert(point, from: nil)
        let view = window.hitTest(windowPoint, with: nil) ?? window
        let touch = UITouch()
        var missing: [String] = []
        if !call(touch, "setWindow:", window) { missing.append("setWindow:") }
        if !call(touch, "setView:", view) { missing.append("setView:") }
        _ = call(touch, "setGestureView:", view)
        if !callInt(touch, "setTapCount:", 1) { missing.append("setTapCount:") }
        if !callPointBool(touch, "_setLocationInWindow:resetPrevious:", windowPoint, true) {
            missing.append("_setLocationInWindow:resetPrevious:")
        }
        _ = callBool(touch, "_setIsFirstTouchForView:", true)
        _ = callBool(touch, "setIsTap:", true)
        guard missing.isEmpty else { return "err missing \(missing.joined(separator: ","))" }

        for (phase, touching) in [(UITouch.Phase.began, true), (UITouch.Phase.ended, false)] {
            _ = callDouble(touch, "setTimestamp:", ProcessInfo.processInfo.systemUptime)
            _ = callInt(touch, "setPhase:", phase.rawValue)
            guard let hid = hidEvent(windowPoint, touching: touching) else { return "err no IOHIDEvent symbols" }
            _ = callPtr(touch, "_setHidEvent:", hid)
            _ = call(event, "_clearTouches")
            if !callPtr(event, "_setHIDEvent:", hid) { return "err no _setHIDEvent:" }
            if !callObjBool(event, "_addTouch:forDelayedDelivery:", touch, false) { return "err no _addTouch:" }
            UIApplication.shared.sendEvent(event as! UIEvent)
            Unmanaged<AnyObject>.fromOpaque(hid).release()
        }
        _ = call(event, "_clearTouches")
        return "ok"
    }
}

// MARK: - Loopback line server

final class InAppTapLineServer {
    private var listenFD: Int32 = -1
    private let token: String
    private let queue = DispatchQueue(label: "bajutsu.in-app-tap", attributes: .concurrent)

    init(token: String) { self.token = token }

    func start(port: UInt16, handler: @escaping (String) -> String) throws {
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
    private static func serve(_ fd: Int32, token: String, _ handler: (String) -> String) {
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
                    answer = handler(line)
                } else if line == "hello \(token)" {
                    authenticated = true
                    answer = "ok"
                } else {
                    return
                }
                let reply = Array((answer + "\n").utf8)
                var sent = 0
                while sent < reply.count {
                    let w = reply[sent...].withUnsafeBufferPointer { write(fd, $0.baseAddress, $0.count) }
                    guard w > 0 else { return }
                    sent += w
                }
            }
        }
    }
}

#else

public enum BajutsuInAppTap {
    public static func startIfRequested(environment: [String: String] = ProcessInfo.processInfo.environment) {}
}

#endif
