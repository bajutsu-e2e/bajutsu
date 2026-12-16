import Foundation
import XCTest

@testable import BajutsuRunner

/// The live server and its reference stack.
///
/// A second provider is scripted identically behind the legacy router. It is separate from the live
/// server's because each mints handles into its own `SnapshotStore`.
internal final class TransportHarness {
    internal struct Reply {
        internal let statusCode: Int
        internal let contentType: String?
        internal let body: Data
    }

    internal static let sample = ElementSnapshot(
        identifier: "submit",
        label: "Submit",
        value: "v",
        traits: ["button"],
        frame: (originX, originY, width, height),
        backingElement: NSObject()
    )

    private static let originX: Double = 10
    private static let originY: Double = 20
    private static let width: Double = 80
    private static let height: Double = 44
    private static let replyTimeout: TimeInterval = 5

    internal let provider: FakeElementProvider = .init()
    private let legacyProvider: FakeElementProvider = .init()
    internal private(set) var port: UInt16 = 0
    private lazy var server: RunnerServer = .init(provider: self.provider, token: HTTPTestClient.token)
    private lazy var legacyRouter: Router = .init(provider: self.legacyProvider)

    internal func start() throws {
        self.port = try self.server.start()
    }

    internal func stop() {
        self.server.stop()
    }

    /// Script both stacks alike, so the request's path through the runner is the only difference.
    internal func script(_ apply: (FakeElementProvider) -> Void) {
        apply(self.provider)
        apply(self.legacyProvider)
    }

    internal func wire(_ method: String, _ path: String, json: JSONObject?) throws -> Reply {
        var request: URLRequest = .init(url: try XCTUnwrap(URL(string: "http://127.0.0.1:\(self.port)\(path)")))
        request.httpMethod = method
        request.setValue("Bearer \(HTTPTestClient.token)", forHTTPHeaderField: "Authorization")
        if let json {
            request.setValue("application/json", forHTTPHeaderField: "Content-Type")
            request.httpBody = try JSONSerialization.data(withJSONObject: json)
        }
        return try self.send(request)
    }

    internal func wire(_ method: String, _ path: String) throws -> Reply {
        try self.wire(method, path, json: nil)
    }

    internal func send(_ request: URLRequest) throws -> Reply {
        let arrived = XCTestExpectation(description: "\(request.httpMethod ?? "") \(request.url?.path ?? "")")
        var reply: Reply?
        URLSession.shared.dataTask(with: request) { data, response, _ in
            if let http = response as? HTTPURLResponse {
                reply = Reply(
                    statusCode: http.statusCode,
                    contentType: http.value(forHTTPHeaderField: "Content-Type"),
                    body: data ?? Data()
                )
            }
            arrived.fulfill()
        }
        .resume()
        // A timeout leaves `reply` nil, which the unwrap below reports.
        _ = XCTWaiter.wait(for: [arrived], timeout: Self.replyTimeout)
        return try XCTUnwrap(reply, "the runner returned no HTTP response")
    }

    internal func reference(_ method: String, _ path: String, json: JSONObject?) throws -> Reply {
        let body: Data? = try json.map { try JSONSerialization.data(withJSONObject: $0) }
        let response: HTTPResponse = self.legacyRouter.handle(HTTPRequest(method: method, path: path, body: body))
        return Reply(
            statusCode: response.statusCode,
            contentType: response.contentType,
            body: response.body
        )
    }

    internal func reference(_ method: String, _ path: String) throws -> Reply {
        try self.reference(method, path, json: nil)
    }

    internal func assertSame(_ live: Reply, _ legacy: Reply, _ what: String) throws {
        try self.assertSame(live, legacy, what, ignoringKeys: [])
    }

    /// Compare a live reply against the legacy one on everything the driver can observe.
    ///
    /// The body is compared as decoded JSON rather than as bytes, because `JSONSerialization` and
    /// `JSONEncoder` do not agree on key order and order is not part of the contract. The content
    /// type is compared on its media type alone, for the reason
    /// `testJSONRepliesGainACharsetParameter` records.
    internal func assertSame(
        _ live: Reply,
        _ legacy: Reply,
        _ what: String,
        ignoringKeys: Set<String>,
        // The default arguments capture the caller's location, so a failure points at it.
        file: StaticString = #filePath,  // swiftlint:disable:this discouraged_default_parameter
        line: UInt = #line  // swiftlint:disable:this discouraged_default_parameter
    ) throws {
        XCTAssertEqual(live.statusCode, legacy.statusCode, "\(what): status code", file: file, line: line)
        XCTAssertEqual(
            self.mediaType(live.contentType),
            self.mediaType(legacy.contentType),
            "\(what): content type",
            file: file,
            line: line
        )
        let liveBody: NSMutableDictionary? =
            try JSONSerialization.jsonObject(
                with: live.body,
                options: [.mutableContainers]
            ) as? NSMutableDictionary
        let legacyBody: NSMutableDictionary? =
            try JSONSerialization.jsonObject(
                with: legacy.body,
                options: [.mutableContainers]
            ) as? NSMutableDictionary
        for key in ignoringKeys {
            liveBody?.removeObject(forKey: key)
            legacyBody?.removeObject(forKey: key)
        }
        XCTAssertEqual(liveBody, legacyBody, "\(what): reply body", file: file, line: line)
    }

    internal func mediaType(_ header: String?) -> String? {
        header?.split(separator: ";").first.map { $0.trimmingCharacters(in: .whitespaces).lowercased() }
    }

    /// A handle minted by each stack's own `/elements`, since each keys into its own store.
    internal func handles() throws -> (live: String, legacy: String) {
        (
            try self.firstHandle(of: try self.wire("GET", "/elements")),
            try self.firstHandle(of: try self.reference("GET", "/elements"))
        )
    }

    internal func alertHandles() throws -> (live: String, legacy: String) {
        (
            try self.firstHandle(of: try self.wire("POST", "/systemAlert/query", json: [:])),
            try self.firstHandle(of: try self.reference("POST", "/systemAlert/query", json: [:]))
        )
    }

    internal func firstHandle(of reply: Reply) throws -> String {
        let json: [String: Any] = try XCTUnwrap(JSONSerialization.jsonObject(with: reply.body) as? JSONObject)
        let elements: [[String: Any]] = try XCTUnwrap(json["elements"] as? [JSONObject])
        return try XCTUnwrap(elements.first?["handle"] as? String)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
