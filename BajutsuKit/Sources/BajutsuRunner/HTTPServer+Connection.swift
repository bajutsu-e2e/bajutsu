import Darwin
import Foundation

extension HTTPServer {
    private static let microsecondsPerSecond: Double = 1_000_000

    /// One accepted connection, kept open across requests (BE-0407 Unit 11) rather than closed after
    /// one: the Python driver opens exactly one persistent connection per lease and reuses it for
    /// every call, so serving several requests here saves the TCP handshake — and this file's own
    /// `SO_RCVTIMEO` (`receiveTimeout`, `configureConnection`) already bounds the idle wait between
    /// them, so a driver that genuinely goes away for that long ends the loop exactly as it would
    /// have ended a single-request connection.
    internal func handleConnection(_ descriptor: Int32) {
        while true {
            switch self.readRequest(descriptor) {
            case .connectionEnded:
                // Nothing arrived since the last request (or ever, on a fresh connection) — a clean
                // keep-alive close or an idle timeout, not a malformed request there was never
                // anything to answer.
                return

            case .malformed:
                // The connection ends either way right below, so a truncated 400 changes nothing
                // here — unlike the `.request` case, whose loop must not continue past one.
                _ = self.writeResponse(descriptor, .error(HTTPStatusCode.badRequest, "bad request"), keepAlive: false)
                return

            case .request(let request):
                let response: HTTPResponse = self.handler(request)
                // A reply that could not be fully written leaves this connection's stream
                // desynchronized — the client is still blocked reading the truncated reply's
                // declared `Content-Length` — so it must end here rather than loop into serving
                // another request behind it (BE-0407 Unit 11).
                guard self.writeResponse(descriptor, response, keepAlive: true) else {
                    return
                }
            }
        }
    }

    /// Apply the socket options every accepted connection needs, before any handler touches it.
    ///
    /// Suppressing `SIGPIPE` is the load-bearing part, and `sendAll`'s `MSG_NOSIGNAL` is what
    /// guarantees it; `SO_NOSIGPIPE` here is the backstop. Darwin raises `SIGPIPE` on a write to a
    /// socket whose peer has closed, and the signal's default disposition terminates the process —
    /// so a driver-side timeout that closes the connection while the handler is still blocked on
    /// the main thread would kill the whole XCTest host the moment that handler finally replied,
    /// taking the runner down with it. That race is routine here rather than exotic: the driver's
    /// read and actuation windows are tighter than a contended host's slowest operation, and
    /// `APIHandler` deliberately queues handlers behind one main-thread lock. The option turns such
    /// a write into a plain `EPIPE`, which `sendAll` already treats as "stop writing" — but only
    /// where the option actually landed: `setsockopt` fails with `EINVAL` on a peer that already
    /// reset, which is why `sendAll` passes `MSG_NOSIGNAL` on every write and this option is the
    /// backstop, not the guarantee. The timeouts then bound the two blocking calls a handler makes,
    /// so a peer that vanishes without closing cannot hold a connection slot for ever.
    ///
    /// Internal rather than private so a test can read the options back off a socket it owns, which
    /// is the only way to assert the timeouts landed at all.
    internal func configureConnection(_ descriptor: Int32) {
        var enabled: Int32 = 1
        setsockopt(descriptor, SOL_SOCKET, SO_NOSIGPIPE, &enabled, socklen_t(MemoryLayout<Int32>.size))
        self.setTimeout(descriptor, SO_RCVTIMEO, self.receiveTimeout)
        self.setTimeout(descriptor, SO_SNDTIMEO, self.sendTimeout)
    }

    private func setTimeout(_ descriptor: Int32, _ option: Int32, _ seconds: TimeInterval) {
        let whole: TimeInterval = seconds.rounded(.down)
        var window = timeval(
            tv_sec: Int(whole),
            tv_usec: Int32((seconds - whole) * Self.microsecondsPerSecond)
        )
        setsockopt(descriptor, SOL_SOCKET, option, &window, socklen_t(MemoryLayout<timeval>.size))
    }
}
