import Foundation
import XCTest

@testable import BajutsuRunner

/// Unit 4 points the runner's socket at the generated handlers (BE-0381), and this is the over-the-wire half of the
/// evidence that the flip is safe.
///
/// Each test drives the **live server** — accept loop, byte-by-byte parser,
/// `LegacyBackedTransport`, the generated handler, and the response framing — then compares what
/// came back against what the legacy `Router` produces for the same request and the same provider
/// state.
///
/// `APIHandlerParityTests` already compares the two handler implementations in isolation. What only
/// this suite can catch is what lives between them and the socket: an operation that never
/// registered, a status code the transport dropped on the way out, or a reply framed with the wrong
/// content type.
internal final class TransportParityTests: XCTestCase {
    private let harness: TransportHarness = .init()

    override internal func setUpWithError() throws {
        try super.setUpWithError()
        try self.harness.start()
    }

    override internal func tearDown() {
        self.harness.stop()
        super.tearDown()
    }

    // MARK: - The eighteen endpoints

    internal func testReadsServeIdenticallyOverTheWire() throws {
        self.harness.script { $0.elementsToReturn = [TransportHarness.sample] }
        self.harness.script { $0.screenSizeValue = (width: 393, height: 852) }

        // `tapSynthesis` and `stepExecutor` (BE-0409) are the generated reply's alone; the legacy
        // router never gains them.
        try self.harness.assertSame(
            try self.harness.wire("GET", "/health"),
            try self.harness.reference("GET", "/health"),
            "/health",
            ignoringKeys: ["tapSynthesis", "stepExecutor"]
        )
        try self.harness.assertSame(
            try self.harness.wire("GET", "/elements"),
            try self.harness.reference("GET", "/elements"),
            "/elements"
        )
        try self.harness.assertSame(
            try self.harness.wire("GET", "/screen"),
            try self.harness.reference("GET", "/screen"),
            "/screen"
        )
    }

    /// An element carrying none of the three optional attributes: the reply must omit those keys rather than emit
    /// nulls, which is what tells the driver `None` from `""`.
    internal func testElementsOmitsAbsentOptionalsOverTheWire() throws {
        self.harness.script { provider in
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
        }
        try self.harness.assertSame(
            try self.harness.wire("GET", "/elements"),
            try self.harness.reference("GET", "/elements"),
            "/elements (bare)"
        )
    }

    /// The handle-addressed group, driven across the whole status vocabulary the driver matches as literals.
    ///
    /// A drifted string here is the exact failure the OpenAPI contract exists to prevent.
    internal func testHandleAddressedActuationsServeIdenticallyOverTheWire() throws {
        for result in [TapResult.ok, .stale, .notFound, .notHittable, .valueNotFound] {
            self.harness.script { provider in
                provider.elementsToReturn = [TransportHarness.sample]
                provider.tapResult = result
                provider.isHittableResult = result
                provider.setPickerValueResult = result
            }
            let handle: (live: String, legacy: String) = try self.harness.handles()

            try self.harness.assertSame(
                try self.harness.wire("POST", "/tap", json: ["handle": handle.live, "taps": 2, "duration": 0.5]),
                try self.harness.reference(
                    "POST",
                    "/tap",
                    json: ["handle": handle.legacy, "taps": 2, "duration": 0.5]
                ),
                "/tap (\(result))",
                // `/tap`'s interruption-drain fold (BE-0407 Unit 6) is a deliberate difference from
                // the legacy `Router`, which never gains it — pinned separately in `TapDrainFoldTests`.
                ignoringKeys: [
                    "labels", "unmatched", "banners", "tappedAlerts", "tappedSurfaces", "unidentified",
                    "gaveUp", "tappedSynthesisIds", "bannerSynthesisIds",
                ]
            )
            try self.harness.assertSame(
                try self.harness.wire("POST", "/isHittable", json: ["handle": handle.live]),
                try self.harness.reference("POST", "/isHittable", json: ["handle": handle.legacy]),
                "/isHittable (\(result))"
            )
            try self.harness.assertSame(
                try self.harness.wire(
                    "POST",
                    "/gesture",
                    json: ["handle": handle.live, "kind": "pinch", "scale": 2.0]
                ),
                try self.harness.reference(
                    "POST",
                    "/gesture",
                    json: ["handle": handle.legacy, "kind": "pinch", "scale": 2.0]
                ),
                "/gesture (\(result))"
            )
            try self.harness.assertSame(
                try self.harness.wire("POST", "/setPickerValue", json: ["handle": handle.live, "value": "Tokyo"]),
                try self.harness.reference(
                    "POST",
                    "/setPickerValue",
                    json: ["handle": handle.legacy, "value": "Tokyo"]
                ),
                "/setPickerValue (\(result))"
            )
        }
    }

    /// The tap arguments have to survive the generated decoder, not just the reply shape: a `taps` or `duration` lost
    /// on the way in would still answer `ok`.
    internal func testTapArgumentsReachTheProviderOverTheWire() throws {
        self.harness.script { $0.elementsToReturn = [TransportHarness.sample] }
        _ = try self.harness.wire(
            "POST",
            "/tap",
            json: ["handle": try self.harness.handles().live, "taps": 2, "duration": 0.5]
        )
        XCTAssertEqual(self.harness.provider.tapCalls.count, 1)
        XCTAssertEqual(self.harness.provider.tapCalls.first?.taps, 2)
        XCTAssertEqual(self.harness.provider.tapCalls.first?.duration, 0.5)
    }

    internal func testCoordinateAndDragActuationsServeIdenticallyOverTheWire() throws {
        try self.harness.assertSame(
            try self.harness.wire("POST", "/tap", json: ["point": [12.5, 34]]),
            try self.harness.reference("POST", "/tap", json: ["point": [12.5, 34]]),
            "/tap (coordinate)",
            ignoringKeys: [
                "labels", "unmatched", "banners", "tappedAlerts", "tappedSurfaces", "unidentified",
                "gaveUp", "tappedSynthesisIds", "bannerSynthesisIds",
            ]
        )
        XCTAssertEqual(self.harness.provider.tapPointCalls.count, 1, "the coordinate path must reach the provider")
        try self.harness.assertSame(
            try self.harness.wire("POST", "/swipe", json: ["from": [1, 2], "to": [3, 4]]),
            try self.harness.reference("POST", "/swipe", json: ["from": [1, 2], "to": [3, 4]]),
            "/swipe"
        )
        try self.harness.assertSame(
            try self.harness.wire("POST", "/scroll", json: ["from": [1, 2], "to": [3, 4]]),
            try self.harness.reference("POST", "/scroll", json: ["from": [1, 2], "to": [3, 4]]),
            "/scroll"
        )
        XCTAssertEqual(self.harness.provider.swipeCalls.count, 1)
        XCTAssertEqual(self.harness.provider.scrollCalls.count, 1)
    }

    internal func testTextEditingServesIdenticallyOverTheWire() throws {
        try self.harness.assertSame(
            try self.harness.wire("POST", "/type", json: ["text": "hello"]),
            try self.harness.reference("POST", "/type", json: ["text": "hello"]),
            "/type"
        )
        try self.harness.assertSame(
            try self.harness.wire("POST", "/deleteText", json: ["count": 3]),
            try self.harness.reference("POST", "/deleteText", json: ["count": 3]),
            "/deleteText"
        )
        try self.harness.assertSame(
            try self.harness.wire("POST", "/pressKey", json: ["key": "Tab", "count": 2]),
            try self.harness.reference("POST", "/pressKey", json: ["key": "Tab", "count": 2]),
            "/pressKey"
        )
        XCTAssertEqual(self.harness.provider.typeCalls, ["hello"])
        XCTAssertEqual(self.harness.provider.deleteTextCalls, [3])
        XCTAssertEqual(self.harness.provider.pressKeyCalls.map(\.key), ["Tab"])
    }

    /// The alert pair resolves against a store of its own (BE-0316), so reading a handle minted by the query back
    /// through the tap is what would catch the wrong store surviving the port.
    internal func testSystemAlertPairServesIdenticallyOverTheWire() throws {
        self.harness.script { $0.systemAlertButtons = [TransportHarness.sample] }
        try self.harness.assertSame(
            try self.harness.wire("POST", "/systemAlert/query", json: [:]),
            try self.harness.reference("POST", "/systemAlert/query", json: [:]),
            "/systemAlert/query"
        )
        let handle: (live: String, legacy: String) = try self.harness.alertHandles()
        try self.harness.assertSame(
            try self.harness.wire("POST", "/systemAlert/tap", json: ["handle": handle.live]),
            try self.harness.reference("POST", "/systemAlert/tap", json: ["handle": handle.legacy]),
            "/systemAlert/tap"
        )
        XCTAssertEqual(self.harness.provider.systemAlertTapCalls.count, 1, "the tap must reach the alert provider")
    }

    /// The banner query resolves against its own store too (BE-0416), keyed apart from the alert's and the app tree's —
    /// it has no tap counterpart, since Unit 3 dismisses by raw coordinate.
    internal func testNotificationBannerQueryServesIdenticallyOverTheWire() throws {
        self.harness.script { $0.notificationBanner = [TransportHarness.sample] }
        try self.harness.assertSame(
            try self.harness.wire("POST", "/notificationBanner/query", json: [:]),
            try self.harness.reference("POST", "/notificationBanner/query", json: [:]),
            "/notificationBanner/query"
        )
    }

    internal func testScreenshotServesRawPNGOverTheWire() throws {
        let png = Data([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])
        self.harness.script { $0.screenshotData = png }
        let live: TransportHarness.Reply = try self.harness.wire("GET", "/screenshot")
        XCTAssertEqual(live.statusCode, 200)
        XCTAssertEqual(live.body, png, "the PNG must reach the driver byte for byte")
        XCTAssertEqual(self.harness.mediaType(live.contentType), "image/png")
    }

    internal func testScreenshotFailureServesIdenticallyOverTheWire() throws {
        self.harness.script { $0.screenshotData = nil }
        try self.harness.assertSame(
            try self.harness.wire("GET", "/screenshot"),
            try self.harness.reference("GET", "/screenshot"),
            "/screenshot (failure)"
        )
    }

    // MARK: - Rejections

    internal func testUnknownPathIsStillA404() throws {
        try self.harness.assertSame(
            try self.harness.wire("GET", "/nope"),
            try self.harness.reference("GET", "/nope"),
            "unknown path"
        )
    }

    /// A known path reached by the wrong method resolves no route, which is the same `default` case the legacy switch
    /// fell into.
    internal func testKnownPathWithTheWrongMethodIsStillA404() throws {
        try self.harness.assertSame(
            try self.harness.wire("GET", "/tap"),
            try self.harness.reference("GET", "/tap"),
            "wrong method"
        )
    }

    /// A body the schema rejects is answered 400, as the legacy router answered its own parse failures — the message
    /// text differs, but the driver reads only `status`.
    internal func testMalformedBodyIsRejectedAsAJSONError() throws {
        var request: URLRequest = .init(url: try XCTUnwrap(URL(string: "http://127.0.0.1:\(self.harness.port)/type")))
        request.setValue("Bearer \(HTTPTestClient.token)", forHTTPHeaderField: "Authorization")
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = Data(#"{"text": 42}"#.utf8)
        let live: TransportHarness.Reply = try self.harness.send(request)

        XCTAssertEqual(live.statusCode, 400)
        let json: [String: Any] = try XCTUnwrap(JSONSerialization.jsonObject(with: live.body) as? JSONObject)
        XCTAssertEqual(json["status"] as? String, "error", "the driver decodes every reply as JSON")
        XCTAssertNotNil(json["message"] as? String)
        XCTAssertTrue(self.harness.provider.typeCalls.isEmpty, "a rejected body must not reach the provider")
    }

    /// A deliberate wire difference, pinned so it is not mistaken for a regression: the generated serializer appends
    /// `charset=utf-8` to every JSON reply, where `Router` sent a bare `application/json`.
    ///
    /// It is safe because the driver never reads the header — `_decode` in
    /// `bajutsu/common/drivers/xcuitest/_functions.py` takes only the status code and the body — and
    /// `/screenshot`, the one reply whose type the driver does branch on by path, is unaffected.
    internal func testJSONRepliesGainACharsetParameter() throws {
        XCTAssertEqual(try self.harness.wire("GET", "/health").contentType, "application/json; charset=utf-8")
        XCTAssertEqual(try self.harness.reference("GET", "/health").contentType, "application/json")
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
