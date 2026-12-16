import Foundation
import ObjCExceptionCatcher

extension Router {
    internal func tapResultResponse(_ result: TapResult) -> HTTPResponse {
        switch result {
        case .ok:
            return .json(HTTPStatusCode.success, ["status": "ok"])

        case .stale:
            return .json(HTTPStatusCode.success, ["status": "stale"])

        case .notFound:
            return .json(HTTPStatusCode.success, ["status": "not-found"])

        case .notHittable:
            return .json(HTTPStatusCode.success, ["status": "not-hittable"])

        case .valueNotFound:
            return .json(HTTPStatusCode.success, ["status": "value-not-found"])
        }
    }

    internal func onMain<T>(_ work: @escaping () -> T) -> T {
        // Already on main (a direct call, or a nested one from inside another operation's work): run
        // in place. Taking `actuationLock` here would deadlock a nested call against the outer hold,
        // and there is nothing to serialize against — the main thread runs one block at a time.
        if Thread.isMainThread {
            return work()
        }
        // Off the main thread (an HTTP connection handler): serialize on the connection side *before*
        // dispatching to main, so a second XCUITest operation never enqueues onto the main queue while
        // the first is mid-flight and pumping the run loop — the re-entrancy that aborts the XCTest
        // host (see `actuationLock`). The lock is released only after the main-thread work returns.
        self.actuationLock.lock()
        defer { self.actuationLock.unlock() }
        return DispatchQueue.main.sync(execute: work)
    }

    /// Run `work` on the main thread, returning `fallback` if it raises an `NSException`.
    ///
    /// An `XCUIElement` interaction — or an `app.snapshot()` query — raises an `NSException` when the
    /// UI is in flux ("No matches found", a failed/timed-out snapshot). Uncaught it unwinds past Swift
    /// and aborts the resident runner's serve method, so every later request gets "connection
    /// refused"; `continueAfterFailure` does not help, because this is a raised exception, not a
    /// recorded soft failure. Catching it here keeps the runner serving and reports a deterministic
    /// fallback the caller turns into a normal reply. The caught reason (the XCUITest diagnostic the
    /// shim preserves) goes to the runner's stderr, which `BAJUTSU_XCUITEST_RUNNER_LOG` captures.
    internal func caughtOnMain<T>(_ fallback: T, _ work: @escaping () -> T) -> T {
        self.onMain {
            var result: T = fallback
            do {
                try ObjCExceptionCatcher.catchException { result = work() }
            } catch {
                FileHandle.standardError.write(
                    Data("bajutsu runner: handler raised, reporting fallback: \(error.localizedDescription)\n".utf8)
                )
                return fallback
            }
            return result
        }
    }

    /// A caught actuation, reported as `.stale` on a raised interaction failure.
    ///
    /// `.stale` is safe for the driver's retried actuations (tap/gesture): XCUITest resolves the
    /// element — and raises if it is gone — before synthesizing any event, so a caught interaction
    /// failure precedes any side effect and the re-resolve-and-retry (BE-0289) cannot double-actuate.
    /// The coordinate/keyboard actuations the driver does not retry (`tapPoint`/`swipe`/`type`/…)
    /// surface `.stale` as a loud failure, so they carry no double-actuation risk either.
    ///
    /// `/setPickerValue` is the first route where a raise can arrive *after* its actuation — the
    /// value read-back runs once `adjust(toPickerWheelValue:)` has already moved the wheel — so the
    /// "precedes any side effect" argument above does not cover it. It is safe only because
    /// `adjust(toPickerWheelValue:)` is idempotent, and because the read-back catches its own raises
    /// (`settlesTo`) rather than letting them reach here at all. A future read-back-shaped route must
    /// re-establish one of those two, not inherit this justification.
    internal func onMainCatching(_ work: @escaping () -> TapResult) -> TapResult {
        self.caughtOnMain(.stale, work)
    }
}
