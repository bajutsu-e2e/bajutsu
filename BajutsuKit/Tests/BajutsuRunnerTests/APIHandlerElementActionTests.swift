import Foundation
import XCTest

@testable import BajutsuRunner

/// What a handle-addressed or coordinate actuation passes to the provider, and how a handle resolves.
internal final class APIHandlerElementActionTests: XCTestCase {
    private let harness: TransportHarness = .init()
    private let backing: NSObject = .init()

    override internal func setUpWithError() throws {
        try super.setUpWithError()
        try self.harness.start()
        self.harness.provider.elementsToReturn = [self.element("first", backing: self.backing)]
    }

    override internal func tearDown() {
        self.harness.stop()
        super.tearDown()
    }

    /// The tap arguments have to survive the generated decoder: a `taps` or `duration` lost on the way in would still
    /// answer `ok`.
    internal func testTapArgumentsReachTheProvider() throws {
        let handle: String = try self.harness.handle()
        _ = try self.harness.wire("POST", "/tap", json: ["handle": handle])
        _ = try self.harness.wire("POST", "/tap", json: ["handle": handle, "taps": 2, "duration": 1.5])
        XCTAssertEqual(self.harness.provider.tapCalls.map(\.taps), [1, 2])
        XCTAssertEqual(self.harness.provider.tapCalls.map(\.duration), [0, 1.5])
        XCTAssertIdentical(self.harness.provider.tapCalls.first?.backingElement, self.backing)
    }

    internal func testACoordinateTapCarriesItsCountAndHold() async throws {
        let provider = FakeElementProvider()
        _ = try await APIHandler(provider: provider).tap(.init(body: .json(.init(point: [1, 2], taps: 2))))
        _ = try await APIHandler(provider: provider).tap(.init(body: .json(.init(point: [1, 2], duration: 0.6))))
        _ = try await APIHandler(provider: provider).tap(.init(body: .json(.init(point: [1, 2]))))
        XCTAssertEqual(provider.tapPointVariants.map(\.taps), [2, 1, 1])
        XCTAssertEqual(provider.tapPointVariants.map(\.duration), [0, 0.6, 0])
    }

    internal func testGestureArgumentsReachTheProvider() throws {
        let handle: String = try self.harness.handle()
        _ = try self.harness.wire("POST", "/gesture", json: ["handle": handle, "kind": "pinch", "scale": 2.0])
        _ = try self.harness.wire("POST", "/gesture", json: ["handle": handle, "kind": "rotate", "radians": 1.57])
        XCTAssertEqual(self.harness.provider.gestureCalls.map(\.kind), ["pinch", "rotate"])
        XCTAssertEqual(self.harness.provider.gestureCalls.first?.scale, 2.0)
        XCTAssertEqual(self.harness.provider.gestureCalls.last?.radians, 1.57)
        XCTAssertIdentical(self.harness.provider.gestureCalls.first?.backingElement, self.backing)
    }

    internal func testIsHittableAndSetPickerValueReachTheResolvedElement() throws {
        let handle: String = try self.harness.handle()
        _ = try self.harness.wire("POST", "/isHittable", json: ["handle": handle])
        _ = try self.harness.wire("POST", "/setPickerValue", json: ["handle": handle, "value": "大学"])
        XCTAssertIdentical(self.harness.provider.isHittableCalls.first, self.backing)
        XCTAssertIdentical(self.harness.provider.setPickerValueCalls.first?.backingElement, self.backing)
        XCTAssertEqual(self.harness.provider.setPickerValueCalls.first?.value, "大学")
        XCTAssertTrue(self.harness.provider.tapCalls.isEmpty, "isHittable must query, never actuate")
    }

    /// A handle from a snapshot a later query replaced reports `stale`, and nothing is actuated.
    internal func testAReplacedHandleReportsStale() throws {
        let handle: String = try self.harness.handle()
        self.harness.provider.elementsToReturn = [self.element("second", backing: NSObject())]
        _ = try self.harness.wire("GET", "/elements")

        let requests: [(String, JSONObject)] = [
            ("/tap", ["handle": handle]),
            ("/isHittable", ["handle": handle]),
            ("/gesture", ["handle": handle, "kind": "pinch", "scale": 1.0]),
            ("/setPickerValue", ["handle": handle, "value": "x"]),
        ]
        for (path, body) in requests {
            let reply: TransportHarness.Reply = try self.harness.wire("POST", path, json: body)
            XCTAssertEqual(try self.harness.json(reply)["status"] as? String, "stale", path)
        }
        XCTAssertTrue(self.harness.provider.tapCalls.isEmpty)
        XCTAssertTrue(self.harness.provider.isHittableCalls.isEmpty)
        XCTAssertTrue(self.harness.provider.gestureCalls.isEmpty)
        XCTAssertTrue(self.harness.provider.setPickerValueCalls.isEmpty)
    }

    internal func testAHandleNeverIssuedReportsNotFound() throws {
        for path in ["/isHittable", "/systemAlert/tap"] {
            try self.harness.assertReply(
                try self.harness.wire("POST", path, json: ["handle": "h-never-issued"]),
                200,
                ["status": "not-found"]
            )
        }
    }

    /// XCUITest raises an `NSException` when an element vanishes mid-tap; the runner answers `stale` so the driver
    /// re-resolves and retries.
    internal func testTapReportsStaleWhenTheInteractionRaisesAnException() throws {
        self.harness.provider.tapRaises = NSException(
            name: .internalInconsistencyException,
            reason: "No matches found for Element at index 2",
            userInfo: nil
        )
        let handle: String = try self.harness.handle()
        let reply: TransportHarness.Reply = try self.harness.wire("POST", "/tap", json: ["handle": handle])
        XCTAssertEqual(try self.harness.json(reply)["status"] as? String, "stale")
        XCTAssertEqual(self.harness.provider.tapCalls.count, 1)
    }

    private func element(_ identifier: String, backing: NSObject) -> ElementSnapshot {
        ElementSnapshot(
            identifier: identifier,
            label: nil,
            value: nil,
            traits: ["button"],
            frame: (0, 0, 10, 10),
            backingElement: backing
        )
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
