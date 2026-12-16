import Foundation
import ObjCExceptionCatcher

extension APIHandler {
    private static let nanosecondsPerMillisecond: Double = 1e6

    /// The main hop and exception catch of `caught`, for a caller already on `operations`.
    private static func onMain<T>(_ fallback: T, _ ledger: SynthesisLedger, _ work: () -> T) -> T {
        var result: T = fallback
        DispatchQueue.main.sync {
            do {
                try ObjCExceptionCatcher.catchException { result = work() }
            } catch {
                ledger.abandonOpenWindows()
                result = fallback
                FileHandle.standardError.write(
                    Data(
                        "bajutsu runner: bundled step raised, reporting fallback: \(error.localizedDescription)\n".utf8
                    )
                )
            }
        }
        return result
    }

    /// BE-0408 stage 4 on the BE-0409 executor.
    internal func runScenarioSegment(
        _ input: Operations.runScenarioSegment.Input
    ) async -> Operations.runScenarioSegment.Output {
        let entered: UInt64 = DispatchTime.now().uptimeNanoseconds
        let request: Components.Schemas.ScenarioRequest
        switch input.body {
        case .json(let body):
            request = body
        }
        let steps: [ExecutorStep]
        do {
            steps = try ScenarioEndpoint.steps(request)
        } catch {
            return .badRequest(.init(body: .json(.init(status: .error, message: "\(error)"))))
        }
        let run: BundledRun = await self.runBundled(steps)
        let totalMs: Double =
            Double(DispatchTime.now().uptimeNanoseconds - entered) / Self.nanosecondsPerMillisecond
        var reply: Components.Schemas.ScenarioReply = ScenarioEndpoint.reply(
            run.outcomes,
            queueMs: run.queueMs,
            totalMs: totalMs
        )
        // The fold `withDrain` gives `/tap`, taken inside the bundle's own hold of the queue.
        let drained: InterruptionRecords = run.drained
        reply.labels = drained.tapped
        reply.unmatched = drained.declined
        reply.banners = drained.banners
        reply.tappedAlerts = drained.tappedAlerts
        reply.tappedSurfaces = drained.tappedSurfaces.map(self.surfacePayload)
        reply.unidentified = drained.unidentified
        reply.gaveUp = drained.gaveUp.map(self.gaveUpPayload)
        reply.tappedSynthesisIds = drained.tappedSynthesisIds
        reply.bannerSynthesisIds = drained.bannerSynthesisIds
        return .ok(.init(body: .json(reply)))
    }

    /// Runs *steps* holding `operations` for the whole bundle, so no other XCUITest operation
    /// interleaves with it, while each provider call hops to main on its own. The executor sleeps
    /// between polls on `operations`' thread, never on main, so the app and the interruption
    /// monitor keep running during a bundled wait.
    private func runBundled(_ steps: [ExecutorStep]) async -> BundledRun {
        let policyStore: InterruptionPolicyStore = self.policyStore
        let enqueued: UInt64 = DispatchTime.now().uptimeNanoseconds
        let tuning = ExecutorTuning(mode: self.tapSynthesis)
        let actuators: StepActuators = self.bundledActuators(tuning: tuning)
        return await withCheckedContinuation { continuation in
            self.operations.async {
                let queueMs: Double =
                    Double(DispatchTime.now().uptimeNanoseconds - enqueued) / Self.nanosecondsPerMillisecond
                let outcomes: [StepOutcome] = StepExecutor(actuators: actuators, tuning: tuning).run(steps)
                continuation.resume(
                    returning: BundledRun(outcomes: outcomes, queueMs: queueMs, drained: policyStore.drain())
                )
            }
        }
    }

    /// The same fallbacks `/elements`, `/tap` and `/type` give a raised XCUITest call.
    private func bundledActuators(tuning: ExecutorTuning) -> StepActuators {
        let provider: ElementProviding = self.provider
        let policyStore: InterruptionPolicyStore = self.policyStore
        let ledger: SynthesisLedger = self.ledger
        let store: SnapshotStore = self.store
        return StepActuators(
            snapshot: tuning.leanRead
                ? { Self.onMain([], ledger) { provider.queryResolvableElements() } }
                : { Self.onMain([], ledger) { provider.queryElements() } },
            // `GET /elements`' read and `POST /tap`'s handle path, so a bundled tap resolves and acts
            // exactly as the two requests it replaces.
            tapSnapshot: {
                let elements: [ElementSnapshot] = Self.onMain([], ledger) { provider.queryElements() }
                // Re-minted as `GET /elements` does, so a handle the driver read before the bundle
                // goes stale exactly when it would have after the read this replaces.
                _ = store.refreshSnapshot(elements: elements)
                return elements
            },
            tap: { element, taps, duration in
                Self.onMain(TapDelivered(result: .stale), ledger) {
                    let (result, synthesisId) = ledger.collect {
                        provider.tap(backingElement: element.backingElement, taps: taps, duration: duration)
                    }
                    policyStore.actuationCompleted(result)
                    return TapDelivered(result: result, synthesisId: synthesisId)
                }
            },
            typeText: { text in
                Self.onMain(.stale, ledger) {
                    let result: TapResult = provider.typeText(text)
                    policyStore.actuationCompleted(result)
                    return result
                }
            }
        )
    }
}
