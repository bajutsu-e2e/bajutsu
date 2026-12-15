import Foundation
import ObjCExceptionCatcher
import OpenAPIRuntime

/// The generated `APIProtocol` implemented against `ElementProviding` (Unit 3 of the OpenAPI
/// migration). Its whole job is translating each operation's generated `Input`/`Output` to and from
/// the provider; the actuation logic itself is unchanged from `Router`, which this replaces
/// endpoint by endpoint.
///
/// The hand-rolled server carries two load-bearing invariants. `serialized(_:)` below preserves the
/// first — XCUITest operations never run concurrently (BE-0323) — now that handlers are `async`.
///
/// The second, BE-0287's cap of eight concurrently-handled connections, is **not** reimplemented
/// here, because nothing in this type accepts a connection: it is the transport's to enforce. Unit 4
/// discharged that obligation by construction rather than by carrying anything over — `RunnerServer`
/// serves these operations through `LegacyBackedTransport`, which accepts nothing of its own, so
/// `HTTPServer`'s `DispatchSemaphore(value: 8)` still bounds exactly what it always bounded. A
/// listener that accepts its own connections would have to re-establish the bound deliberately.
final class APIHandler: APIProtocol {
    private let provider: ElementProviding
    private let store = SnapshotStore()
    /// A separate handle store for SpringBoard alert buttons (BE-0316), so their handles never
    /// collide with the app tree's and a `/systemAlert/query` never disturbs the app snapshot.
    private let alertStore = SnapshotStore()
    /// A separate handle store for the notification banner (BE-0416), for the same reason —
    /// `/notificationBanner/query` mints handles nothing ever resolves back (Unit 3 dismisses by
    /// raw coordinate, not by handle), but it still shares no store with the app tree or the alert.
    private let bannerStore = SnapshotStore()

    /// Serializes every XCUITest-touching operation, and absorbs the blocking main-thread hop.
    ///
    /// This one queue replaces `Router`'s `actuationLock` and carries the same guarantee, for the
    /// same reason: `app.snapshot()` / `app.screenshot()` / an `XCUIElement` interaction pumps the
    /// main run loop while it waits on the app over XPC, and that spin drains the main dispatch
    /// queue. Two operations dispatched to main concurrently would therefore re-enter — the second
    /// XCUITest call starting on the main thread *inside* the first — and XCUITest is not
    /// re-entrant, so the XCTest host aborts (BE-0323). Being serial, the queue means a second
    /// operation never even enqueues onto main while the first is in flight.
    ///
    /// It is a dedicated queue rather than a lock taken inline so that the `async` caller suspends
    /// instead of blocking. The caller is one of `HTTPServer`'s eight connection threads, which
    /// `LegacyBackedTransport` blocks for the life of the request either way, so the choice costs
    /// nothing on this stack. `health` below never touches this queue, so it answers during a long
    /// gesture, which is how the driver tells "runner busy" from "runner dead" (BE-0287).
    ///
    /// Internal rather than `private` so `APIHandlerConcurrencyTests` can assert the one property of
    /// this invariant that is observable in-process — that the queue admits a single operation at a
    /// time. A probe on the provider side cannot see it: the work runs inside
    /// `DispatchQueue.main.sync`, which serializes whether or not this queue does.
    let operations = DispatchQueue(label: "bajutsu.runner.operations", qos: .userInitiated)

    /// The interruption policy and its records. Injectable so a test can drive the pacing on its
    /// own clock; the runner uses the process-wide store the interruption monitor also reads.
    private let policyStore: InterruptionPolicyStore

    /// The touch-synthesis markers (BE-0462). Injectable so a test can read the ids a request reports
    /// against the ones its fake provider marked; the runner uses the process-wide ledger its
    /// interruption monitor also marks into.
    private let ledger: SynthesisLedger

    /// How the provider delivers taps, fixed at startup (BE-0409).
    private let tapSynthesis: TapSynthesisMode

    init(
        provider: ElementProviding, policyStore: InterruptionPolicyStore = .shared,
        ledger: SynthesisLedger = .shared, tapSynthesis: TapSynthesisMode = .public
    ) {
        self.provider = provider
        self.policyStore = policyStore
        self.ledger = ledger
        self.tapSynthesis = tapSynthesis
    }

    // MARK: - Interruption policy

    /// Stores which button the interruption monitor presses. Deliberately off `operations`: it
    /// touches no XCUITest state, only the shared store the monitor reads, and it must stay
    /// answerable while a long interaction is in flight — that interaction is exactly the one an
    /// alert may be interrupting.
    func setInterruptionPolicy(
        _ input: Operations.setInterruptionPolicy.Input
    ) async throws -> Operations.setInterruptionPolicy.Output {
        guard case let .json(body) = input.body else {
            return .badRequest(
                .init(body: .json(.init(status: .error, message: "expected a JSON body")))
            )
        }
        let defaults = AlertPacing()
        policyStore.setPolicy(
            InterruptionPolicy(
                rules: body.rules.map {
                    InterruptionRule(
                        identify: $0.identify, tap: $0.tap, exclude: $0.exclude ?? [],
                        surface: $0.surface.map(alertSurface) ?? .native
                    )
                },
                governs: body.governs,
                pacing: AlertPacing(
                    pollInterval: body.pollIntervalSeconds ?? defaults.pollInterval,
                    retapDelay: body.retapDelaySeconds ?? defaults.retapDelay,
                    maxTaps: body.maxTapsPerShowing ?? defaults.maxTaps,
                    giveUp: body.giveUpSeconds ?? defaults.giveUp
                )
            ),
            scenarioStart: body.scenarioStart ?? false
        )
        return .ok(.init(body: .json(.init(status: .ok))))
    }

    /// Hands back what the monitor tapped, declined and swiped away since the last drain, so the
    /// driver can report them — a tapped label as an `AlertEvent`, a declined button list as an
    /// `UndeclaredInterruption` (BE-0406 Unit 2b), a swiped banner as an `AlertEvent` of its own
    /// kind (BE-0416).
    func drainInterruptions(
        _ input: Operations.drainInterruptions.Input
    ) async throws -> Operations.drainInterruptions.Output {
        let drained = policyStore.drain()
        let reply = Components.Schemas.InterruptionsReply(
            labels: drained.tapped, unmatched: drained.declined, banners: drained.banners,
            tappedAlerts: drained.tappedAlerts,
            tappedSynthesisIds: drained.tappedSynthesisIds,
            bannerSynthesisIds: drained.bannerSynthesisIds,
            tappedSurfaces: drained.tappedSurfaces.map(surfacePayload),
            unidentified: drained.unidentified,
            gaveUp: drained.gaveUp.map(gaveUpPayload)
        )
        return .ok(.init(body: .json(reply)))
    }

    // MARK: - Reads

    func health(_ input: Operations.health.Input) async throws -> Operations.health.Output {
        // Deliberately does not touch `operations`: it reports whether the runner is serving, which
        // must stay answerable while a long gesture holds the main thread.
        .ok(.init(body: .json(.init(
            status: .ready, _protocol: RunnerProtocol.version,
            tapSynthesis: .init(rawValue: tapSynthesis.rawValue),
            stepExecutor: StepExecutor.revision
        ))))
    }

    func queryElements(
        _ input: Operations.queryElements.Input
    ) async throws -> Operations.queryElements.Output {
        // A raised snapshot failure (UI in flux) maps to an empty screen, the same as the provider's
        // `try? app.snapshot()` handles a *thrown* one (BE-0105): the run fails loudly downstream
        // when nothing resolves, and the runner keeps serving rather than aborting on the raise.
        let mode: AlertResolutionMode
        switch input.query.resolveAlerts {
        case nil, ._false:
            let elements = await caught([]) { self.provider.queryElements() }
            return .ok(.init(body: .json(elementsReply(store: store, elements: elements))))
        case ._true: mode = .full
        case .inTree: mode = .inTree
        }
        let force = input.query.forceCheck ?? false
        let resolver = AlertResolver(provider: provider, store: policyStore, ledger: ledger)
        let outcome = await caught(AlertResolutionOutcome(elements: [])) {
            resolver.run(mode: mode, forceCheck: force)
        }
        // The whole store drains into this reply, so the driver can treat it as current the way it
        // treats a `/tap` reply (BE-0407 Unit 6). The record fields are always present, empty
        // included: their absence is how the driver tells a runner predating BE-0461.
        var reply = elementsReply(store: store, elements: outcome.elements)
        let drained = policyStore.drain()
        reply.labels = drained.tapped
        reply.unmatched = drained.declined
        reply.banners = drained.banners
        reply.tappedAlerts = drained.tappedAlerts
        reply.tappedSurfaces = drained.tappedSurfaces.map(surfacePayload)
        reply.unidentified = drained.unidentified
        reply.gaveUp = drained.gaveUp.map(gaveUpPayload)
        reply.tappedSynthesisIds = drained.tappedSynthesisIds
        reply.bannerSynthesisIds = drained.bannerSynthesisIds
        reply.springboardChecked = outcome.springboardChecked
        reply.withheld = outcome.withheld
        return .ok(.init(body: .json(reply)))
    }

    func screen(_ input: Operations.screen.Input) async throws -> Operations.screen.Output {
        let size = await serialized { self.provider.screenSize() }
        return .ok(.init(body: .json(.init(width: size.width, height: size.height))))
    }

    func screenshot(
        _ input: Operations.screenshot.Input
    ) async throws -> Operations.screenshot.Output {
        guard let png = await caught(Data?.none, self.provider.screenshot) else {
            return .internalServerError(
                .init(body: .json(.init(status: .error, message: "screenshot failed")))
            )
        }
        return .ok(.init(body: .png(.init(png))))
    }

    func renderGrid(
        _ input: Operations.renderGrid.Input
    ) async throws -> Operations.renderGrid.Output {
        let cell = input.query.cell
        guard cell >= 1 else {
            return .badRequest(
                .init(body: .json(.init(status: .error, message: "no usable cell")))
            )
        }
        guard
            let grid = await caught(RenderGridCapture?.none, {
                self.provider.renderGrid(cellPoints: cell)
            })
        else {
            return .internalServerError(
                .init(body: .json(.init(status: .error, message: "render grid failed")))
            )
        }
        return .ok(
            .init(
                body: .json(
                    .init(
                        columns: grid.columns, rows: grid.rows, capturedAt: grid.capturedAt,
                        luma: grid.luma.base64EncodedString()
                    )
                )
            )
        )
    }

    func clock(_ input: Operations.clock.Input) async throws -> Operations.clock.Output {
        // Off the `operations` queue, like `health`: reading a clock touches no UI, and the mark the
        // host takes after a gesture must not wait behind one.
        .ok(.init(body: .json(.init(ms: RunnerClock.nowMs()))))
    }

    // MARK: - Actuation

    func tap(_ input: Operations.tap.Input) async throws -> Operations.tap.Output {
        let request: Components.Schemas.TapRequest
        switch input.body { case .json(let body): request = body }
        // `point` wins over `handle`, matching the hand-rolled router: a coordinate tap is the one
        // actuation path with no element handle.
        let taps = max(request.taps ?? 1, 1)
        let duration = max(request.duration ?? 0, 0)
        if let point = request.point, point.count == 2 {
            let reply = await touchActuation {
                taps == 1 && duration == 0
                    ? self.provider.tapPoint(x: point[0], y: point[1])
                    : self.provider.tapPoint(x: point[0], y: point[1], taps: taps, duration: duration)
            }
            return .ok(.init(body: .json(withDrain(reply))))
        }
        guard let handle = request.handle else {
            return .badRequest(.init(body: .json(.init(status: .error, message: "missing handle or point"))))
        }
        let reply = await actOnHandle(store, handle, rearms: true) { snapshot in
            self.provider.tap(backingElement: snapshot.backingElement, taps: taps, duration: duration)
        }
        return .ok(.init(body: .json(withDrain(reply))))
    }

    /// A pure query, unlike `tap`: it reuses the same handle-resolution outcomes but reports
    /// `.ok`/`.notHittable` for a still-live handle without acting on it, so the driver's
    /// `scroll_until_tappable` stop condition can poll it repeatedly with no side effects.
    func isHittable(
        _ input: Operations.isHittable.Input
    ) async throws -> Operations.isHittable.Output {
        let request: Components.Schemas.HandleRequest
        switch input.body { case .json(let body): request = body }
        return .ok(.init(body: .json(await actOnHandle(store, request.handle) { snapshot in
            self.provider.isHittable(backingElement: snapshot.backingElement)
        })))
    }

    func gesture(_ input: Operations.gesture.Input) async throws -> Operations.gesture.Output {
        let request: Components.Schemas.GestureRequest
        switch input.body { case .json(let body): request = body }
        let scale = request.scale ?? 1.0
        let radians = request.radians ?? 0.0
        let kind = request.kind.rawValue
        return .ok(.init(body: .json(await actOnHandle(store, request.handle, rearms: true) { snapshot in
            self.provider.gesture(
                backingElement: snapshot.backingElement, kind: kind, scale: scale, radians: radians
            )
        })))
    }

    func swipe(_ input: Operations.swipe.Input) async throws -> Operations.swipe.Output {
        let request: Components.Schemas.DragRequest
        switch input.body { case .json(let body): request = body }
        guard request.from.count == 2, request.to.count == 2 else {
            return .badRequest(
                .init(body: .json(.init(status: .error, message: "missing or invalid from/to coordinates")))
            )
        }
        let reply = await touchActuation {
            self.provider.swipe(
                fromX: request.from[0], fromY: request.from[1],
                toX: request.to[0], toY: request.to[1]
            )
        }
        return .ok(.init(body: .json(reply)))
    }

    func scroll(_ input: Operations.scroll.Input) async throws -> Operations.scroll.Output {
        let request: Components.Schemas.DragRequest
        switch input.body { case .json(let body): request = body }
        guard request.from.count == 2, request.to.count == 2 else {
            return .badRequest(
                .init(body: .json(.init(status: .error, message: "missing or invalid from/to coordinates")))
            )
        }
        let reply = await touchActuation {
            self.provider.scroll(
                fromX: request.from[0], fromY: request.from[1],
                toX: request.to[0], toY: request.to[1]
            )
        }
        return .ok(.init(body: .json(reply)))
    }

    // MARK: - Bundled steps

    /// BE-0408 stage 4 on the BE-0409 executor.
    func runScenarioSegment(
        _ input: Operations.runScenarioSegment.Input
    ) async throws -> Operations.runScenarioSegment.Output {
        let entered = DispatchTime.now().uptimeNanoseconds
        let request: Components.Schemas.ScenarioRequest
        switch input.body { case .json(let body): request = body }
        let steps: [ExecutorStep]
        do { steps = try ScenarioEndpoint.steps(request) } catch {
            return .badRequest(.init(body: .json(.init(status: .error, message: "\(error)"))))
        }
        let (outcomes, queueMs, drained) = await runBundled(steps)
        let totalMs = Double(DispatchTime.now().uptimeNanoseconds - entered) / 1e6
        var reply = ScenarioEndpoint.reply(outcomes, queueMs: queueMs, totalMs: totalMs)
        // The fold `withDrain` gives `/tap`, taken inside the bundle's own hold of the queue.
        reply.labels = drained.tapped
        reply.unmatched = drained.declined
        reply.banners = drained.banners
        reply.tappedAlerts = drained.tappedAlerts
        reply.tappedSurfaces = drained.tappedSurfaces.map(surfacePayload)
        reply.unidentified = drained.unidentified
        reply.gaveUp = drained.gaveUp.map(gaveUpPayload)
        reply.tappedSynthesisIds = drained.tappedSynthesisIds
        reply.bannerSynthesisIds = drained.bannerSynthesisIds
        return .ok(.init(body: .json(reply)))
    }

    /// Runs *steps* holding `operations` for the whole bundle, so no other XCUITest operation
    /// interleaves with it, while each provider call hops to main on its own. The executor sleeps
    /// between polls on `operations`' thread, never on main, so the app and the interruption
    /// monitor keep running during a bundled wait.
    private func runBundled(_ steps: [ExecutorStep]) async -> ([StepOutcome], Double, InterruptionRecords) {
        let provider = provider
        let policyStore = policyStore
        let ledger = ledger
        let store = store
        let enqueued = DispatchTime.now().uptimeNanoseconds
        let tuning = ExecutorTuning(mode: tapSynthesis)
        // The same fallbacks `/elements`, `/tap` and `/type` give a raised XCUITest call.
        let actuators = StepActuators(
            snapshot: tuning.leanRead
                ? { Self.onMain([], ledger) { provider.queryResolvableElements() } }
                : { Self.onMain([], ledger) { provider.queryElements() } },
            // `GET /elements`' read and `POST /tap`'s handle path, so a bundled tap resolves and acts
            // exactly as the two requests it replaces.
            tapSnapshot: {
                let elements = Self.onMain([], ledger) { provider.queryElements() }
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
                    let result = provider.typeText(text)
                    policyStore.actuationCompleted(result)
                    return result
                }
            }
        )
        return await withCheckedContinuation { continuation in
            operations.async {
                let queueMs = Double(DispatchTime.now().uptimeNanoseconds - enqueued) / 1e6
                let outcomes = StepExecutor(actuators: actuators, tuning: tuning).run(steps)
                continuation.resume(returning: (outcomes, queueMs, policyStore.drain()))
            }
        }
    }

    /// `caught`'s main hop and exception catch, for a caller already on `operations`.
    private static func onMain<T>(_ fallback: T, _ ledger: SynthesisLedger, _ work: () -> T) -> T {
        var result = fallback
        DispatchQueue.main.sync {
            do {
                try ObjCExceptionCatcher.catchException { result = work() }
            } catch {
                ledger.abandonOpenWindows()
                result = fallback
                FileHandle.standardError.write(
                    Data("bajutsu runner: bundled step raised, reporting fallback: \(error.localizedDescription)\n".utf8)
                )
            }
        }
        return result
    }

    // MARK: - Text editing

    func typeText(_ input: Operations.typeText.Input) async throws -> Operations.typeText.Output {
        let request: Components.Schemas.TypeRequest
        switch input.body { case .json(let body): request = body }
        let text = request.text
        let result = await appActuation { self.provider.typeText(text) }
        return .ok(.init(body: .json(actuationReply(result))))
    }

    func deleteText(
        _ input: Operations.deleteText.Input
    ) async throws -> Operations.deleteText.Output {
        let request: Components.Schemas.DeleteTextRequest
        switch input.body { case .json(let body): request = body }
        let count = request.count
        guard count > 0 else {
            return .badRequest(
                .init(body: .json(.init(status: .error, message: "missing or non-positive count")))
            )
        }
        let result = await appActuation { self.provider.deleteText(count: count) }
        return .ok(.init(body: .json(actuationReply(result))))
    }

    func pressKey(
        _ input: Operations.pressKey.Input
    ) async throws -> Operations.pressKey.Output {
        let request: Components.Schemas.PressKeyRequest
        switch input.body { case .json(let body): request = body }
        let key = request.key
        guard PressKeys.names.contains(key) else {
            return .badRequest(.init(body: .json(.init(status: .error, message: "missing or unknown key"))))
        }
        let count = request.count
        guard count > 0 else {
            return .badRequest(
                .init(body: .json(.init(status: .error, message: "missing or non-positive count")))
            )
        }
        let result = await appActuation { self.provider.pressKey(key, count: count) }
        return .ok(.init(body: .json(actuationReply(result))))
    }

    /// Move a picker wheel to the row carrying `value` (BE-0356). Unlike the other actuations this
    /// can report `value-not-found`: the wheel resolved and moved, but never showed the value.
    func setPickerValue(
        _ input: Operations.setPickerValue.Input
    ) async throws -> Operations.setPickerValue.Output {
        let request: Components.Schemas.PickerValueRequest
        switch input.body { case .json(let body): request = body }
        let value = request.value
        return .ok(.init(body: .json(await actOnHandle(store, request.handle, rearms: true) { snapshot in
            self.provider.setPickerValue(backingElement: snapshot.backingElement, value: value)
        })))
    }

    // MARK: - System alerts

    /// The SpringBoard system-alert query (BE-0316): the same element+handle contract as
    /// `queryElements`, but sourced from the out-of-process permission prompt and keyed into
    /// `alertStore`. Empty when no alert is up, so the driver polls it against the step's timeout.
    func querySystemAlert(
        _ input: Operations.querySystemAlert.Input
    ) async throws -> Operations.querySystemAlert.Output {
        let buttons = await caught([]) { self.provider.querySystemAlertButtons() }
        return .ok(.init(body: .json(elementsReply(store: alertStore, elements: buttons))))
    }

    func queryAppState(
        _ input: Operations.queryAppState.Input
    ) async throws -> Operations.queryAppState.Output {
        // `.unknown` as the fallback, not `.notRunning`: a handler that raised tells us nothing about
        // the app, and answering "it crashed" on that would be the exact misdiagnosis this route
        // exists to remove (BE-0424).
        let state = await caught(AppRunState.unknown) { self.provider.appState() }
        return .ok(.init(body: .json(.init(status: .ok, state: appStatePayload(state)))))
    }

    private func appStatePayload(
        _ state: AppRunState
    ) -> Components.Schemas.AppStateReply.statePayload {
        switch state {
        case .notRunning: return .notRunning
        case .runningBackgroundSuspended: return .runningBackgroundSuspended
        case .runningBackground: return .runningBackground
        case .runningForeground: return .runningForeground
        case .unknown: return .unknown
        }
    }

    func tapSystemAlert(
        _ input: Operations.tapSystemAlert.Input
    ) async throws -> Operations.tapSystemAlert.Output {
        let request: Components.Schemas.HandleRequest
        switch input.body { case .json(let body): request = body }
        return .ok(.init(body: .json(await actOnHandle(alertStore, request.handle) { snapshot in
            self.provider.tapSystemAlertButton(backingElement: snapshot.backingElement)
        })))
    }

    /// Applies the pushed policy to the SpringBoard alert a `handleSystemAlert` step judged not to be
    /// its own, while it still offers the labels the step read (BE-0461 Unit 3).
    ///
    /// A raised handler reports `pending`, never `answered`: the step must not read a failed call as
    /// a press. The store drains into the reply either way, so whatever the call recorded before it
    /// raised still reaches the driver.
    func resolveSystemAlert(
        _ input: Operations.resolveSystemAlert.Input
    ) async throws -> Operations.resolveSystemAlert.Output {
        let request: Components.Schemas.SystemAlertResolveRequest
        switch input.body { case .json(let body): request = body }
        let resolver = AlertResolver(provider: provider, store: policyStore, ledger: ledger)
        let status = await caught(SystemAlertResolution.pending) {
            resolver.resolveSystemAlert(expecting: request.labels)
        }
        let drained = policyStore.drain()
        let reply = Components.Schemas.SystemAlertResolveReply(
            status: resolvePayload(status),
            labels: drained.tapped, unmatched: drained.declined, banners: drained.banners,
            tappedAlerts: drained.tappedAlerts,
            tappedSynthesisIds: drained.tappedSynthesisIds,
            bannerSynthesisIds: drained.bannerSynthesisIds,
            tappedSurfaces: drained.tappedSurfaces.map(surfacePayload),
            unidentified: drained.unidentified,
            gaveUp: drained.gaveUp.map(gaveUpPayload)
        )
        return .ok(.init(body: .json(reply)))
    }

    // MARK: - Cross-app control

    /// Activate a named app and make it the target of every following route until a matching
    /// `/app/leave`.
    func enterApp(
        _ input: Operations.enterApp.Input
    ) async throws -> Operations.enterApp.Output {
        let request: Components.Schemas.AppRequest
        switch input.body { case .json(let body): request = body }
        let bundleId = request.bundleId
        let result = await caught(AppActivationResult.notForeground) {
            self.provider.enterApp(bundleId: bundleId)
        }
        return .ok(.init(body: .json(appActivationReply(result))))
    }

    /// Leave the most recently entered app and re-activate the one beneath it.
    func leaveApp(
        _ input: Operations.leaveApp.Input
    ) async throws -> Operations.leaveApp.Output {
        let result = await caught(AppActivationResult.notForeground, self.provider.leaveApp)
        return .ok(.init(body: .json(appActivationReply(result))))
    }

    /// Hand a URL to the operating system for the app every other route addresses (BE-0487).
    ///
    /// Not routed through `caught`, whose fallback drops the raised message: here that message is
    /// the step's failure reason, so a raise becomes `not-opened` carrying it.
    func openUrl(
        _ input: Operations.openUrl.Input
    ) async throws -> Operations.openUrl.Output {
        let request: Components.Schemas.OpenUrlRequest
        switch input.body { case .json(let body): request = body }
        let url = request.url
        let result: AppOpenResult = await serialized {
            var result = AppOpenResult.notOpened("open(_:) did not return")
            do {
                try ObjCExceptionCatcher.catchException { result = self.provider.openUrl(url) }
            } catch {
                return .notOpened(error.localizedDescription)
            }
            return result
        }
        let reply: Components.Schemas.ActuationReply
        switch result {
        case .ok: reply = .init(status: .ok)
        case .notOpened(let reason): reply = .init(status: .not_hyphen_opened, reason: reason)
        case .notForeground: reply = .init(status: .not_hyphen_foreground)
        case .unsupported: reply = .init(status: .unsupported)
        }
        return .ok(.init(body: .json(reply)))
    }

    /// Simulate the device's location (BE-0475). An out-of-range coordinate is the caller's error,
    /// so it answers 400 rather than reaching `XCUIDevice`.
    func setLocation(
        _ input: Operations.setLocation.Input
    ) async throws -> Operations.setLocation.Output {
        let request: Components.Schemas.LocationRequest
        switch input.body { case .json(let body): request = body }
        let lat = request.lat, lon = request.lon
        guard (-90.0...90.0).contains(lat), (-180.0...180.0).contains(lon) else {
            return .badRequest(
                .init(body: .json(.init(status: .error, message: "latitude or longitude out of range")))
            )
        }
        let result = await caught(LocationResult.failed) {
            self.provider.setLocation(lat: lat, lon: lon)
        }
        return .ok(.init(body: .json(locationReply(result))))
    }

    /// Stop simulating the device's location (BE-0475); the host's lease-start reset.
    func clearLocation(
        _ input: Operations.clearLocation.Input
    ) async throws -> Operations.clearLocation.Output {
        let result = await caught(LocationResult.failed, self.provider.clearLocation)
        return .ok(.init(body: .json(locationReply(result))))
    }

    /// Rotate the device (BE-0585). An unknown name never decodes, so it cannot reach `XCUIDevice`.
    func setOrientation(
        _ input: Operations.setOrientation.Input
    ) async throws -> Operations.setOrientation.Output {
        let request: Components.Schemas.OrientationRequest
        switch input.body { case .json(let body): request = body }
        guard let orientation = DeviceOrientationName(rawValue: request.orientation.rawValue) else {
            return .badRequest(
                .init(body: .json(.init(status: .error, message: "unknown orientation")))
            )
        }
        let result = await caught(OrientationResult.failed("the rotation call raised")) {
            self.provider.setOrientation(orientation)
        }
        return .ok(.init(body: .json(orientationReply(result))))
    }

    /// Read the orientation and window size (BE-0585).
    func getOrientation(
        _ input: Operations.getOrientation.Input
    ) async throws -> Operations.getOrientation.Output {
        let result = await caught(
            OrientationResult.failed("the rotation call raised"), self.provider.readOrientation
        )
        return .ok(.init(body: .json(orientationReply(result))))
    }

    /// Pose the hinge (BE-0582). An angle outside 0…180 is the caller's error, so it answers 400
    /// rather than reaching `XCUIDevice`.
    func setPosture(
        _ input: Operations.setPosture.Input
    ) async throws -> Operations.setPosture.Output {
        let request: Components.Schemas.PostureRequest
        switch input.body { case .json(let body): request = body }
        let angle = request.angle
        guard (0.0...180.0).contains(angle) else {
            return .badRequest(
                .init(body: .json(.init(status: .error, message: "angle out of range")))
            )
        }
        let result = await caught(PostureResult.failed("the hinge call raised")) {
            self.provider.setPosture(angle: angle)
        }
        return .ok(.init(body: .json(postureReply(result))))
    }

    /// Read the hinge angle (BE-0582).
    func getPosture(
        _ input: Operations.getPosture.Input
    ) async throws -> Operations.getPosture.Output {
        let result = await caught(
            PostureResult.failed("the hinge call raised"), self.provider.readPosture
        )
        return .ok(.init(body: .json(postureReply(result))))
    }

    /// Pose the hinge through the HID route (BE-0582 unit 4). The range check matches `setPosture`.
    func setPostureHID(
        _ input: Operations.setPostureHID.Input
    ) async throws -> Operations.setPostureHID.Output {
        let request: Components.Schemas.PostureRequest
        switch input.body { case .json(let body): request = body }
        let angle = request.angle
        guard (0.0...180.0).contains(angle) else {
            return .badRequest(
                .init(body: .json(.init(status: .error, message: "angle out of range")))
            )
        }
        let result = await caught(PostureResult.failed("the hinge call raised")) {
            self.provider.setPostureHID(angle: angle)
        }
        return .ok(.init(body: .json(postureReply(result))))
    }

    /// Read the hinge angle through the HID route's read-back (BE-0582 unit 4).
    func getPostureHID(
        _ input: Operations.getPostureHID.Input
    ) async throws -> Operations.getPostureHID.Output {
        let result = await caught(
            PostureResult.failed("the hinge call raised"), self.provider.readPostureHID
        )
        return .ok(.init(body: .json(postureReply(result))))
    }

    /// Make a named app the base every following route addresses, without activating it (BE-0447).
    func targetApp(
        _ input: Operations.targetApp.Input
    ) async throws -> Operations.targetApp.Output {
        let request: Components.Schemas.AppRequest
        switch input.body { case .json(let body): request = body }
        let bundleId = request.bundleId
        let result = await caught(AppActivationResult.notForeground) {
            self.provider.targetApp(bundleId: bundleId)
            return AppActivationResult.ok
        }
        return .ok(.init(body: .json(appActivationReply(result))))
    }

    // MARK: - Notification banner

    /// The notification-banner presence query (BE-0416): the same element+handle contract as
    /// `/systemAlert/query`, sourced from a different SpringBoard element and keyed into its own
    /// store. Empty when no banner is up, so the proactive guard polls it opportunistically between
    /// interactions rather than against any step's own timeout.
    func queryNotificationBanner(
        _ input: Operations.queryNotificationBanner.Input
    ) async throws -> Operations.queryNotificationBanner.Output {
        let banner = await caught([]) { self.provider.queryNotificationBanner() }
        return .ok(.init(body: .json(elementsReply(store: bannerStore, elements: banner))))
    }

    // MARK: - Shared shaping

    /// Serialize a fresh element snapshot into the `{status, elements:[…handle…]}` reply both the
    /// app tree and the SpringBoard alert query share (BE-0316).
    private func elementsReply(
        store: SnapshotStore, elements: [ElementSnapshot]
    ) -> Components.Schemas.ElementsReply {
        .init(
            status: .ok,
            elements: store.refreshSnapshot(elements: elements).map { entry in
                .init(
                    traits: entry.snapshot.traits,
                    frame: [
                        entry.snapshot.frame.x, entry.snapshot.frame.y,
                        entry.snapshot.frame.width, entry.snapshot.frame.height,
                    ],
                    handle: entry.handle,
                    identifier: entry.snapshot.identifier,
                    label: entry.snapshot.label,
                    value: entry.snapshot.value
                )
            }
        )
    }

    private func actuationReply(_ result: TapResult) -> Components.Schemas.ActuationReply {
        switch result {
        case .ok: return .init(status: .ok)
        case .stale: return .init(status: .stale)
        case .notFound: return .init(status: .not_hyphen_found)
        case .notHittable: return .init(status: .not_hyphen_hittable)
        case .valueNotFound: return .init(status: .value_hyphen_not_hyphen_found)
        }
    }

    private func actuationReply(_ outcome: Synthesized) -> Components.Schemas.ActuationReply {
        var reply = actuationReply(outcome.result)
        reply.synthesisId = outcome.synthesisId
        return reply
    }

    private func appActivationReply(_ result: AppActivationResult) -> Components.Schemas.ActuationReply {
        switch result {
        case .ok: return .init(status: .ok)
        case .notForeground: return .init(status: .not_hyphen_foreground)
        }
    }

    private func orientationReply(
        _ result: OrientationResult
    ) -> Components.Schemas.OrientationReply {
        switch result {
        case .ok(let orientation, let width, let height, let foldable, let interface, let turnsUpsideDown):
            return .init(
                status: .ok, orientation: orientation, width: width, height: height,
                foldable: foldable, interfaceOrientation: interface,
                turnsUpsideDown: turnsUpsideDown
            )
        case .failed(let reason): return .init(status: .error, reason: reason)
        }
    }

    private func postureReply(_ result: PostureResult) -> Components.Schemas.PostureReply {
        switch result {
        case .ok(let angle): return .init(status: .ok, angle: angle)
        case .unsupported(let reason): return .init(status: .unsupported, reason: reason)
        case .failed(let reason): return .init(status: .error, reason: reason)
        }
    }

    private func locationReply(_ result: LocationResult) -> Components.Schemas.LocationReply {
        switch result {
        case .ok: return .init(status: .ok)
        case .unsupported: return .init(status: .unsupported)
        case .failed: return .init(status: .error)
        }
    }

    /// Fold the interruption monitor's drain into *reply* (BE-0407 Unit 6) — `tap` alone calls this,
    /// so a step whose last driver call was a tap skips the separate `/interruptionPolicy/drain`
    /// round trip its own drain otherwise costs. Every other actuation (`isHittable`, `gesture`,
    /// `setPickerValue`, …) keeps `actuationReply`'s plain reply undrained, and the driver still
    /// drains explicitly wherever a step's last call was not a tap. Checked unconditional on the
    /// tap's own outcome, matching the standalone endpoint: an interruption can land mid-actuation
    /// regardless of whether the tap itself lands.
    ///
    /// Always attaches `labels` and `unmatched`, empty arrays included, even though the reply schema
    /// marks them optional: their *presence* is itself the driver's signal that this runner folds a
    /// drain into `/tap` at all (BE-0407 Unit 6), so a present-but-empty pair must read differently
    /// from an absent one — a runner predating this fold. `banners` rides along on the same reply
    /// (BE-0416) but carries no such signal of its own: the driver's presence test still keys on the
    /// original two fields alone, since a runner between Unit 6 and BE-0416 folds those and omits
    /// `banners`. `APIHandlerParityTests` accounts for the resulting, deliberate difference from the
    /// legacy `Router`, which never gains these fields at all.
    private func withDrain(
        _ reply: Components.Schemas.ActuationReply
    ) -> Components.Schemas.ActuationReply {
        let drained = policyStore.drain()
        var reply = reply
        reply.labels = drained.tapped
        reply.unmatched = drained.declined
        reply.banners = drained.banners
        reply.tappedAlerts = drained.tappedAlerts
        reply.tappedSurfaces = drained.tappedSurfaces.map(surfacePayload)
        reply.unidentified = drained.unidentified
        reply.gaveUp = drained.gaveUp.map(gaveUpPayload)
        reply.tappedSynthesisIds = drained.tappedSynthesisIds
        reply.bannerSynthesisIds = drained.bannerSynthesisIds
        return reply
    }

    /// Resolve *handle* against *store* and, only on a live match, run *work* against its element.
    /// A stale or unknown handle is reported without touching XCUITest at all, exactly as before.
    ///
    /// *rearms* marks an actuation XCUITest synthesizes on the application (see `appActuation`).
    private func actOnHandle(
        _ store: SnapshotStore, _ handle: String, rearms: Bool = false,
        _ work: @escaping @Sendable (ElementSnapshot) -> TapResult
    ) async -> Components.Schemas.ActuationReply {
        switch store.lookup(handle: handle) {
        case .found(let snapshot):
            let policyStore = policyStore
            let ledger = ledger
            return actuationReply(await caught(Synthesized(result: .stale, synthesisId: nil)) {
                let (result, synthesisId) = ledger.collect { work(snapshot) }
                if rearms { policyStore.actuationCompleted(result) }
                return Synthesized(result: result, synthesisId: synthesisId)
            })
        case .stale:
            return .init(status: .stale)
        case .notFound:
            return .init(status: .not_hyphen_found)
        }
    }

    // MARK: - Main-thread hop

    /// Run *work* on the main thread, serialized against every other XCUITest operation.
    ///
    /// The caller suspends rather than blocking: only `operations`' own thread waits on the main
    /// thread, so an event loop is never held (see `operations`).
    private func serialized<T: Sendable>(_ work: @escaping @Sendable () -> T) async -> T {
        await withCheckedContinuation { continuation in
            operations.async {
                var result: T!
                DispatchQueue.main.sync { result = work() }
                continuation.resume(returning: result)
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
    private func caught<T: Sendable>(
        _ fallback: T, _ work: @escaping @Sendable () -> T
    ) async -> T {
        let ledger = ledger
        return await serialized {
            var result = fallback
            do {
                try ObjCExceptionCatcher.catchException { result = work() }
            } catch {
                // A touch the raise cut short left its marker window open (BE-0462).
                ledger.abandonOpenWindows()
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
    private func caughtActuation(_ work: @escaping @Sendable () -> TapResult) async -> TapResult {
        await caught(.stale, work)
    }

    /// A caught actuation XCUITest synthesizes on the application, which re-arms the native
    /// showings pressed before it once it completes (`InterruptionPolicyStore.actuationCompleted`).
    /// A press on a SpringBoard alert's own button and a pure query never come here.
    ///
    /// The re-arm runs inside the serialized operation, so no resolving read can slip in between the
    /// actuation and it and have its fresh key wiped.
    private func appActuation(_ work: @escaping @Sendable () -> TapResult) async -> TapResult {
        let policyStore = policyStore
        return await caughtActuation {
            let result = work()
            policyStore.actuationCompleted(result)
            return result
        }
    }

    /// `appActuation` for a coordinate touch, whose reply names the touch it synthesized (BE-0462).
    ///
    /// A raised interaction reports `.stale` with no id, the same fallback `caughtActuation` gives:
    /// whatever the provider marked before the raise, the reply does not claim a completed touch.
    private func touchActuation(
        _ work: @escaping @Sendable () -> TapResult
    ) async -> Components.Schemas.ActuationReply {
        let policyStore = policyStore
        let ledger = ledger
        return actuationReply(await caught(Synthesized(result: .stale, synthesisId: nil)) {
            let (result, synthesisId) = ledger.collect(work)
            policyStore.actuationCompleted(result)
            return Synthesized(result: result, synthesisId: synthesisId)
        })
    }

    // MARK: - Alert payloads

    private func alertSurface(_ payload: Components.Schemas.AlertSurface) -> AlertSurface {
        switch payload {
        case .native: return .native
        case .inTree: return .inTree
        }
    }

    private func surfacePayload(_ surface: AlertSurface) -> Components.Schemas.AlertSurface {
        switch surface {
        case .native: return .native
        case .inTree: return .inTree
        }
    }

    private func resolvePayload(
        _ status: SystemAlertResolution
    ) -> Components.Schemas.SystemAlertResolveReply.statusPayload {
        switch status {
        case .answered: return .answered
        case .changed: return .changed
        case .absent: return .absent
        case .unidentified: return .unidentified
        case .pending: return .pending
        }
    }

    private func gaveUpPayload(_ record: GaveUpRecord) -> Components.Schemas.GaveUpRecord {
        .init(identify: record.identify, surface: surfacePayload(record.surface), tap: record.tap)
    }
}

/// A caught actuation's outcome and the id of the touch it synthesized, if it synthesized one
/// (BE-0462). One value rather than a pair, so the id crosses `caught`'s fallback together with the
/// result it belongs to.
private struct Synthesized: Sendable {
    let result: TapResult
    let synthesisId: String?
}
