import Foundation

extension APIHandler {
    /// Stores which button the interruption monitor presses.
    ///
    /// Deliberately off `operations`: it
    /// touches no XCUITest state, only the shared store the monitor reads, and it must stay
    /// answerable while a long interaction is in flight — that interaction is exactly the one an
    /// alert may be interrupting.
    internal func setInterruptionPolicy(
        _ input: Operations.setInterruptionPolicy.Input
    ) -> Operations.setInterruptionPolicy.Output {
        guard case .json(let body) = input.body else {
            return .badRequest(
                .init(body: .json(.init(status: .error, message: "expected a JSON body")))
            )
        }
        let defaults = AlertPacing()
        self.policyStore.setPolicy(
            InterruptionPolicy(
                rules: body.rules.map { rule in
                    InterruptionRule(
                        identify: rule.identify,
                        tap: rule.tap,
                        exclude: rule.exclude ?? [],
                        surface: rule.surface.map(self.alertSurface) ?? .native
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
    internal func drainInterruptions(
        _: Operations.drainInterruptions.Input
    ) -> Operations.drainInterruptions.Output {
        let drained: InterruptionRecords = self.policyStore.drain()
        let reply = Components.Schemas.InterruptionsReply(
            labels: drained.tapped,
            unmatched: drained.declined,
            banners: drained.banners,
            tappedAlerts: drained.tappedAlerts,
            tappedSynthesisIds: drained.tappedSynthesisIds,
            bannerSynthesisIds: drained.bannerSynthesisIds,
            tappedSurfaces: drained.tappedSurfaces.map(self.surfacePayload),
            unidentified: drained.unidentified,
            gaveUp: drained.gaveUp.map(self.gaveUpPayload)
        )
        return .ok(.init(body: .json(reply)))
    }
}
