import Foundation
import XCTest

@testable import BajutsuRunner

/// The operations beyond a plain tap, each compared with the legacy `Router` (BE-0381).
internal final class APIHandlerOperationParityTests: XCTestCase {
    /// `/gesture` is the one operation whose kind the legacy router validates itself.
    ///
    /// Both well-formed kinds are compared here; the unknown-kind case is deliberately absent,
    /// because the schema's `enum` moves that rejection into the generated decoder — see
    /// `testUnknownGestureKindIsRejectedBeforeTheHandler`.
    internal func testGestureParity() async throws {
        for (kind, payloadKind) in [
            ("pinch", Components.Schemas.GestureRequest.kindPayload.pinch),
            ("rotate", .rotate),
        ] {
            let forNew: FakeElementProvider = elementProvider([ParityFixtures.sample])
            let forLegacy: FakeElementProvider = elementProvider([ParityFixtures.sample])
            let handler = APIHandler(provider: forNew)
            let handle: String = try await firstHandle(handler)
            let new: Operations.gesture.Output = try await handler.gesture(
                .init(body: .json(.init(handle: handle, kind: payloadKind, scale: 2.0)))
            )
            guard case .ok(let success) = new, case .json(let payload) = success.body else {
                XCTFail("unexpected gesture output")
                return
            }

            let router = Router(provider: forLegacy)
            let legacyHandle: String = try legacyFirstHandle(router)
            let response: HTTPResponse = router.handle(
                HTTPRequest(
                    method: "POST",
                    path: "/gesture",
                    body: try JSONSerialization.data(
                        withJSONObject: ["handle": legacyHandle, "kind": kind, "scale": 2.0]
                    )
                )
            )
            assertSame(
                try XCTUnwrap(JSONSerialization.jsonObject(with: response.body) as? JSONObject),
                try generated(payload),
                "/gesture (\(kind))"
            )
            XCTAssertEqual(forNew.gestureCalls.first?.kind, kind)
            XCTAssertEqual(forNew.gestureCalls.first?.scale, 2.0)
        }
    }

    /// A contract change the port makes deliberately, recorded so it is not mistaken for a regression: the legacy
    /// router answered `400 {"status":"error","message":"missing or unknown gesture kind"}` for an unrecognised kind,
    /// whereas the schema's `enum: [pinch, rotate]` now rejects it in the generated decoder, before any handler runs.
    ///
    /// The rejection still happens — its body is the transport's, not this handler's.
    internal func testUnknownGestureKindIsRejectedBeforeTheHandler() throws {
        let body = Data(#"{"handle": "h1", "kind": "wiggle"}"#.utf8)
        XCTAssertThrowsError(
            try JSONDecoder().decode(Components.Schemas.GestureRequest.self, from: body),
            "an unknown kind must not decode"
        )
        let legacyResponse: HTTPResponse = Router(provider: FakeElementProvider()).handle(
            HTTPRequest(method: "POST", path: "/gesture", body: body)
        )
        XCTAssertEqual(legacyResponse.statusCode, 400, "the legacy router rejected it in the handler")
    }

    /// `/systemAlert/tap` is the only operation that resolves against `alertStore` rather than the app-tree `store`
    /// (BE-0316).
    ///
    /// Reading a handle minted by the alert query back out through the tap is what would catch a
    /// copy-paste of the wrong store, which no other test covers.
    internal func testSystemAlertTapParity() async throws {
        let forNew = FakeElementProvider()
        forNew.systemAlertButtons = [ParityFixtures.sample]
        let forLegacy = FakeElementProvider()
        forLegacy.systemAlertButtons = [ParityFixtures.sample]

        let handler = APIHandler(provider: forNew)
        let query: Operations.querySystemAlert.Output = try await handler.querySystemAlert(.init(body: .json(.init())))
        guard case .ok(let queried) = query, case .json(let queryPayload) = queried.body,
            let handle = queryPayload.elements.first?.handle
        else {
            XCTFail("the alert query minted no handle")
            return
        }
        let new: Operations.tapSystemAlert.Output = try await handler.tapSystemAlert(
            .init(body: .json(.init(handle: handle)))
        )
        guard case .ok(let success) = new, case .json(let payload) = success.body else {
            XCTFail("unexpected systemAlert/tap output")
            return
        }
        XCTAssertEqual(payload.status, .ok, "a handle from the alert store must resolve, not 404")
        XCTAssertEqual(forNew.systemAlertTapCalls.count, 1, "the tap must reach the alert provider")

        let router = Router(provider: forLegacy)
        let legacyQuery: HTTPResponse = router.handle(
            HTTPRequest(method: "POST", path: "/systemAlert/query", body: Data("{}".utf8))
        )
        let legacyJSON: [String: Any] = try XCTUnwrap(
            JSONSerialization.jsonObject(with: legacyQuery.body) as? JSONObject
        )
        let legacyHandle: String = try XCTUnwrap(
            (legacyJSON["elements"] as? [JSONObject])?.first?["handle"] as? String
        )
        let legacyTap: HTTPResponse = router.handle(
            HTTPRequest(
                method: "POST",
                path: "/systemAlert/tap",
                body: try JSONSerialization.data(withJSONObject: ["handle": legacyHandle])
            )
        )
        assertSame(
            try XCTUnwrap(JSONSerialization.jsonObject(with: legacyTap.body) as? JSONObject),
            try generated(payload),
            "/systemAlert/tap"
        )
    }

    /// The 200 path of `/screenshot`, which returns PNG bytes rather than JSON, so it is compared as bytes against what
    /// the legacy router wrote.
    internal func testScreenshotSuccessParity() async throws {
        let png = Data([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])
        let forNew = FakeElementProvider()
        forNew.screenshotData = png
        let forLegacy = FakeElementProvider()
        forLegacy.screenshotData = png

        let new: Operations.screenshot.Output = try await APIHandler(provider: forNew).screenshot(.init())
        guard case .ok(let success) = new, case .png(let body) = success.body else {
            XCTFail("unexpected screenshot output")
            return
        }
        let generatedBytes: Data = try await Data(collecting: body, upTo: 1_024)
        let legacyResponse: HTTPResponse = Router(provider: forLegacy).handle(
            HTTPRequest(method: "GET", path: "/screenshot", body: nil)
        )
        XCTAssertEqual(generatedBytes, legacyResponse.body, "/screenshot bytes differ")
        XCTAssertEqual(legacyResponse.contentType, "image/png")
    }

    /// `/setPickerValue` arrived on `main` while this work was in flight (BE-0356).
    ///
    /// It is the only operation that can report `value-not-found`, and the only one whose request
    /// carries a value alongside the handle, so both halves are compared here.
    internal func testSetPickerValueParityAcrossEveryStatus() async throws {
        for result in [TapResult.ok, .valueNotFound, .stale, .notFound] {
            let forNew: FakeElementProvider = elementProvider([ParityFixtures.sample])
            forNew.setPickerValueResult = result
            let forLegacy: FakeElementProvider = elementProvider([ParityFixtures.sample])
            forLegacy.setPickerValueResult = result

            let handler = APIHandler(provider: forNew)
            let handle: String = try await firstHandle(handler)
            let new: Operations.setPickerValue.Output = try await handler.setPickerValue(
                .init(body: .json(.init(handle: handle, value: "Tokyo")))
            )
            guard case .ok(let success) = new, case .json(let payload) = success.body else {
                XCTFail("unexpected setPickerValue output")
                return
            }

            let router = Router(provider: forLegacy)
            let legacyHandle: String = try legacyFirstHandle(router)
            let response: HTTPResponse = router.handle(
                HTTPRequest(
                    method: "POST",
                    path: "/setPickerValue",
                    body: try JSONSerialization.data(
                        withJSONObject: ["handle": legacyHandle, "value": "Tokyo"]
                    )
                )
            )
            assertSame(
                try XCTUnwrap(JSONSerialization.jsonObject(with: response.body) as? JSONObject),
                try generated(payload),
                "/setPickerValue (\(result))"
            )
            XCTAssertEqual(
                forNew.setPickerValueCalls.first?.value,
                "Tokyo",
                "the requested row value must reach the provider"
            )
        }
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
