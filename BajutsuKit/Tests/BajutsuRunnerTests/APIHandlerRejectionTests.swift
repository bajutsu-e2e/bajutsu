import Foundation
import XCTest

@testable import BajutsuRunner

/// The requests the runner refuses, over the live server.
internal final class APIHandlerRejectionTests: XCTestCase {
    private let harness: TransportHarness = .init()

    override internal func setUpWithError() throws {
        try super.setUpWithError()
        try self.harness.start()
    }

    override internal func tearDown() {
        self.harness.stop()
        super.tearDown()
    }

    internal func testUnknownPathIsA404() throws {
        try self.harness.assertReply(
            try self.harness.wire("GET", "/nope"),
            404,
            ["status": "error", "message": "unknown endpoint"]
        )
    }

    /// A known path reached by the wrong method resolves no route.
    internal func testKnownPathWithTheWrongMethodIsA404() throws {
        try self.harness.assertReply(
            try self.harness.wire("GET", "/tap"),
            404,
            ["status": "error", "message": "unknown endpoint"]
        )
    }

    internal func testNonPositiveCountIsRejected() throws {
        let expected: JSONObject = ["status": "error", "message": "missing or non-positive count"]
        try self.harness.assertReply(
            try self.harness.wire("POST", "/deleteText", json: ["count": 0]),
            400,
            expected
        )
        try self.harness.assertReply(
            try self.harness.wire("POST", "/pressKey", json: ["key": "Tab", "count": 0]),
            400,
            expected
        )
        XCTAssertTrue(self.harness.provider.deleteTextCalls.isEmpty)
        XCTAssertTrue(self.harness.provider.pressKeyCalls.isEmpty)
    }

    internal func testAKeyOutsideTheVocabularyIsRejected() throws {
        try self.harness.assertReply(
            try self.harness.wire("POST", "/pressKey", json: ["key": "F1", "count": 1]),
            400,
            ["status": "error", "message": "missing or unknown key"]
        )
        XCTAssertTrue(self.harness.provider.pressKeyCalls.isEmpty)
    }

    /// The driver reads only `status` from these, so the message is not pinned.
    internal func testAMalformedBodyIsRejectedAsAJSONError() throws {
        self.harness.provider.elementsToReturn = [TransportHarness.sample]
        let handle: String = try self.harness.handle()
        let requests: [(String, JSONObject)] = [
            ("/type", ["text": 42]),
            ("/type", ["value": "oops"]),
            ("/swipe", ["from": [10, 20]]),
            ("/isHittable", [:]),
            ("/systemAlert/tap", [:]),
            ("/gesture", ["kind": "pinch", "scale": 1.0]),
            ("/gesture", ["handle": handle, "scale": 1.0]),
            ("/gesture", ["handle": handle, "kind": "flick", "scale": 1.0]),
            ("/setPickerValue", ["value": "x"]),
            ("/setPickerValue", ["handle": handle]),
        ]
        for (path, body) in requests {
            let reply: TransportHarness.Reply = try self.harness.wire("POST", path, json: body)
            XCTAssertEqual(reply.statusCode, 400, "\(path) \(body)")
            let json: JSONObject = try self.harness.json(reply)
            XCTAssertEqual(json["status"] as? String, "error", "the driver decodes every reply as JSON")
            XCTAssertNotNil(json["message"] as? String)
        }
        XCTAssertTrue(self.harness.provider.typeCalls.isEmpty, "a rejected body must not reach the provider")
        XCTAssertTrue(self.harness.provider.swipeCalls.isEmpty)
        XCTAssertTrue(self.harness.provider.gestureCalls.isEmpty)
        XCTAssertTrue(self.harness.provider.setPickerValueCalls.isEmpty)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
