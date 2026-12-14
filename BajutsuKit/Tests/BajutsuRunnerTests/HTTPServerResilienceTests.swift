import Darwin
import Foundation
import XCTest

@testable import BajutsuRunner

/// The runner's HTTP server must survive what a driver-side timeout routinely does to it.
///
/// Every failure covered here reaches the Python driver the same way — the runner stops answering
/// `/health` — so the driver reports a timeout and cannot say why. The three causes are distinct:
/// an `accept()` failure that ended the accept loop while the listening socket stayed open (so
/// connections still succeed and are never answered), a reply to a peer that vanished first, which
/// raised `SIGPIPE` and killed the XCTest host outright, and a peer that connects without ever
/// sending a request, which held one of the eight connection slots for the life of the process.
internal final class HTTPServerResilienceTests: XCTestCase {
    // MARK: - The accept loop

    internal func testPerConnectionAcceptFailuresRetryWhileListenerFailuresEndTheLoop() {
        for code in [EINTR, ECONNABORTED, EAGAIN, EPROTO] {
            XCTAssertEqual(
                HTTPServer.acceptRetryDelay(code),
                0,
                "errno \(code) concerns one connection, so the loop must retry at once"
            )
        }
        for code in [EMFILE, ENFILE, ENOMEM, ENOBUFS] {
            guard let delay = HTTPServer.acceptRetryDelay(code) else {
                XCTFail("errno \(code) is transient exhaustion, so the loop must keep going")
                continue
            }
            XCTAssertGreaterThan(
                delay,
                0,
                "errno \(code) needs a pause, or the retry spins against the exhaustion"
            )
        }
        XCTAssertNil(
            HTTPServer.acceptRetryDelay(EBADF),
            "a listening socket closed by stop() cannot serve again, so the loop must end"
        )
        XCTAssertNil(HTTPServer.acceptRetryDelay(EINVAL))
    }

    // MARK: - Socket options

    internal func testAcceptedConnectionsSuppressSigpipeAndBoundBothBlockingCalls() throws {
        let server = HTTPServer(receiveTimeout: 3, sendTimeout: 7) { _ in .json(200, [:]) }
        let fd: Int32 = socket(AF_INET, SOCK_STREAM, 0)
        try XCTSkipIf(fd < 0, "could not create a socket to configure")
        defer { close(fd) }

        server.configureConnection(fd)

        XCTAssertEqual(
            Self.intOption(fd, SO_NOSIGPIPE),
            1,
            "SO_NOSIGPIPE is the backstop beside sendAll's MSG_NOSIGNAL for a reply to a departed peer"
        )
        XCTAssertEqual(Self.timeoutOption(fd, SO_RCVTIMEO), 3, accuracy: 0.01)
        XCTAssertEqual(Self.timeoutOption(fd, SO_SNDTIMEO), 7, accuracy: 0.01)
    }

    // MARK: - End to end

    /// A peer that vanishes while its handler is blocked used to take the process with it: the reply
    /// wrote to a closed socket, Darwin raised `SIGPIPE`, and its default disposition terminated the
    /// XCTest host. That is exactly the shape of a driver-side socket timeout landing on a handler
    /// still queued behind the main-thread lock, so this is the routine case rather than the exotic
    /// one. Without the fix this test does not fail — it kills the test process.
    internal func testServerKeepsServingAfterAPeerVanishesMidReply() throws {
        let release = DispatchSemaphore(value: 0)
        let entered = XCTestExpectation(description: "the slow handler was entered")
        // Large enough that the reply needs more than one `send`, so a write meets the vanished peer
        // even if the first one is still absorbed by the socket buffer.
        let bulk = Data(repeating: 0x41, count: 4 << 20)
        let server = HTTPServer { request in
            guard request.path == "/slow" else { return .json(200, ["status": "fast"]) }
            entered.fulfill()
            release.wait()
            return .png(bulk)
        }
        let port: UInt16 = try server.start()
        defer {
            release.signal()
            server.stop()
        }

        let abandoned: Int32 = try Self.connect(port: port)
        Self.write(abandoned, "GET /slow HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        wait(for: [entered], timeout: 5)
        Self.resetAndClose(abandoned)  // an abortive close, as an abandoned connection looks

        release.signal()

        // Reaching this line at all is most of the assertion; the server must also still be serving.
        XCTAssertEqual(
            Self.get(port: port, path: "/fast"),
            200,
            "the server must keep serving after a peer vanished mid-reply"
        )
    }

    /// A reply to a peer that already hung up must not raise `SIGPIPE`, even on a socket that never
    /// got `SO_NOSIGPIPE`: `configureConnection`'s `setsockopt` fails with `EINVAL` on a peer that
    /// reset before the accept loop reached it, so only `MSG_NOSIGNAL` on the `send` itself covers
    /// that socket. Writing straight to a socket pair whose other end is closed reaches that path on
    /// every run rather than on the attempts where a reset wins a race. Without the flag this test
    /// does not fail — it kills the test process.
    internal func testAReplyToAClosedPeerDoesNotRaiseSigpipe() throws {
        let server = HTTPServer { _ in .json(200, [:]) }
        var fds: [Int32] = [-1, -1]
        try XCTSkipIf(socketpair(AF_UNIX, SOCK_STREAM, 0, &fds) != 0, "no socket pair available")
        close(fds[1])
        defer { close(fds[0]) }

        XCTAssertFalse(
            server.sendAll(fds[0], Data("HTTP/1.1 200 OK\r\n\r\n".utf8)),
            "a write to a departed peer must report failure rather than signal"
        )
    }

    /// Nine silent peers — one more than the eight concurrent handler slots — so an unbounded read
    /// would occupy every slot and leave `/health` unanswerable for as long as they stayed connected.
    internal func testSilentPeersCannotStarveTheServerOfConnectionSlots() throws {
        let server = HTTPServer(receiveTimeout: 0.3, sendTimeout: 1) { _ in
            .json(200, ["status": "ready"])
        }
        let port: UInt16 = try server.start()
        defer { server.stop() }

        var silent: [Int32] = []
        defer { silent.forEach { close($0) } }
        for _ in 0..<9 { silent.append(try Self.connect(port: port)) }
        // Let the accept loop take all nine before probing, so every slot is genuinely occupied and a
        // pass cannot come from the probe simply winning a race to an idle server.
        Thread.sleep(forTimeInterval: 0.2)

        XCTAssertEqual(
            Self.get(port: port, path: "/health", timeout: 10),
            200,
            "a bounded read must free each slot so /health stays answerable"
        )
    }

    /// A header that never terminates must not be parsed as though it had: the request line the
    /// client was still sending is not one the server may act on.
    internal func testHeaderThatOverrunsTheCapIsRejectedWithoutReachingTheHandler() throws {
        let reached = DispatchSemaphore(value: 0)
        let server = HTTPServer(receiveTimeout: 3, sendTimeout: 3) { _ in
            reached.signal()
            return .json(200, ["status": "handled"])
        }
        let port: UInt16 = try server.start()
        defer { server.stop() }

        let fd: Int32 = try Self.connect(port: port)
        defer { close(fd) }
        // No blank line anywhere, and exactly the 8 KiB header cap: the server consumes every byte
        // it was sent, so its close() sends a FIN rather than an RST that would discard the 400.
        let head: String = "GET /tap HTTP/1.1\r\nX-Pad: "
        Self.write(fd, head + String(repeating: "A", count: 8_192 - head.utf8.count))

        XCTAssertTrue(
            Self.readAll(fd).hasPrefix("HTTP/1.1 400 "),
            "an unterminated header must be answered 400, not parsed"
        )
        XCTAssertEqual(
            reached.wait(timeout: .now()),
            .timedOut,
            "the handler must never see a partial request"
        )
    }

    /// The header test's invariant, applied to the body. `/app/leave` reads no body at all, so a
    /// truncated request that reached a handler would actuate the device rather than draw
    /// the loud `400 missing or invalid JSON body` the body-reading routes answer with. The receive
    /// timeout is what makes the case reachable from a peer that merely stalls mid-body, where
    /// before only a peer that closed got this far.
    internal func testBodyThatStopsShortIsRejectedWithoutReachingTheHandler() throws {
        let reached = DispatchSemaphore(value: 0)
        let server = HTTPServer(receiveTimeout: 0.3, sendTimeout: 3) { _ in
            reached.signal()
            return .json(200, ["status": "handled"])
        }
        let port: UInt16 = try server.start()
        defer { server.stop() }

        let fd: Int32 = try Self.connect(port: port)
        defer { close(fd) }
        // A complete header declaring 64 bytes, then a body that stops short and never resumes.
        Self.write(fd, "POST /app/leave HTTP/1.1\r\nContent-Length: 64\r\n\r\n{\"partial\":")

        XCTAssertTrue(
            Self.readAll(fd).hasPrefix("HTTP/1.1 400 "),
            "a body that stopped short must be answered 400, not dispatched"
        )
        XCTAssertEqual(
            reached.wait(timeout: .now()),
            .timedOut,
            "/app/leave takes no body, so dispatching a truncated request would actuate the device"
        )
    }

    /// A declared length the server cannot honour must fail the request outright. Clamping it to the
    /// 64 KiB cap would satisfy the read after `maxBodySize` bytes and hand a handler a body the
    /// client never finished — the same defect as a short body, reached from the other direction.
    internal func testUnreadableContentLengthIsRejectedWithoutReachingTheHandler() throws {
        for declared in ["999999", "-1", "not-a-number"] {
            let reached = DispatchSemaphore(value: 0)
            let server = HTTPServer(receiveTimeout: 1, sendTimeout: 3) { _ in
                reached.signal()
                return .json(200, ["status": "handled"])
            }
            let port: UInt16 = try server.start()
            defer { server.stop() }

            let fd: Int32 = try Self.connect(port: port)
            defer { close(fd) }
            Self.write(fd, "POST /app/leave HTTP/1.1\r\nContent-Length: \(declared)\r\n\r\n")

            XCTAssertTrue(
                Self.readAll(fd).hasPrefix("HTTP/1.1 400 "),
                "Content-Length '\(declared)' describes a body the server cannot read faithfully"
            )
            XCTAssertEqual(
                reached.wait(timeout: .now()),
                .timedOut,
                "Content-Length '\(declared)' must not reach a handler"
            )
        }
    }

    // MARK: - Keep-alive (BE-0407 Unit 11)

    /// Two requests over one connection the driver never reconnects for — the point of the whole
    /// unit. Pipelined (both written before either is read) rather than round-tripped one at a time,
    /// since the server itself still answers them strictly in order; pipelining only proves the
    /// second request did not have to wait for a fresh TCP handshake to arrive.
    internal func testTwoRequestsAreServedOverOneKeptAliveConnection() throws {
        // `seenPaths` is appended to from `HTTPServer`'s connection-handling queue (inside the
        // handler closure below) and read from this test thread once `readAll` returns — two
        // threads, with nothing but the kernel-level socket ordering between them, so an `NSLock`
        // guards it the same way `reached`/`release` guard the semaphore-based tests above.
        let seenPathsLock = NSLock()
        var seenPaths: [String] = []
        func record(_ path: String) {
            seenPathsLock.withLock { seenPaths.append(path) }
        }
        let server = HTTPServer(receiveTimeout: 0.3, sendTimeout: 3) { request in
            record(request.path)
            return .json(200, ["status": "ok", "path": request.path])
        }
        let port: UInt16 = try server.start()
        defer { server.stop() }

        let fd: Int32 = try Self.connect(port: port)
        defer { close(fd) }
        Self.write(fd, "GET /a HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        Self.write(fd, "GET /b HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")

        // Blocks until the server's own receive timeout ends the (now idle) connection, so this
        // reads both replies without the test racing the server's reply timing — and orders this
        // read of `seenPaths` after every append above, the same way `reached.wait` orders the
        // semaphore-based tests' own assertions.
        let combined: String = Self.readAll(fd)
        XCTAssertEqual(
            seenPathsLock.withLock { seenPaths },
            ["/a", "/b"],
            "one connection served both requests, in order"
        )
        XCTAssertEqual(
            combined.components(separatedBy: "HTTP/1.1 200 OK").count - 1,
            2,
            "both replies arrived over the connection this test never reconnected"
        )
        XCTAssertTrue(
            combined.contains("Connection: keep-alive"),
            "a reply that keeps the connection open must say so"
        )
    }

    /// A reply too big to fit in the client's receive buffer plus the server's own send buffer,
    /// written to a client that never reads it, forces `sendAll` to give up mid-write once
    /// `sendTimeout` fires. `handleConnection` must end the connection there rather than loop back
    /// to whatever the client already pipelined behind it — the exact desync a truncated write would
    /// otherwise cause, since the client is still reading toward the truncated reply's own
    /// `Content-Length` and would misparse the next reply's bytes as that reply's tail.
    internal func testATruncatedWriteEndsTheConnectionInsteadOfServingWhatWasPipelinedBehindIt() throws {
        // Asserted (non-inverted) first: without it, a scheduling delay that keeps this whole
        // scenario from ever reaching the handler would pass the inverted expectation below
        // vacuously — proving nothing about the behavior this test exists to pin.
        let bigRequestReached = XCTestExpectation(description: "the big reply's handler was entered")
        let secondRequestReached = XCTestExpectation(
            description: "the pipelined second request must never reach the handler"
        )
        secondRequestReached.isInverted = true
        // Large enough that neither the client's receive buffer nor the server's send buffer can
        // absorb it on loopback, so the second `send` call is guaranteed to block until `sendTimeout`
        // fires rather than racing it.
        let bulk = Data(repeating: 0x41, count: 8 << 20)
        let server = HTTPServer(receiveTimeout: 5, sendTimeout: 0.2) { request in
            if request.path == "/big" { bigRequestReached.fulfill() }
            if request.path == "/second" { secondRequestReached.fulfill() }
            return request.path == "/big" ? .png(bulk) : .json(200, ["status": "ok"])
        }
        let port: UInt16 = try server.start()
        defer { server.stop() }

        let fd: Int32 = try Self.connect(port: port)
        defer { close(fd) }
        // Pipelined, and never read: the client's own receive buffer fills, then the server's send
        // buffer fills behind the unread reply, so the big reply's write blocks until it times out.
        Self.write(fd, "GET /big HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        Self.write(fd, "GET /second HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")

        wait(for: [bigRequestReached], timeout: 2)
        wait(for: [secondRequestReached], timeout: 2)
    }

    /// A malformed request arriving as the *second* one on an otherwise-good connection must still
    /// end it — the loop must not keep trying to resynchronize against whatever garbage follows.
    internal func testAMalformedSecondRequestStillClosesTheConnection() throws {
        let server = HTTPServer(receiveTimeout: 1, sendTimeout: 3) { _ in
            .json(200, ["status": "ok"])
        }
        let port: UInt16 = try server.start()
        defer { server.stop() }

        let fd: Int32 = try Self.connect(port: port)
        defer { close(fd) }
        Self.write(fd, "GET /a HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        Self.write(fd, "POST /b HTTP/1.1\r\nContent-Length: -1\r\n\r\n")

        let combined: String = Self.readAll(fd)
        XCTAssertTrue(combined.contains("HTTP/1.1 200 OK"), "the first, well-formed request still lands")
        guard let badReplyStart = combined.range(of: "HTTP/1.1 400 ") else {
            XCTFail("the second, malformed request must be answered 400")
            return
        }
        XCTAssertTrue(
            combined[badReplyStart.lowerBound...].contains("Connection: close"),
            "the 400 must be the connection's last reply, not an invitation to keep sending"
        )
    }

    /// An idle keep-alive connection — nothing sent since the last reply — ends quietly on the
    /// receive timeout: `readRequest`'s `.connectionEnded`, not a spurious 400 for a request that
    /// was never sent.
    internal func testAnIdleKeptAliveConnectionEndsWithoutAMalformedRequestReply() throws {
        let server = HTTPServer(receiveTimeout: 0.3, sendTimeout: 3) { _ in .json(200, ["status": "ok"]) }
        let port: UInt16 = try server.start()
        defer { server.stop() }

        let fd: Int32 = try Self.connect(port: port)
        defer { close(fd) }
        Self.write(fd, "GET /a HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")

        let combined: String = Self.readAll(fd)  // blocks until the idle timeout closes the connection
        XCTAssertEqual(
            combined.components(separatedBy: "HTTP/1.1").count - 1,
            1,
            "exactly the one reply — no 400 fabricated for a second request that was never sent"
        )
    }

    // MARK: - Raw socket helpers

    private enum SocketFailure: Error { case create, connect }

    private static func connect(port: UInt16) throws -> Int32 {
        let fd: Int32 = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { throw SocketFailure.create }
        var target = sockaddr_in()
        target.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        target.sin_family = sa_family_t(AF_INET)
        target.sin_port = port.bigEndian
        target.sin_addr.s_addr = inet_addr("127.0.0.1")
        let result: Int32 = withUnsafePointer(to: &target) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { sockPtr in
                Darwin.connect(fd, sockPtr, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        guard result == 0 else {
            close(fd)
            throw SocketFailure.connect
        }
        // The tests below write to a server that may close first, and read from one that may not
        // answer; without these the test process would hit the very defects it is checking for.
        var enabled: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &enabled, socklen_t(MemoryLayout<Int32>.size))
        var window = timeval(tv_sec: 10, tv_usec: 0)
        setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &window, socklen_t(MemoryLayout<timeval>.size))
        return fd
    }

    private static func write(_ fd: Int32, _ text: String) {
        let bytes: [String.UTF8View.Element] = Array(text.utf8)
        _ = bytes.withUnsafeBytes { send(fd, $0.baseAddress, bytes.count, 0) }
    }

    private static func readAll(_ fd: Int32) -> String {
        var received = Data()
        var buffer = [UInt8](repeating: 0, count: 4_096)
        while true {
            let n: Int = recv(fd, &buffer, buffer.count, 0)
            if n <= 0 { break }
            received.append(contentsOf: buffer[0..<n])
        }
        return String(data: received, encoding: .utf8) ?? ""
    }

    /// Close with an abortive reset rather than a graceful shutdown, so a later write to the socket
    /// meets `EPIPE` the way an abandoned connection makes it.
    private static func resetAndClose(_ fd: Int32) {
        var abortive = linger(l_onoff: 1, l_linger: 0)
        setsockopt(fd, SOL_SOCKET, SO_LINGER, &abortive, socklen_t(MemoryLayout<linger>.size))
        close(fd)
    }

    private static func intOption(_ fd: Int32, _ option: Int32) -> Int32 {
        var value: Int32 = 0
        var size = socklen_t(MemoryLayout<Int32>.size)
        getsockopt(fd, SOL_SOCKET, option, &value, &size)
        return value
    }

    private static func timeoutOption(_ fd: Int32, _ option: Int32) -> TimeInterval {
        var window = timeval()
        var size = socklen_t(MemoryLayout<timeval>.size)
        getsockopt(fd, SOL_SOCKET, option, &window, &size)
        return TimeInterval(window.tv_sec) + TimeInterval(window.tv_usec) / 1_000_000
    }

    private static func get(port: UInt16, path: String, timeout: TimeInterval = 4) -> Int? {
        let done = DispatchSemaphore(value: 0)
        var status: Int?
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = timeout
        let url = URL(string: "http://127.0.0.1:\(port)\(path)")!
        URLSession(configuration: config).dataTask(with: url) { _, response, _ in
            status = (response as? HTTPURLResponse)?.statusCode
            done.signal()
        }.resume()
        _ = done.wait(timeout: .now() + timeout + 1)
        return status
    }
}
