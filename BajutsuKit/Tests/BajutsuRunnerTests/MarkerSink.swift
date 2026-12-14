import Foundation

/// Collects what a ledger writes, in place of the unified log.
internal final class MarkerSink: @unchecked Sendable {
    private let lock: NSLock = .init()
    private var storedLines: [String] = []

    internal var lines: [String] {
        lock.lock()
        defer { lock.unlock() }
        return storedLines
    }

    internal func write(_ line: String) {
        lock.lock()
        storedLines.append(line)
        lock.unlock()
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
