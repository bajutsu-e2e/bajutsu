import XCTest

@testable import BajutsuRunner

/// The synthesis ids carried beside interruption records (BE-0462 Unit 2).
internal final class SynthesisFoldTests: XCTestCase {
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

    private func handle(_ handler: APIHandler) async throws -> String {
        let out: Operations.queryElements.Output = try await handler.queryElements(.init())
        guard case .ok(let success) = out, case .json(let payload) = success.body,
            let handle = payload.elements.first?.handle
        else {
            throw XCTSkip("no handle minted")
        }
        return handle
    }

    private func reply(_ out: Operations.tap.Output) throws -> Components.Schemas.ActuationReply {
        guard case .ok(let success) = out, case .json(let payload) = success.body else {
            XCTFail("unexpected /tap output")
            throw CancellationError()
        }
        return payload
    }

    internal func testATapFoldsTheRecordIdsBesideItsOwn() async throws {
        let provider = FakeElementProvider()
        provider.elementsToReturn = [Self.sample]
        provider.ledger = self.ledger
        let store = InterruptionPolicyStore()
        let handler = APIHandler(provider: provider, policyStore: store, ledger: self.ledger)
        let handle: String = try await self.handle(handler)
        store.recordMonitorPress(Self.notifications, alert: ["Allow"], synthesisId: "m/7")
        store.recordBanner("Reminder", synthesisIds: ["m/8"])
        let tapped: Components.Schemas.ActuationReply = try self.reply(
            await handler.tap(.init(body: .json(.init(handle: handle))))
        )
        XCTAssertEqual(tapped.synthesisId, "n0/1")
        XCTAssertEqual(tapped.tappedSynthesisIds, [["m/7"]])
        XCTAssertEqual(tapped.bannerSynthesisIds, [["m/8"]])
    }

    internal func testAnInTreeResolvingPressIsReportedOnTheElementsReply() async throws {
        let rule = InterruptionRule(identify: ["Save Password", "Not Now"], tap: "Not Now", surface: .inTree)
        let provider = FakeElementProvider()
        provider.elementsToReturn = ["Save Password", "Not Now"].map { label in
            ElementSnapshot(
                identifier: nil,
                label: label,
                value: nil,
                traits: ["button"],
                frame: (0, 0, 10, 10),
                backingElement: NSObject()
            )
        }
        provider.afterTap = { [provider] in provider.elementsToReturn = [] }
        provider.ledger = self.ledger
        let store = InterruptionPolicyStore()
        store.setPolicy(InterruptionPolicy(rules: [rule], governs: true), scenarioStart: true)
        let handler = APIHandler(provider: provider, policyStore: store, ledger: self.ledger)

        let out: Operations.queryElements.Output = try await handler.queryElements(
            .init(query: .init(resolveAlerts: ._true))
        )
        guard case .ok(let success) = out, case .json(let payload) = success.body else {
            XCTFail("unexpected /elements output")
            return
        }
        XCTAssertEqual(payload.labels, ["Not Now"])
        XCTAssertEqual(payload.tappedSynthesisIds, [["n0/1"]])
        XCTAssertEqual(payload.bannerSynthesisIds, [])
    }

    internal func testAResolvingReadsPressIsReportedAgainstItsAnswerNotTheRequest() async throws {
        let provider = FakeElementProvider()
        provider.systemAlertButtons = ["Allow", "Don’t Allow"].map { label in
            ElementSnapshot(
                identifier: nil,
                label: label,
                value: nil,
                traits: ["button"],
                frame: (0, 0, 10, 10),
                backingElement: NSObject()
            )
        }
        provider.ledger = self.ledger
        let store = InterruptionPolicyStore()
        store.setPolicy(InterruptionPolicy(rules: [Self.notifications], governs: true), scenarioStart: true)
        let handler = APIHandler(provider: provider, policyStore: store, ledger: self.ledger)

        let out: Operations.resolveSystemAlert.Output = try await handler.resolveSystemAlert(
            .init(body: .json(.init(labels: ["Allow", "Don’t Allow"])))
        )
        guard case .ok(let success) = out, case .json(let payload) = success.body else {
            XCTFail("unexpected /systemAlert/resolve output")
            return
        }
        XCTAssertEqual(payload.labels, ["Don’t Allow"])
        XCTAssertEqual(payload.tappedSynthesisIds, [["n0/1"]])
    }

    internal func testTheDrainEndpointCarriesTheIdArrays() async throws {
        let store = InterruptionPolicyStore()
        store.recordBanner("Reminder", synthesisIds: ["n0/9"])
        let handler = APIHandler(provider: FakeElementProvider(), policyStore: store, ledger: self.ledger)
        let out: Operations.drainInterruptions.Output = try await handler.drainInterruptions(.init())
        guard case .ok(let success) = out, case .json(let payload) = success.body else {
            XCTFail("unexpected drain output")
            return
        }
        XCTAssertEqual(payload.bannerSynthesisIds, [["n0/9"]])
        XCTAssertEqual(payload.tappedSynthesisIds, [])
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
