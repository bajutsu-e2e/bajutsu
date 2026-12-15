import Foundation
import OpenAPIRuntime

/// Translates `POST /scenario` (BE-0408 stage 4) between the generated types and the executor's.
///
/// `ScenarioStep.payload` generates as an untyped `OpenAPIValueContainer`, because the contract
/// cannot tie its shape to `kind` in a form the generator supports (see the schema's description).
/// Each payload is therefore re-encoded and decoded into the generated schema its `kind` names,
/// which keeps that schema's own `additionalProperties: false` check.
enum ScenarioEndpoint {
    struct Invalid: Error, CustomStringConvertible {
        let description: String
    }

    static func steps(_ request: Components.Schemas.ScenarioRequest) throws -> [ExecutorStep] {
        guard !request.steps.isEmpty else { throw Invalid(description: "steps is empty") }
        return try request.steps.enumerated().map { index, step in
            do { return try decode(step) } catch let error as Invalid {
                throw Invalid(description: "step \(index): \(error.description)")
            } catch {
                throw Invalid(description: "step \(index): payload does not match \(step.kind.rawValue): \(error)")
            }
        }
    }

    static func reply(
        _ outcomes: [StepOutcome], queueMs: Double, totalMs: Double
    ) -> Components.Schemas.ScenarioReply {
        .init(
            results: outcomes.map { outcome in
                .init(
                    status: wireStatus(outcome.status),
                    message: outcome.message,
                    element: outcome.element.map(wireElement),
                    resolution: outcome.resolution.map(wireResolution),
                    synthesisId: outcome.synthesisId,
                    timing: .init(
                        totalMs: outcome.timing.totalMs, snapshotMs: outcome.timing.snapshotMs,
                        resolveMs: outcome.timing.resolveMs, actuateMs: outcome.timing.actuateMs,
                        sleepMs: outcome.timing.sleepMs, polls: outcome.timing.polls
                    )
                )
            },
            timing: .init(queueMs: queueMs, totalMs: totalMs),
            labels: [],
            unmatched: []
        )
    }

    /// *element* as `GET /elements` writes it, an absent key standing for nil.
    static func wireElement(_ element: ResolvableElement) -> Components.Schemas.ScenarioResolvedElement {
        .init(
            identifier: element.identifier, label: element.label, value: element.value,
            traits: element.traits, frame: element.frame
        )
    }

    /// *failure* in the contract's vocabulary. The `notFound` message is the host's own wording up
    /// to its selector (`resolve_unique`), which the driver completes with its selector's repr.
    static func wireResolution(_ failure: SelectorFailure) -> Components.Schemas.ScenarioResolutionFailure {
        switch failure {
        case .notFound(let message): return .init(kind: .notFound, message: message)
        case .ambiguous(let count): return .init(kind: .ambiguous, candidates: count)
        case .invalidPattern(let pattern): return .init(kind: .invalidPattern, message: pattern)
        }
    }

    /// *status* in the contract's vocabulary. `StepStatusMirrorTests` pins the two enums together; a
    /// status the contract lacks still answers as a failed step rather than trapping the runner.
    static func wireStatus(_ status: StepStatus) -> Components.Schemas.ScenarioStepResult.statusPayload {
        Components.Schemas.ScenarioStepResult.statusPayload(rawValue: status.rawValue) ?? .failed
    }

    // MARK: - Decoding

    private static func decode(_ step: Components.Schemas.ScenarioStep) throws -> ExecutorStep {
        let json = try JSONEncoder().encode(step.payload)
        let decoder = JSONDecoder()
        switch step.kind {
        case .tap:
            let tap = try decoder.decode(Components.Schemas.ScenarioTapRequest.self, from: json)
            return .tap(
                selector: selector(tap.selector), taps: max(tap.taps ?? 1, 1),
                duration: max(tap.duration ?? 0, 0)
            )
        case ._type:
            return .type(text: try decoder.decode(Components.Schemas.TypeRequest.self, from: json).text)
        case .wait:
            let wait = try decoder.decode(Components.Schemas.WaitRequest.self, from: json)
            guard let mode = WaitSpec.Mode(rawValue: wait.mode.rawValue) else {
                throw Invalid(description: "wait mode \(wait.mode.rawValue) is not one the executor runs")
            }
            // The rule the draft's `if` / `then` carried, which the live schema leaves to prose.
            switch (mode, wait.selector) {
            case (.for, nil), (.gone, nil):
                throw Invalid(description: "wait \(mode.rawValue) needs a selector")
            case (.screenChanged, .some), (.settled, .some):
                throw Invalid(description: "wait \(mode.rawValue) takes no selector")
            default: break
            }
            return .wait(WaitSpec(mode: mode, selector: wait.selector.map(selector), timeoutMs: wait.timeoutMs))
        case .assert:
            return .assert(try assertion(decoder.decode(Components.Schemas.AssertRequest.self, from: json)))
        }
    }

    private static func assertion(_ request: Components.Schemas.AssertRequest) throws -> AssertSpec {
        guard let kind = AssertSpec.Kind(rawValue: request.kind.rawValue) else {
            throw Invalid(description: "assert kind \(request.kind.rawValue) is not one the executor runs")
        }
        var spec = AssertSpec(kind: kind, selector: selector(request.selector), negate: request.negate ?? false)
        switch kind {
        case .value, .label:
            var ops: [AssertSpec.TextOp] = []
            if case .case1(let s)? = request.equals { ops.append(.equals(s)) }
            if let s = request.contains { ops.append(.contains(s)) }
            if let s = request.matches { ops.append(.matches(s)) }
            guard ops.count == 1 else { throw Invalid(description: "\(kind.rawValue) needs exactly one of equals, contains, matches") }
            spec.text = ops[0]
        case .count:
            var ops: [AssertSpec.CountOp] = []
            if case .case2(let n)? = request.equals { ops.append(.equals(n)) }
            if let n = request.atLeast { ops.append(.atLeast(n)) }
            if let n = request.atMost { ops.append(.atMost(n)) }
            guard ops.count == 1 else { throw Invalid(description: "count needs exactly one of equals, atLeast, atMost") }
            spec.count = ops[0]
        case .exists, .enabled, .disabled, .selected:
            break
        }
        return spec
    }

    private static func selector(_ wire: Components.Schemas.Selector) -> SelectorSpec {
        SelectorSpec(
            id: wire.id.map(candidates), idMatches: wire.idMatches.map(candidates),
            label: wire.label, labelMatches: wire.labelMatches, traits: wire.traits,
            value: wire.value, within: wire.within.map(selector), index: wire.index
        )
    }

    private static func candidates(_ payload: Components.Schemas.Selector.idPayload) -> [String] {
        switch payload {
        case .case1(let one): return [one]
        case .case2(let many): return many
        }
    }

    private static func candidates(_ payload: Components.Schemas.Selector.idMatchesPayload) -> [String] {
        switch payload {
        case .case1(let one): return [one]
        case .case2(let many): return many
        }
    }
}
