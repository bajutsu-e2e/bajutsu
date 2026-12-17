import Foundation
import XCTest

@testable import BajutsuRunner

internal final class RouterInputTests: XCTestCase {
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
        XCTAssertIdentical(provider.gestureCalls[0].backingElement, backing)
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

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
