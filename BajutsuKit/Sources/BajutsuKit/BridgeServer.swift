import Darwin
import Foundation

// MARK: - Minimal HTTP server (self-contained, no dependency on BajutsuRunner)

// Internal rather than private only so a test can call `sendAll` on a socket it owns.
internal final class BridgeServer {
    internal enum Failure: Error {
        case bindFailed
        case listenFailed
        case socketFailed
    }

    private static let backlog: Int32 = 4
    private static let timeoutSeconds: Int = 2

    private var listenDescriptor: Int32 = -1
    private let lock: NSLock = .init()
    private let queue: DispatchQueue = .init(label: "bajutsu.webview.bridge")
    private let token: String?

    internal init(token: String?) {
        self.token = token
    }

    @discardableResult
    internal func start(port: UInt16) throws -> UInt16 {
        let descriptor: Int32 = socket(AF_INET, SOCK_STREAM, 0)
        guard descriptor >= 0 else {
            throw Failure.socketFailed
        }

        var reuse: Int32 = 1
        setsockopt(descriptor, SOL_SOCKET, SO_REUSEADDR, &reuse, socklen_t(MemoryLayout<Int32>.size))

        var addr: sockaddr_in = .init()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = port.bigEndian
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")

        let result: Int32 = withUnsafePointer(to: &addr) { pointer in
            pointer.withMemoryRebound(to: sockaddr.self, capacity: 1) { address in
                bind(descriptor, address, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        guard result == 0 else {
            close(descriptor)
            throw Failure.bindFailed
        }
        guard listen(descriptor, Self.backlog) == 0 else {
            close(descriptor)
            throw Failure.listenFailed
        }

        self.listenDescriptor = descriptor
        self.queue.async { [weak self] in self?.acceptLoop() }
        return port
    }

    internal func stop() {
        let descriptor: Int32 = self.lock.withLock { () -> Int32 in
            let old: Int32 = self.listenDescriptor
            self.listenDescriptor = -1
            return old
        }
        guard descriptor >= 0 else {
            return
        }
        close(descriptor)
    }

    private func acceptLoop() {
        while true {
            let descriptor: Int32 = self.lock.withLock { self.listenDescriptor }
            guard descriptor >= 0 else {
                break
            }
            var clientAddr: sockaddr_in = .init()
            var addrLen: socklen_t = .init(MemoryLayout<sockaddr_in>.size)
            let client: Int32 = withUnsafeMutablePointer(to: &clientAddr) { pointer in
                pointer.withMemoryRebound(to: sockaddr.self, capacity: 1) { address in
                    accept(descriptor, address, &addrLen)
                }
            }
            if client < 0 {
                // Neither says anything about the listening socket: a signal interrupted the call,
                // or the peer went away between its handshake and this accept. Anything else means
                // the socket is gone (`stop()`'s own `close` produces EBADF), so stop rather than
                // spin on a dead descriptor.
                if errno == EINTR || errno == ECONNABORTED {
                    continue
                }
                break
            }
            // As in `ZOrderServer`: a client that connects and sends nothing must not wedge this
            // single-threaded loop on an unbounded `recv`. A request arrives whole within
            // microseconds over loopback, so the bound never cuts a real one short.
            var timeout: timeval = .init(tv_sec: Self.timeoutSeconds, tv_usec: 0)
            setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, &timeout, socklen_t(MemoryLayout<timeval>.size))
            // The backstop beside `sendAll`'s `MSG_NOSIGNAL` (`ZOrderServer` says why both): a
            // reply to a peer that already hung up must not raise SIGPIPE and end the app.
            var noSigPipe: Int32 = 1
            setsockopt(client, SOL_SOCKET, SO_NOSIGPIPE, &noSigPipe, socklen_t(MemoryLayout<Int32>.size))
            self.handleConnection(client)
            close(client)
        }
    }

    private func handleConnection(_ descriptor: Int32) {
        guard let request = self.readRequest(descriptor) else {
            self.writeJSON(descriptor, status: .badRequest, object: ["status": "error", "message": "bad request"])
            return
        }
        guard let token = self.token else {
            self.writeJSON(
                descriptor,
                status: .unauthorized,
                object: [
                    "status": "error",
                    "message": "unauthorized: the app was launched without BAJUTSU_WEBVIEW_TOKEN;"
                        + " update Bajutsu to a version that sends it",
                ]
            )
            return
        }
        guard CollectorSigning.matches(token, request.token) else {
            self.writeJSON(descriptor, status: .unauthorized, object: ["status": "error", "message": "unauthorized"])
            return
        }
        self.route(descriptor, request: request)
    }

    // MARK: - Routing

    private func route(_ descriptor: Int32, request: BridgeRequest) {
        let method: String = request.method
        let path: String = request.path
        let body: Data? = request.body
        if method == "GET", path.hasPrefix("/webview/dom") {
            self.handleDOM(descriptor, path: path)
        } else if method == "POST", path == "/webview/tap" {
            self.handleTap(descriptor, body: body)
        } else if method == "POST", path == "/webview/type" {
            self.handleType(descriptor, body: body)
        } else if method == "POST", path == "/webview/scroll" {
            self.handleScroll(descriptor, body: body)
        } else if method == "GET", path == "/health" {
            self.writeJSON(descriptor, status: .success, object: ["status": "ready"])
        } else {
            self.writeJSON(descriptor, status: .notFound, object: ["status": "error", "message": "not found"])
        }
    }

    deinit {
        // `stop()` closes the socket; the accept loop keeps this instance alive until then.
    }
}
