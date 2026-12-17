import Foundation

extension ScenarioEndpoint {
    internal static func decode(_ step: Components.Schemas.ScenarioStep) throws -> ExecutorStep {
        let json: Data = try JSONEncoder().encode(step.payload)
        let decoder = JSONDecoder()
        switch step.kind {
        case .tap:
            let tap: Components.Schemas.ScenarioTapRequest = try decoder.decode(
                Components.Schemas.ScenarioTapRequest.self,
                from: json
            )
            return .tap(
                selector: Self.selector(tap.selector),
                taps: max(tap.taps ?? 1, 1),
                duration: max(tap.duration ?? 0, 0)
            )

        case ._type:
            return .type(text: try decoder.decode(Components.Schemas.TypeRequest.self, from: json).text)

        case .wait:
            return .wait(try Self.wait(decoder.decode(Components.Schemas.WaitRequest.self, from: json)))

        case .assert:
            return .assert(try Self.assertion(decoder.decode(Components.Schemas.AssertRequest.self, from: json)))
        }
    }

    private static func wait(_ request: Components.Schemas.WaitRequest) throws -> WaitSpec {
        guard let mode = WaitSpec.Mode(rawValue: request.mode.rawValue) else {
            throw Invalid(description: "wait mode \(request.mode.rawValue) is not one the executor runs")
        }
        // The rule the draft's `if` / `then` carried, which the live schema leaves to prose.
        switch (mode, request.selector) {
        case (.for, nil), (.gone, nil):
            throw Invalid(description: "wait \(mode.rawValue) needs a selector")

        case (.screenChanged, .some), (.settled, .some):
            throw Invalid(description: "wait \(mode.rawValue) takes no selector")

        default:
            break
        }
        return WaitSpec(mode: mode, selector: request.selector.map(Self.selector), timeoutMs: request.timeoutMs)
    }

    private static func assertion(_ request: Components.Schemas.AssertRequest) throws -> AssertSpec {
        guard let kind = AssertSpec.Kind(rawValue: request.kind.rawValue) else {
            throw Invalid(description: "assert kind \(request.kind.rawValue) is not one the executor runs")
        }
        var spec = AssertSpec(kind: kind, selector: Self.selector(request.selector), negate: request.negate ?? false)
        switch kind {
        case .value, .label:
            spec.text = try Self.textOp(request, kind)

        case .count:
            spec.count = try Self.countOp(request)

        case .exists, .enabled, .disabled, .selected:
            break
        }
        return spec
    }

    private static func textOp(
        _ request: Components.Schemas.AssertRequest,
        _ kind: AssertSpec.Kind
    ) throws -> AssertSpec.TextOp {
        var ops: [AssertSpec.TextOp] = []
        if case .case1(let expected)? = request.equals {
            ops.append(.equals(expected))
        }
        if let expected = request.contains {
            ops.append(.contains(expected))
        }
        if let pattern = request.matches {
            ops.append(.matches(pattern))
        }
        guard ops.count == 1 else {
            throw Invalid(description: "\(kind.rawValue) needs exactly one of equals, contains, matches")
        }
        return ops[0]
    }

    private static func countOp(_ request: Components.Schemas.AssertRequest) throws -> AssertSpec.CountOp {
        var ops: [AssertSpec.CountOp] = []
        if case .case2(let expected)? = request.equals {
            ops.append(.equals(expected))
        }
        if let expected = request.atLeast {
            ops.append(.atLeast(expected))
        }
        if let expected = request.atMost {
            ops.append(.atMost(expected))
        }
        guard ops.count == 1 else {
            throw Invalid(description: "count needs exactly one of equals, atLeast, atMost")
        }
        return ops[0]
    }

    private static func selector(_ wire: Components.Schemas.Selector) -> SelectorSpec {
        SelectorSpec(
            id: wire.id.map(Self.candidates),
            idMatches: wire.idMatches.map(Self.candidates),
            label: wire.label,
            labelMatches: wire.labelMatches,
            traits: wire.traits,
            value: wire.value,
            within: wire.within.map(Self.selector),
            index: wire.index
        )
    }

    private static func candidates(_ payload: Components.Schemas.Selector.idPayload) -> [String] {
        switch payload {
        case .case1(let one):
            return [one]

        case .case2(let many):
            return many
        }
    }

    private static func candidates(_ payload: Components.Schemas.Selector.idMatchesPayload) -> [String] {
        switch payload {
        case .case1(let one):
            return [one]

        case .case2(let many):
            return many
        }
    }
}
