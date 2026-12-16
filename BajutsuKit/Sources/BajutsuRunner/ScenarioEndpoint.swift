/// Translates `POST /scenario` (BE-0408 stage 4) between the generated types and the executor's.
///
/// `ScenarioStep.payload` generates as an untyped `OpenAPIValueContainer`, because the contract
/// cannot tie its shape to `kind` in a form the generator supports (see the schema's description).
/// Each payload is therefore re-encoded and decoded into the generated schema its `kind` names,
/// which keeps that schema's own `additionalProperties: false` check.
internal enum ScenarioEndpoint {
    internal struct Invalid: Error, CustomStringConvertible {
        internal let description: String
    }

    internal static func steps(_ request: Components.Schemas.ScenarioRequest) throws -> [ExecutorStep] {
        guard !request.steps.isEmpty else {
            throw Invalid(description: "steps is empty")
        }
        return try request.steps.enumerated().map { index, step in
            do {
                return try Self.decode(step)
            } catch let error as Invalid {
                throw Invalid(description: "step \(index): \(error.description)")
            } catch {
                throw Invalid(description: "step \(index): payload does not match \(step.kind.rawValue): \(error)")
            }
        }
    }

    internal static func reply(
        _ outcomes: [StepOutcome],
        queueMs: Double,
        totalMs: Double
    ) -> Components.Schemas.ScenarioReply {
        .init(
            results: outcomes.map { outcome in
                .init(
                    status: Self.wireStatus(outcome.status),
                    message: outcome.message,
                    element: outcome.element.map(Self.wireElement),
                    resolution: outcome.resolution.map(Self.wireResolution),
                    synthesisId: outcome.synthesisId,
                    timing: .init(
                        totalMs: outcome.timing.totalMs,
                        snapshotMs: outcome.timing.snapshotMs,
                        resolveMs: outcome.timing.resolveMs,
                        actuateMs: outcome.timing.actuateMs,
                        sleepMs: outcome.timing.sleepMs,
                        polls: outcome.timing.polls
                    )
                )
            },
            timing: .init(queueMs: queueMs, totalMs: totalMs),
            labels: [],
            unmatched: []
        )
    }

    /// *element* as `GET /elements` writes it, an absent key standing for nil.
    internal static func wireElement(_ element: ResolvableElement) -> Components.Schemas.ScenarioResolvedElement {
        .init(
            identifier: element.identifier,
            label: element.label,
            value: element.value,
            traits: element.traits,
            frame: element.frame
        )
    }

    /// *failure* in the contract's vocabulary.
    ///
    /// The `notFound` message is the host's own wording up
    /// to its selector (`resolve_unique`), which the driver completes with its selector's repr.
    internal static func wireResolution(
        _ failure: SelectorFailure
    ) -> Components.Schemas.ScenarioResolutionFailure {
        switch failure {
        case .notFound(let message):
            return .init(kind: .notFound, message: message)

        case .ambiguous(let count):
            return .init(kind: .ambiguous, candidates: count)

        case .invalidPattern(let pattern):
            return .init(kind: .invalidPattern, message: pattern)
        }
    }

    /// *status* in the contract's vocabulary.
    ///
    /// `StepStatusMirrorTests` pins the two enums together; a
    /// status the contract lacks still answers as a failed step rather than trapping the runner.
    internal static func wireStatus(_ status: StepStatus) -> Components.Schemas.ScenarioStepResult.statusPayload {
        Components.Schemas.ScenarioStepResult.statusPayload(rawValue: status.rawValue) ?? .failed
    }
}
