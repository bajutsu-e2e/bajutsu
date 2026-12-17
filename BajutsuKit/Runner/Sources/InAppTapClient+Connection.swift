import Foundation

extension InAppTapClient {
    internal enum Exchange {
        case reply(String)
        /// The peer had closed the connection: the write failed or the read met end of file
        /// before any reply byte.
        case closed
        case timedOut
    }

    private static let readBufferSize: Int = 256
    private static let newline: UInt8 = 0x0A

    /// Whether the peer has closed *descriptor*, read without blocking or consuming anything.
    internal static func peerClosed(_ descriptor: Int32) -> Bool {
        var probe: pollfd = .init(fd: descriptor, events: Int16(POLLIN), revents: 0)
        guard poll(&probe, 1, 0) > 0 else {
            return false
        }
        if probe.revents & Int16(POLLHUP | POLLERR) != 0 {
            return true
        }
        var byte: UInt8 = 0
        return recv(descriptor, &byte, 1, MSG_PEEK | MSG_DONTWAIT) <= 0
    }

    internal static func setReplyTimeout(_ descriptor: Int32, _ seconds: TimeInterval) {
        var limit: timeval = .init(tv_sec: Int(seconds.rounded(.up)), tv_usec: 0)
        setsockopt(descriptor, SOL_SOCKET, SO_RCVTIMEO, &limit, socklen_t(MemoryLayout<timeval>.size))
    }

    /// Writes *line* and reads its final reply, past the interim `sent` a tap answers first, which
    /// sets *handedOver*.
    internal static func exchange(_ descriptor: Int32, _ line: String, handedOver: inout Bool) -> Exchange {
        let bytes: [UInt8] = Array((line + "\n").utf8)
        var sent: Int = 0
        while sent < bytes.count {
            let written: Int = bytes[sent...].withUnsafeBufferPointer { buffer in
                write(descriptor, buffer.baseAddress, buffer.count)
            }
            guard written > 0 else {
                return .closed
            }
            sent += written
        }
        var pending: Data = .init()
        var buffer: [UInt8] = .init(repeating: 0, count: Self.readBufferSize)
        while true {
            while let end = pending.firstIndex(of: Self.newline) {
                let reply: String = String(bytes: pending[pending.startIndex..<end], encoding: .utf8) ?? ""
                pending.removeSubrange(pending.startIndex...end)
                if reply == "sent" {
                    handedOver = true
                    continue
                }
                return .reply(reply)
            }
            let count: Int = read(descriptor, &buffer, buffer.count)
            if count > 0 {
                pending.append(contentsOf: buffer[0..<count])
            } else if count == 0 || (errno != EAGAIN && errno != EWOULDBLOCK) {
                return pending.isEmpty ? .closed : .timedOut
            } else {
                return .timedOut
            }
        }
    }

    internal func connectWaiting(until deadline: Date) -> Int32 {
        while true {
            let connection: Int32 = self.connectAndAuthenticate()
            if connection >= 0 || Date() >= deadline || !self.appRunning() {
                return connection
            }
            // The app opens the channel while it launches; the pause bounds a condition wait on it.
            Thread.sleep(forTimeInterval: Self.retryPause)
        }
    }

    private func connectAndAuthenticate() -> Int32 {
        let connection: Int32 = socket(AF_INET, SOCK_STREAM, 0)
        guard connection >= 0 else {
            return -1
        }
        var one: Int32 = 1
        setsockopt(connection, IPPROTO_TCP, TCP_NODELAY, &one, socklen_t(MemoryLayout<Int32>.size))
        // A relaunched app closes the old connection under us; a write to it must fail, not signal.
        setsockopt(connection, SOL_SOCKET, SO_NOSIGPIPE, &one, socklen_t(MemoryLayout<Int32>.size))
        Self.setReplyTimeout(connection, Self.replyTimeout)
        var address: sockaddr_in = .init()
        address.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        address.sin_family = sa_family_t(AF_INET)
        address.sin_port = self.port.bigEndian
        address.sin_addr.s_addr = inet_addr("127.0.0.1")
        let connected: Int32 = withUnsafePointer(to: &address) { pointer in
            pointer.withMemoryRebound(to: sockaddr.self, capacity: 1) { generic in
                connect(connection, generic, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        var ignored: Bool = false
        guard connected == 0,
            case .reply("ok") = Self.exchange(connection, "hello \(self.token)", handedOver: &ignored)
        else {
            close(connection)
            return -1
        }
        return connection
    }
}
