import Foundation
import XCTest

@testable import BajutsuRunner

/// The runner answers only the host that spawned it: loopback is not isolated between apps, and
/// the routes behind the gate drive the whole device.
internal final class RunnerAuthTests: XCTestCase {
    private func request(_ method: String, _ path: String, bearer: String?) -> HTTPRequest {
        HTTPRequest(method: method, path: path, body: nil, bearer: bearer)
    }

    internal func testItAdmitsOnlyTheTokenItWasStartedWith() {
        let auth = RunnerAuth(token: "secret")
        XCTAssertTrue(auth.admits(self.request("GET", "/elements", bearer: "secret")))
        XCTAssertFalse(auth.admits(self.request("GET", "/elements", bearer: "wrong")))
        XCTAssertFalse(auth.admits(self.request("GET", "/elements", bearer: "secre")))
        XCTAssertFalse(auth.admits(self.request("GET", "/elements", bearer: "secrets")))
        XCTAssertFalse(auth.admits(self.request("GET", "/elements", bearer: "")))
        XCTAssertFalse(auth.admits(self.request("POST", "/tap", bearer: nil)))
    }

    internal func testHealthAloneNeedsNoToken() {
        let auth = RunnerAuth(token: "secret")
        XCTAssertTrue(auth.admits(self.request("GET", "/health", bearer: nil)))
        XCTAssertTrue(auth.admits(self.request("GET", "/health?x=1", bearer: nil)))
        // Only the read: nothing else may borrow the exemption by sharing the path or its prefix.
        XCTAssertFalse(auth.admits(self.request("POST", "/health", bearer: nil)))
        XCTAssertFalse(auth.admits(self.request("GET", "/healthz", bearer: nil)))
        XCTAssertFalse(auth.admits(self.request("GET", "/elements?/health", bearer: nil)))
    }

    internal func testARunnerStartedWithoutATokenAdmitsNothingButHealth() {
        for token in [nil, ""] as [String?] {
            let auth = RunnerAuth(token: token)
            XCTAssertTrue(auth.admits(self.request("GET", "/health", bearer: nil)))
            XCTAssertFalse(auth.admits(self.request("GET", "/elements", bearer: nil)))
            XCTAssertFalse(auth.admits(self.request("GET", "/elements", bearer: "")))
            XCTAssertFalse(auth.admits(self.request("GET", "/elements", bearer: "anything")))
        }
    }

    internal func testALiveServerRefusesARequestWithoutTheToken() throws {
        let provider = FakeElementProvider()
        let server = RunnerServer(provider: provider, token: "secret")
        let port: UInt16 = try server.start()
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
        self.wait(for: [replied], timeout: 10)
        XCTAssertEqual(admitted, 200)
        XCTAssertEqual(HTTPTestClient.get(port: port, path: "/health", token: nil).status, 200)
    }

    internal func testALiveServerWithoutATokenServesHealthOnly() throws {
        let server = RunnerServer(provider: FakeElementProvider(), token: nil)
        let port: UInt16 = try server.start()
        defer { server.stop() }

        XCTAssertEqual(HTTPTestClient.get(port: port, path: "/health", token: nil).status, 200)
        XCTAssertEqual(HTTPTestClient.get(port: port, path: "/screen", token: nil).status, 401)
        XCTAssertEqual(HTTPTestClient.get(port: port, path: "/screen", token: "secret").status, 401)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
