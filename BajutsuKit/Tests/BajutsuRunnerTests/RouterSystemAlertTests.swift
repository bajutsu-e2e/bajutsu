import Foundation
import XCTest

@testable import BajutsuRunner

internal final class RouterSystemAlertTests: XCTestCase {
    // MARK: - /systemAlert (BE-0316)

    internal func testSystemAlertQueryReturnsButtonsWithHandles() {
        let provider = FakeElementProvider()
        provider.systemAlertButtons = [
            ElementSnapshot(
                identifier: nil,
                label: "Allow",
                value: nil,
                traits: ["button"],
                frame: (0, 0, 100, 44),
                backingElement: NSObject()
            ),
            ElementSnapshot(
                identifier: nil,
                label: "Don't Allow",
                value: nil,
                traits: ["button"],
                frame: (0, 44, 100, 44),
                backingElement: NSObject()
            ),
        ]
        let router: Router = makeRouter(provider)
        let response: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/systemAlert/query", body: nil))
        let json: JSONObject? = parseJSON(response)
        XCTAssertEqual(json?["status"] as? String, "ok")
        let elements: JSONArray? = json?["elements"] as? [JSONObject]
        XCTAssertEqual(elements?.count, 2)
        XCTAssertEqual(elements?.first?["label"] as? String, "Allow")
        XCTAssertNotNil(elements?.first?["handle"] as? String)
    }

    internal func testSystemAlertQueryEmptyWhenNoAlert() {
        let provider = FakeElementProvider()  // no buttons seeded → no alert up
        let router: Router = makeRouter(provider)
        let response: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/systemAlert/query", body: nil))
        XCTAssertEqual((parseJSON(response)?["elements"] as? [JSONObject])?.count, 0)
    }

    internal func testSystemAlertTapWithValidHandleCallsProvider() throws {
        let provider = FakeElementProvider()
        let backing = NSObject()
        provider.systemAlertButtons = [
            ElementSnapshot(
                identifier: nil,
                label: "Allow",
                value: nil,
                traits: ["button"],
                frame: (0, 0, 100, 44),
                backingElement: backing
            )
        ]
        let router: Router = makeRouter(provider)

        let queryResponse: HTTPResponse = router.handle(
            HTTPRequest(method: "POST", path: "/systemAlert/query", body: nil)
        )
        let handle: String? = (parseJSON(queryResponse)?["elements"] as? [JSONObject])?.first?["handle"] as? String
        XCTAssertNotNil(handle)

        let tapBody: Data = try JSONSerialization.data(withJSONObject: ["handle": try XCTUnwrap(handle)])
        let tapResponse: HTTPResponse = router.handle(
            HTTPRequest(method: "POST", path: "/systemAlert/tap", body: tapBody)
        )
        XCTAssertEqual(parseJSON(tapResponse)?["status"] as? String, "ok")
        XCTAssertEqual(provider.systemAlertTapCalls.count, 1)
        XCTAssertIdentical(provider.systemAlertTapCalls[0], backing)
    }

    internal func testSystemAlertTapWithUnknownHandleReturnsNotFound() throws {
        let router: Router = makeRouter()
        let tapBody: Data = try JSONSerialization.data(withJSONObject: ["handle": "h-never-issued"])
        let response: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/systemAlert/tap", body: tapBody))
        XCTAssertEqual(parseJSON(response)?["status"] as? String, "not-found")
    }

    internal func testSystemAlertTapMissingHandleReturns400() {
        let router: Router = makeRouter()
        let response: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/systemAlert/tap", body: nil))
        XCTAssertEqual(response.statusCode, 400)
    }

    // MARK: - /interruptionPolicy

    internal func testSetInterruptionPolicyMissingGovernsReturns400() throws {
        // `governs` decides whether a declined alert gets reported at all (BE-0406 Unit 2b), so a
        // missing value is rejected rather than silently defaulting to `false` — which would
        // reinstate, for this legacy transport alone, the unrecorded grant the field exists to close.
        let body: Data = try JSONSerialization.data(withJSONObject: ["rules": [[String: Any]]()])
        let response: HTTPResponse = makeRouter().handle(
            HTTPRequest(method: "POST", path: "/interruptionPolicy", body: body)
        )
        XCTAssertEqual(response.statusCode, 400)
    }

    internal func testSetInterruptionPolicyInvalidGovernsTypeReturns400() throws {
        let body: Data = try JSONSerialization.data(withJSONObject: ["rules": [[String: Any]](), "governs": "yes"])
        let response: HTTPResponse = makeRouter().handle(
            HTTPRequest(method: "POST", path: "/interruptionPolicy", body: body)
        )
        XCTAssertEqual(response.statusCode, 400)
    }

    // MARK: - unknown route

    internal func testUnknownRouteReturns404() {
        let response: HTTPResponse = makeRouter().handle(HTTPRequest(method: "GET", path: "/nope", body: nil))
        XCTAssertEqual(response.statusCode, 404)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
