import Foundation
import XCTest

@testable import BajutsuRunner

/// What every endpoint answers, pinned as fixed fixtures (BE-0381).
///
/// Each test drives the **live server** — accept loop, byte-by-byte parser,
/// `LegacyBackedTransport`, the generated handler, and the response framing. A difference in any
/// field, status string, or optional-versus-absent key fails here rather than on a device.
internal final class APIHandlerReplyTests: XCTestCase {
    private let harness: TransportHarness = .init()

    /// `TransportHarness.sample` as it reads on the wire, without its handle.
    private var sampleElement: JSONObject {
        [
            "identifier": "submit",
            "label": "Submit",
            "value": "v",
            "traits": ["button"],
            "frame": [10, 20, 80, 44],
        ]
    }

    override internal func setUpWithError() throws {
        try super.setUpWithError()
        try self.harness.start()
    }

    override internal func tearDown() {
        self.harness.stop()
        super.tearDown()
    }

    // MARK: - Reads

    internal func testHealthReply() throws {
        try self.harness.assertReply(
            try self.harness.wire("GET", "/health"),
            200,
            [
                "status": "ready",
                "protocol": RunnerProtocol.version,
                "tapSynthesis": "public",
                "stepExecutor": StepExecutor.revision,
            ]
        )
    }

    internal func testHealthReportsTheTapSynthesisTheRunnerStartedWith() async throws {
        for mode in TapSynthesisMode.allCases {
            let handler = APIHandler(provider: FakeElementProvider(), tapSynthesis: mode)
            let output: Operations.health.Output = try await handler.health(.init())
            guard case .ok(let success) = output, case .json(let payload) = success.body else {
                XCTFail("unexpected health output")
                return
            }
            XCTAssertEqual(payload.tapSynthesis?.rawValue, mode.rawValue)
        }
    }

    /// The driver reads a 200 as success here, so the reply carries no `status` key.
    internal func testScreenReply() throws {
        self.harness.provider.screenSizeValue = (width: 393, height: 852)
        try self.harness.assertReply(
            try self.harness.wire("GET", "/screen"),
            200,
            ["width": 393, "height": 852]
        )
    }

    internal func testElementsReply() throws {
        self.harness.provider.elementsToReturn = [TransportHarness.sample]
        try self.harness.assertElements(try self.harness.wire("GET", "/elements"), [self.sampleElement])
    }

    /// An element carrying none of the three optional attributes: the reply must omit those keys rather than emit
    /// nulls, which is what tells the driver `None` from `""`.
    internal func testElementsOmitsAbsentOptionals() throws {
        self.harness.provider.elementsToReturn = [
            ElementSnapshot(
                identifier: nil,
                label: nil,
                value: nil,
                traits: [],
                frame: (0, 0, 1, 1),
                backingElement: NSObject()
            )
        ]
        try self.harness.assertElements(
            try self.harness.wire("GET", "/elements"),
            [["traits": [String](), "frame": [0, 0, 1, 1]]]
        )
    }

    /// An `app.snapshot()` that raises while the UI is in flux must answer an empty screen, never abort the runner.
    internal func testElementsReportsEmptyWhenTheSnapshotRaisesAnException() throws {
        self.harness.provider.elementsToReturn = [TransportHarness.sample]
        self.harness.provider.queryRaises = NSException(
            name: .internalInconsistencyException,
            reason: "snapshot failed while UI in flux",
            userInfo: nil
        )
        try self.harness.assertElements(try self.harness.wire("GET", "/elements"), [])
    }

    internal func testSystemAlertQueryReply() throws {
        self.harness.provider.systemAlertButtons = [TransportHarness.sample]
        try self.harness.assertElements(
            try self.harness.wire("POST", "/systemAlert/query", json: [:]),
            [self.sampleElement]
        )
    }

    internal func testSystemAlertQueryIsEmptyWhenNoAlertIsUp() throws {
        try self.harness.assertElements(try self.harness.wire("POST", "/systemAlert/query", json: [:]), [])
    }

    internal func testNotificationBannerQueryReply() throws {
        self.harness.provider.notificationBanner = [TransportHarness.sample]
        try self.harness.assertElements(
            try self.harness.wire("POST", "/notificationBanner/query", json: [:]),
            [self.sampleElement]
        )
    }

    internal func testScreenshotServesRawPNG() throws {
        let png = Data([0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A])
        self.harness.provider.screenshotData = png
        let reply: TransportHarness.Reply = try self.harness.wire("GET", "/screenshot")
        XCTAssertEqual(reply.statusCode, 200)
        XCTAssertEqual(reply.body, png, "the PNG must reach the driver byte for byte")
        XCTAssertEqual(self.harness.mediaType(reply.contentType), "image/png")
    }

    internal func testScreenshotFailureReply() throws {
        self.harness.provider.screenshotData = nil
        try self.harness.assertReply(
            try self.harness.wire("GET", "/screenshot"),
            500,
            ["status": "error", "message": "screenshot failed"]
        )
    }

    /// The driver never reads the header — `_decode` takes only the status code and the body.
    internal func testJSONRepliesCarryACharsetParameter() throws {
        XCTAssertEqual(try self.harness.wire("GET", "/health").contentType, "application/json; charset=utf-8")
    }

    // MARK: - Actuations

    /// The five statuses are the contract's whole vocabulary, and the driver matches them as literals.
    ///
    /// `/tap` never yields `.valueNotFound` on a device — only `/setPickerValue` does (BE-0356) — but
    /// the reply mapping is shared, so driving it here covers the status without extra scaffolding.
    internal func testHandleAddressedActuationsAnswerEveryStatus() throws {
        let cases: [(TapResult, String)] = [
            (.ok, "ok"),
            (.stale, "stale"),
            (.notFound, "not-found"),
            (.notHittable, "not-hittable"),
            (.valueNotFound, "value-not-found"),
        ]
        for (result, status) in cases {
            self.harness.provider.elementsToReturn = [TransportHarness.sample]
            self.harness.provider.tapResult = result
            self.harness.provider.isHittableResult = result
            self.harness.provider.setPickerValueResult = result
            let handle: String = try self.harness.handle()
            let expected: JSONObject = ["status": status]

            try self.harness.assertReply(
                try self.harness.wire("POST", "/tap", json: ["handle": handle]),
                200,
                expected,
                ignoringKeys: TransportHarness.drainFoldKeys
            )
            try self.harness.assertReply(
                try self.harness.wire("POST", "/isHittable", json: ["handle": handle]),
                200,
                expected
            )
            try self.harness.assertReply(
                try self.harness.wire("POST", "/gesture", json: ["handle": handle, "kind": "pinch", "scale": 2.0]),
                200,
                expected
            )
            try self.harness.assertReply(
                try self.harness.wire("POST", "/setPickerValue", json: ["handle": handle, "value": "Tokyo"]),
                200,
                expected
            )
        }
    }

    internal func testCoordinateAndDragReplies() throws {
        try self.harness.assertReply(
            try self.harness.wire("POST", "/tap", json: ["point": [12.5, 34]]),
            200,
            ["status": "ok"],
            ignoringKeys: TransportHarness.drainFoldKeys
        )
        XCTAssertEqual(self.harness.provider.tapPointCalls.map(\.x), [12.5])
        XCTAssertEqual(self.harness.provider.tapPointCalls.map(\.y), [34])
        for path in ["/swipe", "/scroll"] {
            try self.harness.assertReply(
                try self.harness.wire("POST", path, json: ["from": [1, 2], "to": [3, 4]]),
                200,
                ["status": "ok"]
            )
        }
        XCTAssertEqual(self.harness.provider.swipeCalls.map(\.fromX), [1])
        XCTAssertEqual(self.harness.provider.swipeCalls.map(\.fromY), [2])
        XCTAssertEqual(self.harness.provider.swipeCalls.map(\.toX), [3])
        XCTAssertEqual(self.harness.provider.swipeCalls.map(\.toY), [4])
        XCTAssertEqual(self.harness.provider.scrollCalls.count, 1)
    }

    internal func testTextEditingReplies() throws {
        let requests: [(String, JSONObject)] = [
            ("/type", ["text": "hello"]),
            ("/deleteText", ["count": 3]),
            ("/pressKey", ["key": "Tab", "count": 2]),
        ]
        for (path, body) in requests {
            try self.harness.assertReply(
                try self.harness.wire("POST", path, json: body),
                200,
                ["status": "ok"]
            )
        }
        XCTAssertEqual(self.harness.provider.typeCalls, ["hello"])
        XCTAssertEqual(self.harness.provider.deleteTextCalls, [3])
        XCTAssertEqual(self.harness.provider.pressKeyCalls.map(\.key), ["Tab"])
        XCTAssertEqual(self.harness.provider.pressKeyCalls.map(\.count), [2])
    }

    /// The alert pair resolves against a store of its own (BE-0316), so reading a handle minted by the query back
    /// through the tap is what would catch the wrong store.
    internal func testSystemAlertTapResolvesTheQueriedHandle() throws {
        let backing = NSObject()
        self.harness.provider.systemAlertButtons = [
            ElementSnapshot(
                identifier: nil,
                label: "Allow",
                value: nil,
                traits: ["button"],
                frame: (0, 0, 100, 44),
                backingElement: backing
            )
        ]
        let handle: String = try self.harness.alertHandle()
        try self.harness.assertReply(
            try self.harness.wire("POST", "/systemAlert/tap", json: ["handle": handle]),
            200,
            ["status": "ok"]
        )
        XCTAssertEqual(self.harness.provider.systemAlertTapCalls.count, 1, "the tap must reach the alert provider")
        XCTAssertIdentical(self.harness.provider.systemAlertTapCalls.first, backing)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
