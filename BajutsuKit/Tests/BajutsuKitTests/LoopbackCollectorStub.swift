import Darwin
import Foundation

@testable import BajutsuKit

// Only the control channel's tests need a collector to talk to, so the stub is selected by the same
// compilation condition the channel is.
#if BAJUTSU_ENABLE_CONTROL_CHANNEL

    /// A stand-in for the two endpoints `NetworkCollector` serves the control channel (BE-0365), so the
    /// app-side poll round can be tested over a real socket rather than only in its pure pieces.
    ///
    /// It answers the collector's contract and nothing more: `GET /commands` hands over whatever is
    /// queued and empties it, `POST /commands/ack` takes the app's report, and every other path is a
    /// 404 — the same shape unit 1 landed. Each request is recorded whole, so a test can assert the
    /// method, the path, the `Authorization` header, and the body that actually went over the wire.
    ///
    /// With `signingToken` set, it signs every answer to a signed request against that request's nonce
    /// as the collector does (BE-0459); a token other than the app's stands in for an answer rewritten
    /// on the route. `drainStatuses` scripts the status of the next drains, ahead of the normal 200.
    internal final class LoopbackCollectorStub {
        internal enum Failure: Error {
            case bind
            case socket
        }

        internal struct Request {
            internal let method: String
            internal let path: String
            internal let authorization: String
            internal let body: Data
        }

        private static let backlog: Int32 = 8
        private static let receiveBufferSize: Int = 4_096
        private static let statusCodeDigits: Int = 3
        private static let conflictStatus: Int = 409
        /// The two answers the collector leaves unsigned: neither has a verified request to bind to.
        private static let unsignedStatuses: Set<Int> = [LoopbackHTTPStatus.unauthorized.rawValue, conflictStatus]

        private let lock: NSLock = .init()
        private var listenDescriptor: Int32 = -1
        private var recorded: [Request] = []
        private var pending: String = "[]"
        private let queue: DispatchQueue = .init(label: "bajutsu.tests.collector-stub")

        /// Called on the server's own thread once an acknowledgement has been answered, so a test can
        /// wait on the round trip finishing instead of on a duration.
        internal var onAcknowledge: (() -> Void)?
        /// The token answers are signed with; nil sends them unsigned.
        ///
        /// Set before `start()`.
        internal var signingToken: String?
        /// Signs every answer against this nonce instead of the request's: a captured answer replayed to a
        /// later poll.
        ///
        /// Set before `start()`.
        internal var staleNonce: String?
        /// Statuses the next drains answer with, in order, before the stub serves the queue.
        ///
        /// Set before `start()`.
        internal var drainStatuses: [Int] = []

        internal var requests: [Request] { self.lock.withLock { self.recorded } }

        /// The nonce a signed `Authorization` value carries, or nil for any other value.
        internal static func nonce(in authorization: String) -> String? {
            guard authorization.hasPrefix("\(CollectorSigning.scheme) ") else {
                return nil
            }
            let params: Substring = authorization.dropFirst(CollectorSigning.scheme.count + 1)
            for part in params.split(separator: ",") {
                let pair: [Substring] = part.trimmingCharacters(in: .whitespaces).split(separator: "=", maxSplits: 1)
                if pair.count > 1, pair[0] == "nonce" {
                    return String(pair[1])
                }
            }
            return nil
        }

        /// Queue the JSON body the next `GET /commands` will hand over.
        internal func enqueue(_ commandsJSON: String) {
            self.lock.withLock { self.pending = commandsJSON }
        }

        /// Bind an ephemeral loopback port and start serving.
        ///
        /// Returns the port that was bound.
        internal func start() throws -> UInt16 {
            let descriptor: Int32 = socket(AF_INET, SOCK_STREAM, 0)
            guard descriptor >= 0 else {
                throw Failure.socket
            }
            var reuse: Int32 = 1
            setsockopt(descriptor, SOL_SOCKET, SO_REUSEADDR, &reuse, socklen_t(MemoryLayout<Int32>.size))

            var addr: sockaddr_in = .init()
            addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
            addr.sin_family = sa_family_t(AF_INET)
            addr.sin_port = 0  // let the OS choose, so parallel test runs cannot collide
            addr.sin_addr.s_addr = inet_addr("127.0.0.1")
            let bound: Int32 = withUnsafePointer(to: &addr) { ptr in
                ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { address in
                    bind(descriptor, address, socklen_t(MemoryLayout<sockaddr_in>.size))
                }
            }
            guard bound == 0, listen(descriptor, Self.backlog) == 0 else {
                close(descriptor)
                throw Failure.bind
            }

            var actual: sockaddr_in = .init()
            var length: socklen_t = .init(MemoryLayout<sockaddr_in>.size)
            let named: Int32 = withUnsafeMutablePointer(to: &actual) { ptr in
                ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { address in
                    getsockname(descriptor, address, &length)
                }
            }
            guard named == 0 else {
                close(descriptor)
                throw Failure.bind
            }

            self.lock.withLock { self.listenDescriptor = descriptor }
            self.queue.async { [weak self] in self?.acceptLoop() }
            return UInt16(bigEndian: actual.sin_port)
        }

        internal func stop() {
            let descriptor: Int32 = self.lock.withLock { () -> Int32 in
                let previous: Int32 = self.listenDescriptor
                self.listenDescriptor = -1
                return previous
            }
            if descriptor >= 0 {
                close(descriptor)
            }
        }

        // --- serving ---

        private func acceptLoop() {
            while true {
                let descriptor: Int32 = self.lock.withLock { self.listenDescriptor }
                guard descriptor >= 0 else {
                    return
                }
                let client: Int32 = accept(descriptor, nil, nil)
                if client < 0 {
                    if errno == EINTR {
                        continue
                    }
                    return  // `stop()` closed the listener out from under us
                }
                var noSigPipe: Int32 = 1
                setsockopt(
                    client,
                    SOL_SOCKET,
                    SO_NOSIGPIPE,
                    &noSigPipe,
                    socklen_t(MemoryLayout<Int32>.size)
                )
                self.handle(client)
                close(client)
            }
        }

        private func handle(_ descriptor: Int32) {
            guard let request = self.read(descriptor) else {
                return
            }
            self.lock.withLock { self.recorded.append(request) }
            switch (request.method, request.path) {
            case ("GET", "/commands"):
                if let scripted = self.lock.withLock({
                    self.drainStatuses.isEmpty ? nil : self.drainStatuses.removeFirst()
                }) {
                    self.write(descriptor, status: "\(scripted) Scripted", body: Data(), for: request)
                    return
                }
                let body: String = self.lock.withLock { () -> String in
                    let queued: String = self.pending
                    self.pending = "[]"  // the collector's drain empties the queue in the same step
                    return queued
                }
                self.write(descriptor, status: "200 OK", body: Data(body.utf8), for: request)

            case ("POST", "/commands/ack"):
                self.write(descriptor, status: "204 No Content", body: Data(), for: request)
                self.onAcknowledge?()

            default:
                self.write(descriptor, status: "404 Not Found", body: Data(), for: request)
            }
        }

        private func read(_ descriptor: Int32) -> Request? {
            var raw: Data = .init()
            var buffer: [UInt8] = .init(repeating: 0, count: Self.receiveBufferSize)
            var headerEnd: Range<Data.Index>?
            while headerEnd == nil {
                let count: Int = recv(descriptor, &buffer, buffer.count, 0)
                guard count > 0 else {
                    return nil
                }
                raw.append(contentsOf: buffer[0..<count])
                headerEnd = raw.range(of: Data("\r\n\r\n".utf8))
            }
            guard let separator = headerEnd,
                let head = String(data: raw[..<separator.lowerBound], encoding: .utf8)
            else {
                return nil
            }

            let lines: [String] = head.components(separatedBy: "\r\n")
            let requestLine: [String] = lines.first?.components(separatedBy: " ") ?? []
            guard requestLine.count > 1 else {
                return nil
            }

            var headers: [String: String] = [:]
            for line in lines.dropFirst() {
                guard let colon = line.firstIndex(of: ":") else {
                    continue
                }
                let name: String = line[..<colon].lowercased()
                headers[name] = line[line.index(after: colon)...].trimmingCharacters(in: .whitespaces)
            }

            var body: Data = raw[separator.upperBound...]
            let expected: Int = Int(headers["content-length"] ?? "") ?? 0
            while body.count < expected {
                let count: Int = recv(descriptor, &buffer, buffer.count, 0)
                guard count > 0 else {
                    break
                }
                body.append(contentsOf: buffer[0..<count])
            }
            return Request(
                method: requestLine[0],
                path: requestLine[1],
                authorization: headers["authorization"] ?? "",
                body: Data(body)
            )
        }

        private func write(_ descriptor: Int32, status: String, body: Data, for request: Request) {
            var signature: String = ""
            let code: Int = Int(status.prefix(Self.statusCodeDigits)) ?? 0
            if let signingToken, !Self.unsignedStatuses.contains(code),
                let nonce = self.staleNonce ?? Self.nonce(in: request.authorization)
            {
                let value: String = CollectorSigning.answerSignature(
                    token: signingToken,
                    nonce: nonce,
                    status: code,
                    body: body
                )
                signature = "\(CollectorSigning.answerHeader): \(value)\r\n"
            }
            // `Connection: close` and an explicit length keep the client from waiting on a reuse this
            // one-connection-at-a-time stub never offers.
            let head: String = """
                HTTP/1.1 \(status)\r
                Content-Type: application/json\r
                Content-Length: \(body.count)\r
                Connection: close\r
                \(signature)\r

                """
            var out: Data = .init(head.utf8)
            out.append(body)
            out.withUnsafeBytes { bytes in
                _ = Darwin.send(descriptor, bytes.baseAddress, bytes.count, 0)
            }
        }

        deinit {
            // Each test calls `stop()` to close the listener.
        }
    }

#endif
