import Foundation

extension APIHandler {
    /// Serialize a fresh element snapshot into the `{status, elements:[…handle…]}` reply both the
    /// app tree and the SpringBoard alert query share (BE-0316).
    internal func elementsReply(
        store: SnapshotStore,
        elements: [ElementSnapshot]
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

    internal func actuationReply(_ result: TapResult) -> Components.Schemas.ActuationReply {
        switch result {
        case .ok:
            return .init(status: .ok)

        case .stale:
            return .init(status: .stale)

        case .notFound:
            return .init(status: .not_hyphen_found)

        case .notHittable:
            return .init(status: .not_hyphen_hittable)

        case .valueNotFound:
            return .init(status: .value_hyphen_not_hyphen_found)
        }
    }

    internal func actuationReply(_ outcome: Synthesized) -> Components.Schemas.ActuationReply {
        var reply: Components.Schemas.ActuationReply = self.actuationReply(outcome.result)
        reply.synthesisId = outcome.synthesisId
        return reply
    }

    internal func appActivationReply(_ result: AppActivationResult) -> Components.Schemas.ActuationReply {
        switch result {
        case .ok:
            return .init(status: .ok)

        case .notForeground:
            return .init(status: .not_hyphen_foreground)
        }
    }

    internal func orientationReply(
        _ result: OrientationResult
    ) -> Components.Schemas.OrientationReply {
        switch result {
        // swift-format's `UseLetInEveryBoundCaseVariable` requires the `let` on each binding.
        // swiftlint:disable:next pattern_matching_keywords
        case .ok(let orientation, let width, let height, let foldable, let interface, let turnsUpsideDown):
            return .init(
                status: .ok,
                orientation: orientation,
                width: width,
                height: height,
                foldable: foldable,
                interfaceOrientation: interface,
                turnsUpsideDown: turnsUpsideDown
            )

        case .failed(let reason):

            return .init(status: .error, reason: reason)
        }
    }

    internal func postureReply(_ result: PostureResult) -> Components.Schemas.PostureReply {
        switch result {
        case .ok(let angle):
            return .init(status: .ok, angle: angle)

        case .unsupported(let reason):
            return .init(status: .unsupported, reason: reason)

        case .failed(let reason):
            return .init(status: .error, reason: reason)
        }
    }

    internal func locationReply(_ result: LocationResult) -> Components.Schemas.LocationReply {
        switch result {
        case .ok:
            return .init(status: .ok)

        case .unsupported:
            return .init(status: .unsupported)

        case .failed:
            return .init(status: .error)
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
    internal func withDrain(
        _ reply: Components.Schemas.ActuationReply
    ) -> Components.Schemas.ActuationReply {
        let drained: InterruptionRecords = self.policyStore.drain()
        var reply: Components.Schemas.ActuationReply = reply
        reply.labels = drained.tapped
        reply.unmatched = drained.declined
        reply.banners = drained.banners
        reply.tappedAlerts = drained.tappedAlerts
        reply.tappedSurfaces = drained.tappedSurfaces.map(self.surfacePayload)
        reply.unidentified = drained.unidentified
        reply.gaveUp = drained.gaveUp.map(self.gaveUpPayload)
        reply.tappedSynthesisIds = drained.tappedSynthesisIds
        reply.bannerSynthesisIds = drained.bannerSynthesisIds
        return reply
    }
}
