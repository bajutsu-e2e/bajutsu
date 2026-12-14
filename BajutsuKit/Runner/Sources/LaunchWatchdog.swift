import Foundation

/// Force-exits the runner if `app.launch()` overruns *timeout*.
///
/// An intermittent iOS 26 Simulator
/// launch hang then becomes the fast process exit the Python cold-spawn retry heals — not a stall that
/// consumes the whole startup budget and earns no retry. `disarm()` is called the instant `launch()`
/// returns, so a healthy launch (well under the ceiling) never trips it.
internal final class LaunchWatchdog {
    private let lock = NSLock()
    private var completed: Bool = false

    internal init(timeout: TimeInterval) {
        DispatchQueue.global().asyncAfter(deadline: .now() + timeout) { [weak self] in
            guard let self else {
                return
            }
            self.lock.lock()
            let done: Bool = self.completed
            self.lock.unlock()
            guard !done else {
                return
            }
            FileHandle.standardError.write(
                Data("bajutsu runner: app.launch() exceeded \(Int(timeout))s — exiting for a fresh cold spawn\n".utf8)
            )
            // `_exit` (not `exit`) so no atexit handler can deadlock on a lock the stuck launch holds.
            _exit(EXIT_FAILURE)
        }
    }

    internal func disarm() {
        self.lock.lock()
        self.completed = true
        self.lock.unlock()
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
