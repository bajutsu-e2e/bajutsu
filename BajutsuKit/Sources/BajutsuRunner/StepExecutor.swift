import Foundation

/// One bundled step of `POST /scenario` (BE-0408 stage 4), decoded out of the generated types so
/// the executor stays free of both XCTest and the generator.
enum ExecutorStep: Equatable {
    case tap(selector: SelectorSpec, taps: Int, duration: Double)
    case type(text: String)
    case wait(WaitSpec)
    case assert(AssertSpec)
}

struct WaitSpec: Equatable {
    enum Mode: String { case `for`, gone, screenChanged, settled }
    var mode: Mode
    var selector: SelectorSpec?
    var timeoutMs: Int
}

struct AssertSpec: Equatable {
    enum Kind: String { case exists, value, label, count, enabled, disabled, selected }
    enum TextOp: Equatable { case equals(String), contains(String), matches(String) }
    enum CountOp: Equatable { case equals(Int), atLeast(Int), atMost(Int) }
    var kind: Kind
    var selector: SelectorSpec
    var negate = false
    var text: TextOp?
    var count: CountOp?
}

/// The closed status vocabulary of `ScenarioStepResult.status` (BE-0408).
enum StepStatus: String, Equatable {
    case ok, stale, timeout, failed
    case notFound = "not-found"
    case notHittable = "not-hittable"
    case valueNotFound = "value-not-found"
}

/// Where one step's time went, in milliseconds.
struct StepTiming: Equatable {
    var totalMs = 0.0
    var snapshotMs = 0.0
    var resolveMs = 0.0
    var actuateMs = 0.0
    var sleepMs = 0.0
    var polls = 0
}

struct StepOutcome: Equatable {
    var status: StepStatus
    var message: String?
    var timing: StepTiming
    /// The element a tap's selector resolved to, whatever the tap's own status.
    var element: ResolvableElement?
    /// Why a selector did not resolve to one element, for the host to raise its own error.
    var resolution: SelectorFailure?
    /// The touch a tap synthesized (BE-0462); nil when it synthesized none.
    var synthesisId: String?
}

/// A tap's outcome and the id of the touch it synthesized, if it synthesized one.
struct TapDelivered: Equatable {
    var result: TapResult
    var synthesisId: String?
}

/// The provider calls the executor makes, each already wrapped by the caller in whatever main-thread
/// hop and exception catch its context needs. `APIHandler` supplies the serialized hop; a unit test
/// can call a fake provider directly.
struct StepActuators {
    /// The read a wait or an assertion polls.
    var snapshot: () -> [ElementSnapshot]
    /// The read a tap resolves against: the tree `GET /elements` returns, whatever the tuning.
    var tapSnapshot: () -> [ElementSnapshot]
    /// Taps one element of a `tapSnapshot` read as `POST /tap` with its handle does.
    var tap: (_ element: ElementSnapshot, _ taps: Int, _ duration: Double) -> TapDelivered
    var typeText: (String) -> TapResult

    /// Calls *provider* on the current thread, with no hop and no catch; *tuning* picks the read.
    static func direct(_ provider: ElementProviding, tuning: ExecutorTuning = ExecutorTuning()) -> StepActuators {
        StepActuators(
            snapshot: tuning.leanRead ? { provider.queryResolvableElements() } : { provider.queryElements() },
            tapSnapshot: { provider.queryElements() },
            tap: { TapDelivered(result: provider.tap(backingElement: $0.backingElement, taps: $1, duration: $2)) },
            typeText: { provider.typeText($0) }
        )
    }
}

/// Runs bundled steps on the runner itself (BE-0409): selectors resolve against one snapshot, a tap
/// acts on the resolved element as `POST /tap` does with its handle, and a wait is a snapshot loop
/// at `pollInterval` rather than the host's HTTP poll.
///
/// Runs synchronously on its caller's thread and sleeps there between polls, so the caller must not
/// be the main thread: the actuators hop to it themselves.
struct StepExecutor {
    /// What `GET /health` states as `stepExecutor`; raise it whenever a step's meaning on the wire
    /// changes, so a driver can refuse a runner it would misread.
    static let revision = 1

    var actuators: StepActuators
    /// The BE-0409 snapshot cadence; only the remainder after each read is slept, like the host's
    /// `_adaptive_sleep`.
    var pollInterval: Double = 0.035
    var now: () -> UInt64 = { DispatchTime.now().uptimeNanoseconds }
    var sleep: (Double) -> Void = { Thread.sleep(forTimeInterval: $0) }
    var tuning = ExecutorTuning()

    /// When the last actuation happened, for the fast poll window. A class so the non-mutating step
    /// functions can update it.
    private final class Memory {
        var lastActuation: UInt64?
    }
    private let memory = Memory()

    /// Runs *steps* in order and stops at the first that is not `ok`, as the host's step loop does;
    /// the BE-0408 README leaves mid-bundle failure handling to this first implementation.
    func run(_ steps: [ExecutorStep]) -> [StepOutcome] {
        var outcomes: [StepOutcome] = []
        for step in steps {
            let outcome = runOne(step)
            outcomes.append(outcome)
            if outcome.status != .ok { break }
        }
        return outcomes
    }

    func runOne(_ step: ExecutorStep) -> StepOutcome {
        let start = now()
        var timing = StepTiming()
        var outcome: (StepStatus, String?)
        var tapped = TapReport()
        switch step {
        case let .tap(selector, taps, duration):
            tapped = tap(selector, taps: taps, duration: duration, &timing)
            outcome = (tapped.status, tapped.message)
        case let .type(text):
            let result = measured(&timing.actuateMs) { actuators.typeText(text) }
            actuated()
            outcome = (status(result), nil)
        case let .wait(spec):
            outcome = wait(spec, &timing)
        case let .assert(spec):
            let tree = read(&timing)
            outcome = measured(&timing.resolveMs) { evaluate(spec, tree) }
        }
        timing.totalMs = ms(now() - start)
        return StepOutcome(
            status: outcome.0, message: outcome.1, timing: timing, element: tapped.element,
            resolution: tapped.resolution, synthesisId: tapped.synthesisId)
    }

    /// What a tap step reports beyond its status.
    private struct TapReport {
        var status = StepStatus.ok
        var message: String?
        var element: ResolvableElement?
        var resolution: SelectorFailure?
        var synthesisId: String?
    }

    // MARK: - Steps

    /// Always a fresh read of the `GET /elements` tree, never one from before: the host resolves a
    /// tap that way, and an app can change its screen with nothing actuating it.
    private func tap(
        _ selector: SelectorSpec, taps: Int, duration: Double, _ timing: inout StepTiming
    ) -> TapReport {
        timing.polls += 1
        let snapshots = measured(&timing.snapshotMs) { actuators.tapSnapshot() }
        let tree = measured(&timing.resolveMs) { snapshots.map(Self.resolvable) }
        let resolved = measured(&timing.resolveMs) { SelectorResolver.resolveUnique(tree, selector) }
        switch resolved {
        case .failure(let failure):
            let (status, message) = failed(failure)
            return TapReport(status: status, message: message, resolution: failure)
        case .success(let index):
            let delivered = measured(&timing.actuateMs) { actuators.tap(snapshots[index], taps, duration) }
            actuated()
            return TapReport(
                status: status(delivered.result), element: tree[index], synthesisId: delivered.synthesisId)
        }
    }

    private func wait(_ spec: WaitSpec, _ timing: inout StepTiming) -> (StepStatus, String?) {
        let deadline = now() + UInt64(spec.timeoutMs) * 1_000_000
        let seconds = Double(spec.timeoutMs) / 1000
        switch spec.mode {
        case .for, .gone:
            guard let selector = spec.selector else { return (.failed, "wait \(spec.mode.rawValue) needs a selector") }
            let want = spec.mode == .for
            return poll(deadline, &timing) { tree in
                switch Result(catching: { try SelectorResolver.findAll(tree, selector) }) {
                case .success(let hits): return (!hits.isEmpty) == want ? (.ok, nil) : nil
                case .failure(let error): return (.failed, "\(error)")
                }
            } onTimeout: {
                (.timeout, "wait timeout: \(spec.mode.rawValue) \(describe(selector)) (\(seconds)s)")
            }
        case .screenChanged:
            let before = read(&timing)
            return poll(deadline, &timing) { tree in tree != before ? (.ok, nil) : nil } onTimeout: {
                (.timeout, "wait timeout: screenChanged (\(seconds)s)")
            }
        case .settled:
            // The host's tree-diff rule (`_wait_settled`, `_SETTLE_POLLS = 2`): two consecutive reads
            // unchanged from the previous one, with an identified element, and a deadline that passes
            // rather than fails. It never reads the BE-0310 transition signal, so the driver keeps
            // every wait on the host.
            var previous = read(&timing)
            var stable = 0
            return poll(deadline, &timing) { current in
                if current == previous, current.contains(where: { $0.identifier != nil }) {
                    stable += 1
                } else {
                    stable = 0
                    previous = current
                }
                return stable >= 2 ? (.ok, nil) : nil
            } onTimeout: { (.ok, nil) }
        }
    }

    /// Reads, checks, and sleeps the cadence's remainder until *check* decides or *deadline* passes.
    private func poll(
        _ deadline: UInt64, _ timing: inout StepTiming,
        _ check: ([ResolvableElement]) -> (StepStatus, String?)?,
        onTimeout: () -> (StepStatus, String?)
    ) -> (StepStatus, String?) {
        while true {
            let t0 = now()
            let tree = read(&timing)
            if let decided = measured(&timing.resolveMs, { check(tree) }) { return decided }
            if now() >= deadline { return onTimeout() }
            var interval = pollInterval
            if let fast = tuning.fastPollInterval, let last = memory.lastActuation,
               ms(now() - last) < tuning.fastPollWindowMs {
                interval = fast
            }
            let remaining = interval - Double(now() - t0) / 1e9
            if remaining > 0 { measured(&timing.sleepMs) { sleep(remaining) } }
        }
    }

    // MARK: - Assertions

    /// Mirrors `bajutsu/common/assertions/evaluate/_functions.py` for the selector-resolving kinds.
    private func evaluate(_ spec: AssertSpec, _ tree: [ResolvableElement]) -> (StepStatus, String?) {
        switch spec.kind {
        case .exists:
            let hits: [Int]
            do { hits = try SelectorResolver.findAll(tree, spec.selector) } catch { return (.failed, "\(error)") }
            let found = !hits.isEmpty
            if found != spec.negate { return (.ok, nil) }
            let want = spec.negate ? "absent" : "present"
            return (.failed, "expected \(want) but was \(found ? "present" : "absent")")
        case .count:
            guard let op = spec.count else { return (.failed, "count needs equals, atLeast, or atMost") }
            let n: Int
            do { n = try SelectorResolver.findAll(tree, spec.selector).count } catch { return (.failed, "\(error)") }
            let (holds, name, k): (Bool, String, Int) = switch op {
            case .equals(let k): (n == k, "equals", k)
            case .atLeast(let k): (n >= k, "atLeast", k)
            case .atMost(let k): (n <= k, "atMost", k)
            }
            return holds ? (.ok, nil) : (.failed, "expected count \(name)=\(k) but n=\(n)")
        case .value, .label:
            guard let op = spec.text else { return (.failed, "\(spec.kind.rawValue) needs equals, contains, or matches") }
            let element: ResolvableElement
            switch SelectorResolver.resolveUnique(tree, spec.selector) {
            case .failure(let failure): return failed(failure)
            case .success(let index): element = tree[index]
            }
            let actual = spec.kind == .value ? element.value : element.label
            return textVerdict(actual, op)
        case .enabled, .disabled, .selected:
            let traits: [String]
            switch SelectorResolver.resolveUnique(tree, spec.selector) {
            case .failure(let failure): return failed(failure)
            case .success(let index): traits = tree[index].traits
            }
            let holds = switch spec.kind {
            case .enabled: !traits.contains("notEnabled")
            case .disabled: traits.contains("notEnabled")
            default: traits.contains("selected")
            }
            return holds ? (.ok, nil) : (.failed, "not \(spec.kind.rawValue): traits=\(traits)")
        }
    }

    private func textVerdict(_ actual: String?, _ op: AssertSpec.TextOp) -> (StepStatus, String?) {
        let (name, expected): (String, String)
        let holds: Bool
        switch op {
        // Code points, as the host compares `str`: Swift's `==` and `contains` would call an NFC and
        // an NFD spelling equal where the host does not.
        case .equals(let e): (name, expected, holds) = ("equals", e, actual.map { sameText($0, e) } ?? false)
        case .contains(let e): (name, expected, holds) = ("contains", e, actual.map { codePointsContain($0, e) } ?? false)
        case .matches(let e):
            // NSRegularExpression is ICU, not Python `re`, so this is no parity claim; the driver
            // never sends an assertion here (BE-0409).
            guard let regex = try? NSRegularExpression(pattern: e) else {
                return (.failed, "invalid pattern: \(e)")
            }
            (name, expected) = ("matches", e)
            holds = actual.map {
                regex.firstMatch(in: $0, range: NSRange($0.startIndex..., in: $0)) != nil
            } ?? false
        }
        if holds { return (.ok, nil) }
        return (.failed, "expected \(name)=\(expected.debugDescription) but actual=\(actual?.debugDescription ?? "None")")
    }

    // MARK: - Plumbing

    private func actuated() {
        memory.lastActuation = now()
    }

    private func read(_ timing: inout StepTiming) -> [ResolvableElement] {
        timing.polls += 1
        let snapshots = measured(&timing.snapshotMs) { actuators.snapshot() }
        return measured(&timing.resolveMs) { snapshots.map(Self.resolvable) }
    }

    private static func resolvable(_ snapshot: ElementSnapshot) -> ResolvableElement {
        ResolvableElement(
            identifier: snapshot.identifier, label: snapshot.label, value: snapshot.value,
            traits: snapshot.traits,
            frame: [snapshot.frame.x, snapshot.frame.y, snapshot.frame.width, snapshot.frame.height]
        )
    }

    private func measured<T>(_ bucket: inout Double, _ work: () -> T) -> T {
        let t0 = now()
        let result = work()
        bucket += ms(now() - t0)
        return result
    }

    /// A compact `key=value` rendering for messages, after the host's `sel_str`.
    private func describe(_ selector: SelectorSpec) -> String {
        var parts: [String] = []
        if let id = selector.id { parts.append("id=\(id.count == 1 ? id[0] : id.description)") }
        if let p = selector.idMatches { parts.append("idMatches=\(p.count == 1 ? p[0] : p.description)") }
        if let label = selector.label { parts.append("label=\(label)") }
        if let pattern = selector.labelMatches { parts.append("labelMatches=\(pattern)") }
        if let value = selector.value { parts.append("value=\(value)") }
        if let traits = selector.traits { parts.append("traits=\(traits)") }
        if let index = selector.index { parts.append("index=\(index)") }
        if let within = selector.within { parts.append("within(\(describe(within.selector)))") }
        return parts.joined(separator: " ")
    }

    private func ms(_ nanos: UInt64) -> Double { Double(nanos) / 1e6 }

    private func failed(_ failure: SelectorFailure) -> (StepStatus, String?) {
        switch failure {
        case .notFound(let what): return (.notFound, what)
        case .ambiguous(let count): return (.failed, "ambiguous selector: \(count) matches")
        case .invalidPattern(let pattern): return (.failed, "invalid pattern: \(pattern)")
        }
    }

    private func status(_ result: TapResult) -> StepStatus {
        switch result {
        case .ok: return .ok
        case .stale: return .stale
        case .notFound: return .notFound
        case .notHittable: return .notHittable
        case .valueNotFound: return .valueNotFound
        }
    }
}
