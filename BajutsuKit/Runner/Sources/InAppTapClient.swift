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
        var last = "no answer"
        repeat {
            if let reply = request("ping") {
                if reply == "ok" { return }
                last = "answered \(reply)"
            }
            // The app opens the channel while it launches; a short pause between tries is a bounded
            // condition wait on that, not a guess at how long it takes.
            Thread.sleep(forTimeInterval: 0.05)
        } while Date() < deadline
        throw Unavailable(description:
            "the app did not answer the in-app tap channel on 127.0.0.1:\(port) within \(Int(timeout))s (\(last)); "
            + "inApp needs a Debug build of the app that links BajutsuKit and calls BajutsuInAppTap.startIfRequested()")
    }

    /// Asks the app to tap (*x*, *y*), interface points; true once the app reports the touch sent
    /// through its own event dispatch.
    func tap(x: Double, y: Double) -> Bool {
        let reply = request(String(format: "tap %.2f %.2f", x, y))
        if reply != "ok" { log("the app answered the tap with \(reply ?? "nothing")") }
        return reply == "ok"
    }

    /// Reconnects once on a dropped connection, so a relaunched app is reached again.
    private func request(_ line: String) -> String? {
        for _ in 0..<2 {
            if fd < 0 { fd = connectAndAuthenticate() }
            guard fd >= 0 else { return nil }
            if let reply = Self.exchange(fd, line) { return reply }
            close(fd)
            fd = -1
        }
        return nil
    }

    private func connectAndAuthenticate() -> Int32 {
        let s = socket(AF_INET, SOCK_STREAM, 0)
        guard s >= 0 else { return -1 }
        var one: Int32 = 1
        setsockopt(s, IPPROTO_TCP, TCP_NODELAY, &one, socklen_t(MemoryLayout<Int32>.size))
        // A relaunched app closes the old connection under us; a write to it must fail, not signal.
        setsockopt(s, SOL_SOCKET, SO_NOSIGPIPE, &one, socklen_t(MemoryLayout<Int32>.size))
        // An app whose main thread never comes back would otherwise hold the runner's main thread
        // forever; the actuation window the host allows is 30 s.
        var limit = timeval(tv_sec: 10, tv_usec: 0)
        setsockopt(s, SOL_SOCKET, SO_RCVTIMEO, &limit, socklen_t(MemoryLayout<timeval>.size))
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
        guard connected == 0, Self.exchange(s, "hello \(token)") == "ok" else {
            close(s)
            return -1
        }
        return s
    }

    private static func exchange(_ fd: Int32, _ line: String) -> String? {
        let bytes = Array((line + "\n").utf8)
        var sent = 0
        while sent < bytes.count {
            let written = bytes[sent...].withUnsafeBufferPointer { write(fd, $0.baseAddress, $0.count) }
            guard written > 0 else { return nil }
            sent += written
        }
        var reply = Data()
        var buffer = [UInt8](repeating: 0, count: 256)
        while !reply.contains(0x0A) {
            let count = read(fd, &buffer, buffer.count)
            guard count > 0 else { return nil }
            reply.append(contentsOf: buffer[0..<count])
        }
        return String(decoding: reply.prefix { $0 != 0x0A }, as: UTF8.self)
    }

    private func log(_ message: String) {
        FileHandle.standardError.write(Data("bajutsu runner: inApp: \(message)\n".utf8))
    }
}
