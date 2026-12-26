import Foundation

/// Times the named phases of one request's XCUITest work (BE-0590 Unit 1).
///
/// `collect` brackets one request and `measure` names a span inside it. Every XCUITest operation
/// is serialized on the main thread, so one log serves the whole runner. A span measured outside a
/// collection is discarded by the next one.
public final class PhaseLog: @unchecked Sendable {
    /// The process-wide log.
    public static let shared: PhaseLog = .init()

    private static let nanosecondsPerMillisecond: Double = 1_000_000

    private let lock = NSLock()
    private var phases: [String: Double] = [:]
    private let now: @Sendable () -> UInt64

    /// *now* reads a monotonic clock in nanoseconds; injectable for the tests.
    internal init(now: @escaping @Sendable () -> UInt64) {
        self.now = now
    }

    /// A log on the system's monotonic clock.
    internal convenience init() {
        self.init { DispatchTime.now().uptimeNanoseconds }
    }

    /// Runs *work*, adding its duration to the phase *name*.
    public func measure<T>(_ name: String, _ work: () throws -> T) rethrows -> T {
        let start: UInt64 = self.now()
        defer {
            let elapsed: Double = self.milliseconds(since: start)
            self.lock.lock()
            self.phases[name, default: 0] += elapsed
            self.lock.unlock()
        }
        return try work()
    }

    /// Runs *work* and hands *report* the phases measured inside it.
    ///
    /// Nests, as `SynthesisLedger.collect` does: an inner collection leaves the outer one's phases
    /// as it found them.
    ///
    /// *remainder*, when given, names a phase holding whatever of the whole span no `measure` claimed.
    internal func collect<T>(into report: PhaseReport?, remainder: String?, _ work: () -> T) -> T {
        self.lock.lock()
        let outer: [String: Double] = self.phases
        self.phases = [:]
        self.lock.unlock()
        let start: UInt64 = self.now()
        let value: T = work()
        let total: Double = self.milliseconds(since: start)
        self.lock.lock()
        var measured: [String: Double] = self.phases
        self.phases = outer
        self.lock.unlock()
        if let remainder {
            measured[remainder] = max(total - measured.values.reduce(0, +), 0)
        }
        report?.phases = measured
        return value
    }

    private func milliseconds(since start: UInt64) -> Double {
        Double(self.now() - start) / Self.nanosecondsPerMillisecond
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
