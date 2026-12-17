import Foundation

extension StepExecutor {
    /// Consecutive unchanged reads before a screen counts as settled (`_SETTLE_POLLS`).
    private static let settlePolls: Int = 2
    private static let nanosPerMillisecondCount: UInt64 = 1_000_000
    private static let millisecondsPerSecond: Double = 1_000
    private static let nanosPerSecond: Double = 1e9

    internal func wait(_ spec: WaitSpec, _ timing: inout StepTiming) -> StepVerdict {
        let deadline: UInt64 = self.now() + UInt64(spec.timeoutMs) * Self.nanosPerMillisecondCount
        let seconds: Double = Double(spec.timeoutMs) / Self.millisecondsPerSecond
        switch spec.mode {
        case .for, .gone:
            guard let selector = spec.selector else {
                return StepVerdict(status: .failed, message: "wait \(spec.mode.rawValue) needs a selector")
            }
            let want: Bool = spec.mode == .for
            return self.poll(deadline, &timing) { tree in
                switch Result { try SelectorResolver.findAll(tree, selector) } {
                case .success(let hits):
                    return !hits.isEmpty == want ? .passed : nil

                case .failure(let error):
                    return StepVerdict(status: .failed, message: "\(error)")
                }
            } onTimeout: {
                StepVerdict(
                    status: .timeout,
                    message: "wait timeout: \(spec.mode.rawValue) \(self.describe(selector)) (\(seconds)s)"
                )
            }

        case .screenChanged:
            let before: [ResolvableElement] = self.read(&timing)
            return self.poll(deadline, &timing) { tree in
                tree != before ? .passed : nil
            } onTimeout: {
                StepVerdict(status: .timeout, message: "wait timeout: screenChanged (\(seconds)s)")
            }

        case .settled:
            // The host's tree-diff rule (`_wait_settled`, `_SETTLE_POLLS = 2`): two consecutive reads
            // unchanged from the previous one, with an identified element, and a deadline that passes
            // rather than fails. It never reads the BE-0310 transition signal, so the driver keeps
            // every wait on the host.
            var previous: [ResolvableElement] = self.read(&timing)
            var stable: Int = 0
            return self.poll(deadline, &timing) { current in
                if current == previous, current.contains(where: { $0.identifier != nil }) {
                    stable += 1
                } else {
                    stable = 0
                    previous = current
                }
                return stable >= Self.settlePolls ? .passed : nil
            } onTimeout: {
                .passed
            }
        }
    }

    /// Reads, checks, and sleeps the cadence's remainder until *check* decides or *deadline* passes.
    private func poll(
        _ deadline: UInt64,
        _ timing: inout StepTiming,
        _ check: ([ResolvableElement]) -> StepVerdict?,
        onTimeout: () -> StepVerdict
    ) -> StepVerdict {
        while true {
            let started: UInt64 = self.now()
            let tree: [ResolvableElement] = self.read(&timing)
            if let decided = self.measured(&timing.resolveMs, { check(tree) }) {
                return decided
            }
            if self.now() >= deadline {
                return onTimeout()
            }
            var interval: Double = self.pollInterval
            if let fast = self.tuning.fastPollInterval, let last = self.memory.lastActuation,
                self.milliseconds(self.now() - last) < self.tuning.fastPollWindowMs
            {
                interval = fast
            }
            let remaining: Double = interval - Double(self.now() - started) / Self.nanosPerSecond
            if remaining > 0 {
                self.measured(&timing.sleepMs) { self.sleep(remaining) }
            }
        }
    }

    /// A compact `key=value` rendering for messages, after the host's `sel_str`.
    private func describe(_ selector: SelectorSpec) -> String {
        var parts: [String] = []
        if let ids = selector.id {
            parts.append("id=\(ids.count == 1 ? ids[0] : ids.description)")
        }
        if let patterns = selector.idMatches {
            parts.append("idMatches=\(patterns.count == 1 ? patterns[0] : patterns.description)")
        }
        if let label = selector.label {
            parts.append("label=\(label)")
        }
        if let pattern = selector.labelMatches {
            parts.append("labelMatches=\(pattern)")
        }
        if let value = selector.value {
            parts.append("value=\(value)")
        }
        if let traits = selector.traits {
            parts.append("traits=\(traits)")
        }
        if let index = selector.index {
            parts.append("index=\(index)")
        }
        if let within = selector.within {
            parts.append("within(\(self.describe(within.selector)))")
        }
        return parts.joined(separator: " ")
    }
}
