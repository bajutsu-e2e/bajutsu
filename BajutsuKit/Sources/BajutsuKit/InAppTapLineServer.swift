#if DEBUG && canImport(UIKit)
    import Darwin
    import Foundation

    /// The loopback line server behind the in-app tap channel.
    internal final class InAppTapLineServer {
        private static let backlog: Int32 = 4
        private static let readBufferSize: Int = 512
        private static let newline: UInt8 = 0x0A

        private var listenDescriptor: Int32 = -1
        private let token: String
        private let queue: DispatchQueue = .init(label: "bajutsu.in-app-tap", attributes: .concurrent)

        internal init(token: String) {
            self.token = token
        }

        /// Serves one persistent connection: newline-terminated requests, one reply line each, after a
        /// first line carrying the token.
        ///
        /// A wrong token closes the connection unanswered.
        private static func serve(
            _ descriptor: Int32,
            token: String,
            _ handler: (String, (String) -> Void) -> String
        ) {
            defer { close(descriptor) }
            var authenticated: Bool = false
            var pending: Data = .init()
            var buffer: [UInt8] = .init(repeating: 0, count: readBufferSize)
            while true {
                let received: Int = read(descriptor, &buffer, buffer.count)
                guard received > 0 else {
                    return
                }
                pending.append(contentsOf: buffer[0..<received])
                while let end = pending.firstIndex(of: newline) {
                    // A malformed byte must still reach the parser as a line, so the client gets an answer.
                    // swiftlint:disable:next optional_data_string_conversion
                    let line: String = .init(decoding: pending[pending.startIndex..<end], as: UTF8.self)
                    pending.removeSubrange(pending.startIndex...end)
                    let answer: String
                    if authenticated {
                        answer = handler(line) { interim in _ = writeLine(descriptor, interim) }
                    } else if line == "hello \(token)" {
                        authenticated = true
                        answer = "ok"
                    } else {
                        return
                    }
                    guard writeLine(descriptor, answer) else {
                        return
                    }
                }
            }
        }

        private static func writeLine(_ descriptor: Int32, _ line: String) -> Bool {
            let bytes: [UInt8] = .init((line + "\n").utf8)
            var sent: Int = 0
            while sent < bytes.count {
                let written: Int = bytes[sent...].withUnsafeBufferPointer { chunk in
                    write(descriptor, chunk.baseAddress, chunk.count)
                }
                guard written > 0 else {
                    return false
                }
                sent += written
            }
            return true
        }

        /// `handler` answers one request line; the closure it is given writes an interim line first.
        internal func start(port: UInt16, handler: @escaping (String, (String) -> Void) -> String) throws {
            let descriptor: Int32 = socket(AF_INET, SOCK_STREAM, 0)
            guard descriptor >= 0 else {
                throw NSError(domain: "bajutsu.in-app-tap", code: Int(errno))
            }
            var reuse: Int32 = 1
            setsockopt(descriptor, SOL_SOCKET, SO_REUSEADDR, &reuse, socklen_t(MemoryLayout<Int32>.size))
            var addr: sockaddr_in = .init()
            addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
            addr.sin_family = sa_family_t(AF_INET)
            addr.sin_port = port.bigEndian
            addr.sin_addr.s_addr = inet_addr("127.0.0.1")
            let bound: Int32 = withUnsafePointer(to: &addr) { pointer in
                pointer.withMemoryRebound(to: sockaddr.self, capacity: 1) { address in
                    bind(descriptor, address, socklen_t(MemoryLayout<sockaddr_in>.size))
                }
            }
            guard bound == 0, listen(descriptor, Self.backlog) == 0 else {
                close(descriptor)
                throw NSError(domain: "bajutsu.in-app-tap", code: Int(errno))
            }
            self.listenDescriptor = descriptor
            self.queue.async { [weak self] in
                while let self, self.listenDescriptor >= 0 {
                    let client: Int32 = accept(descriptor, nil, nil)
                    guard client >= 0 else {
                        break
                    }
                    var one: Int32 = 1
                    setsockopt(client, IPPROTO_TCP, TCP_NODELAY, &one, socklen_t(MemoryLayout<Int32>.size))
                    let expected: String = self.token
                    self.queue.async { Self.serve(client, token: expected, handler) }
                }
            }
        }

        deinit {
            // The channel lives as long as the app does, so there is nothing to release.
        }
    }
#endif
