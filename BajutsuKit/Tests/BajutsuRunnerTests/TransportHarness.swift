import Foundation
import XCTest

@testable import BajutsuRunner

/// The live server over a scripted provider, and the helpers that read its replies.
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

    /// The keys a tap reply folds in from the interruption drain (BE-0407 Unit 6).
    ///
    /// `TapDrainFoldTests` pins the fold itself, so the reply fixtures leave these out.
    internal static let drainFoldKeys: Set<String> = [
        "labels", "unmatched", "banners", "tappedAlerts", "tappedSurfaces", "unidentified",
        "gaveUp", "tappedSynthesisIds", "bannerSynthesisIds",
    ]

    internal let provider: FakeElementProvider = .init()
    internal private(set) var port: UInt16 = 0
    private lazy var server: RunnerServer = .init(provider: self.provider, token: HTTPTestClient.token)

    internal func start() throws {
        self.port = try self.server.start()
    }

    internal func stop() {
        self.server.stop()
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

    internal func json(_ reply: Reply) throws -> JSONObject {
        try XCTUnwrap(JSONSerialization.jsonObject(with: reply.body) as? JSONObject)
    }

    /// Compare a JSON reply with its fixed fixture on everything the driver can observe.
    ///
    /// The body is compared as decoded JSON rather than as bytes, because key order is not part of
    /// the contract. Which keys exist, and what they hold, is compared exactly.
    internal func assertReply(
        _ reply: Reply,
        _ statusCode: Int,
        _ expected: JSONObject,
        // The default arguments capture the caller's location, so a failure points at it.
        ignoringKeys: Set<String> = [],  // swiftlint:disable:this discouraged_default_parameter
        file: StaticString = #filePath,  // swiftlint:disable:this discouraged_default_parameter
        line: UInt = #line  // swiftlint:disable:this discouraged_default_parameter
    ) throws {
        XCTAssertEqual(reply.statusCode, statusCode, "status code", file: file, line: line)
        XCTAssertEqual(self.mediaType(reply.contentType), "application/json", file: file, line: line)
        var body: JSONObject = try self.json(reply)
        for key in ignoringKeys {
            body[key] = nil
        }
        // `[String: Any]` is not `Equatable`; the bridged dictionary compares decoded JSON by value.
        // swiftlint:disable:next legacy_objc_type
        XCTAssertEqual(body as NSDictionary, expected as NSDictionary, "reply body", file: file, line: line)
    }

    /// Compare an element-list reply, whose handles are asserted present and then set aside.
    internal func assertElements(
        _ reply: Reply,
        _ expected: [JSONObject],
        // The default arguments capture the caller's location, so a failure points at it.
        file: StaticString = #filePath,  // swiftlint:disable:this discouraged_default_parameter
        line: UInt = #line  // swiftlint:disable:this discouraged_default_parameter
    ) throws {
        let success: Int = 200
        XCTAssertEqual(reply.statusCode, success, "status code", file: file, line: line)
        var body: JSONObject = try self.json(reply)
        var elements: [JSONObject] = try XCTUnwrap(body["elements"] as? [JSONObject], file: file, line: line)
        for index in elements.indices {
            let handle: Any? = elements[index].removeValue(forKey: "handle")
            XCTAssertFalse((handle as? String ?? "").isEmpty, "handle", file: file, line: line)
        }
        body["elements"] = elements
        let fixture: JSONObject = ["status": "ok", "elements": expected]
        // `[String: Any]` is not `Equatable`; the bridged dictionary compares decoded JSON by value.
        // swiftlint:disable:next legacy_objc_type
        XCTAssertEqual(body as NSDictionary, fixture as NSDictionary, "reply body", file: file, line: line)
    }

    internal func mediaType(_ header: String?) -> String? {
        header?.split(separator: ";").first.map { $0.trimmingCharacters(in: .whitespaces).lowercased() }
    }

    /// A handle minted by `/elements`.
    internal func handle() throws -> String {
        try self.firstHandle(of: try self.wire("GET", "/elements"))
    }

    /// A handle minted by `/systemAlert/query`.
    internal func alertHandle() throws -> String {
        try self.firstHandle(of: try self.wire("POST", "/systemAlert/query", json: [:]))
    }

    private func firstHandle(of reply: Reply) throws -> String {
        let elements: [JSONObject] = try XCTUnwrap(try self.json(reply)["elements"] as? [JSONObject])
        return try XCTUnwrap(elements.first?["handle"] as? String)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
