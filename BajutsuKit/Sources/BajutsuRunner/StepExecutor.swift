import Foundation

/// Runs bundled steps on the runner itself (BE-0409): selectors resolve against one snapshot, a tap
/// acts on the resolved element as `POST /tap` does with its handle, and a wait is a snapshot loop
/// at `pollInterval` rather than the host's HTTP poll.
///
/// Runs synchronously on its caller's thread and sleeps there between polls, so the caller must not
/// be the main thread: the actuators hop to it themselves.
internal struct StepExecutor {
    /// What `GET /health` states as `stepExecutor`; raise it whenever a step's meaning on the wire
    /// changes, so a driver can refuse a runner it would misread.
    internal static let revision: Int = 1

    /// The BE-0409 snapshot cadence.
    private static let defaultPollInterval: Double = 0.035
    private static let nanosPerMillisecond: Double = 1e6

    internal var actuators: StepActuators
    /// The BE-0409 snapshot cadence; only the remainder after each read is slept, like the host's
    /// `_adaptive_sleep`.
    internal var pollInterval: Double = Self.defaultPollInterval
    internal var now: () -> UInt64 = { DispatchTime.now().uptimeNanoseconds }
    internal var sleep: (Double) -> Void = { Thread.sleep(forTimeInterval: $0) }
    internal var tuning = ExecutorTuning()

    internal let memory = StepClock()

    private static func resolvable(_ snapshot: ElementSnapshot) -> ResolvableElement {
        ResolvableElement(
            identifier: snapshot.identifier,
            label: snapshot.label,
            value: snapshot.value,
            traits: snapshot.traits,
            frame: [snapshot.frame.x, snapshot.frame.y, snapshot.frame.width, snapshot.frame.height]
        )
    }

    /// Runs *steps* in order and stops at the first that is not `ok`, as the host's step loop does;
    /// the BE-0408 README leaves mid-bundle failure handling to this first implementation.
    internal func run(_ steps: [ExecutorStep]) -> [StepOutcome] {
        var outcomes: [StepOutcome] = []
        for step in steps {
            let outcome: StepOutcome = self.runOne(step)
            outcomes.append(outcome)
            if outcome.status != .ok {
                break
            }
        }
        return outcomes
    }

    internal func runOne(_ step: ExecutorStep) -> StepOutcome {
        let start: UInt64 = self.now()
        var timing = StepTiming()
        var report = TapReport()
        switch step {
        // swift-format's `UseLetInEveryBoundCaseVariable` requires the `let` on each binding.
        // swiftlint:disable:next pattern_matching_keywords
        case .tap(let selector, let taps, let duration):
            report = self.tap(selector, taps: taps, duration: duration, &timing)

        case .type(let text):
            let result: TapResult = self.measured(&timing.actuateMs) { self.actuators.typeText(text) }
            self.actuated()
            report.verdict = StepVerdict(status: self.status(result), message: nil)

        case .wait(let spec):
            report.verdict = self.wait(spec, &timing)

        case .assert(let spec):
            let tree: [ResolvableElement] = self.read(&timing)
            report.verdict = self.measured(&timing.resolveMs) { self.evaluate(spec, tree) }
        }
        timing.totalMs = self.milliseconds(self.now() - start)
        return StepOutcome(
            status: report.verdict.status,
            message: report.verdict.message,
            timing: timing,
            element: report.element,
            resolution: report.resolution,
            synthesisId: report.synthesisId
        )
    }

    // MARK: - Steps

    /// Always a fresh read of the `GET /elements` tree, never one from before: the host resolves a
    /// tap that way, and an app can change its screen with nothing actuating it.
    private func tap(
        _ selector: SelectorSpec,
        taps: Int,
        duration: Double,
        _ timing: inout StepTiming
    ) -> TapReport {
        timing.polls += 1
        let snapshots: [ElementSnapshot] = self.measured(&timing.snapshotMs) { self.actuators.tapSnapshot() }
        let tree: [ResolvableElement] = self.measured(&timing.resolveMs) { snapshots.map(Self.resolvable) }
        let resolved: Result<Int, SelectorFailure> = self.measured(&timing.resolveMs) {
            SelectorResolver.resolveUnique(tree, selector)
        }
        switch resolved {
        case .failure(let failure):
            return TapReport(verdict: self.failed(failure), resolution: failure)

        case .success(let index):
            let delivered: TapDelivered = self.measured(&timing.actuateMs) {
                self.actuators.tap(snapshots[index], taps, duration)
            }
            self.actuated()
            return TapReport(
                verdict: StepVerdict(status: self.status(delivered.result), message: nil),
                element: tree[index],
                synthesisId: delivered.synthesisId
            )
        }
    }

    // MARK: - Plumbing

    private func actuated() {
        self.memory.lastActuation = self.now()
    }

    internal func read(_ timing: inout StepTiming) -> [ResolvableElement] {
        timing.polls += 1
        let snapshots: [ElementSnapshot] = self.measured(&timing.snapshotMs) { self.actuators.snapshot() }
        return self.measured(&timing.resolveMs) { snapshots.map(Self.resolvable) }
    }

    internal func measured<T>(_ bucket: inout Double, _ work: () -> T) -> T {
        let started: UInt64 = self.now()
        let result: T = work()
        bucket += self.milliseconds(self.now() - started)
        return result
    }

    internal func milliseconds(_ nanos: UInt64) -> Double { Double(nanos) / Self.nanosPerMillisecond }

    internal func failed(_ failure: SelectorFailure) -> StepVerdict {
        switch failure {
        case .notFound(let what):
            return StepVerdict(status: .notFound, message: what)

        case .ambiguous(let count):
            return StepVerdict(status: .failed, message: "ambiguous selector: \(count) matches")

        case .invalidPattern(let pattern):
            return StepVerdict(status: .failed, message: "invalid pattern: \(pattern)")
        }
    }

    private func status(_ result: TapResult) -> StepStatus {
        switch result {
        case .ok:
            return .ok

        case .stale:
            return .stale

        case .notFound:
            return .notFound

        case .notHittable:
            return .notHittable

        case .valueNotFound:
            return .valueNotFound
        }
    }
}
