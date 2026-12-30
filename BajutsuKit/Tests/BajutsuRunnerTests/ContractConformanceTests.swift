import Foundation
import XCTest

@testable import BajutsuRunner

/// The OpenAPI contract must describe the runner the Python driver already talks to, not a redesign of it.
///
/// Each test here drives the *legacy* `Router` and decodes its real response bytes into the
/// *generated* types, so a schema that drifts from shipped behaviour fails here rather than on a
/// device. The request-side tests decode the exact JSON `bajutsu/common/drivers/xcuitest/xcuitest_driver.py` sends
/// today, which is the other half of the same contract.
internal final class ContractConformanceTests: XCTestCase {
    private let decoder = JSONDecoder()

    private func route(
        _ method: String,
        _ path: String,
        body: JSONObject? = nil,
        provider: FakeElementProvider = FakeElementProvider()
    ) throws -> HTTPResponse {
        let data: Data? = try body.map { try JSONSerialization.data(withJSONObject: $0) }
        return Router(provider: provider).handle(
            HTTPRequest(method: method, path: path, body: data)
        )
    }

    private func decode<T: Decodable>(_ type: T.Type, from response: HTTPResponse) throws -> T {
        try self.decoder.decode(type, from: response.body)
    }

    // MARK: - Responses: the generated types must accept what the Router emits

    internal func testHealthReplyDecodesFromTheRouter() throws {
        let reply: Components.Schemas.HealthReply = try self.decode(
            Components.Schemas.HealthReply.self,
            from: try self.route("GET", "/health")
        )
        // The driver's readiness wait polls until this exact string comes back.
        XCTAssertEqual(reply.status, .ready)
    }

    internal func testScreenReplyDecodesFromTheRouter() throws {
        let provider = FakeElementProvider()
        provider.screenSizeValue = (width: 393, height: 852)
        let reply: Components.Schemas.ScreenReply = try self.decode(
            Components.Schemas.ScreenReply.self,
            from: try self.route("GET", "/screen", provider: provider)
        )
        XCTAssertEqual(reply.width, 393)
        XCTAssertEqual(reply.height, 852)
    }

    /// `/screen` carries no `status`; the driver reads a 200 as success (`_decode` in `xcuitest.py` defaults the
    /// status).
    ///
    /// Pin that, so adding a `status` to the schema — which would look harmless — is caught here.
    internal func testScreenReplyCarriesNoStatusField() throws {
        let json: JSONObject? =
            try JSONSerialization.jsonObject(
                with: try self.route("GET", "/screen").body
            ) as? JSONObject
        XCTAssertEqual(json?.keys.sorted(), ["height", "width"])
    }

    internal func testElementsReplyDecodesFromTheRouter() throws {
        let provider = FakeElementProvider()
        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: "home.title",
                label: "Home",
                value: "v",
                traits: ["staticText"],
                frame: (10, 20, 100, 44),
                backingElement: NSObject()
            )
        ]
        let reply: Components.Schemas.ElementsReply = try self.decode(
            Components.Schemas.ElementsReply.self,
            from: try self.route("GET", "/elements", provider: provider)
        )
        XCTAssertEqual(reply.status, .ok)
        let element: Components.Schemas.Element = try XCTUnwrap(reply.elements.first)
        XCTAssertEqual(element.identifier, "home.title")
        XCTAssertEqual(element.label, "Home")
        XCTAssertEqual(element.value, "v")
        XCTAssertEqual(element.traits, ["staticText"])
        XCTAssertEqual(element.frame, [10, 20, 100, 44])
        XCTAssertFalse(element.handle.isEmpty)
    }

    /// The runner *omits* `identifier` / `label` / `value` when the platform reports none — a Swift dictionary drops a
    /// key assigned nil rather than emitting a null.
    ///
    /// So the schema must make them optional-and-absent, never nullable; a `required` there would
    /// fail to decode a perfectly ordinary unlabelled element.
    internal func testElementDecodesWhenOptionalFieldsAreAbsent() throws {
        let provider = FakeElementProvider()
        provider.elementsToReturn = [
            ElementSnapshot(
                identifier: nil,
                label: nil,
                value: nil,
                traits: [],
                frame: (0, 0, 1, 1),
                backingElement: NSObject()
            )
        ]
        let response: HTTPResponse = try self.route("GET", "/elements", provider: provider)
        let raw: JSONObject? = try JSONSerialization.jsonObject(with: response.body) as? JSONObject
        let rawElement: [String: Any] = try XCTUnwrap((raw?["elements"] as? [JSONObject])?.first)
        XCTAssertNil(rawElement["identifier"], "expected the key to be absent, not null")
        XCTAssertNil(rawElement["label"])
        XCTAssertNil(rawElement["value"])

        let reply: Components.Schemas.ElementsReply = try self.decode(
            Components.Schemas.ElementsReply.self,
            from: response
        )
        let element: Components.Schemas.Element = try XCTUnwrap(reply.elements.first)
        XCTAssertNil(element.identifier)
        XCTAssertNil(element.label)
        XCTAssertNil(element.value)
    }

    /// The five status strings the driver matches against its own `_OK` / `_STALE` / `_NOT_FOUND` / `_NOT_HITTABLE` /
    /// `_VALUE_NOT_FOUND` constants.
    ///
    /// Every status the driver compares as a literal is modelled as an enum — these five, plus
    /// `ready` and `/elements`' own `ok` — which is the whole point of the contract: renaming one
    /// on either side stops compiling instead of silently mismatching at run time.
    internal func testActuationReplyCoversEveryStatusTheRouterEmits() throws {
        let cases: [(TapResult, Components.Schemas.ActuationReply.statusPayload)] = [
            (.ok, .ok),
            (.stale, .stale),
            (.notFound, .not_hyphen_found),
            (.notHittable, .not_hyphen_hittable),
            (.valueNotFound, .value_hyphen_not_hyphen_found),
        ]
        for (result, expected) in cases {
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
            provider.tapResult = result
            let router = Router(provider: provider)
            let handle: String = try self.handleFromFirstElement(router)
            let response: HTTPResponse = router.handle(
                HTTPRequest(
                    method: "POST",
                    path: "/tap",
                    body: try JSONSerialization.data(withJSONObject: ["handle": handle])
                )
            )
            let reply: Components.Schemas.ActuationReply = try self.decoder.decode(
                Components.Schemas.ActuationReply.self,
                from: response.body
            )
            XCTAssertEqual(reply.status, expected, "for \(result)")
        }
    }

    internal func testErrorReplyDecodesFromTheRouter() throws {
        // A missing body is the Router's own 400 path.
        let response: HTTPResponse = try self.route("POST", "/type")
        XCTAssertEqual(response.statusCode, 400)
        let reply: Components.Schemas.ErrorReply = try self.decode(Components.Schemas.ErrorReply.self, from: response)
        XCTAssertEqual(reply.status, .error)
        XCTAssertFalse(reply.message.isEmpty)
    }

    internal func testSystemAlertQueryReusesTheElementsReplyShape() throws {
        let provider = FakeElementProvider()
        provider.systemAlertButtons = [
            ElementSnapshot(
                identifier: nil,
                label: "Allow",
                value: nil,
                traits: ["button"],
                frame: (0, 0, 80, 40),
                backingElement: NSObject()
            )
        ]
        let reply: Components.Schemas.ElementsReply = try self.decode(
            Components.Schemas.ElementsReply.self,
            from: try self.route("POST", "/systemAlert/query", body: [:], provider: provider)
        )
        XCTAssertEqual(reply.elements.first?.label, "Allow")
    }

    internal func testNotificationBannerQueryReusesTheElementsReplyShape() throws {
        let provider = FakeElementProvider()
        provider.notificationBanner = [
            ElementSnapshot(
                identifier: "NotificationShortLookView",
                label: "Test message",
                value: nil,
                traits: [],
                frame: (8, 58.7, 386, 78.7),
                backingElement: NSObject()
            )
        ]
        let reply: Components.Schemas.ElementsReply = try self.decode(
            Components.Schemas.ElementsReply.self,
            from: try self.route("POST", "/notificationBanner/query", body: [:], provider: provider)
        )
        XCTAssertEqual(reply.elements.first?.label, "Test message")
    }

    // MARK: - Requests: the generated types must accept what the driver sends

    /// Each literal below is the body `bajutsu/common/drivers/xcuitest/xcuitest_driver.py` builds today.
    ///
    /// Decoding them into the generated request types is what proves the schema did not tighten the
    /// contract under the shipping driver.
    internal func testGeneratedRequestTypesDecodeTheDriversBodies() throws {
        let tap: Components.Schemas.TapRequest = try self.decoder.decode(
            Components.Schemas.TapRequest.self,
            from: Data(#"{"handle": "h1"}"#.utf8)
        )
        XCTAssertEqual(tap.handle, "h1")
        XCTAssertNil(tap.point)

        let doubleTap: Components.Schemas.TapRequest = try self.decoder.decode(
            Components.Schemas.TapRequest.self,
            from: Data(#"{"handle": "h1", "taps": 2}"#.utf8)
        )
        XCTAssertEqual(doubleTap.taps, 2)

        let longPress: Components.Schemas.TapRequest = try self.decoder.decode(
            Components.Schemas.TapRequest.self,
            from: Data(#"{"handle": "h1", "duration": 1.5}"#.utf8)
        )
        XCTAssertEqual(longPress.duration, 1.5)

        let pointTap: Components.Schemas.TapRequest = try self.decoder.decode(
            Components.Schemas.TapRequest.self,
            from: Data(#"{"point": [12.5, 34.0]}"#.utf8)
        )
        XCTAssertEqual(pointTap.point, [12.5, 34.0])
        XCTAssertNil(pointTap.handle)

        let hittable: Components.Schemas.HandleRequest = try self.decoder.decode(
            Components.Schemas.HandleRequest.self,
            from: Data(#"{"handle": "h1"}"#.utf8)
        )
        XCTAssertEqual(hittable.handle, "h1")

        let pinch: Components.Schemas.GestureRequest = try self.decoder.decode(
            Components.Schemas.GestureRequest.self,
            from: Data(#"{"handle": "h1", "kind": "pinch", "scale": 2.0}"#.utf8)
        )
        XCTAssertEqual(pinch.kind, .pinch)
        XCTAssertEqual(pinch.scale, 2.0)

        let rotate: Components.Schemas.GestureRequest = try self.decoder.decode(
            Components.Schemas.GestureRequest.self,
            from: Data(#"{"handle": "h1", "kind": "rotate", "radians": 1.57}"#.utf8)
        )
        XCTAssertEqual(rotate.kind, .rotate)

        try self.assertDecodesTheDriversEditingBodies()

        // `/app/leave`, `/systemAlert/query`, and `/notificationBanner/query` are sent an empty
        // object, not an absent body, so the schema has to accept `{}`.
        XCTAssertNoThrow(
            try self.decoder.decode(Components.Schemas.EmptyRequest.self, from: Data("{}".utf8))
        )
    }

    // MARK: - Helpers

    private func assertDecodesTheDriversEditingBodies() throws {
        let drag: Components.Schemas.DragRequest = try self.decoder.decode(
            Components.Schemas.DragRequest.self,
            from: Data(#"{"from": [1.0, 2.0], "to": [3.0, 4.0]}"#.utf8)
        )
        XCTAssertEqual(drag.from, [1, 2])
        XCTAssertEqual(drag.to, [3, 4])

        let type: Components.Schemas.TypeRequest = try self.decoder.decode(
            Components.Schemas.TypeRequest.self,
            from: Data(#"{"text": "hello"}"#.utf8)
        )
        XCTAssertEqual(type.text, "hello")

        let delete: Components.Schemas.DeleteTextRequest = try self.decoder.decode(
            Components.Schemas.DeleteTextRequest.self,
            from: Data(#"{"count": 3}"#.utf8)
        )
        XCTAssertEqual(delete.count, 3)

        let press: Components.Schemas.PressKeyRequest = try self.decoder.decode(
            Components.Schemas.PressKeyRequest.self,
            from: Data(#"{"key": "Escape", "count": 2}"#.utf8)
        )
        XCTAssertEqual(press.key, "Escape")
        XCTAssertEqual(press.count, 2)
    }

    private func handleFromFirstElement(_ router: Router) throws -> String {
        let response: HTTPResponse = router.handle(HTTPRequest(method: "GET", path: "/elements", body: nil))
        let reply: Components.Schemas.ElementsReply = try self.decoder.decode(
            Components.Schemas.ElementsReply.self,
            from: response.body
        )
        return try XCTUnwrap(reply.elements.first?.handle)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
