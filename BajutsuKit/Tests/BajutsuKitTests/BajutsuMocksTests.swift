import Foundation
import XCTest

@testable import BajutsuKit

/// Unit tests for the deterministic request-matching / mock-parsing logic — the part of
/// BajutsuKit that is pure Foundation and needs no Simulator (so it runs in `swift test`
/// on a plain macOS runner, mirroring how the Python core's gate needs no device).
internal final class BajutsuMocksTests: XCTestCase {
    private func request(
        _ method: String,
        _ urlString: String
    ) throws -> URLRequest {
        var req: URLRequest = .init(url: try XCTUnwrap(URL(string: urlString)))
        req.httpMethod = method
        return req
    }

    private func rule(
        method: String? = nil,
        url: String? = nil,
        urlMatches: String? = nil,
        path: String? = nil,
        pathMatches: String? = nil,
        bodyMatches: String? = nil
    ) -> BajutsuMockRule {
        BajutsuMockRule(
            method: method,
            url: url,
            urlMatches: urlMatches,
            path: path,
            pathMatches: pathMatches,
            bodyMatches: bodyMatches,
            status: 200,
            headers: [:],
            body: Data(),
            delaySeconds: 0
        )
    }

    internal func testMethodAndExactPathMatch() throws {
        let subject: BajutsuMockRule = self.rule(method: "get", path: "/api/users")
        XCTAssertTrue(subject.matches(try self.request("GET", "https://example.com/api/users"), body: nil))
        // Method is compared case-insensitively, path exactly.
        XCTAssertFalse(subject.matches(try self.request("POST", "https://example.com/api/users"), body: nil))
        XCTAssertFalse(subject.matches(try self.request("GET", "https://example.com/api/users/1"), body: nil))
    }

    internal func testUrlAndPathRegexMatch() throws {
        let subject: BajutsuMockRule = self.rule(urlMatches: "users/[0-9]+", pathMatches: "^/api/")
        XCTAssertTrue(subject.matches(try self.request("GET", "https://example.com/api/users/42"), body: nil))
        XCTAssertFalse(subject.matches(try self.request("GET", "https://example.com/api/posts/42"), body: nil))
    }

    internal func testBodyMatchAgainstRequestBody() throws {
        let subject: BajutsuMockRule = self.rule(bodyMatches: "\"token\"")
        let matching: Data = .init("{\"token\":\"abc\"}".utf8)
        let other: Data = .init("{\"other\":1}".utf8)
        XCTAssertTrue(subject.matches(try self.request("POST", "https://example.com/login"), body: matching))
        XCTAssertFalse(subject.matches(try self.request("POST", "https://example.com/login"), body: other))
    }

    internal func testLoadParsesEnvAndFirstMatchWins() throws {
        let json: String = """
            [
              {"match": {"path": "/a"}, "respond": {"status": 201, "body": "first"}},
              {"match": {"path": "/a"}, "respond": {"status": 202, "body": "second"}}
            ]
            """
        let mocks: BajutsuMocks = .init()
        mocks.load(["BAJUTSU_MOCKS": json])
        XCTAssertEqual(mocks.rules.count, 2)

        let stub: BajutsuMockRule? = mocks.stub(for: try self.request("GET", "https://example.com/a"), body: nil)
        XCTAssertEqual(stub?.status, 201)
        XCTAssertEqual(stub.flatMap { String(bytes: $0.body, encoding: .utf8) }, "first")

        XCTAssertNil(mocks.stub(for: try self.request("GET", "https://example.com/b"), body: nil))
    }

    internal func testReplaceSwapsTheWholeTableRatherThanMerging() throws {
        let mocks: BajutsuMocks = .init()
        mocks.load(["BAJUTSU_MOCKS": #"[{"match": {"path": "/a"}, "respond": {"status": 201}}]"#])
        mocks.replace(with: [["match": ["path": "/b"], "respond": ["status": 503]]])
        XCTAssertNil(mocks.stub(for: try self.request("GET", "https://example.com/a"), body: nil))
        XCTAssertEqual(mocks.stub(for: try self.request("GET", "https://example.com/b"), body: nil)?.status, 503)

        mocks.replace(with: [])
        XCTAssertTrue(mocks.rules.isEmpty)
    }

    internal func testLoadIgnoresMissingOrMalformedEnv() {
        let mocks: BajutsuMocks = .init()
        mocks.load([:])
        XCTAssertTrue(mocks.rules.isEmpty)
        mocks.load(["BAJUTSU_MOCKS": "not json"])
        XCTAssertTrue(mocks.rules.isEmpty)
    }

    deinit {
        // XCTest requires no teardown of the instance itself.
    }
}
