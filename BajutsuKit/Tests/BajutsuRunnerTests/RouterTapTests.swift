import Foundation
import XCTest

@testable import BajutsuRunner

/// The tap and screenshot routes of the legacy `Router`.
internal final class RouterTapTests: XCTestCase {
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
        XCTAssertIdentical(provider.setPickerValueCalls[0].backingElement, backing)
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

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
