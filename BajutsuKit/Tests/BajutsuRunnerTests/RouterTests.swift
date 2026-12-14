import Foundation
import XCTest

@testable import BajutsuRunner

internal final class RouterTests: XCTestCase {
    // MARK: - /health

    internal func testHealthReturnsReady() {
        let response: HTTPResponse = makeRouter().handle(HTTPRequest(method: "GET", path: "/health", body: nil))
        let json: JSONObject? = parseJSON(response)
        XCTAssertEqual(json?["status"] as? String, "ready")
    }

    // MARK: - /screen

    internal func testScreenReturnsTheProviderSize() {
        // GET /screen reports the device screen size for the `scroll` viewport (BE-0326).
        let provider = FakeElementProvider()
        provider.screenSizeValue = (width: 393, height: 852)
        let response: HTTPResponse = makeRouter(provider).handle(HTTPRequest(method: "GET", path: "/screen", body: nil))
        let json: JSONObject? = parseJSON(response)
        XCTAssertEqual(json?["width"] as? Double, 393)
        XCTAssertEqual(json?["height"] as? Double, 852)
    }

    // MARK: - /elements

    internal func testElementsReturnsSnapshotWithHandles() {
        let provider = FakeElementProvider()
        let backing = NSObject()
        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "home.title",
                label: "Home",
                value: nil,
                traits: ["staticText"],
                frame: (10, 20, 100, 44),
                backingElement: backing
            )
        ]
        let router: Router = makeRouter(provider)
        let response: HTTPResponse = router.handle(HTTPRequest(method: "GET", path: "/elements", body: nil))
        let json: JSONObject? = parseJSON(response)
        XCTAssertEqual(json?["status"] as? String, "ok")

        guard let elements = json?["elements"] as? [JSONObject],
            let first = elements.first
        else {
            XCTFail("expected elements array")
            return
        }
        XCTAssertEqual(first["identifier"] as? String, "home.title")
        XCTAssertEqual(first["label"] as? String, "Home")
        XCTAssertNil(first["value"] as? String)
        XCTAssertEqual(first["traits"] as? [String], ["staticText"])
        XCTAssertEqual(first["frame"] as? [Double], [10, 20, 100, 44])
        XCTAssertNotNil(first["handle"] as? String)
    }

    internal func testElementsReportsEmptyWhenTheSnapshotRaisesAnException() {
        // The read-path guard: an `app.snapshot()` that raises while the UI is in flux must not abort
        // the resident runner. The Router catches it and answers an empty screen (the run then fails
        // loudly downstream when nothing resolves), never a crash → connection refused.
        let provider = FakeElementProvider()
        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "home.title",
                label: "Home",
                value: nil,
                traits: ["staticText"],
                frame: (0, 0, 10, 10),
                backingElement: NSObject()
            )
        ]
        provider.queryRaises = NSException(
            name: .internalInconsistencyException,
            reason: "snapshot failed while UI in flux",
            userInfo: nil
        )
        let router: Router = makeRouter(provider)

        let response: HTTPResponse = router.handle(HTTPRequest(method: "GET", path: "/elements", body: nil))
        let json: JSONObject? = parseJSON(response)
        XCTAssertEqual(json?["status"] as? String, "ok")
        XCTAssertEqual((json?["elements"] as? [JSONObject])?.count, 0)  // empty screen, not a crash
    }

    // MARK: - /tap

    internal func testTapWithValidHandleCallsProvider() throws {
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
        let router: Router = makeRouter(provider)

        let elemResponse: HTTPResponse = router.handle(HTTPRequest(method: "GET", path: "/elements", body: nil))
        let elemJSON: JSONObject? = parseJSON(elemResponse)
        let elements: JSONArray? = elemJSON?["elements"] as? [JSONObject]
        let handle: String? = elements?.first?["handle"] as? String
        XCTAssertNotNil(handle)

        let tapBody: Data = try JSONSerialization.data(withJSONObject: ["handle": try XCTUnwrap(handle)])
        let tapResponse: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/tap", body: tapBody))
        let tapJSON: JSONObject? = parseJSON(tapResponse)
        XCTAssertEqual(tapJSON?["status"] as? String, "ok")
        XCTAssertEqual(provider.tapCalls.count, 1)
        XCTAssertIdentical(provider.tapCalls[0].backingElement, backing)
        XCTAssertEqual(provider.tapCalls[0].taps, 1)
    }

    internal func testTapWithStaleHandleReturnsStale() throws {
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

        let tapBody: Data = try JSONSerialization.data(withJSONObject: ["handle": try XCTUnwrap(handle)])
        let tapResponse: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/tap", body: tapBody))
        XCTAssertEqual(parseJSON(tapResponse)?["status"] as? String, "stale")
        XCTAssertEqual(provider.tapCalls.count, 0)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
