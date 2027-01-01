import Darwin
import Foundation

internal typealias RequestHandler = (HTTPRequest) -> HTTPResponse

internal final class HTTPServer {
    internal enum ServerError: Error {
        case bindFailed(Int32)
        case listenFailed(Int32)
        case socketCreationFailed
    }

    /// The result of `readRequest`.
    ///
    /// It distinguishes a genuinely empty read (the peer closed this
    /// keep-alive connection between requests, or went idle) from a read that saw some bytes but
    /// never formed a valid request — only the latter is a 400 (BE-0407 Unit 11): the former closed
    /// the connection the ordinary way and has nothing to be told it did wrong.
    internal enum ReadOutcome {
        case connectionEnded
        case malformed
        case request(HTTPRequest)
    }

    // Bounds two different reads (BE-0407 Unit 11 repurposed this timeout for the second): a
    // request's own bytes, which follow its connect over loopback within microseconds, so a read
    // that stalls this long on the *first* byte of a connection is a peer that died or never sent
    // one; and, on a connection already serving requests, the idle gap between one reply and the
    // next request the same kept-alive driver sends — routine now that a connection outlives a
    // single request, so this window is also this server's own keep-alive idle bound, not only a
    // dead-peer detector. Unbounded, either kind of stall holds one of the eight connection slots
    // below for the life of the process, and enough of them starve `/health`, which the driver then
    // reads as a dead runner (BE-0287's whole point is that `/health` stays answerable). The driver
    // reconnects at half this window (`_KEEPALIVE_IDLE_RECONNECT_SECONDS`, 5s, in
    // `bajutsu/common/drivers/xcuitest/_functions.py`), so it retires an idle connection well before this side
    // closes it out from under a request; that constant is derived from this one and has to be
    // revisited whenever this value changes.
    internal static let defaultReceiveTimeout: TimeInterval = 10

    // A reply is written to a peer that is waiting for it, so only a peer that stopped reading — yet
    // left the connection open — stalls a send. The driver's own windows are 15s for a read and 30s
    // for an actuation (`_SOCKET_TIMEOUT_SECONDS` / `_ACTUATION_TIMEOUT_SECONDS` in
    // `bajutsu/common/drivers/xcuitest/_functions.py`), so this matches the wider of the two rather than exceeding it.
    // That is enough because the only reply large enough to approach the bound is a screenshot's
    // PNG, which travels the 15s read path; an actuation's reply is a few bytes of JSON.
    internal static let defaultSendTimeout: TimeInterval = 30

    /// The kernel's queue of completed handshakes not yet accepted.
    internal static let listenBacklog: Int32 = 16
    /// The pause before retrying `accept()` after descriptor or memory exhaustion.
    internal static let exhaustionBackoff: TimeInterval = 0.05
    // Driver calls are sequential and health polls are sporadic, so the realistic
    // peak is well under 8 simultaneous handlers; cap at 8 to bound concurrent
    // handler execution if polls pile up during a long gesture.
    private static let maxHandlers: Int = 8

    internal let handler: RequestHandler

    internal let receiveTimeout: TimeInterval

    internal let sendTimeout: TimeInterval

    private var listenDescriptor: Int32 = -1

    private let lock = NSLock()

    // .userInitiated is declared, not inherited (BE-0362). Every request exists because the
    // driver is blocked on the reply — the /health polls that decide whether the runner is
    // alive among them — which is what the class denotes. Propagation from the XCUITest test
    // method's main thread already lands both queues here today, so declaring it changes no
    // priority; it stops the priority of the liveness-deciding path from moving silently when
    // someone later moves where start() is submitted from.
    private let queue = DispatchQueue(label: "bajutsu.runner.http", qos: .userInitiated)

    // Each accepted connection is handled here so the accept loop can return to
    // accept() at once. A long main-thread-bound gesture (BE-0287) must not wedge
    // the whole server: /health touches no shared state, so it has to stay
    // answerable while the gesture holds the main thread — that is what lets the
    // driver tell "runner busy" from "runner dead".
    private let connections = DispatchQueue(
        label: "bajutsu.runner.http.conn",
        qos: .userInitiated,
        attributes: .concurrent
    )

    // The declared classes, readable by the tests without handing out the queues themselves: the
    // accept loop owns `queue` for the server's lifetime, and `connections` may be entered only
    // through the accept loop, or the handler cap above stops bounding anything. A declaration
    // nothing reads back is the same silent drift the declaration itself guards against.
    internal var declaredQoS: (accept: DispatchQoS, connections: DispatchQoS) { (self.queue.qos, self.connections.qos) }

    private let connectionSemaphore = DispatchSemaphore(value: HTTPServer.maxHandlers)

    internal private(set) var port: UInt16 = 0

    internal let maxHeaderSize: Int = 8_192
    internal let maxBodySize: Int = 65_536

    internal init(
        receiveTimeout: TimeInterval,
        sendTimeout: TimeInterval,
        handler: @escaping RequestHandler
    ) {
        self.receiveTimeout = receiveTimeout
        self.sendTimeout = sendTimeout
        self.handler = handler
    }

    /// A server with the default receive and send timeouts.
    internal convenience init(handler: @escaping RequestHandler) {
        self.init(
            receiveTimeout: Self.defaultReceiveTimeout,
            sendTimeout: Self.defaultSendTimeout,
            handler: handler
        )
    }

    /// How long to wait before retrying `accept()` after it failed with *code*, or `nil` when the
    /// failure is terminal and the loop must end.
    ///
    /// Ending the loop on *every* failure — the original behaviour — wedges the server rather than
    /// stopping it. The listening socket stays open, so the kernel keeps completing handshakes into
    /// the backlog: every connection the driver opens still succeeds, and none is ever accepted or
    /// answered. `/health` included, which leaves a live runner indistinguishable from a dead one and
    /// costs the driver a full timeout ladder per call. Only a failure of the listening socket itself
    /// justifies that, so a per-connection failure retries instead.
    ///
    /// Internal rather than private so a test can enumerate the classification directly: these are
    /// failures no test can reliably provoke against a real listening socket.
    internal static func acceptRetryDelay(_ code: Int32) -> TimeInterval? {
        switch code {
        // None of these say anything about the listening socket: a signal interrupted the call, or
        // the peer went away between completing its handshake and our accepting it. The latter is the
        // one to expect here — a driver-side health poll that hits its own timeout and disconnects
        // while still queued in the backlog produces exactly it.
        case EINTR, ECONNABORTED, EAGAIN, EPROTO:
            return 0

        // Descriptor or memory exhaustion: transient, but retrying at once would spin against a
        // condition that only time relieves, so pause briefly first.
        case EMFILE, ENFILE, ENOMEM, ENOBUFS:
            return exhaustionBackoff

        // `EBADF` once `stop()` has closed the listening socket, plus anything unrecognised: the
        // socket will not serve again, so end the loop as before.
        default:
            return nil
        }
    }

    /// Start on an ephemeral port.
    @discardableResult
    internal func start() throws -> UInt16 {
        try self.start(port: 0)
    }

    @discardableResult
    internal func start(port requestedPort: UInt16) throws -> UInt16 {
        let descriptor: Int32 = socket(AF_INET, SOCK_STREAM, 0)
        guard descriptor >= 0 else {
            throw ServerError.socketCreationFailed
        }

        var reuse: Int32 = 1
        setsockopt(descriptor, SOL_SOCKET, SO_REUSEADDR, &reuse, socklen_t(MemoryLayout<Int32>.size))

        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = requestedPort.bigEndian
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")

        let bindResult: Int32 = withUnsafePointer(to: &addr) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sockPtr in
                bind(descriptor, sockPtr, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        guard bindResult == 0 else {
            close(descriptor)
            throw ServerError.bindFailed(errno)
        }

        // Backlog of 1 was too small: a burst of driver + health-poll connections
        // arriving while the accept loop was busy could exhaust it and refuse a
        // poll outright (BE-0287). Give the kernel room to queue them.
        guard listen(descriptor, Self.listenBacklog) == 0 else {
            close(descriptor)
            throw ServerError.listenFailed(errno)
        }

        var boundAddr = sockaddr_in()
        var addrLen = socklen_t(MemoryLayout<sockaddr_in>.size)
        _ = withUnsafeMutablePointer(to: &boundAddr) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sockPtr in
                getsockname(descriptor, sockPtr, &addrLen)
            }
        }
        self.port = UInt16(bigEndian: boundAddr.sin_port)
        self.listenDescriptor = descriptor

        self.queue.async { [weak self] in self?.acceptLoop() }
        return self.port
    }

    internal func stop() {
        let descriptor: Int32 = self.lock.withLock { () -> Int32 in
            let current: Int32 = self.listenDescriptor
            self.listenDescriptor = -1
            return current
        }
        guard descriptor >= 0 else {
            return
        }
        close(descriptor)
    }

    private func acceptLoop() {
        while true {
            let listener: Int32 = self.lock.withLock { self.listenDescriptor }
            guard listener >= 0 else {
                break
            }
            var clientAddr = sockaddr_in()
            var addrLen = socklen_t(MemoryLayout<sockaddr_in>.size)
            var failure: Int32 = 0
            let clientFD: Int32 = withUnsafeMutablePointer(to: &clientAddr) { ptr in
                ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sockPtr -> Int32 in
                    let result: Int32 = accept(listener, sockPtr, &addrLen)
                    failure = errno  // read before anything else can overwrite it
                    return result
                }
            }
            guard clientFD >= 0 else {
                guard let backoff = Self.acceptRetryDelay(failure) else {
                    break
                }
                if backoff > 0 {
                    Thread.sleep(forTimeInterval: backoff)
                }
                continue
            }
            self.configureConnection(clientFD)
            self.connections.async { [weak self] in
                guard let self else {
                    close(clientFD)
                    return
                }
                self.connectionSemaphore.wait()
                defer { self.connectionSemaphore.signal() }
                self.handleConnection(clientFD)
                close(clientFD)
            }
        }
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
