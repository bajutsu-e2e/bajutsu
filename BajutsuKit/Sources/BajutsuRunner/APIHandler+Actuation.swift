import Foundation

extension APIHandler {
    internal func tap(_ input: Operations.tap.Input) async -> Operations.tap.Output {
        let request: Components.Schemas.TapRequest
        switch input.body {
        case .json(let body):
            request = body
        }
        // `point` wins over `handle`, matching the hand-rolled router: a coordinate tap is the one
        // actuation path with no element handle.
        let taps: Int = max(request.taps ?? 1, 1)
        let duration: Double = max(request.duration ?? 0, 0)
        let report: PhaseReport? = PhaseReport.current
        if let point = request.point, point.count == Self.pairCount {
            let reply: Components.Schemas.ActuationReply = await self.touchActuation {
                PhaseLog.shared.collect(into: report, remainder: "resolve") {
                    taps == 1 && duration == 0
                        ? self.provider.tapPoint(x: point[0], y: point[1])
                        : self.provider.tapPoint(x: point[0], y: point[1], taps: taps, duration: duration)
                }
            }
            return .ok(.init(body: .json(self.withDrain(reply))))
        }
        guard let handle = request.handle else {
            return .badRequest(.init(body: .json(.init(status: .error, message: "missing handle or point"))))
        }
        let reply: Components.Schemas.ActuationReply = await self.actOnHandle(
            self.store,
            handle,
            rearms: true
        ) { snapshot in
            PhaseLog.shared.collect(into: report, remainder: "resolve") {
                self.provider.tap(backingElement: snapshot.backingElement, taps: taps, duration: duration)
            }
        }
        return .ok(.init(body: .json(self.withDrain(reply))))
    }

    /// A pure query, unlike `tap`: it reuses the same handle-resolution outcomes but reports
    /// `.ok`/`.notHittable` for a still-live handle without acting on it, so the driver's
    /// `scroll_until_tappable` stop condition can poll it repeatedly with no side effects.
    internal func isHittable(
        _ input: Operations.isHittable.Input
    ) async -> Operations.isHittable.Output {
        let request: Components.Schemas.HandleRequest
        switch input.body {
        case .json(let body):
            request = body
        }
        return .ok(
            .init(
                body: .json(
                    await self.actOnHandle(self.store, request.handle, rearms: false) { snapshot in
                        self.provider.isHittable(backingElement: snapshot.backingElement)
                    }
                )
            )
        )
    }

    internal func gesture(_ input: Operations.gesture.Input) async -> Operations.gesture.Output {
        let request: Components.Schemas.GestureRequest
        switch input.body {
        case .json(let body):
            request = body
        }
        let scale: Double = request.scale ?? 1.0
        let radians: Double = request.radians ?? 0.0
        let kind: String = request.kind.rawValue
        return .ok(
            .init(
                body: .json(
                    await self.actOnHandle(self.store, request.handle, rearms: true) { snapshot in
                        self.provider.gesture(
                            backingElement: snapshot.backingElement,
                            kind: kind,
                            scale: scale,
                            radians: radians
                        )
                    }
                )
            )
        )
    }

    internal func swipe(_ input: Operations.swipe.Input) async -> Operations.swipe.Output {
        let request: Components.Schemas.DragRequest
        switch input.body {
        case .json(let body):
            request = body
        }
        guard request.from.count == Self.pairCount, request.to.count == Self.pairCount else {
            return .badRequest(
                .init(body: .json(.init(status: .error, message: "missing or invalid from/to coordinates")))
            )
        }
        let reply: Components.Schemas.ActuationReply = await self.touchActuation {
            self.provider.swipe(
                fromX: request.from[0],
                fromY: request.from[1],
                toX: request.to[0],
                toY: request.to[1]
            )
        }
        return .ok(.init(body: .json(reply)))
    }

    internal func scroll(_ input: Operations.scroll.Input) async -> Operations.scroll.Output {
        let request: Components.Schemas.DragRequest
        switch input.body {
        case .json(let body):
            request = body
        }
        guard request.from.count == Self.pairCount, request.to.count == Self.pairCount else {
            return .badRequest(
                .init(body: .json(.init(status: .error, message: "missing or invalid from/to coordinates")))
            )
        }
        let reply: Components.Schemas.ActuationReply = await self.touchActuation {
            self.provider.scroll(
                fromX: request.from[0],
                fromY: request.from[1],
                toX: request.to[0],
                toY: request.to[1]
            )
        }
        return .ok(.init(body: .json(reply)))
    }
}
