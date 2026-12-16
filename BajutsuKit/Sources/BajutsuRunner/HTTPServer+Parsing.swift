import Darwin
import Foundation

extension HTTPServer {
    /// The method and the path.
    private static let requestLineMinimumParts: Int = 2
    /// The method, the path, and the version.
    private static let requestLineMaxSplits: Int = 2
    /// CR LF CR LF.
    private static let headerTerminator = Data("\r\n\r\n".utf8)

    internal func readRequest(_ descriptor: Int32) -> ReadOutcome {
        var headerBuf = Data()
        // Reaching the cap without the blank-line terminator means the header was truncated or
        // oversized. Parsing it anyway would act on a request line the client never finished sending,
        // so report it as unparseable and let the caller answer 400.
        guard self.readHeader(descriptor, into: &headerBuf) else {
            return headerBuf.isEmpty ? .connectionEnded : .malformed
        }

        guard let headerString = String(data: headerBuf, encoding: .utf8) else {
            return .malformed
        }
        let lines: [String] = headerString.components(separatedBy: "\r\n")
        guard let requestLine = lines.first else {
            return .malformed
        }
        let parts: [String.SubSequence] = requestLine.split(separator: " ", maxSplits: Self.requestLineMaxSplits)
        guard parts.count >= Self.requestLineMinimumParts else {
            return .malformed
        }

        let method = String(parts[0])
        let path = String(parts[1])

        let bearer: String? = self.bearerCredential(of: lines)

        guard let contentLength = self.contentLength(of: lines) else {
            return .malformed
        }

        var body: Data?
        if contentLength > 0 {
            guard let received = self.readBody(descriptor, length: contentLength) else {
                return .malformed
            }
            body = received
        }

        return .request(HTTPRequest(method: method, path: path, body: body, bearer: bearer))
    }

    /// The credential of the last `Authorization: Bearer` header, or nil when the request has none.
    private func bearerCredential(of lines: [String]) -> String? {
        var bearer: String?
        for line in lines.dropFirst() where line.lowercased().hasPrefix("authorization:") {
            let value: String = line.dropFirst("authorization:".count).trimmingCharacters(in: .whitespaces)
            guard value.lowercased().hasPrefix("bearer ") else {
                continue
            }
            bearer = String(value.dropFirst("bearer ".count))
        }
        return bearer
    }

    /// Reads up to and including the blank line, returning false if it never arrived.
    private func readHeader(_ descriptor: Int32, into headerBuf: inout Data) -> Bool {
        var singleByte = [UInt8](repeating: 0, count: 1)
        while headerBuf.count < self.maxHeaderSize {
            // `recv` now returns -1 with `EAGAIN` once the receive timeout elapses, which lands here
            // with the same verdict as a peer that closed: no more of a request arrived. Empty so
            // far, this is the ordinary end of a keep-alive connection, not a malformed request.
            let received: Int = recv(descriptor, &singleByte, 1, 0)
            if received <= 0 {
                return false
            }
            headerBuf.append(singleByte[0])
            if headerBuf.suffix(Self.headerTerminator.count) == Self.headerTerminator {
                return true
            }
        }
        return false
    }

    /// The declared body length, zero when none is declared, or nil when the declaration is unusable.
    private func contentLength(of lines: [String]) -> Int? {
        // A length that does not parse, is negative, or exceeds the cap describes a body we cannot
        // read faithfully. Clamping it to the cap — the earlier behaviour — would read the first
        // `maxBodySize` bytes, find the count satisfied, and dispatch a truncated body as a complete
        // one, so reject the request instead and let the caller answer 400.
        var contentLength: Int = 0
        for line in lines.dropFirst() where line.lowercased().hasPrefix("content-length:") {
            let value: String = line.dropFirst("content-length:".count).trimmingCharacters(in: .whitespaces)
            guard let declared = Int(value), declared >= 0, declared <= self.maxBodySize else {
                return nil
            }
            contentLength = declared
        }
        return contentLength
    }

    private func readBody(_ descriptor: Int32, length: Int) -> Data? {
        var bodyBuf = Data(count: length)
        var totalRead: Int = 0
        bodyBuf.withUnsafeMutableBytes { ptr in
            guard let base = ptr.baseAddress else {
                return
            }
            while totalRead < length {
                let received: Int = recv(descriptor, base + totalRead, length - totalRead, 0)
                if received <= 0 {
                    break
                }
                totalRead += received
            }
        }
        // The same invariant as the unterminated header above, applied to the body: a client that
        // stopped short never finished sending this request, so it must not reach a handler.
        // Returning it with a nil body would leave that call to each route, and `/app/leave`
        // reads no body at all — it would actuate the device on a truncated request.
        // The receive timeout above makes the short read reachable from a peer that merely
        // stalls, not only from one that closed, which is what makes the guard load-bearing.
        guard totalRead == length else {
            return nil
        }
        return bodyBuf
    }
}
