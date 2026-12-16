import XCTest

@testable import BajutsuRunner

/// The ids every actuation reply reports against the markers `SynthesisLedgerTests` pins (BE-0462 Unit 2).
internal final class SynthesisReplyTests: XCTestCase {
    private static let sample = ElementSnapshot(
        identifier: "ok",
        label: "OK",
        value: nil,
        traits: ["button"],
        frame: (0, 0, 10, 10),
        backingElement: NSObject()
    )
    private static let notifications = InterruptionRule(
        identify: ["Allow", "Don’t Allow"],
        tap: "Don’t Allow",
        surface: .native
    )

    private let sink: MarkerSink = .init()
    private lazy var ledger: SynthesisLedger = .init(nonce: "n0") { [sink] in sink.write($0) }

    // MARK: - Replies

    private func json<T: Encodable>(_ value: T) throws -> [String: Any] {
        try XCTUnwrap(JSONSerialization.jsonObject(with: JSONEncoder().encode(value)) as? JSONObject)
    }

    private func reply(_ out: Operations.tap.Output) throws -> Components.Schemas.ActuationReply {
        guard case .ok(let success) = out, case .json(let payload) = success.body else {
            XCTFail("unexpected /tap output")
            throw CancellationError()
        }
        return payload
    }

    private func reply(_ out: Operations.swipe.Output) throws -> Components.Schemas.ActuationReply {
        guard case .ok(let success) = out, case .json(let payload) = success.body else {
            XCTFail("unexpected /swipe output")
            throw CancellationError()
        }
        return payload
    }

    private func reply(_ out: Operations.scroll.Output) throws -> Components.Schemas.ActuationReply {
        guard case .ok(let success) = out, case .json(let payload) = success.body else {
            XCTFail("unexpected /scroll output")
            throw CancellationError()
        }
        return payload
    }

    private func reply(_ out: Operations.setPickerValue.Output) throws -> Components.Schemas.ActuationReply {
        guard case .ok(let success) = out, case .json(let payload) = success.body else {
            XCTFail("unexpected /setPickerValue output")
            throw CancellationError()
        }
        return payload
    }

    private func reply(_ out: Operations.gesture.Output) throws -> Components.Schemas.ActuationReply {
        guard case .ok(let success) = out, case .json(let payload) = success.body else {
            XCTFail("unexpected /gesture output")
            throw CancellationError()
        }
        return payload
    }

    private func reply(_ out: Operations.tapSystemAlert.Output) throws -> Components.Schemas.ActuationReply {
        guard case .ok(let success) = out, case .json(let payload) = success.body else {
            XCTFail("unexpected /tapSystemAlert output")
            throw CancellationError()
        }
        return payload
    }

    private func reply(_ out: Operations.typeText.Output) throws -> Components.Schemas.ActuationReply {
        guard case .ok(let success) = out, case .json(let payload) = success.body else {
            XCTFail("unexpected /typeText output")
            throw CancellationError()
        }
        return payload
    }

    private func handler(_ provider: FakeElementProvider) -> APIHandler {
        provider.ledger = self.ledger
        return APIHandler(provider: provider, policyStore: InterruptionPolicyStore(), ledger: self.ledger)
    }

    private func handle(_ handler: APIHandler) async throws -> String {
        let out: Operations.queryElements.Output = try await handler.queryElements(.init())
        guard case .ok(let success) = out, case .json(let payload) = success.body,
            let handle = payload.elements.first?.handle
        else {
            throw XCTSkip("no handle minted")
        }
        return handle
    }

    internal func testEveryTouchActuationNamesTheWindowItsTouchWasMarkedIn() async throws {
        let provider = FakeElementProvider()
        provider.elementsToReturn = [Self.sample]
        let handler: APIHandler = self.handler(provider)
        let handle: String = try await self.handle(handler)
        let drag = Components.Schemas.DragRequest(from: [1, 2], to: [3, 4])

        var ids: [String?] = []
        ids.append(try self.reply(await handler.tap(.init(body: .json(.init(handle: handle))))).synthesisId)
        ids.append(try self.reply(await handler.tap(.init(body: .json(.init(point: [5, 6]))))).synthesisId)
        ids.append(try self.reply(await handler.swipe(.init(body: .json(drag)))).synthesisId)
        ids.append(try self.reply(await handler.scroll(.init(body: .json(drag)))).synthesisId)
        ids.append(
            try self.reply(
                await handler.setPickerValue(
                    .init(body: .json(.init(handle: handle, value: "May")))
                )
            ).synthesisId
        )
        XCTAssertEqual(ids, ["n0/1", "n0/2", "n0/3", "n0/4", "n0/5"])
    }

    internal func testARetriedGestureReportsItsLastAttempt() async throws {
        let provider = FakeElementProvider()
        provider.elementsToReturn = [Self.sample]
        provider.gestureAttempts = 3
        let handler: APIHandler = self.handler(provider)
        let handle: String = try await self.handle(handler)
        let out: Operations.gesture.Output = try await handler.gesture(
            .init(body: .json(.init(handle: handle, kind: .pinch, scale: 2)))
        )
        XCTAssertEqual(try self.reply(out).synthesisId, "n0/3")
    }

    internal func testASystemAlertTapNamesItsWindow() async throws {
        let provider = FakeElementProvider()
        provider.systemAlertButtons = [Self.sample]
        let handler: APIHandler = self.handler(provider)
        let query: Operations.querySystemAlert.Output = try await handler.querySystemAlert(.init())
        guard case .ok(let success) = query, case .json(let payload) = success.body,
            let handle = payload.elements.first?.handle
        else {
            throw XCTSkip("no alert handle minted")
        }
        let out: Operations.tapSystemAlert.Output = try await handler.tapSystemAlert(
            .init(body: .json(.init(handle: handle)))
        )
        XCTAssertEqual(try self.reply(out).synthesisId, "n0/1")
    }

    internal func testAnActuationThatSynthesizedNoTouchCarriesNoId() async throws {
        let provider = FakeElementProvider()
        provider.elementsToReturn = [Self.sample]
        let handler: APIHandler = self.handler(provider)
        let handle: String = try await self.handle(handler)

        // Refused before any touch: an unreachable element, and a stale handle.
        provider.tapResult = .notHittable
        let refused: [String: Any] = try self.json(
            try self.reply(await handler.tap(.init(body: .json(.init(handle: handle)))))
        )
        XCTAssertNil(refused["synthesisId"])
        let stale: Components.Schemas.ActuationReply = try self.reply(
            await handler.tap(.init(body: .json(.init(handle: "gone"))))
        )
        XCTAssertNil(stale.synthesisId)

        // Typing goes through key events, not the touch digitizer.
        provider.tapResult = .ok
        let typed: Components.Schemas.ActuationReply = try self.reply(
            await handler.typeText(.init(body: .json(.init(text: "hi"))))
        )
        XCTAssertNil(typed.synthesisId)

        // A raised interaction reports the stale fallback, never a completed touch, and closes the
        // window the raise cut short.
        provider.tapRaises = NSException(name: .genericException, reason: "No matches found")
        let raised: Components.Schemas.ActuationReply = try self.reply(
            await handler.tap(.init(body: .json(.init(handle: handle))))
        )
        XCTAssertEqual(raised.status, .stale)
        XCTAssertNil(raised.synthesisId)
        XCTAssertEqual(self.sink.lines.suffix(2), ["bajutsu.synthesis begin n0/1", "bajutsu.synthesis abort n0/1"])
    }

    internal func testDoubleTapAndLongPressNameTheirWindow() async throws {
        let provider = FakeElementProvider()
        provider.elementsToReturn = [Self.sample]
        let handler: APIHandler = self.handler(provider)
        let handle: String = try await self.handle(handler)
        let double: Components.Schemas.ActuationReply = try self.reply(
            await handler.tap(.init(body: .json(.init(handle: handle, taps: 2))))
        )
        let press: Components.Schemas.ActuationReply = try self.reply(
            await handler.tap(.init(body: .json(.init(handle: handle, duration: 1))))
        )
        XCTAssertEqual([double.synthesisId, press.synthesisId], ["n0/1", "n0/2"])
    }

    internal func testAMonitorTouchDuringATapNeverReplacesTheTapsOwnId() async throws {
        let provider = FakeElementProvider()
        provider.elementsToReturn = [Self.sample]
        let monitorLedger: SynthesisLedger = self.ledger
        provider.afterTap = { monitorLedger.mark(actuation: false, noTouch) }
        let handler: APIHandler = self.handler(provider)
        let handle: String = try await self.handle(handler)
        let tapped: Components.Schemas.ActuationReply = try self.reply(
            await handler.tap(.init(body: .json(.init(handle: handle))))
        )
        XCTAssertEqual(tapped.synthesisId, "n0/1")
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
