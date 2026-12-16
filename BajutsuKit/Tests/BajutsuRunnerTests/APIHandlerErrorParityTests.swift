import Foundation
import XCTest

@testable import BajutsuRunner

/// The error replies of both implementations (BE-0381).
internal final class APIHandlerErrorParityTests: XCTestCase {
    // MARK: - Error paths

    internal func testBadRequestParity() async throws {
        // A non-positive count is the one 400 both implementations derive from a well-formed body,
        // so it is the 400 that can be compared field-for-field.
        let new: Operations.deleteText.Output = try await APIHandler(provider: FakeElementProvider())
            .deleteText(.init(body: .json(.init(count: 0))))
        guard case .badRequest(let bad) = new, case .json(let payload) = bad.body else {
            XCTFail("expected a 400 for a non-positive count")
            return
        }
        assertSame(
            try legacy("POST", "/deleteText", provider: FakeElementProvider(), body: ["count": 0]),
            try generated(payload),
            "/deleteText (count 0)"
        )
        let unknown: Operations.pressKey.Output = try await APIHandler(provider: FakeElementProvider())
            .pressKey(.init(body: .json(.init(key: "F1", count: 1))))
        guard case .badRequest(let badKey) = unknown, case .json(let keyPayload) = badKey.body else {
            XCTFail("expected a 400 for a key outside the vocabulary")
            return
        }
        assertSame(
            try legacy("POST", "/pressKey", provider: FakeElementProvider(), body: ["key": "F1", "count": 1]),
            try generated(keyPayload),
            "/pressKey (unknown key)"
        )
    }

    internal func testScreenshotFailureParity() async throws {
        let provider = FakeElementProvider()
        provider.screenshotData = nil
        let new: Operations.screenshot.Output = try await APIHandler(provider: provider).screenshot(.init())
        guard case .internalServerError(let error) = new, case .json(let payload) = error.body else {
            XCTFail("expected a 500 when the capture fails")
            return
        }
        let other = FakeElementProvider()
        other.screenshotData = nil
        assertSame(
            try legacy("GET", "/screenshot", provider: other),
            try generated(payload),
            "/screenshot (failure)"
        )
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
