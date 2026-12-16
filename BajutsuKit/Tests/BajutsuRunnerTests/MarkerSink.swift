import Foundation

/// Collects what a ledger writes, in place of the unified log.
internal final class MarkerSink: @unchecked Sendable {
    private let lock: NSLock = .init()
    private var storedLines: [String] = []

    internal var lines: [String] {
        self.lock.lock()
        defer { self.lock.unlock() }
        return self.storedLines
    }

    internal func write(_ line: String) {
        self.lock.lock()
        self.storedLines.append(line)
        self.lock.unlock()
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
