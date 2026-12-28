import Foundation

extension APIHandler {
    internal func health(_: Operations.health.Input) -> Operations.health.Output {
        // Deliberately does not touch `operations`: it reports whether the runner is serving, which
        // must stay answerable while a long gesture holds the main thread.
        .ok(
            .init(
                body: .json(
                    .init(
                        status: .ready,
                        _protocol: RunnerProtocol.version,
                        tapSynthesis: .init(rawValue: self.tapSynthesis.rawValue),
                        stepExecutor: StepExecutor.revision
                    )
                )
            )
        )
    }

    internal func queryElements(
        _ input: Operations.queryElements.Input
    ) async -> Operations.queryElements.Output {
        // A raised snapshot failure (UI in flux) maps to an empty screen, the same as the provider's
        // `try? app.snapshot()` handles a *thrown* one (BE-0105): the run fails loudly downstream
        // when nothing resolves, and the runner keeps serving rather than aborting on the raise.
        let mode: AlertResolutionMode
        switch input.query.resolveAlerts {
        case nil, ._false:
            let elements: [ElementSnapshot] = await self.caught([]) { self.provider.queryElements() }
            return .ok(.init(body: .json(self.elementsReply(store: self.store, elements: elements))))

        case ._true:

            mode = .full

        case .inTree:
            mode = .inTree
        }
        let force: Bool = input.query.forceCheck ?? false
        let resolver = AlertResolver(provider: self.provider, store: self.policyStore, ledger: self.ledger)
        let outcome: AlertResolutionOutcome = await self.caught(AlertResolutionOutcome(elements: [])) {
            resolver.run(mode: mode, forceCheck: force)
        }
        // The whole store drains into this reply, so the driver can treat it as current the way it
        // treats a `/tap` reply (BE-0407 Unit 6). The record fields are always present, empty
        // included: their absence is how the driver tells a runner predating BE-0461.
        var reply: Components.Schemas.ElementsReply = self.elementsReply(store: self.store, elements: outcome.elements)
        let drained: InterruptionRecords = self.policyStore.drain()
        reply.labels = drained.tapped
        reply.unmatched = drained.declined
        reply.banners = drained.banners
        reply.tappedAlerts = drained.tappedAlerts
        reply.tappedSurfaces = drained.tappedSurfaces.map(self.surfacePayload)
        reply.unidentified = drained.unidentified
        reply.gaveUp = drained.gaveUp.map(self.gaveUpPayload)
        reply.tappedSynthesisIds = drained.tappedSynthesisIds
        reply.bannerSynthesisIds = drained.bannerSynthesisIds
        reply.springboardChecked = outcome.springboardChecked
        reply.withheld = outcome.withheld
        return .ok(.init(body: .json(reply)))
    }

    internal func screen(_: Operations.screen.Input) async -> Operations.screen.Output {
        let size: (width: Double, height: Double) = await self.serialized { self.provider.screenSize() }
        return .ok(.init(body: .json(.init(width: size.width, height: size.height))))
    }

    internal func screenshot(
        _: Operations.screenshot.Input
    ) async -> Operations.screenshot.Output {
        let report: PhaseReport? = PhaseReport.current
        let capture: @Sendable () -> Data? = {
            PhaseLog.shared.collect(into: report, remainder: nil) { self.provider.screenshot() }
        }
        guard let png = await self.caught(Data?.none, capture) else {
            return .internalServerError(
                .init(body: .json(.init(status: .error, message: "screenshot failed")))
            )
        }
        return .ok(.init(body: .png(.init(png))))
    }

    internal func renderGrid(
        _ input: Operations.renderGrid.Input
    ) async -> Operations.renderGrid.Output {
        let cell: Int = input.query.cell
        guard cell >= 1 else {
            return .badRequest(
                .init(body: .json(.init(status: .error, message: "no usable cell")))
            )
        }
        guard
            let grid = await self.caught(
                RenderGridCapture?.none,
                {
                    self.provider.renderGrid(cellPoints: cell)
                }
            )
        else {
            return .internalServerError(
                .init(body: .json(.init(status: .error, message: "render grid failed")))
            )
        }
        return .ok(
            .init(
                body: .json(
                    .init(
                        columns: grid.columns,
                        rows: grid.rows,
                        capturedAt: grid.capturedAt,
                        luma: grid.luma.base64EncodedString()
                    )
                )
            )
        )
    }

    internal func clock(_: Operations.clock.Input) -> Operations.clock.Output {
        // Off the `operations` queue, like `health`: reading a clock touches no UI, and the mark the
        // host takes after a gesture must not wait behind one.
        .ok(.init(body: .json(.init(ms: RunnerClock.nowMs()))))
    }
}
