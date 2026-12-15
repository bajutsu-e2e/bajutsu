import Foundation
import XCTest
@testable import BajutsuRunner

/// The runner answers only the host that spawned it: loopback is not isolated between apps, and
/// the routes behind the gate drive the whole device.
final class RunnerAuthTests: XCTestCase {
    private func request(_ method: String, _ path: String, bearer: String?) -> HTTPRequest {
        HTTPRequest(method: method, path: path, body: nil, bearer: bearer)
    }

    func testItAdmitsOnlyTheTokenItWasStartedWith() {
        let auth = RunnerAuth(token: "secret")
        XCTAssertTrue(auth.admits(request("GET", "/elements", bearer: "secret")))
        XCTAssertFalse(auth.admits(request("GET", "/elements", bearer: "wrong")))
        XCTAssertFalse(auth.admits(request("GET", "/elements", bearer: "secre")))
        XCTAssertFalse(auth.admits(request("GET", "/elements", bearer: "secrets")))
        XCTAssertFalse(auth.admits(request("GET", "/elements", bearer: "")))
        XCTAssertFalse(auth.admits(request("POST", "/tap", bearer: nil)))
    }

    func testHealthAloneNeedsNoToken() {
        let auth = RunnerAuth(token: "secret")
        XCTAssertTrue(auth.admits(request("GET", "/health", bearer: nil)))
        XCTAssertTrue(auth.admits(request("GET", "/health?x=1", bearer: nil)))
        // Only the read: nothing else may borrow the exemption by sharing the path or its prefix.
        XCTAssertFalse(auth.admits(request("POST", "/health", bearer: nil)))
        XCTAssertFalse(auth.admits(request("GET", "/healthz", bearer: nil)))
        XCTAssertFalse(auth.admits(request("GET", "/elements?/health", bearer: nil)))
    }

    func testARunnerStartedWithoutATokenAdmitsNothingButHealth() {
        for token in [nil, ""] as [String?] {
            let auth = RunnerAuth(token: token)
            XCTAssertTrue(auth.admits(request("GET", "/health", bearer: nil)))
            XCTAssertFalse(auth.admits(request("GET", "/elements", bearer: nil)))
            XCTAssertFalse(auth.admits(request("GET", "/elements", bearer: "")))
            XCTAssertFalse(auth.admits(request("GET", "/elements", bearer: "anything")))
        }
    }

    func testALiveServerRefusesARequestWithoutTheToken() throws {
        let provider = FakeElementProvider()
        let server = RunnerServer(provider: provider, token: "secret")
        let port = try server.start()
        defer { server.stop() }

        XCTAssertEqual(HTTPTestClient.get(port: port, path: "/screen", token: nil).status, 401)
        XCTAssertEqual(HTTPTestClient.get(port: port, path: "/screen", token: "wrong").status, 401)
        // Off the main thread, which has to spin for the admitted operation's `DispatchQueue.main.sync`.
        let replied = XCTestExpectation(description: "the admitted request answered")
        var admitted: Int?
        DispatchQueue.global().async {
            admitted = HTTPTestClient.get(port: port, path: "/screen", token: "secret").status
            replied.fulfill()
        }
        wait(for: [replied], timeout: 10)
        XCTAssertEqual(admitted, 200)
        XCTAssertEqual(HTTPTestClient.get(port: port, path: "/health", token: nil).status, 200)
    }

    func testALiveServerWithoutATokenServesHealthOnly() throws {
        let server = RunnerServer(provider: FakeElementProvider(), token: nil)
        let port = try server.start()
        defer { server.stop() }

        XCTAssertEqual(HTTPTestClient.get(port: port, path: "/health", token: nil).status, 200)
        XCTAssertEqual(HTTPTestClient.get(port: port, path: "/screen", token: nil).status, 401)
        XCTAssertEqual(HTTPTestClient.get(port: port, path: "/screen", token: "secret").status, 401)
    }
}
