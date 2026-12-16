import Foundation

extension StepExecutor {
    /// Mirrors `bajutsu/common/assertions/evaluate/_functions.py` for the selector-resolving kinds.
    internal func evaluate(_ spec: AssertSpec, _ tree: [ResolvableElement]) -> StepVerdict {
        switch spec.kind {
        case .exists:
            return self.existsVerdict(spec, tree)

        case .count:
            return self.countVerdict(spec, tree)

        case .value, .label:
            return self.textVerdict(spec, tree)

        case .enabled, .disabled, .selected:
            return self.traitVerdict(spec, tree)
        }
    }

    private func existsVerdict(_ spec: AssertSpec, _ tree: [ResolvableElement]) -> StepVerdict {
        let hits: [Int]
        do {
            hits = try SelectorResolver.findAll(tree, spec.selector)
        } catch {
            return StepVerdict(status: .failed, message: "\(error)")
        }
        let found: Bool = !hits.isEmpty
        if found != spec.negate {
            return .passed
        }
        let want: String = spec.negate ? "absent" : "present"
        return StepVerdict(status: .failed, message: "expected \(want) but was \(found ? "present" : "absent")")
    }

    private func countVerdict(_ spec: AssertSpec, _ tree: [ResolvableElement]) -> StepVerdict {
        guard let countOp = spec.count else {
            return StepVerdict(status: .failed, message: "count needs equals, atLeast, or atMost")
        }
        let found: Int
        do {
            found = try SelectorResolver.findAll(tree, spec.selector).count
        } catch {
            return StepVerdict(status: .failed, message: "\(error)")
        }
        let holds: Bool
        let name: String
        let wanted: Int
        switch countOp {
        case .equals(let expected):
            (holds, name, wanted) = (found == expected, "equals", expected)

        case .atLeast(let expected):
            (holds, name, wanted) = (found >= expected, "atLeast", expected)

        case .atMost(let expected):
            (holds, name, wanted) = (found <= expected, "atMost", expected)
        }
        return holds
            ? .passed : StepVerdict(status: .failed, message: "expected count \(name)=\(wanted) but n=\(found)")
    }

    private func textVerdict(_ spec: AssertSpec, _ tree: [ResolvableElement]) -> StepVerdict {
        guard let textOp = spec.text else {
            return StepVerdict(status: .failed, message: "\(spec.kind.rawValue) needs equals, contains, or matches")
        }
        switch SelectorResolver.resolveUnique(tree, spec.selector) {
        case .failure(let failure):
            return self.failed(failure)

        case .success(let index):
            let element: ResolvableElement = tree[index]
            return self.compare(spec.kind == .value ? element.value : element.label, textOp)
        }
    }

    private func traitVerdict(_ spec: AssertSpec, _ tree: [ResolvableElement]) -> StepVerdict {
        let traits: [String]
        switch SelectorResolver.resolveUnique(tree, spec.selector) {
        case .failure(let failure):
            return self.failed(failure)

        case .success(let index):
            traits = tree[index].traits
        }
        let holds: Bool
        switch spec.kind {
        case .enabled:
            holds = !traits.contains("notEnabled")

        case .disabled:
            holds = traits.contains("notEnabled")

        default:
            holds = traits.contains("selected")
        }
        return holds
            ? .passed : StepVerdict(status: .failed, message: "not \(spec.kind.rawValue): traits=\(traits)")
    }

    private func compare(_ actual: String?, _ textOp: AssertSpec.TextOp) -> StepVerdict {
        let name: String
        let expected: String
        let holds: Bool
        switch textOp {
        // Code points, as the host compares `str`: Swift's `==` and `contains` would call an NFC and
        // an NFD spelling equal where the host does not.
        case .equals(let wanted):
            (name, expected, holds) = ("equals", wanted, actual.map { sameText($0, wanted) } ?? false)

        case .contains(let wanted):
            (name, expected, holds) = ("contains", wanted, actual.map { codePointsContain($0, wanted) } ?? false)

        case .matches(let pattern):
            // NSRegularExpression is ICU, not Python `re`, so this is no parity claim; the driver
            // never sends an assertion here (BE-0409).
            guard let regex = try? NSRegularExpression(pattern: pattern) else {
                return StepVerdict(status: .failed, message: "invalid pattern: \(pattern)")
            }
            (name, expected) = ("matches", pattern)
            holds =
                actual.map { text in
                    regex.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)) != nil
                } ?? false
        }
        if holds {
            return .passed
        }
        return StepVerdict(
            status: .failed,
            message: "expected \(name)=\(expected.debugDescription) but actual=\(actual?.debugDescription ?? "None")"
        )
    }
}
