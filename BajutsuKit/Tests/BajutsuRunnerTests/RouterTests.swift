import Foundation
import XCTest

@testable import BajutsuRunner

internal final class RouterTests: XCTestCase {
    private func makeRouter(_ provider: FakeElementProvider = FakeElementProvider()) -> Router {
        Router(provider: provider)
    }

    private func parseJSON(_ response: HTTPResponse) -> [String: Any]? {
        try? JSONSerialization.jsonObject(with: response.body) as? [String: Any]
    }

    // MARK: - /health

    internal func testHealthReturnsReady() {
        let response: HTTPResponse = makeRouter().handle(HTTPRequest(method: "GET", path: "/health", body: nil))
        let json: [String: Any]? = parseJSON(response)
        XCTAssertEqual(json?["status"] as? String, "ready")
    }

    // MARK: - /screen

    internal func testScreenReturnsTheProviderSize() {
        // GET /screen reports the device screen size for the `scroll` viewport (BE-0326).
        let provider = FakeElementProvider()
        provider.screenSizeValue = (width: 393, height: 852)
        let response: HTTPResponse = makeRouter(provider).handle(HTTPRequest(method: "GET", path: "/screen", body: nil))
        let json: [String: Any]? = parseJSON(response)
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
        let json: [String: Any]? = parseJSON(response)
        XCTAssertEqual(json?["status"] as? String, "ok")

        guard let elements = json?["elements"] as? [[String: Any]],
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
        let json: [String: Any]? = parseJSON(response)
        XCTAssertEqual(json?["status"] as? String, "ok")
        XCTAssertEqual((json?["elements"] as? [[String: Any]])?.count, 0)  // empty screen, not a crash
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
        let elemJSON: [String: Any]? = parseJSON(elemResponse)
        let elements: [[String: Any]]? = elemJSON?["elements"] as? [[String: Any]]
        let handle: String? = elements?.first?["handle"] as? String
        XCTAssertNotNil(handle)

        let tapBody: Data = try JSONSerialization.data(withJSONObject: ["handle": handle!])
        let tapResponse: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/tap", body: tapBody))
        let tapJSON: [String: Any]? = parseJSON(tapResponse)
        XCTAssertEqual(tapJSON?["status"] as? String, "ok")
        XCTAssertEqual(provider.tapCalls.count, 1)
        XCTAssertTrue(provider.tapCalls[0].backingElement === backing)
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
        let handle: String? = (parseJSON(first)?["elements"] as? [[String: Any]])?.first?["handle"] as? String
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

        let tapBody: Data = try JSONSerialization.data(withJSONObject: ["handle": handle!])
        let tapResponse: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/tap", body: tapBody))
        XCTAssertEqual(parseJSON(tapResponse)?["status"] as? String, "stale")
        XCTAssertEqual(provider.tapCalls.count, 0)
    }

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
        let handle: String? = (parseJSON(elemResponse)?["elements"] as? [[String: Any]])?.first?["handle"] as? String
        XCTAssertNotNil(handle)

        let body: Data = try JSONSerialization.data(withJSONObject: ["handle": handle!])
        let response: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/isHittable", body: body))
        XCTAssertEqual(parseJSON(response)?["status"] as? String, "ok")
        XCTAssertEqual(provider.isHittableCalls.count, 1)
        XCTAssertTrue(provider.isHittableCalls[0] === backing)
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
        let handle: String? = (parseJSON(elemResponse)?["elements"] as? [[String: Any]])?.first?["handle"] as? String
        XCTAssertNotNil(handle)

        let body: Data = try JSONSerialization.data(withJSONObject: ["handle": handle!])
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
        let handle: String? = (parseJSON(first)?["elements"] as? [[String: Any]])?.first?["handle"] as? String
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

        let body: Data = try JSONSerialization.data(withJSONObject: ["handle": handle!])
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
        let handle: String? = (parseJSON(elemResponse)?["elements"] as? [[String: Any]])?.first?["handle"] as? String
        let tapBody: Data = try JSONSerialization.data(withJSONObject: ["handle": handle!])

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
        let handle: String? = (parseJSON(elemResponse)?["elements"] as? [[String: Any]])?.first?["handle"] as? String

        let tapBody: Data = try JSONSerialization.data(withJSONObject: ["handle": handle!, "taps": 2])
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
        let handle: String? = (parseJSON(elemResponse)?["elements"] as? [[String: Any]])?.first?["handle"] as? String

        let tapBody: Data = try JSONSerialization.data(withJSONObject: ["handle": handle!, "duration": 1.5])
        _ = router.handle(HTTPRequest(method: "POST", path: "/tap", body: tapBody))
        XCTAssertEqual(provider.tapCalls.first?.duration, 1.5)
    }

    internal func testTapWithPointCallsTapPoint() throws {
        let provider = FakeElementProvider()
        let router: Router = makeRouter(provider)

        let tapBody: Data = try JSONSerialization.data(withJSONObject: ["point": [100.0, 200.0]])
        let response: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/tap", body: tapBody))
        XCTAssertEqual(parseJSON(response)?["status"] as? String, "ok")
        XCTAssertEqual(provider.tapPointCalls.count, 1)
        XCTAssertEqual(provider.tapPointCalls[0].x, 100.0)
        XCTAssertEqual(provider.tapPointCalls[0].y, 200.0)
    }

    // MARK: - /screenshot

    internal func testScreenshotReturnsRawPNGBytes() {
        let provider = FakeElementProvider()
        let png = Data([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A])
        provider.screenshotData = png
        let response: HTTPResponse = makeRouter(provider).handle(
            HTTPRequest(method: "GET", path: "/screenshot", body: nil)
        )
        XCTAssertEqual(response.statusCode, 200)
        XCTAssertEqual(response.contentType, "image/png")
        XCTAssertEqual(response.body, png)
    }

    internal func testScreenshotFailureReturnsError() {
        let provider = FakeElementProvider()
        provider.screenshotData = nil
        let response: HTTPResponse = makeRouter(provider).handle(
            HTTPRequest(method: "GET", path: "/screenshot", body: nil)
        )
        XCTAssertEqual(response.statusCode, 500)
    }

    // MARK: - Helpers

    private func extractHandle(from router: Router) throws -> String {
        let response: HTTPResponse = router.handle(HTTPRequest(method: "GET", path: "/elements", body: nil))
        let elements: [[String: Any]] = try XCTUnwrap(parseJSON(response)?["elements"] as? [[String: Any]])
        return try XCTUnwrap(elements.first?["handle"] as? String)
    }

    // MARK: - /setPickerValue

    internal func testSetPickerValueSendsValueToProvider() throws {
        let provider = FakeElementProvider()
        let backing = NSObject()
        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "form.school",
                label: nil,
                value: "高校",
                traits: ["pickerWheel"],
                frame: (0, 0, 200, 100),
                backingElement: backing
            )
        ]
        let router: Router = makeRouter(provider)
        let handle: String = try extractHandle(from: router)

        let body: Data = try JSONSerialization.data(
            withJSONObject: ["handle": handle, "value": "大学"]
        )
        let response: HTTPResponse = router.handle(
            HTTPRequest(method: "POST", path: "/setPickerValue", body: body)
        )
        XCTAssertEqual(parseJSON(response)?["status"] as? String, "ok")
        XCTAssertEqual(provider.setPickerValueCalls.count, 1)
        XCTAssertTrue(provider.setPickerValueCalls[0].backingElement === backing)
        XCTAssertEqual(provider.setPickerValueCalls[0].value, "大学")
    }

    internal func testSetPickerValueAbsentValueReportsValueNotFound() throws {
        // The wheel resolves and is adjusted, but never shows the value — its own status, distinct
        // from `not-found`, so the Python driver can name the value rather than the selector (BE-0356).
        let provider = FakeElementProvider()
        provider.setPickerValueResult = .valueNotFound
        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "form.school",
                label: nil,
                value: "高校",
                traits: ["pickerWheel"],
                frame: (0, 0, 200, 100),
                backingElement: NSObject()
            )
        ]
        let router: Router = makeRouter(provider)
        let handle: String = try extractHandle(from: router)

        let body: Data = try JSONSerialization.data(
            withJSONObject: ["handle": handle, "value": "存在しない"]
        )
        let response: HTTPResponse = router.handle(
            HTTPRequest(method: "POST", path: "/setPickerValue", body: body)
        )
        XCTAssertEqual(parseJSON(response)?["status"] as? String, "value-not-found")
    }

    internal func testSetPickerValueStaleHandleReturnsStale() throws {
        let provider = FakeElementProvider()
        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "a",
                label: nil,
                value: nil,
                traits: ["pickerWheel"],
                frame: (0, 0, 1, 1),
                backingElement: NSObject()
            )
        ]
        let router: Router = makeRouter(provider)
        let handle: String = try extractHandle(from: router)

        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "b",
                label: nil,
                value: nil,
                traits: ["pickerWheel"],
                frame: (0, 0, 1, 1),
                backingElement: NSObject()
            )
        ]
        _ = router.handle(HTTPRequest(method: "GET", path: "/elements", body: nil))

        let body: Data = try JSONSerialization.data(withJSONObject: ["handle": handle, "value": "x"])
        let response: HTTPResponse = router.handle(
            HTTPRequest(method: "POST", path: "/setPickerValue", body: body)
        )
        XCTAssertEqual(parseJSON(response)?["status"] as? String, "stale")
        XCTAssertEqual(provider.setPickerValueCalls.count, 0)
    }

    internal func testSetPickerValueMissingHandleReturns400() throws {
        let body: Data = try JSONSerialization.data(withJSONObject: ["value": "x"])
        let response: HTTPResponse = makeRouter().handle(
            HTTPRequest(method: "POST", path: "/setPickerValue", body: body)
        )
        XCTAssertEqual(response.statusCode, 400)
    }

    internal func testSetPickerValueMissingValueReturns400() throws {
        let provider = FakeElementProvider()
        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "a",
                label: nil,
                value: nil,
                traits: ["pickerWheel"],
                frame: (0, 0, 1, 1),
                backingElement: NSObject()
            )
        ]
        let router: Router = makeRouter(provider)
        let handle: String = try extractHandle(from: router)

        let body: Data = try JSONSerialization.data(withJSONObject: ["handle": handle])
        let response: HTTPResponse = router.handle(
            HTTPRequest(method: "POST", path: "/setPickerValue", body: body)
        )
        XCTAssertEqual(response.statusCode, 400)
        XCTAssertEqual(provider.setPickerValueCalls.count, 0)
    }

    // MARK: - /gesture

    internal func testGesturePinchSendsScaleToProvider() throws {
        let provider = FakeElementProvider()
        let backing = NSObject()
        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "photo",
                label: "Photo",
                value: nil,
                traits: ["image"],
                frame: (0, 0, 200, 200),
                backingElement: backing
            )
        ]
        let router: Router = makeRouter(provider)
        let handle: String = try extractHandle(from: router)

        let body: Data = try JSONSerialization.data(
            withJSONObject: ["handle": handle, "kind": "pinch", "scale": 2.0]
        )
        let response: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/gesture", body: body))
        XCTAssertEqual(parseJSON(response)?["status"] as? String, "ok")
        XCTAssertEqual(provider.gestureCalls.count, 1)
        XCTAssertTrue(provider.gestureCalls[0].backingElement === backing)
        XCTAssertEqual(provider.gestureCalls[0].kind, "pinch")
        XCTAssertEqual(provider.gestureCalls[0].scale, 2.0)
    }

    internal func testGestureRotateSendsRadiansToProvider() throws {
        let provider = FakeElementProvider()
        let backing = NSObject()
        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "map",
                label: "Map",
                value: nil,
                traits: ["image"],
                frame: (0, 0, 300, 300),
                backingElement: backing
            )
        ]
        let router: Router = makeRouter(provider)
        let handle: String = try extractHandle(from: router)

        let body: Data = try JSONSerialization.data(
            withJSONObject: ["handle": handle, "kind": "rotate", "radians": 1.57]
        )
        let response: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/gesture", body: body))
        XCTAssertEqual(parseJSON(response)?["status"] as? String, "ok")
        XCTAssertEqual(provider.gestureCalls.count, 1)
        XCTAssertEqual(provider.gestureCalls[0].kind, "rotate")
        XCTAssertEqual(provider.gestureCalls[0].radians, 1.57)
    }

    internal func testGestureStaleHandleReturnsStale() throws {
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
        let handle: String = try extractHandle(from: router)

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

        let body: Data = try JSONSerialization.data(
            withJSONObject: ["handle": handle, "kind": "pinch", "scale": 1.0]
        )
        let response: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/gesture", body: body))
        XCTAssertEqual(parseJSON(response)?["status"] as? String, "stale")
        XCTAssertEqual(provider.gestureCalls.count, 0)
    }

    internal func testGestureMissingHandleReturns400() throws {
        let body: Data = try JSONSerialization.data(withJSONObject: ["kind": "pinch", "scale": 1.0])
        let response: HTTPResponse = makeRouter().handle(HTTPRequest(method: "POST", path: "/gesture", body: body))
        XCTAssertEqual(response.statusCode, 400)
    }

    internal func testGestureMissingKindReturns400() throws {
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
        let handle: String = try extractHandle(from: router)

        let body: Data = try JSONSerialization.data(withJSONObject: ["handle": handle, "scale": 1.0])
        let response: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/gesture", body: body))
        XCTAssertEqual(response.statusCode, 400)
    }

    internal func testGestureUnknownKindReturns400() throws {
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
        let handle: String = try extractHandle(from: router)

        let body: Data = try JSONSerialization.data(
            withJSONObject: ["handle": handle, "kind": "flick", "scale": 1.0]
        )
        let response: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/gesture", body: body))
        XCTAssertEqual(response.statusCode, 400)
    }

    // MARK: - /swipe

    internal func testSwipeSendsPointsToProvider() throws {
        let provider = FakeElementProvider()
        let router: Router = makeRouter(provider)

        let body: Data = try JSONSerialization.data(
            withJSONObject: ["from": [10.0, 20.0], "to": [100.0, 200.0]]
        )
        let response: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/swipe", body: body))
        XCTAssertEqual(parseJSON(response)?["status"] as? String, "ok")
        XCTAssertEqual(provider.swipeCalls.count, 1)
        XCTAssertEqual(provider.swipeCalls[0].fromX, 10.0)
        XCTAssertEqual(provider.swipeCalls[0].fromY, 20.0)
        XCTAssertEqual(provider.swipeCalls[0].toX, 100.0)
        XCTAssertEqual(provider.swipeCalls[0].toY, 200.0)
    }

    internal func testSwipeMissingFieldsReturns400() throws {
        let body: Data = try JSONSerialization.data(withJSONObject: ["from": [10.0, 20.0]])
        let response: HTTPResponse = makeRouter().handle(HTTPRequest(method: "POST", path: "/swipe", body: body))
        XCTAssertEqual(response.statusCode, 400)
    }

    // MARK: - /type

    internal func testTypeSendsTextToProvider() throws {
        let provider = FakeElementProvider()
        let router: Router = makeRouter(provider)

        let body: Data = try JSONSerialization.data(withJSONObject: ["text": "hello"])
        let response: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/type", body: body))
        XCTAssertEqual(parseJSON(response)?["status"] as? String, "ok")
        XCTAssertEqual(provider.typeCalls, ["hello"])
    }

    internal func testTypeMissingTextReturns400() throws {
        let body: Data = try JSONSerialization.data(withJSONObject: ["value": "oops"])
        let response: HTTPResponse = makeRouter().handle(HTTPRequest(method: "POST", path: "/type", body: body))
        XCTAssertEqual(response.statusCode, 400)
    }

    // MARK: - /deleteText (BE-0265)

    internal func testDeleteTextSendsCountToProvider() throws {
        let provider = FakeElementProvider()
        let router: Router = makeRouter(provider)

        let body: Data = try JSONSerialization.data(withJSONObject: ["count": 3])
        let response: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/deleteText", body: body))
        XCTAssertEqual(parseJSON(response)?["status"] as? String, "ok")
        XCTAssertEqual(provider.deleteTextCalls, [3])
    }

    internal func testDeleteTextNonPositiveCountReturns400() throws {
        let body: Data = try JSONSerialization.data(withJSONObject: ["count": 0])
        let response: HTTPResponse = makeRouter().handle(HTTPRequest(method: "POST", path: "/deleteText", body: body))
        XCTAssertEqual(response.statusCode, 400)
    }

    // MARK: - /pressKey (BE-0527)

    internal func testPressKeySendsKeyAndCountToProvider() throws {
        let provider = FakeElementProvider()
        let router: Router = makeRouter(provider)

        let body: Data = try JSONSerialization.data(withJSONObject: ["key": "Escape", "count": 2])
        let response: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/pressKey", body: body))
        XCTAssertEqual(parseJSON(response)?["status"] as? String, "ok")
        XCTAssertEqual(provider.pressKeyCalls.map(\.key), ["Escape"])
        XCTAssertEqual(provider.pressKeyCalls.map(\.count), [2])
    }

    internal func testPressKeyUnknownKeyReturns400() throws {
        let provider = FakeElementProvider()
        let body: Data = try JSONSerialization.data(withJSONObject: ["key": "F1", "count": 1])
        let response: HTTPResponse = makeRouter(provider).handle(
            HTTPRequest(method: "POST", path: "/pressKey", body: body)
        )
        XCTAssertEqual(response.statusCode, 400)
        XCTAssertTrue(provider.pressKeyCalls.isEmpty)
    }

    internal func testPressKeyNonPositiveCountReturns400() throws {
        let body: Data = try JSONSerialization.data(withJSONObject: ["key": "Tab", "count": 0])
        let response: HTTPResponse = makeRouter().handle(HTTPRequest(method: "POST", path: "/pressKey", body: body))
        XCTAssertEqual(response.statusCode, 400)
    }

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
        let json: [String: Any]? = parseJSON(response)
        XCTAssertEqual(json?["status"] as? String, "ok")
        let elements: [[String: Any]]? = json?["elements"] as? [[String: Any]]
        XCTAssertEqual(elements?.count, 2)
        XCTAssertEqual(elements?.first?["label"] as? String, "Allow")
        XCTAssertNotNil(elements?.first?["handle"] as? String)
    }

    internal func testSystemAlertQueryEmptyWhenNoAlert() {
        let provider = FakeElementProvider()  // no buttons seeded → no alert up
        let router: Router = makeRouter(provider)
        let response: HTTPResponse = router.handle(HTTPRequest(method: "POST", path: "/systemAlert/query", body: nil))
        XCTAssertEqual((parseJSON(response)?["elements"] as? [[String: Any]])?.count, 0)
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
        let handle: String? = (parseJSON(queryResponse)?["elements"] as? [[String: Any]])?.first?["handle"] as? String
        XCTAssertNotNil(handle)

        let tapBody: Data = try JSONSerialization.data(withJSONObject: ["handle": handle!])
        let tapResponse: HTTPResponse = router.handle(
            HTTPRequest(method: "POST", path: "/systemAlert/tap", body: tapBody)
        )
        XCTAssertEqual(parseJSON(tapResponse)?["status"] as? String, "ok")
        XCTAssertEqual(provider.systemAlertTapCalls.count, 1)
        XCTAssertTrue(provider.systemAlertTapCalls[0] === backing)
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
}
