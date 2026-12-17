import Darwin
import Foundation

extension BridgeServer {
    private static let maximumHeaderBytes: Int = 8_192
    private static let maximumBodyBytes: Int = 65_536
    private static let requestLineSplits: Int = 2

    internal static func sendAll(_ descriptor: Int32, _ data: Data) {
        data.withUnsafeBytes { buffer in
            guard var base = buffer.baseAddress else {
                return
            }
            var remaining: Int = data.count
            while remaining > 0 {
                // MSG_NOSIGNAL, not only the connection's SO_NOSIGPIPE, which fails to land on a
                // peer that reset before the accept loop reached it.
                let sent: Int = send(descriptor, base, remaining, MSG_NOSIGNAL)
                if sent <= 0 {
                    break
                }
                base += sent
                remaining -= sent
            }
        }
    }

    internal func queryParam(_ path: String, key: String) -> String? {
        guard let queryStart = path.firstIndex(of: "?") else {
            return nil
        }
        let query: String.SubSequence = path[path.index(after: queryStart)...]
        for pair in query.split(separator: "&") {
            let parts: [Substring.SubSequence] = pair.split(separator: "=", maxSplits: 1)
            guard parts.count > 1, parts[0] == key else {
                continue
            }
            return String(parts[1]).removingPercentEncoding
        }
        return nil
    }

    internal func readRequest(_ descriptor: Int32) -> BridgeRequest? {
        guard let header = self.readHeader(descriptor) else {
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

        var contentLength: Int = 0
        var bearer: String = ""
        for line in lines.dropFirst() {
            if line.lowercased().hasPrefix("content-length:") {
                let value: String = line.dropFirst("content-length:".count).trimmingCharacters(in: .whitespaces)
                contentLength = min(Int(value) ?? 0, Self.maximumBodyBytes)
            } else if line.lowercased().hasPrefix("authorization:") {
                let value: String = line.dropFirst("authorization:".count).trimmingCharacters(in: .whitespaces)
                guard value.lowercased().hasPrefix("bearer ") else {
                    continue
                }
                bearer = String(value.dropFirst("bearer ".count))
            }
        }

        return BridgeRequest(
            method: String(parts[0]),
            path: String(parts[1]),
            token: bearer,
            body: self.readBody(descriptor, length: contentLength)
        )
    }

    internal func writeJSON(_ descriptor: Int32, status: LoopbackHTTPStatus, object: [String: Any]) {
        let data: Data = (try? JSONSerialization.data(withJSONObject: object)) ?? Data()
        var header: String = "HTTP/1.1 \(status.rawValue) \(status.reason)\r\n"
        header += "Content-Type: application/json\r\n"
        header += "Content-Length: \(data.count)\r\n"
        header += "Connection: close\r\n\r\n"
        Self.sendAll(descriptor, Data(header.utf8))
        Self.sendAll(descriptor, data)
    }

    private func readHeader(_ descriptor: Int32) -> String? {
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
        return String(data: buf, encoding: .utf8)
    }

    private func readBody(_ descriptor: Int32, length: Int) -> Data? {
        guard length > 0 else {
            return nil
        }
        var body: Data = .init(count: length)
        var total: Int = 0
        body.withUnsafeMutableBytes { buffer in
            guard let base = buffer.baseAddress else {
                return
            }
            while total < length {
                let received: Int = recv(descriptor, base + total, length - total, 0)
                if received <= 0 {
                    break
                }
                total += received
            }
        }
        return total == length ? body : nil
    }
}
