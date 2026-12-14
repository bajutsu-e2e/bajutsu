import Foundation

/// Collects the XCTest failures recorded while one call runs, so a route can report them.
///
/// The resident runner keeps `continueAfterFailure` on, so a call such as
/// `XCUIApplication.open(_:)` that fails by recording an issue returns normally, and its reply
/// would read as success. `RunnerUITest.record(_:)` forwards every issue here, and only a
/// `collect` in progress keeps it (BE-0487). Every caller runs on the main thread, serialized by
/// `APIHandler`, and the lock keeps a stray issue from another thread from racing the buffer.
internal final class RecordedIssues: @unchecked Sendable {
    internal static let shared: RecordedIssues = .init()

    private let lock: NSLock = .init()
    private var buffer: [String] = []
    private var isCollecting: Bool = false

    /// Run *work* and return the description of every issue recorded meanwhile, oldest first.
    internal func collect(_ work: () -> Void) -> [String] {
        self.locked {
            self.buffer = []
            self.isCollecting = true
        }
        work()
        // An NSException unwinding through *work* skips this reset, leaving the buffer collecting
        // until the next `collect` starts it afresh: bounded, and read by no one meanwhile.
        return self.locked {
            let issues: [String] = self.buffer
            self.buffer = []
            self.isCollecting = false
            return issues
        }
    }

    /// Keep *description* when a `collect` is in progress; drop it otherwise.
    internal func record(_ description: String) {
        self.locked {
            if self.isCollecting { self.buffer.append(description) }
        }
    }

    // `NSLock.withLock` needs iOS 16; the runner deploys to iOS 15.
    private func locked<T>(_ body: () -> T) -> T {
        self.lock.lock()
        defer { self.lock.unlock() }
        return body()
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
