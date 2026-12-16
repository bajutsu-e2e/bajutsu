import Darwin
import Foundation

// MARK: - Minimal HTTP server

// Internal rather than private only so a test can call `sendAll` on a socket it owns.
internal final class ZOrderServer {
    internal enum Failure: Error {
        case bindFailed
        case listenFailed
        case socketFailed
    }

    private struct Request {
        let method: String
        let path: String
        let token: String
    }

    private static let backlog: Int32 = 4
    private static let maximumHeaderBytes: Int = 8_192
    private static let timeoutSeconds: Int = 2
    private static let requestLineSplits: Int = 2

    private var listenDescriptor: Int32 = -1
    private let lock: NSLock = .init()
    private let queue: DispatchQueue = .init(label: "bajutsu.zorder.responder")
    private let token: String

    internal init(token: String) {
        self.token = token
    }

    internal static func sendAll(_ descriptor: Int32, _ data: Data) {
        data.withUnsafeBytes { buffer in
            guard var base = buffer.baseAddress else {
                return
            }
            var remaining: Int = data.count
            while remaining > 0 {
                // MSG_NOSIGNAL, not only the connection's SO_NOSIGPIPE: setting that option fails
                // (EINVAL) on a peer that reset before `acceptLoop` reached it, which is exactly
                // the peer whose write would raise SIGPIPE.
                let sent: Int = send(descriptor, base, remaining, MSG_NOSIGNAL)
                if sent <= 0 {
                    break
                }
                base += sent
                remaining -= sent
            }
        }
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
                // EINTR is routine on a device under test (signals, the debugger attaching) and
                // means nothing about the socket itself — retrying is what every other accept
                // loop does. Anything else here means the listening socket is gone (`stop()`'s
                // own `close` produces EBADF), so stop rather than spin on a dead descriptor.
                if errno == EINTR {
                    continue
                }
                break
            }
            // A stalled client must not wedge this single-threaded loop the way an unbounded
            // `recv` in `readRequest` would (BajutsuAndroidUIAutomatorServer's resident server
            // sets the equivalent `soTimeout` for the same reason): loopback is not isolated
            // between apps, so a connection here is not necessarily bajutsu's own driver.
            var timeout: timeval = .init(tv_sec: Self.timeoutSeconds, tv_usec: 0)
            setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, &timeout, socklen_t(MemoryLayout<timeval>.size))
            // Defense in depth beside `sendAll`'s `MSG_NOSIGNAL`: writing a reply to a peer that
            // has already hung up raises SIGPIPE, whose default action terminates the whole app
            // under test — not this responder — over a diagnostic write. This option cannot be the
            // only guard, since it fails (EINVAL) on a peer that reset before this line, which is
            // why the send carries the flag itself; where it does land it also covers a future
            // write that forgets it. A client racing this responder's own 2s main-thread deadline
            // (`handleZOrder`) with its own timeout is the realistic way that happens.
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
        guard CollectorSigning.matches(self.token, request.token) else {
            self.writeJSON(descriptor, status: .unauthorized, object: ["status": "error", "message": "unauthorized"])
            return
        }
        guard request.method == "GET", request.path == "/zorder" else {
            self.writeJSON(descriptor, status: .notFound, object: ["status": "error", "message": "not found"])
            return
        }
        self.handleZOrder(descriptor)
    }

    private func handleZOrder(_ descriptor: Int32) {
        #if canImport(UIKit)
            let semaphore: DispatchSemaphore = .init(value: 0)
            var elements: [[String: Any]] = []
            DispatchQueue.main.async {
                elements = MainActor.assumeIsolated { BajutsuZOrder.positions() }
                semaphore.signal()
            }
            // A wedged main thread must not wedge the responder: the driver is waiting on this reply
            // inline with its own element query, and an absent position is a supported answer.
            guard semaphore.wait(timeout: .now() + .seconds(Self.timeoutSeconds)) == .success else {
                self.writeJSON(
                    descriptor,
                    status: .serviceUnavailable,
                    object: ["status": "error", "message": "main thread busy"]
                )
                return
            }
            self.writeJSON(descriptor, status: .success, object: ["status": "ok", "elements": elements])
        #else
            self.writeJSON(descriptor, status: .success, object: ["status": "ok", "elements": []])
        #endif
    }

    // MARK: - HTTP helpers

    private func readRequest(_ descriptor: Int32) -> Request? {
        var buf: Data = .init()
        var byte: [UInt8] = .init(repeating: 0, count: 1)
        let terminator: Data = .init("\r\n\r\n".utf8)
        while buf.count < Self.maximumHeaderBytes {
            let received: Int = recv(descriptor, &byte, 1, 0)
            if received <= 0 {
                return nil
            }
            buf.append(byte[0])
            if buf.count >= terminator.count, buf.suffix(terminator.count) == terminator {
                break
            }
        }
        guard let header = String(data: buf, encoding: .utf8) else {
            return nil
        }
        let lines: [String] = header.components(separatedBy: "\r\n")
        guard let first = lines.first else {
            return nil
        }
        let parts: [String.SubSequence] = first.split(separator: " ", maxSplits: Self.requestLineSplits)
        guard parts.count > 1 else {
            return nil
        }

        var bearer: String = ""
        for line in lines.dropFirst() where line.lowercased().hasPrefix("authorization:") {
            let value: String = line.dropFirst("authorization:".count).trimmingCharacters(in: .whitespaces)
            guard value.lowercased().hasPrefix("bearer ") else {
                continue
            }
            bearer = String(value.dropFirst("bearer ".count))
        }
        return Request(method: String(parts[0]), path: String(parts[1]), token: bearer)
    }

    private func writeJSON(_ descriptor: Int32, status: LoopbackHTTPStatus, object: [String: Any]) {
        let data: Data = (try? JSONSerialization.data(withJSONObject: object)) ?? Data()
        var header: String = "HTTP/1.1 \(status.rawValue) \(status.reason)\r\n"
        header += "Content-Type: application/json\r\n"
        header += "Content-Length: \(data.count)\r\n"
        header += "Connection: close\r\n\r\n"
        Self.sendAll(descriptor, Data(header.utf8))
        Self.sendAll(descriptor, data)
    }

    deinit {
        // `stop()` closes the socket; the accept loop keeps this instance alive until then.
    }
}
