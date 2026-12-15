import Darwin
import Foundation
import XCTest

@testable import BajutsuKit

/// The WebView bridge answers only the host that launched this run: it reads field values and
/// types into the page, and iOS loopback is not isolated between apps.
final class BajutsuWebViewAuthTests: XCTestCase {
    override func tearDown() {
        BajutsuWebView.stop()
        super.tearDown()
    }

    func testItStaysOffWithoutAPort() throws {
        let port = try freePort()
        BajutsuWebView.startIfEnabled(environment: ["BAJUTSU_WEBVIEW_TOKEN": "t"])
        XCTAssertNil(status(port: port, token: "t"), "nothing should be listening")
    }

    func testItAnswersOnlyTheTokenItWasLaunchedWith() throws {
        let port = try freePort()
        BajutsuWebView.startIfEnabled(
            environment: ["BAJUTSU_WEBVIEW_PORT": String(port), "BAJUTSU_WEBVIEW_TOKEN": "secret"])
        XCTAssertEqual(status(port: port, token: "secret"), 200)
        XCTAssertEqual(status(port: port, token: "wrong"), 401)
        XCTAssertEqual(status(port: port, token: "secrets"), 401)
        XCTAssertEqual(status(port: port, token: nil), 401)
    }

    func testEveryRouteIsBehindTheToken() throws {
        let port = try freePort()
        BajutsuWebView.startIfEnabled(
            environment: ["BAJUTSU_WEBVIEW_PORT": String(port), "BAJUTSU_WEBVIEW_TOKEN": "secret"])
        XCTAssertEqual(status(port: port, token: nil, path: "/webview/dom?id=w"), 401)
        for path in ["/webview/tap", "/webview/type", "/webview/scroll"] {
            XCTAssertEqual(status(port: port, token: nil, path: path, body: "{}"), 401, path)
        }
        XCTAssertEqual(status(port: port, token: nil, path: "/nowhere"), 401)
    }

    /// A host from before the token names a port and no secret: the bridge refuses it, with or
    /// without a credential, instead of serving an open listener.
    func testItRefusesEveryRequestWhenLaunchedWithoutAToken() throws {
        for launch in [[:], ["BAJUTSU_WEBVIEW_TOKEN": ""]] as [[String: String]] {
            let port = try freePort()
            BajutsuWebView.startIfEnabled(
                environment: launch.merging(["BAJUTSU_WEBVIEW_PORT": String(port)]) { $1 })
            XCTAssertEqual(status(port: port, token: nil), 401)
            XCTAssertEqual(status(port: port, token: ""), 401)
            XCTAssertEqual(status(port: port, token: "anything"), 401)
            BajutsuWebView.stop()
        }
    }

    /// A client that connects and never sends a request must not hold the single-threaded accept
    /// loop: the next caller is still answered once the stalled read times out.
    func testASilentClientDoesNotWedgeTheBridge() throws {
        let port = try freePort()
        BajutsuWebView.startIfEnabled(
            environment: ["BAJUTSU_WEBVIEW_PORT": String(port), "BAJUTSU_WEBVIEW_TOKEN": "secret"])
        let silent = socket(AF_INET, SOCK_STREAM, 0)
        try XCTSkipIf(silent < 0, "no socket available")
        defer { close(silent) }
        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = port.bigEndian
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")
        let connected = withUnsafePointer(to: &addr) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                Darwin.connect(silent, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        XCTAssertEqual(connected, 0)

        XCTAssertEqual(status(port: port, token: "secret"), 200)
    }

    /// As `BajutsuZOrderTests`' twin: without `MSG_NOSIGNAL` this does not fail, it kills the test
    /// process.
    func testAReplyToAClosedPeerDoesNotRaiseSigpipe() throws {
        var fds: [Int32] = [-1, -1]
        try XCTSkipIf(socketpair(AF_UNIX, SOCK_STREAM, 0, &fds) != 0, "no socket pair available")
        close(fds[1])
        defer { close(fds[0]) }

        _BridgeServer._sendAll(fds[0], Data("HTTP/1.1 400 Bad Request\r\n\r\n".utf8))
    }

    // MARK: - Helpers

    /// The HTTP status of one request, or nil when nothing is listening on *port*.
    private func status(
        port: UInt16, token: String?, path: String = "/health", body: String? = nil
    ) -> Int? {
        var request = URLRequest(url: URL(string: "http://127.0.0.1:\(port)\(path)")!)
        request.timeoutInterval = 5
        if let body {
            request.httpMethod = "POST"
            request.httpBody = Data(body.utf8)
        }
        if let token { request.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization") }
        let done = expectation(description: "responded")
        var code: Int?
        URLSession.shared.dataTask(with: request) { _, response, _ in
            code = (response as? HTTPURLResponse)?.statusCode
            done.fulfill()
        }.resume()
        wait(for: [done], timeout: 10)
        return code
    }

    /// An ephemeral loopback port, closed again so the bridge can bind it.
    private func freePort() throws -> UInt16 {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        try XCTSkipIf(fd < 0, "no socket available")
        defer { close(fd) }
        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = 0
        addr.sin_addr.s_addr = inet_addr("127.0.0.1")
        let bound = withUnsafePointer(to: &addr) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                Darwin.bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        try XCTSkipIf(bound != 0, "could not bind a loopback port")
        var assigned = sockaddr_in()
        var length = socklen_t(MemoryLayout<sockaddr_in>.size)
        _ = withUnsafeMutablePointer(to: &assigned) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                getsockname(fd, $0, &length)
            }
        }
        return assigned.sin_port.bigEndian
    }
}
