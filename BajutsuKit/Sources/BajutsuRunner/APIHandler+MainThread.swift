import Foundation
import ObjCExceptionCatcher

extension APIHandler {
    /// Resolve *handle* against *store* and, only on a live match, run *work* against its element.
    ///
    /// A stale or unknown handle is reported without touching XCUITest at all, exactly as before.
    ///
    /// *rearms* marks an actuation XCUITest synthesizes on the application (see `appActuation`).
    internal func actOnHandle(
        _ store: SnapshotStore,
        _ handle: String,
        rearms: Bool,
        _ work: @escaping @Sendable (ElementSnapshot) -> TapResult
    ) async -> Components.Schemas.ActuationReply {
        switch store.lookup(handle: handle) {
        case .found(let snapshot):
            let sharedStore: InterruptionPolicyStore = self.policyStore
            let sharedLedger: SynthesisLedger = self.ledger
            return self.actuationReply(
                await self.caught(Synthesized(result: .stale, synthesisId: nil)) {
                    let (result, synthesisId) = sharedLedger.collect { work(snapshot) }
                    if rearms { sharedStore.actuationCompleted(result) }
                    return Synthesized(result: result, synthesisId: synthesisId)
                }
            )

        case .stale:
            return .init(status: .stale)

        case .notFound:
            return .init(status: .not_hyphen_found)
        }
    }

    /// Run *work* on the main thread, serialized against every other XCUITest operation.
    ///
    /// The caller suspends rather than blocking: only `operations`' own thread waits on the main
    /// thread, so an event loop is never held (see `operations`).
    internal func serialized<T: Sendable>(_ work: @escaping @Sendable () -> T) async -> T {
        await withCheckedContinuation { continuation in
            self.operations.async {
                continuation.resume(returning: DispatchQueue.main.sync(execute: work))
            }
        }
    }

    /// `serialized`, returning *fallback* if the work raises an `NSException`.
    ///
    /// An `XCUIElement` interaction — or an `app.snapshot()` query — raises an `NSException` when
    /// the UI is in flux ("No matches found", a failed or timed-out snapshot). Uncaught it unwinds
    /// past Swift and aborts the runner, so every later request gets "connection refused";
    /// `continueAfterFailure` does not help, because this is a raised exception rather than a
    /// recorded soft failure. Catching it here keeps the runner serving and reports a deterministic
    /// fallback the caller turns into a normal reply. The caught reason goes to the runner's stderr,
    /// which `BAJUTSU_XCUITEST_RUNNER_LOG` captures.
    internal func caught<T: Sendable>(
        _ fallback: T,
        _ work: @escaping @Sendable () -> T
    ) async -> T {
        let sharedLedger: SynthesisLedger = self.ledger
        return await self.serialized {
            var result: T = fallback
            do {
                try ObjCExceptionCatcher.catchException { result = work() }
            } catch {
                // A touch the raise cut short left its marker window open (BE-0462).
                sharedLedger.abandonOpenWindows()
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
    /// The coordinate/keyboard actuations the driver does not retry surface `.stale` as a loud
    /// failure, so they carry no double-actuation risk either.
    internal func caughtActuation(_ work: @escaping @Sendable () -> TapResult) async -> TapResult {
        await self.caught(.stale, work)
    }

    /// A caught actuation XCUITest synthesizes on the application.
    ///
    /// It re-arms the native
    /// showings pressed before it once it completes (`InterruptionPolicyStore.actuationCompleted`).
    /// A press on a SpringBoard alert's own button and a pure query never come here.
    ///
    /// The re-arm runs inside the serialized operation, so no resolving read can slip in between the
    /// actuation and it and have its fresh key wiped.
    internal func appActuation(_ work: @escaping @Sendable () -> TapResult) async -> TapResult {
        let sharedStore: InterruptionPolicyStore = self.policyStore
        return await self.caughtActuation {
            let result: TapResult = work()
            sharedStore.actuationCompleted(result)
            return result
        }
    }

    /// `appActuation` for a coordinate touch, whose reply names the touch it synthesized (BE-0462).
    ///
    /// A raised interaction reports `.stale` with no id, the same fallback `caughtActuation` gives:
    /// whatever the provider marked before the raise, the reply does not claim a completed touch.
    internal func touchActuation(
        _ work: @escaping @Sendable () -> TapResult
    ) async -> Components.Schemas.ActuationReply {
        let sharedStore: InterruptionPolicyStore = self.policyStore
        let sharedLedger: SynthesisLedger = self.ledger
        return self.actuationReply(
            await self.caught(Synthesized(result: .stale, synthesisId: nil)) {
                let (result, synthesisId) = sharedLedger.collect(work)
                sharedStore.actuationCompleted(result)
                return Synthesized(result: result, synthesisId: synthesisId)
            }
        )
    }
}
