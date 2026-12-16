import Foundation
import XCTest

@testable import BajutsuRunner

/// The actuation routes, compared with the legacy `Router` (BE-0381).
internal final class APIHandlerActuationParityTests: XCTestCase {
    // MARK: - Actuation

    /// The five statuses are the contract's whole vocabulary, and the driver matches them as literals, so each has to
    /// survive the port unchanged.
    ///
    /// `/tap` never yields `.valueNotFound` on a device — only `/setValue` does (BE-0356) — but the
    /// reply mapping is shared, so driving it here covers the status without a second endpoint's
    /// worth of scaffolding.
    internal func testTapParityAcrossEveryStatus() async throws {
        for result in [TapResult.ok, .stale, .notFound, .notHittable, .valueNotFound] {
            let forNew: FakeElementProvider = elementProvider([ParityFixtures.sample])
            forNew.tapResult = result
            let forLegacy: FakeElementProvider = elementProvider([ParityFixtures.sample])
            forLegacy.tapResult = result

            let handler = APIHandler(provider: forNew)
            _ = try await handler.queryElements(.init())  // mint a handle
            let handle: String = try await firstHandle(handler)
            let new: Operations.tap.Output = try await handler.tap(.init(body: .json(.init(handle: handle))))
            guard case .ok(let success) = new, case .json(let payload) = success.body else {
                XCTFail("unexpected tap output")
                return
            }

            let router = Router(provider: forLegacy)
            let legacyHandle: String = try legacyFirstHandle(router)
            let response: HTTPResponse = router.handle(
                HTTPRequest(
                    method: "POST",
                    path: "/tap",
                    body: try JSONSerialization.data(withJSONObject: ["handle": legacyHandle])
                )
            )
            let legacyJSON: [String: Any] = try XCTUnwrap(
                JSONSerialization.jsonObject(with: response.body) as? JSONObject
            )
            assertSame(legacyJSON, withoutDrainFold(try generated(payload)), "/tap (\(result))")
        }
    }

    internal func testCoordinateTapParity() async throws {
        let provider = FakeElementProvider()
        let new: Operations.tap.Output = try await APIHandler(provider: provider).tap(
            .init(body: .json(.init(point: [12.5, 34])))
        )
        guard case .ok(let success) = new, case .json(let payload) = success.body else {
            XCTFail("unexpected tap output")
            return
        }
        assertSame(
            try legacy("POST", "/tap", provider: FakeElementProvider(), body: ["point": [12.5, 34]]),
            withoutDrainFold(try generated(payload)),
            "/tap (coordinate)"
        )
        XCTAssertEqual(provider.tapPointCalls.count, 1, "the coordinate path must still reach the provider")
    }

    internal func testACoordinateTapCarriesItsCountAndHold() async throws {
        let provider = FakeElementProvider()
        _ = try await APIHandler(provider: provider).tap(.init(body: .json(.init(point: [1, 2], taps: 2))))
        _ = try await APIHandler(provider: provider).tap(.init(body: .json(.init(point: [1, 2], duration: 0.6))))
        _ = try await APIHandler(provider: provider).tap(.init(body: .json(.init(point: [1, 2]))))
        XCTAssertEqual(provider.tapPointVariants.map(\.taps), [2, 1, 1])
        XCTAssertEqual(provider.tapPointVariants.map(\.duration), [0, 0.6, 0])
    }

    internal func testDragAndTextParity() async throws {
        let cases: [DragCase] = [
            DragCase(name: "/swipe", path: "/swipe", body: ["from": [1, 2], "to": [3, 4]], run: self.generatedSwipe),
            DragCase(
                name: "/scroll",
                path: "/scroll",
                body: ["from": [1, 2], "to": [3, 4]],
                run: self.generatedScroll
            ),
            DragCase(name: "/type", path: "/type", body: ["text": "hello"], run: self.generatedType),
            DragCase(name: "/deleteText", path: "/deleteText", body: ["count": 3], run: self.generatedDeleteText),
            DragCase(
                name: "/pressKey",
                path: "/pressKey",
                body: ["key": "Enter", "count": 1],
                run: self.generatedPressKey
            ),
        ]
        for item in cases {
            assertSame(
                try legacy("POST", item.path, provider: FakeElementProvider(), body: item.body),
                try await item.run(),
                item.name
            )
        }
    }

    private func generatedSwipe() async throws -> JSONObject {
        let output: Operations.swipe.Output = try await APIHandler(provider: FakeElementProvider())
            .swipe(.init(body: .json(.init(from: [1, 2], to: [3, 4]))))
        guard case .ok(let success) = output, case .json(let payload) = success.body else {
            throw ParityFixtures.ShapeError.shape
        }
        return try generated(payload)
    }

    private func generatedScroll() async throws -> JSONObject {
        let output: Operations.scroll.Output = try await APIHandler(provider: FakeElementProvider())
            .scroll(.init(body: .json(.init(from: [1, 2], to: [3, 4]))))
        guard case .ok(let success) = output, case .json(let payload) = success.body else {
            throw ParityFixtures.ShapeError.shape
        }
        return try generated(payload)
    }

    private func generatedType() async throws -> JSONObject {
        let output: Operations.typeText.Output = try await APIHandler(provider: FakeElementProvider())
            .typeText(.init(body: .json(.init(text: "hello"))))
        guard case .ok(let success) = output, case .json(let payload) = success.body else {
            throw ParityFixtures.ShapeError.shape
        }
        return try generated(payload)
    }

    private func generatedDeleteText() async throws -> JSONObject {
        let output: Operations.deleteText.Output = try await APIHandler(provider: FakeElementProvider())
            .deleteText(.init(body: .json(.init(count: 3))))
        guard case .ok(let success) = output, case .json(let payload) = success.body else {
            throw ParityFixtures.ShapeError.shape
        }
        return try generated(payload)
    }

    private func generatedPressKey() async throws -> JSONObject {
        let output: Operations.pressKey.Output = try await APIHandler(provider: FakeElementProvider())
            .pressKey(.init(body: .json(.init(key: "Enter", count: 1))))
        guard case .ok(let success) = output, case .json(let payload) = success.body else {
            throw ParityFixtures.ShapeError.shape
        }
        return try generated(payload)
    }

    /// The hittability check must report the same outcomes as a tap without acting.
    ///
    /// `/isHittable` shares `tap`'s resolution, so it is compared across the hittable and covered results as well as
    /// the two handle-resolution failures.
    internal func testIsHittableParityAcrossEveryStatus() async throws {
        for result in [TapResult.ok, .notHittable, .stale, .notFound] {
            let forNew: FakeElementProvider = elementProvider([ParityFixtures.sample])
            forNew.isHittableResult = result
            let forLegacy: FakeElementProvider = elementProvider([ParityFixtures.sample])
            forLegacy.isHittableResult = result

            let handler = APIHandler(provider: forNew)
            let handle: String = try await firstHandle(handler)
            let new: Operations.isHittable.Output = try await handler.isHittable(
                .init(body: .json(.init(handle: handle)))
            )
            guard case .ok(let success) = new, case .json(let payload) = success.body else {
                XCTFail("unexpected isHittable output")
                return
            }

            let router = Router(provider: forLegacy)
            let legacyHandle: String = try legacyFirstHandle(router)
            let response: HTTPResponse = router.handle(
                HTTPRequest(
                    method: "POST",
                    path: "/isHittable",
                    body: try JSONSerialization.data(withJSONObject: ["handle": legacyHandle])
                )
            )
            assertSame(
                try XCTUnwrap(JSONSerialization.jsonObject(with: response.body) as? JSONObject),
                try generated(payload),
                "/isHittable (\(result))"
            )
            XCTAssertTrue(forNew.tapCalls.isEmpty, "isHittable must query, never actuate")
        }
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
