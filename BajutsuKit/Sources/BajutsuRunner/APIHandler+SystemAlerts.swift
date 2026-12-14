import Foundation

extension APIHandler {
    /// The SpringBoard system-alert query (BE-0316).
    ///
    /// It has the same element+handle contract as
    /// `queryElements`, but sourced from the out-of-process permission prompt and keyed into
    /// `alertStore`. Empty when no alert is up, so the driver polls it against the step's timeout.
    internal func querySystemAlert(
        _: Operations.querySystemAlert.Input
    ) async -> Operations.querySystemAlert.Output {
        let buttons: [ElementSnapshot] = await self.caught([]) { self.provider.querySystemAlertButtons() }
        return .ok(.init(body: .json(self.elementsReply(store: self.alertStore, elements: buttons))))
    }

    internal func tapSystemAlert(
        _ input: Operations.tapSystemAlert.Input
    ) async -> Operations.tapSystemAlert.Output {
        let request: Components.Schemas.HandleRequest
        switch input.body {
        case .json(let body):
            request = body
        }
        return .ok(
            .init(
                body: .json(
                    await self.actOnHandle(self.alertStore, request.handle, rearms: false) { snapshot in
                        self.provider.tapSystemAlertButton(backingElement: snapshot.backingElement)
                    }
                )
            )
        )
    }

    /// Applies the pushed policy to the SpringBoard alert a `handleSystemAlert` step judged not to be
    /// its own, while it still offers the labels the step read (BE-0461 Unit 3).
    ///
    /// A raised handler reports `pending`, never `answered`: the step must not read a failed call as
    /// a press. The store drains into the reply either way, so whatever the call recorded before it
    /// raised still reaches the driver.
    internal func resolveSystemAlert(
        _ input: Operations.resolveSystemAlert.Input
    ) async -> Operations.resolveSystemAlert.Output {
        let request: Components.Schemas.SystemAlertResolveRequest
        switch input.body {
        case .json(let body):
            request = body
        }
        let resolver = AlertResolver(provider: self.provider, store: self.policyStore, ledger: self.ledger)
        let status: SystemAlertResolution = await self.caught(SystemAlertResolution.pending) {
            resolver.resolveSystemAlert(expecting: request.labels)
        }
        let drained: InterruptionRecords = self.policyStore.drain()
        let reply = Components.Schemas.SystemAlertResolveReply(
            status: self.resolvePayload(status),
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

    /// The notification-banner presence query (BE-0416).
    ///
    /// It has the same element+handle contract as
    /// `/systemAlert/query`, sourced from a different SpringBoard element and keyed into its own
    /// store. Empty when no banner is up, so the proactive guard polls it opportunistically between
    /// interactions rather than against any step's own timeout.
    internal func queryNotificationBanner(
        _: Operations.queryNotificationBanner.Input
    ) async -> Operations.queryNotificationBanner.Output {
        let banner: [ElementSnapshot] = await self.caught([]) { self.provider.queryNotificationBanner() }
        return .ok(.init(body: .json(self.elementsReply(store: self.bannerStore, elements: banner))))
    }
}
