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
        let descriptor: Int32 = socket(AF_INET, SOCK_STREAM, 0)
        try XCTSkipIf(descriptor < 0, "could not create a socket to configure")
        defer { close(descriptor) }

        server.configureConnection(descriptor)

        XCTAssertEqual(
            RawSocket.intOption(descriptor, SO_NOSIGPIPE),
            1,
            "SO_NOSIGPIPE is the backstop beside sendAll's MSG_NOSIGNAL for a reply to a departed peer"
        )
        XCTAssertEqual(RawSocket.timeoutOption(descriptor, SO_RCVTIMEO), 3, accuracy: 0.01)
        XCTAssertEqual(RawSocket.timeoutOption(descriptor, SO_SNDTIMEO), 7, accuracy: 0.01)
    }

    // MARK: - End to end

    /// A peer that vanishes while its handler is blocked used to take the process with it: the reply wrote to a closed
    /// socket, Darwin raised `SIGPIPE`, and its default disposition terminated the XCTest host.
    ///
    /// That is exactly the shape of a driver-side socket timeout landing on a handler still queued
    /// behind the main-thread lock, so this is the routine case rather than the exotic one. Without
    /// the fix this test does not fail — it kills the test process.
    internal func testServerKeepsServingAfterAPeerVanishesMidReply() throws {
        let release = DispatchSemaphore(value: 0)
        let entered = XCTestExpectation(description: "the slow handler was entered")
        // Large enough that the reply needs more than one `send`, so a write meets the vanished peer
        // even if the first one is still absorbed by the socket buffer.
        let bulk = Data(repeating: 0x41, count: 4 << 20)
        let server = HTTPServer { request in
            guard request.path == "/slow" else {
                return .json(200, ["status": "fast"])
            }
            entered.fulfill()
            release.wait()
            return .png(bulk)
        }
        let port: UInt16 = try server.start()
        defer {
            release.signal()
            server.stop()
        }

        let abandoned: Int32 = try RawSocket.connect(port: port)
        RawSocket.write(abandoned, "GET /slow HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
        self.wait(for: [entered], timeout: 5)
        RawSocket.resetAndClose(abandoned)  // an abortive close, as an abandoned connection looks

        release.signal()

        // Reaching this line at all is most of the assertion; the server must also still be serving.
        XCTAssertEqual(
            RawSocket.get(port: port, path: "/fast"),
            200,
            "the server must keep serving after a peer vanished mid-reply"
        )
    }

    /// A departed peer must not take the process down.
    ///
    /// A reply to a peer that already hung up must not raise `SIGPIPE`, even on a socket that never got
    /// `SO_NOSIGPIPE`: `configureConnection`'s `setsockopt` fails with `EINVAL` on a peer that reset before the accept
    /// loop reached it, so only `MSG_NOSIGNAL` on the `send` itself covers that socket. Writing straight to a socket
    /// pair whose other end is closed reaches that path on every run rather than on the attempts where a reset wins a
    /// race. Without the flag this test does not fail — it kills the test process.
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

    /// Nine silent peers — one more than the eight concurrent handler slots — so an unbounded read would occupy every
    /// slot and leave `/health` unanswerable for as long as they stayed connected.
    internal func testSilentPeersCannotStarveTheServerOfConnectionSlots() throws {
        let server = HTTPServer(receiveTimeout: 0.3, sendTimeout: 1) { _ in
            .json(200, ["status": "ready"])
        }
        let port: UInt16 = try server.start()
        defer { server.stop() }

        var silent: [Int32] = []
        defer {
            for descriptor in silent { close(descriptor) }
        }
        for _ in 0..<9 { silent.append(try RawSocket.connect(port: port)) }
        // Let the accept loop take all nine before probing, so every slot is genuinely occupied and a
        // pass cannot come from the probe simply winning a race to an idle server.
        Thread.sleep(forTimeInterval: 0.2)

        XCTAssertEqual(
            RawSocket.get(port: port, path: "/health", timeout: 10),
            200,
            "a bounded read must free each slot so /health stays answerable"
        )
    }

    /// A header that never terminates must not be parsed as though it had: the request line the client was still
    /// sending is not one the server may act on.
    internal func testHeaderThatOverrunsTheCapIsRejectedWithoutReachingTheHandler() throws {
        let reached = DispatchSemaphore(value: 0)
        let server = HTTPServer(receiveTimeout: 3, sendTimeout: 3) { _ in
            reached.signal()
            return .json(200, ["status": "handled"])
        }
        let port: UInt16 = try server.start()
        defer { server.stop() }

        let descriptor: Int32 = try RawSocket.connect(port: port)
        defer { close(descriptor) }
        // No blank line anywhere, and exactly the 8 KiB header cap: the server consumes every byte
        // it was sent, so its close() sends a FIN rather than an RST that would discard the 400.
        let head: String = "GET /tap HTTP/1.1\r\nX-Pad: "
        RawSocket.write(descriptor, head + String(repeating: "A", count: 8_192 - head.utf8.count))

        XCTAssertTrue(
            RawSocket.readAll(descriptor).hasPrefix("HTTP/1.1 400 "),
            "an unterminated header must be answered 400, not parsed"
        )
        XCTAssertEqual(
            reached.wait(timeout: .now()),
            .timedOut,
            "the handler must never see a partial request"
        )
    }

    /// The header test's invariant, applied to the body.
    ///
    /// `/app/leave` reads no body at all, so a truncated request that reached a handler would
    /// actuate the device rather than draw the loud `400 missing or invalid JSON body` the
    /// body-reading routes answer with. The receive timeout is what makes the case reachable from a
    /// peer that merely stalls mid-body, where before only a peer that closed got this far.
    internal func testBodyThatStopsShortIsRejectedWithoutReachingTheHandler() throws {
        let reached = DispatchSemaphore(value: 0)
        let server = HTTPServer(receiveTimeout: 0.3, sendTimeout: 3) { _ in
            reached.signal()
            return .json(200, ["status": "handled"])
        }
        let port: UInt16 = try server.start()
        defer { server.stop() }

        let descriptor: Int32 = try RawSocket.connect(port: port)
        defer { close(descriptor) }
        // A complete header declaring 64 bytes, then a body that stops short and never resumes.
        RawSocket.write(descriptor, "POST /app/leave HTTP/1.1\r\nContent-Length: 64\r\n\r\n{\"partial\":")

        XCTAssertTrue(
            RawSocket.readAll(descriptor).hasPrefix("HTTP/1.1 400 "),
            "a body that stopped short must be answered 400, not dispatched"
        )
        XCTAssertEqual(
            reached.wait(timeout: .now()),
            .timedOut,
            "/app/leave takes no body, so dispatching a truncated request would actuate the device"
        )
    }

    /// A declared length the server cannot honour must fail the request outright.
    ///
    /// Clamping it to the 64 KiB cap would satisfy the read after `maxBodySize` bytes and hand a
    /// handler a body the client never finished — the same defect as a short body, reached from the
    /// other direction.
    internal func testUnreadableContentLengthIsRejectedWithoutReachingTheHandler() throws {
        for declared in ["999999", "-1", "not-a-number"] {
            let reached = DispatchSemaphore(value: 0)
            let server = HTTPServer(receiveTimeout: 1, sendTimeout: 3) { _ in
                reached.signal()
                return .json(200, ["status": "handled"])
            }
            let port: UInt16 = try server.start()
            defer { server.stop() }

            let descriptor: Int32 = try RawSocket.connect(port: port)
            defer { close(descriptor) }
            RawSocket.write(descriptor, "POST /app/leave HTTP/1.1\r\nContent-Length: \(declared)\r\n\r\n")

            XCTAssertTrue(
                RawSocket.readAll(descriptor).hasPrefix("HTTP/1.1 400 "),
                "Content-Length '\(declared)' describes a body the server cannot read faithfully"
            )
            XCTAssertEqual(
                reached.wait(timeout: .now()),
                .timedOut,
                "Content-Length '\(declared)' must not reach a handler"
            )
        }
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
