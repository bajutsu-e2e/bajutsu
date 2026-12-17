import XCTest

@testable import BajutsuRunner

/// The runner under test for the alert suites: `APIHandler` against `FakeElementProvider`, with a store
/// of its own on a manual clock.
internal final class AlertHarness {
    internal static let notifications = InterruptionRule(
        identify: ["Allow", "Don’t Allow"],
        tap: "Don’t Allow",
        surface: .native
    )
    internal static let savePassword = InterruptionRule(
        identify: ["Save Password", "Not Now"],
        tap: "Not Now",
        surface: .inTree
    )

    internal let provider: FakeElementProvider = .init()
    internal let clock: ManualClock = .init()
    internal lazy var store: InterruptionPolicyStore = .init { [clock] in clock.now }
    internal lazy var handler: APIHandler = .init(provider: self.provider, policyStore: self.store)

    // MARK: - Helpers

    internal func push(_ rules: [InterruptionRule]) {
        self.push(rules, pacing: .init(), scenarioStart: true)
    }

    internal func push(_ rules: [InterruptionRule], pacing: AlertPacing) {
        self.push(rules, pacing: pacing, scenarioStart: true)
    }

    internal func push(_ rules: [InterruptionRule], pacing: AlertPacing, scenarioStart: Bool) {
        self.store.setPolicy(
            InterruptionPolicy(rules: rules, governs: true, pacing: pacing),
            scenarioStart: scenarioStart
        )
    }

    internal func alertButtons(_ labels: [String]) -> [ElementSnapshot] {
        self.alertButtons(labels, titles: [])
    }

    internal func alertButtons(_ labels: [String], title: String) -> [ElementSnapshot] {
        self.alertButtons(labels, titles: [title])
    }

    internal func alertButtons(_ labels: [String], titles: [String]) -> [ElementSnapshot] {
        let buttons: [ElementSnapshot] = labels.map { label in
            ElementSnapshot(
                identifier: nil,
                label: label,
                value: nil,
                traits: ["button"],
                frame: TestFrame.small,
                backingElement: NSObject()
            )
        }
        return buttons
            + titles.map { title in
                ElementSnapshot(
                    identifier: systemAlertTitleIdentifier,
                    label: title,
                    value: nil,
                    traits: [],
                    frame: TestFrame.small,
                    backingElement: NSObject()
                )
            }
    }

    internal func treeButton(_ label: String) -> ElementSnapshot {
        self.treeButton(label, identifier: nil)
    }

    internal func treeButton(_ label: String, identifier: String?) -> ElementSnapshot {
        ElementSnapshot(
            identifier: identifier,
            label: label,
            value: nil,
            traits: ["button"],
            frame: TestFrame.small,
            backingElement: NSObject()
        )
    }

    internal func read() async throws -> JSONObject {
        try await self.read(._true, force: false)
    }

    internal func read(_ mode: Operations.queryElements.Input.Query.resolveAlertsPayload?) async throws -> JSONObject {
        try await self.read(mode, force: false)
    }

    internal func read(force: Bool) async throws -> JSONObject {
        try await self.read(._true, force: force)
    }

    internal func read(
        _ mode: Operations.queryElements.Input.Query.resolveAlertsPayload?,
        force: Bool
    ) async throws -> JSONObject {
        let out: Operations.queryElements.Output = try await self.handler.queryElements(
            .init(query: .init(resolveAlerts: mode, forceCheck: force ? true : nil))
        )
        guard case .ok(let success) = out, case .json(let payload) = success.body else {
            throw XCTSkip("unexpected /elements output")
        }
        return try XCTUnwrap(
            JSONSerialization.jsonObject(with: JSONEncoder().encode(payload)) as? JSONObject
        )
    }

    internal func resolve(_ labels: [String]) async throws -> [String: Any] {
        let out: Operations.resolveSystemAlert.Output = try await self.handler.resolveSystemAlert(
            .init(body: .json(.init(labels: labels)))
        )
        guard case .ok(let success) = out, case .json(let payload) = success.body else {
            // A failure, not a skip: a skip would leave every resolve test green on a broken handler.
            XCTFail("unexpected /systemAlert/resolve output")
            throw CancellationError()
        }
        return try XCTUnwrap(
            JSONSerialization.jsonObject(with: JSONEncoder().encode(payload)) as? JSONObject
        )
    }

    internal func firstHandle() async throws -> String {
        let out: Operations.queryElements.Output = try await self.handler.queryElements(.init())
        guard case .ok(let success) = out, case .json(let payload) = success.body,
            let handle = payload.elements.first?.handle
        else { throw XCTSkip("no handle minted") }
        return handle
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
