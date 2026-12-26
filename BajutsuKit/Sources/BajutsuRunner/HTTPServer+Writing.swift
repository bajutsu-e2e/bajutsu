import Darwin
import Foundation

extension HTTPServer {
    /// Writes the status line, headers, and body, returning whether the whole reply went out.
    ///
    /// Before keep-alive (BE-0407 Unit 11) a truncated write didn't matter: this function
    /// returned, the caller closed `descriptor`, and the client's `http.client` read the short body followed
    /// by EOF and failed loudly. Now the caller loops back to serve another request on the same
    /// connection, so a truncated write must be reported rather than silently treated as done — see
    /// `sendAll`. Deliberately not `@discardableResult`: the one caller that has nothing further to
    /// do with the outcome (`handleConnection`'s `.malformed` branch) says so with an explicit
    /// `_ = `, so the compiler still flags a future call site that forgets to check it.
    internal func writeResponse(_ descriptor: Int32, _ response: HTTPResponse, keepAlive: Bool) -> Bool {
        let statusText: String
        switch response.statusCode {
        case HTTPStatusCode.success:
            statusText = "OK"

        case HTTPStatusCode.badRequest:
            statusText = "Bad Request"

        case HTTPStatusCode.unauthorized:
            statusText = "Unauthorized"

        case HTTPStatusCode.notFound:
            statusText = "Not Found"

        case HTTPStatusCode.internalServerError:
            statusText = "Internal Server Error"

        default:
            statusText = "Unknown"
        }

        var header: String = "HTTP/1.1 \(response.statusCode) \(statusText)\r\n"
        header += "Content-Type: \(response.contentType)\r\n"
        header += "Content-Length: \(response.body.count)\r\n"
        for (name, value) in response.headers.sorted(by: { $0.key < $1.key }) {
            header += "\(name): \(value)\r\n"
        }
        header += "Connection: \(keepAlive ? "keep-alive" : "close")\r\n"
        header += "\r\n"

        return self.sendAll(descriptor, Data(header.utf8)) && self.sendAll(descriptor, response.body)
    }

    /// Sends the whole buffer, or stops and reports failure the moment `send` stops making progress.
    ///
    /// That is a `SO_SNDTIMEO` fire, `EPIPE`, or any other `n <= 0`. Returning `Bool` instead of swallowing
    /// that outcome is what lets `writeResponse`/`handleConnection` tell a complete reply from a
    /// truncated one — needed now that a connection serves more than one reply (BE-0407 Unit 11): a
    /// caller that kept looping after a truncated write would desynchronize the stream, since the
    /// client is still reading toward the truncated reply's own declared `Content-Length`. Not
    /// `@discardableResult`, for the same reason as `writeResponse`: both its own callers use the
    /// result (the `&&` in `writeResponse`), so nothing here should ever need to silence the check.
    /// Internal rather than private so a test can write to a socket whose peer is already gone.
    internal func sendAll(_ descriptor: Int32, _ data: Data) -> Bool {
        guard !data.isEmpty else {
            return true
        }
        return data.withUnsafeBytes { ptr in
            guard var base = ptr.baseAddress else {
                return false
            }
            var remaining: Int = data.count
            while remaining > 0 {
                // MSG_NOSIGNAL too: `configureConnection` says why SO_NOSIGPIPE alone is not enough.
                let sent: Int = send(descriptor, base, remaining, MSG_NOSIGNAL)
                if sent <= 0 {
                    return false
                }
                base += sent
                remaining -= sent
            }
            return true
        }
    }
}
