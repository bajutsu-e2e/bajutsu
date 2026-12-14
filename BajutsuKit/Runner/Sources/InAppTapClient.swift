import BajutsuRunner
import Foundation

/// The runner's end of the loopback line channel `BajutsuInAppTap` serves inside a Debug build of
/// the app under test (BE-0409's `inApp` mode): the runner asks the app to deliver a tap itself
/// rather than synthesizing one through the test daemon.
///
/// The port and the token come from the app's own launch environment, which the host fills for this
/// mode on every launch it makes, so the two sides never need configuring apart. One request line,
/// one reply line, over one connection that opens with the token.
final class InAppTapClient {
    struct Unavailable: Error, CustomStringConvertible {
        let description: String
    }

    static let portKey = "BAJUTSU_IN_APP_TAP_PORT"
    static let tokenKey = "BAJUTSU_IN_APP_TAP_TOKEN"
    /// The line protocol's version, which `ping` answers with; `BajutsuInAppTap.protocolVersion`.
    static let protocolVersion = 2

    private let port: UInt16
    private let token: String
    private var fd: Int32 = -1

    /// Reads the port and token from the app's launch environment.
    ///
    /// Throws: `Unavailable` when either is missing, which is a run that did not launch the app
    /// for this mode (an attach, or a host predating it).
    init(launchEnvironment: [String: String]) throws {
        guard let raw = launchEnvironment[Self.portKey], let port = UInt16(raw),
              let token = launchEnvironment[Self.tokenKey], !token.isEmpty
        else {
            throw Unavailable(description:
                "inApp needs the app launched with \(Self.portKey) and \(Self.tokenKey), which bajutsu sets for "
                + "tapSynthesis: inApp; this launch lacked one or both")
        }
        self.port = port
        self.token = token
    }

    deinit {
        if fd >= 0 { close(fd) }
    }

    /// Waits, a bounded number of tries, for the app to answer the channel.
    ///
    /// Throws: `Unavailable` when it never does: an app built without BajutsuKit's channel, built
    /// for Release, or not calling `BajutsuInAppTap.startIfRequested()`.
    func awaitAnswer(within timeout: TimeInterval) throws {
        let deadline = Date().addingTimeInterval(timeout)
        repeat {
            if fd < 0 { fd = connectWaiting(until: deadline) }
            if fd >= 0, let reply = request("ping") {
                if reply == "ok \(Self.protocolVersion)" { return }
                // An app built against another BajutsuKit answers, but in another dialect; waiting
                // longer would not change it.
                throw Unavailable(description:
                    "the app's in-app tap channel answered ping with \"\(reply)\", not \"ok \(Self.protocolVersion)\": "
                    + "rebuild the app against the BajutsuKit this runner was built from")
            }
            // The app opens the channel while it launches; a short pause between tries is a bounded
            // condition wait on that, not a guess at how long it takes.
            Thread.sleep(forTimeInterval: 0.05)
        } while Date() < deadline
        throw Unavailable(description:
            "the app did not answer the in-app tap channel on 127.0.0.1:\(port) within \(Int(timeout))s; "
            + "inApp needs a Debug build of the app that links BajutsuKit and calls BajutsuInAppTap.startIfRequested(), "
            + "and the port free on the device (the app logs a failed listen)")
    }

    /// Asks the app to tap (*x*, *y*), interface points, *taps* times, each touch held *duration*
    /// seconds. `delivered` once the app reports every touch sent through its own event dispatch;
    /// `outOfReach` when the app declined before sending anything, because the point is not on a
    /// view it draws or it is not the active app.
    func tap(x: Double, y: Double, taps: Int, duration: Double) -> TapDelivery {
        let reply = request(
            String(format: "tap %.2f %.2f %d %.3f", x, y, max(taps, 1), max(duration, 0)),
            holding: Double(max(taps, 1)) * (max(duration, 0) + multiTapGap))
        if reply == nil, lastHandedOver, lastPeerClosed {
            // The press was in UIKit's queue and the lift was going there when the app's end of the
            // channel closed, which only its process ending does: the touch crashed it, as a tap on
            // a crashing control does under `public`, whose tap has returned by then. The next step
            // meets the stopped app; XCUITest may still see it running while its crash report is
            // written, so its state is not waited for here.
            log("the app stopped while UIKit handled the tap's lift")
            return .delivered
        }
        if reply == nil, !lastRequestSent, !appRunning() {
            // Nothing was written: the app is gone from the foreground (crashed, terminated), and
            // what a tap does then is XCUITest's to say, as under `public`.
            return .outOfReach("the app is not running in the foreground")
        }
        switch reply {
        case "ok":
            return .delivered
        case let out? where out.hasPrefix("out "):
            return .outOfReach(String(out.dropFirst(4)))
        default:
            let reason = "the app answered the tap with \(reply.map { "\"\($0)\"" } ?? "nothing")"
            log(reason)
            return .failed(reason)
        }
    }

    /// How long the app has to answer, past any hold the request itself asks for. An app whose main
    /// thread never comes back would otherwise hold the runner's main thread for good.
    private static let replyTimeout: TimeInterval = 10

    /// Whether the app the channel lives in is running in the foreground; while it is not, a lost
    /// connection is not waited for. Set by the synthesizer, which holds the app.
    var appRunning: () -> Bool = { true }

    /// Whether the last request reached a connection at all, so a failure before it is told apart
    /// from one after the app may have acted on it.
    private var lastRequestSent = false

    /// Whether the app's end of the connection closed during the last request.
    private var lastPeerClosed = false

    /// Whether the app said `sent` for the last request: every press was in UIKit's queue and the
    /// last lift was going there.
    private var lastHandedOver = false

    /// Sends *line* and returns the app's reply, or nil.
    ///
    /// A connection the app's old process left behind (a relaunch, a crash) is found closed before
    /// anything is written on it, and replaced by a new one, waited for while the app is running:
    /// a relaunched app opens the channel from its entry point. A request is never sent twice: once
    /// written, a connection that closes or a reply that does not come in time is the answer.
    private func request(_ line: String, holding hold: TimeInterval = 0) -> String? {
        lastRequestSent = false
        lastHandedOver = false
        lastPeerClosed = false
        if fd >= 0, Self.peerClosed(fd) {
            close(fd)
            fd = -1
        }
        if fd < 0 { fd = connectWaiting(until: Date().addingTimeInterval(Self.replyTimeout)) }
        guard fd >= 0 else { return nil }
        Self.setReplyTimeout(fd, Self.replyTimeout + hold)
        lastRequestSent = true
        switch Self.exchange(fd, line, handedOver: &lastHandedOver) {
        case .reply(let reply):
            return reply
        case .closed:
            lastPeerClosed = true
            log("the app closed the channel before answering \"\(line)\"")
        case .timedOut:
            log("the app did not answer \"\(line)\" within \(Int(Self.replyTimeout + hold))s")
        }
        close(fd)
        fd = -1
        return nil
    }

    private func connectWaiting(until deadline: Date) -> Int32 {
        while true {
            let s = connectAndAuthenticate()
            if s >= 0 || Date() >= deadline || !appRunning() { return s }
            // The app opens the channel while it launches; the pause bounds a condition wait on it.
            Thread.sleep(forTimeInterval: 0.05)
        }
    }

    /// Whether the peer has closed *fd*, read without blocking or consuming anything.
    private static func peerClosed(_ fd: Int32) -> Bool {
        var probe = pollfd(fd: fd, events: Int16(POLLIN), revents: 0)
        guard poll(&probe, 1, 0) > 0 else { return false }
        if probe.revents & Int16(POLLHUP | POLLERR) != 0 { return true }
        var byte: UInt8 = 0
        return recv(fd, &byte, 1, MSG_PEEK | MSG_DONTWAIT) <= 0
    }

    private static func setReplyTimeout(_ fd: Int32, _ seconds: TimeInterval) {
        var limit = timeval(tv_sec: Int(seconds.rounded(.up)), tv_usec: 0)
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &limit, socklen_t(MemoryLayout<timeval>.size))
    }

    private func connectAndAuthenticate() -> Int32 {
        let s = socket(AF_INET, SOCK_STREAM, 0)
        guard s >= 0 else { return -1 }
        var one: Int32 = 1
        setsockopt(s, IPPROTO_TCP, TCP_NODELAY, &one, socklen_t(MemoryLayout<Int32>.size))
        // A relaunched app closes the old connection under us; a write to it must fail, not signal.
        setsockopt(s, SOL_SOCKET, SO_NOSIGPIPE, &one, socklen_t(MemoryLayout<Int32>.size))
        Self.setReplyTimeout(s, Self.replyTimeout)
        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = port.bigEndian
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")
        let connected = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                connect(s, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        var ignored = false
        guard connected == 0, case .reply("ok") = Self.exchange(s, "hello \(token)", handedOver: &ignored) else {
            close(s)
            return -1
        }
        return s
    }

    private enum Exchange {
        case reply(String)
        /// The peer had closed the connection: the write failed or the read met end of file
        /// before any reply byte.
        case closed
        case timedOut
    }

    /// Writes *line* and reads its final reply, past the interim `sent` a tap answers first, which
    /// sets *handedOver*.
    private static func exchange(_ fd: Int32, _ line: String, handedOver: inout Bool) -> Exchange {
        let bytes = Array((line + "\n").utf8)
        var sent = 0
        while sent < bytes.count {
            let written = bytes[sent...].withUnsafeBufferPointer { write(fd, $0.baseAddress, $0.count) }
            guard written > 0 else { return .closed }
            sent += written
        }
        var pending = Data()
        var buffer = [UInt8](repeating: 0, count: 256)
        while true {
            while let nl = pending.firstIndex(of: 0x0A) {
                let reply = String(decoding: pending[pending.startIndex..<nl], as: UTF8.self)
                pending.removeSubrange(pending.startIndex...nl)
                if reply == "sent" {
                    handedOver = true
                    continue
                }
                return .reply(reply)
            }
            let count = read(fd, &buffer, buffer.count)
            if count > 0 {
                pending.append(contentsOf: buffer[0..<count])
            } else if count == 0 || (errno != EAGAIN && errno != EWOULDBLOCK) {
                return pending.isEmpty ? .closed : .timedOut
            } else {
                return .timedOut
            }
        }
    }

    private func log(_ message: String) {
        FileHandle.standardError.write(Data("bajutsu runner: inApp: \(message)\n".utf8))
    }
}
