import Foundation
import XCTest

@testable import BajutsuRunner

internal final class RouterElementActionTests: XCTestCase {
    internal func testIsHittableWithValidHandleCallsProviderAndReportsOk() throws {
        let provider = FakeElementProvider()
        let backing = NSObject()
        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "ok",
                label: "OK",
                value: nil,
                traits: ["button"],
                frame: (0, 0, 10, 10),
                backingElement: backing
            )
        ]
        provider.isHittableResult = .ok
        let router: Router = makeRouter(provider)

        let elemResponse: HTTPResponse = router.handle(HTTPRequest(method: "GET", path: "/elements", body: nil))
        let handle: String? = (parseJSON(elemResponse)?["elements"] as? [JSONObject])?.first?["handle"] as? String
        XCTAssertNotNil(handle)

        let body: Data = try JSONSerialization.data(withJSONObject: ["handle": try XCTUnwrap(handle)])
        let response: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/isHittable", body: body))
        XCTAssertEqual(parseJSON(response)?["status"] as? String, "ok")
        XCTAssertEqual(provider.isHittableCalls.count, 1)
        XCTAssertIdentical(provider.isHittableCalls[0], backing)
    }

    internal func testIsHittableReportsNotHittableWhenCovered() throws {
        let provider = FakeElementProvider()
        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "ok",
                label: nil,
                value: nil,
                traits: ["button"],
                frame: (0, 0, 10, 10),
                backingElement: NSObject()
            )
        ]
        provider.isHittableResult = .notHittable
        let router: Router = makeRouter(provider)

        let elemResponse: HTTPResponse = router.handle(HTTPRequest(method: "GET", path: "/elements", body: nil))
        let handle: String? = (parseJSON(elemResponse)?["elements"] as? [JSONObject])?.first?["handle"] as? String
        XCTAssertNotNil(handle)

        let body: Data = try JSONSerialization.data(withJSONObject: ["handle": try XCTUnwrap(handle)])
        let response: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/isHittable", body: body))
        XCTAssertEqual(parseJSON(response)?["status"] as? String, "not-hittable")
    }

    internal func testIsHittableWithStaleHandleReturnsStale() throws {
        let provider = FakeElementProvider()
        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "a",
                label: nil,
                value: nil,
                traits: [],
                frame: (0, 0, 1, 1),
                backingElement: NSObject()
            )
        ]
        let router: Router = makeRouter(provider)

        let first: HTTPResponse = router.handle(HTTPRequest(method: "GET", path: "/elements", body: nil))
        let handle: String? = (parseJSON(first)?["elements"] as? [JSONObject])?.first?["handle"] as? String
        XCTAssertNotNil(handle)

        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "b",
                label: nil,
                value: nil,
                traits: [],
                frame: (0, 0, 1, 1),
                backingElement: NSObject()
            )
        ]
        _ = router.handle(HTTPRequest(method: "GET", path: "/elements", body: nil))

        let body: Data = try JSONSerialization.data(withJSONObject: ["handle": try XCTUnwrap(handle)])
        let response: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/isHittable", body: body))
        XCTAssertEqual(parseJSON(response)?["status"] as? String, "stale")
        XCTAssertEqual(provider.isHittableCalls.count, 0)
    }

    internal func testIsHittableWithUnknownHandleReturnsNotFound() throws {
        let provider = FakeElementProvider()
        let router: Router = makeRouter(provider)
        let body: Data = try JSONSerialization.data(withJSONObject: ["handle": "bogus-handle"])
        let response: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/isHittable", body: body))
        XCTAssertEqual(parseJSON(response)?["status"] as? String, "not-found")
    }

    internal func testIsHittableMissingHandleReturns400() throws {
        let provider = FakeElementProvider()
        let router: Router = makeRouter(provider)
        let body: Data = try JSONSerialization.data(withJSONObject: [String: Any]())
        let response: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/isHittable", body: body))
        XCTAssertEqual(response.statusCode, 400)
    }

    internal func testTapReportsStaleWhenTheInteractionRaisesAnException() throws {
        // The runner-survival guard: XCUITest raises an NSException when an element vanishes mid-tap
        // ("No matches found"). Uncaught it would abort the resident runner; the Router must catch it
        // and answer "stale" (so the Python side re-resolves and retries) rather than let it escape.
        let provider = FakeElementProvider()
        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "ok",
                label: nil,
                value: nil,
                traits: ["button"],
                frame: (0, 0, 10, 10),
                backingElement: NSObject()
            )
        ]
        provider.tapRaises = NSException(
            name: .internalInconsistencyException,
            reason: "No matches found for Element at index 2",
            userInfo: nil
        )
        let router: Router = makeRouter(provider)

        let elemResponse: HTTPResponse = router.handle(HTTPRequest(method: "GET", path: "/elements", body: nil))
        let handle: String? = (parseJSON(elemResponse)?["elements"] as? [JSONObject])?.first?["handle"] as? String
        let tapBody: Data = try JSONSerialization.data(withJSONObject: ["handle": try XCTUnwrap(handle)])

        let tapResponse: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/tap", body: tapBody))
        XCTAssertEqual(parseJSON(tapResponse)?["status"] as? String, "stale")
        XCTAssertEqual(provider.tapCalls.count, 1)  // the interaction was attempted, then caught
    }

    internal func testTapWithDoubleTapPassesTapsCount() throws {
        let provider = FakeElementProvider()
        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "ok",
                label: nil,
                value: nil,
                traits: [],
                frame: (0, 0, 1, 1),
                backingElement: NSObject()
            )
        ]
        let router: Router = makeRouter(provider)

        let elemResponse: HTTPResponse = router.handle(HTTPRequest(method: "GET", path: "/elements", body: nil))
        let handle: String? = (parseJSON(elemResponse)?["elements"] as? [JSONObject])?.first?["handle"] as? String

        let tapBody: Data = try JSONSerialization.data(withJSONObject: ["handle": try XCTUnwrap(handle), "taps": 2])
        _ = router.handle(HTTPRequest(method: "POST", path: "/tap", body: tapBody))
        XCTAssertEqual(provider.tapCalls.first?.taps, 2)
    }

    internal func testTapWithDurationPassesLongPress() throws {
        let provider = FakeElementProvider()
        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "ok",
                label: nil,
                value: nil,
                traits: [],
                frame: (0, 0, 1, 1),
                backingElement: NSObject()
            )
        ]
        let router: Router = makeRouter(provider)

        let elemResponse: HTTPResponse = router.handle(HTTPRequest(method: "GET", path: "/elements", body: nil))
        let handle: String? = (parseJSON(elemResponse)?["elements"] as? [JSONObject])?.first?["handle"] as? String

        let tapBody: Data = try JSONSerialization.data(withJSONObject: [
            "handle": try XCTUnwrap(handle), "duration": 1.5,
        ])
        _ = router.handle(HTTPRequest(method: "POST", path: "/tap", body: tapBody))
        XCTAssertEqual(provider.tapCalls.first?.duration, 1.5)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
