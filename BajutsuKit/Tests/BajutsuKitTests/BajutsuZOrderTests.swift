import Darwin
import Foundation
import XCTest

@testable import BajutsuKit

/// Unit tests for the in-app `nativeZ` responder's gate and its token check (BE-0355).
///
/// The responder is a listener inside the app under test, and iOS loopback is not isolated between
/// apps, so "answers only the host that launched this run" is a property worth a test rather than a
/// comment. What it measures needs UIKit and a rendered screen, so that half is covered on device.
internal final class BajutsuZOrderTests: XCTestCase {
    override internal func setUp() {
        super.setUp()
        // A responder an earlier test class left running would answer for this one.
        BajutsuZOrder.stop()
    }

    override internal func tearDown() {
        BajutsuZOrder.stop()
        super.tearDown()
    }

    internal func testItStaysOffWithoutAPort() throws {
        let port: UInt16 = try self.freePort()
        BajutsuZOrder.startIfEnabled(environment: ["BAJUTSU_ZORDER_TOKEN": "t"])
        XCTAssertNil(try self.status(port: port, token: "t"), "nothing should be listening")
    }

    internal func testItStaysOffWithoutAToken() throws {
        let port: UInt16 = try self.freePort()
        BajutsuZOrder.startIfEnabled(environment: ["BAJUTSU_ZORDER_PORT": String(port)])
        XCTAssertNil(try self.status(port: port, token: nil), "an unauthenticated responder must not start")
    }

    internal func testItStaysOffForAnEmptyToken() throws {
        let port: UInt16 = try self.freePort()
        BajutsuZOrder.startIfEnabled(
            environment: ["BAJUTSU_ZORDER_PORT": String(port), "BAJUTSU_ZORDER_TOKEN": ""]
        )
        XCTAssertNil(try self.status(port: port, token: ""), "an empty secret is no secret")
    }

    internal func testItAnswersOnlyTheTokenItWasLaunchedWith() throws {
        let port: UInt16 = try self.freePort()
        BajutsuZOrder.startIfEnabled(
            environment: ["BAJUTSU_ZORDER_PORT": String(port), "BAJUTSU_ZORDER_TOKEN": "secret"]
        )
        XCTAssertEqual(try self.status(port: port, token: "secret"), 200)
        XCTAssertEqual(try self.status(port: port, token: "wrong"), 401)
        XCTAssertEqual(try self.status(port: port, token: nil), 401)
    }

    internal func testItRefusesAPathItDoesNotServe() throws {
        let port: UInt16 = try self.freePort()
        BajutsuZOrder.startIfEnabled(
            environment: ["BAJUTSU_ZORDER_PORT": String(port), "BAJUTSU_ZORDER_TOKEN": "secret"]
        )
        XCTAssertEqual(try self.status(port: port, token: "secret", path: "/elements"), 404)
    }

    /// A reply to a peer that already hung up must not raise SIGPIPE, even on a socket that never got
    /// `SO_NOSIGPIPE` — the accept loop's `setsockopt` fails (EINVAL) on a peer that reset before it, so
    /// only the send's own `MSG_NOSIGNAL` covers that socket.
    ///
    /// Writing straight to a socket pair whose other end is closed reaches that path on every run rather
    /// than on the attempts where a reset wins a race. Without the flag this test does not fail — it kills
    /// the test process.
    internal func testAReplyToAClosedPeerDoesNotRaiseSigpipe() throws {
        var fds: [Int32] = [-1, -1]
        try XCTSkipIf(socketpair(AF_UNIX, SOCK_STREAM, 0, &fds) != 0, "no socket pair available")
        close(fds[1])
        defer { close(fds[0]) }

        ZOrderServer.sendAll(fds[0], Data("HTTP/1.1 400 Bad Request\r\n\r\n".utf8))
    }

    // MARK: - Helpers

    /// The HTTP status of one `/zorder` request, or nil when nothing is listening on *port*.
    private func status(port: UInt16, token: String?, path: String = "/zorder") throws -> Int? {
        var request: URLRequest = .init(url: try XCTUnwrap(URL(string: "http://127.0.0.1:\(port)\(path)")))
        request.timeoutInterval = 5
        if let token { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        let done: XCTestExpectation = self.expectation(description: "responded")
        var code: Int?
        let task: URLSessionDataTask = URLSession.shared.dataTask(with: request) { _, response, _ in
            code = (response as? HTTPURLResponse)?.statusCode
            done.fulfill()
        }
        task.resume()
        self.wait(for: [done], timeout: 10)
        return code
    }

    /// An ephemeral loopback port, closed again so the responder can bind it.
    private func freePort() throws -> UInt16 {
        let descriptor: Int32 = socket(AF_INET, SOCK_STREAM, 0)
        try XCTSkipIf(descriptor < 0, "no socket available")
        defer { close(descriptor) }
        var addr: sockaddr_in = .init()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = 0
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")
        let bound: Int32 = withUnsafePointer(to: &addr) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { address in
                Darwin.bind(descriptor, address, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        try XCTSkipIf(bound != 0, "could not bind a loopback port")
        var assigned: sockaddr_in = .init()
        var length: socklen_t = .init(MemoryLayout<sockaddr_in>.size)
        _ = withUnsafeMutablePointer(to: &assigned) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) { address in
                getsockname(descriptor, address, &length)
            }
        }
        return assigned.sin_port.bigEndian
    }

    deinit {
        // XCTest requires no teardown of the instance itself.
    }
}
