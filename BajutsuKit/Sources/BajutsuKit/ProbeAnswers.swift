import Foundation

/// Each candidate's probe result (absent until it returns), written from the probes' own queues.
internal final class ProbeAnswers: @unchecked Sendable {
    private let lock: NSLock = .init()
    private let settled: DispatchSemaphore = .init(value: 0)
    private let count: Int
    private var results: [Int: Bool] = [:]
    private var signalled: Bool = false

    internal init(count: Int) {
        self.count = count
    }

    internal func record(_ index: Int, _ answered: Bool) {
        lock.lock()
        defer { lock.unlock() }
        guard results[index] == nil else {
            return
        }
        results[index] = answered
        if !signalled, isSettled() {
            signalled = true
            settled.signal()
        }
    }

    internal func waitUntilSettled(timeout: TimeInterval) {
        _ = settled.wait(timeout: .now() + timeout)
    }

    /// The first candidate known to have answered, in the host's order.
    internal func firstAnswered() -> Int? {
        lock.lock()
        defer { lock.unlock() }
        return (0..<count).first { results[$0] == true }
    }

    /// Settled once the first unresolved-or-answered slot is an answer, or every probe has failed.
    private func isSettled() -> Bool {
        for index in 0..<count {
            guard let answered = results[index] else {
                return false
            }
            if answered {
                return true
            }
        }
        return true
    }

    deinit {
        // Holds only memory and its own synchronization primitives.
    }
}
