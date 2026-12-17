import Foundation

extension Router {
    private static let pairCount: Int = 2

    /// Runs `body` with the request's JSON object, answering 400 when there is none.
    internal func withJSONBody(of request: HTTPRequest, _ body: ([String: Any]) -> HTTPResponse) -> HTTPResponse {
        guard let data = request.body,
            let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
        else {
            return .error(HTTPStatusCode.badRequest, "missing or invalid JSON body")
        }
        return body(json)
    }

    /// An `[x, y]` pair of numbers, or nil for anything else.
    private func coordinate(_ value: Any?) -> (Double, Double)? {
        guard let pair = value as? [Any], pair.count == Self.pairCount,
            let first = pair.first as? Double,
            let second = pair.last as? Double
        else {
            return nil
        }
        return (first, second)
    }

    /// A JSON number truncated toward zero, or nil when it is not one that fits.
    private func integer(_ value: Any?) -> Int? {
        (value as? Double).flatMap { Int(exactly: $0.rounded(.towardZero)) }
    }

    internal func handleTap(_ request: HTTPRequest) -> HTTPResponse {
        self.withJSONBody(of: request) { json in
            if let point = self.coordinate(json["point"]) {
                let result: TapResult = self.onMainCatching { self.provider.tapPoint(x: point.0, y: point.1) }
                return self.tapResultResponse(result)
            }

            guard let handle = json["handle"] as? String else {
                return .error(HTTPStatusCode.badRequest, "missing handle or point")
            }

            let taps: Int = max(self.integer(json["taps"]) ?? 1, 1)
            let duration: Double = max(json["duration"] as? Double ?? 0, 0)

            switch self.store.lookup(handle: handle) {
            case .found(let snapshot):
                let result: TapResult = self.onMainCatching {
                    self.provider.tap(backingElement: snapshot.backingElement, taps: taps, duration: duration)
                }
                return self.tapResultResponse(result)

            case .stale:
                return .json(HTTPStatusCode.success, ["status": "stale"])

            case .notFound:
                return .json(HTTPStatusCode.success, ["status": "not-found"])
            }
        }
    }

    /// A pure query, unlike `handleTap`: reuses the same handle-resolution outcomes (`.stale` /
    /// `.notFound`), but reports `.ok`/`.notHittable` for a still-live handle without acting on it —
    /// so the driver's `scroll_until_tappable` stop condition can poll this repeatedly with no
    /// side effects.
    internal func handleIsHittable(_ request: HTTPRequest) -> HTTPResponse {
        self.withJSONBody(of: request) { json in
            guard let handle = json["handle"] as? String else {
                return .error(HTTPStatusCode.badRequest, "missing handle")
            }
            switch self.store.lookup(handle: handle) {
            case .found(let snapshot):
                let result: TapResult = self.onMainCatching {
                    self.provider.isHittable(backingElement: snapshot.backingElement)
                }
                return self.tapResultResponse(result)

            case .stale:
                return .json(HTTPStatusCode.success, ["status": "stale"])

            case .notFound:
                return .json(HTTPStatusCode.success, ["status": "not-found"])
            }
        }
    }

    internal func handleGesture(_ request: HTTPRequest) -> HTTPResponse {
        self.withJSONBody(of: request) { json in
            guard let handle = json["handle"] as? String else {
                return .error(HTTPStatusCode.badRequest, "missing handle")
            }
            guard let kind = json["kind"] as? String, Self.knownGestureKinds.contains(kind) else {
                return .error(HTTPStatusCode.badRequest, "missing or unknown gesture kind")
            }
            let scale: Double = json["scale"] as? Double ?? 1.0
            let radians: Double = json["radians"] as? Double ?? 0.0

            switch self.store.lookup(handle: handle) {
            case .found(let snapshot):
                let result: TapResult = self.onMainCatching {
                    self.provider.gesture(
                        backingElement: snapshot.backingElement,
                        kind: kind,
                        scale: scale,
                        radians: radians
                    )
                }
                return self.tapResultResponse(result)

            case .stale:
                return .json(HTTPStatusCode.success, ["status": "stale"])

            case .notFound:
                return .json(HTTPStatusCode.success, ["status": "not-found"])
            }
        }
    }

    internal func handleSwipe(_ request: HTTPRequest) -> HTTPResponse {
        self.withJSONBody(of: request) { json in
            guard let from = self.coordinate(json["from"]), let target = self.coordinate(json["to"]) else {
                return .error(HTTPStatusCode.badRequest, "missing or invalid from/to coordinates")
            }
            let result: TapResult = self.onMainCatching {
                self.provider.swipe(fromX: from.0, fromY: from.1, toX: target.0, toY: target.1)
            }
            return self.tapResultResponse(result)
        }
    }

    // A directional scroll (BE-0326). Same coordinates as `/swipe`, but the provider drags
    // non-inertially, at a speed the drag's length can stop from (`ScrollVelocity`), so the scroll
    // view stops where the gesture left it rather than flinging past the target with momentum.
    internal func handleScroll(_ request: HTTPRequest) -> HTTPResponse {
        self.withJSONBody(of: request) { json in
            guard let from = self.coordinate(json["from"]), let target = self.coordinate(json["to"]) else {
                return .error(HTTPStatusCode.badRequest, "missing or invalid from/to coordinates")
            }
            let result: TapResult = self.onMainCatching {
                self.provider.scroll(fromX: from.0, fromY: from.1, toX: target.0, toY: target.1)
            }
            return self.tapResultResponse(result)
        }
    }

    internal func handleSystemAlertTap(_ request: HTTPRequest) -> HTTPResponse {
        self.withJSONBody(of: request) { json in
            guard let handle = json["handle"] as? String else {
                return .error(HTTPStatusCode.badRequest, "missing handle")
            }
            switch self.alertStore.lookup(handle: handle) {
            case .found(let snapshot):
                let result: TapResult = self.onMainCatching {
                    self.provider.tapSystemAlertButton(backingElement: snapshot.backingElement)
                }
                return self.tapResultResponse(result)

            case .stale:
                return .json(HTTPStatusCode.success, ["status": "stale"])

            case .notFound:
                return .json(HTTPStatusCode.success, ["status": "not-found"])
            }
        }
    }

    internal func handleType(_ request: HTTPRequest) -> HTTPResponse {
        self.withJSONBody(of: request) { json in
            guard let text = json["text"] as? String else {
                return .error(HTTPStatusCode.badRequest, "missing text")
            }
            let result: TapResult = self.onMainCatching { self.provider.typeText(text) }
            return self.tapResultResponse(result)
        }
    }

    internal func handleDeleteText(_ request: HTTPRequest) -> HTTPResponse {
        self.withJSONBody(of: request) { json in
            guard let count = self.integer(json["count"]), count > 0 else {
                return .error(HTTPStatusCode.badRequest, "missing or non-positive count")
            }
            return self.tapResultResponse(self.onMainCatching { self.provider.deleteText(count: count) })
        }
    }

    internal func handlePressKey(_ request: HTTPRequest) -> HTTPResponse {
        self.withJSONBody(of: request) { json in
            guard let key = json["key"] as? String, PressKeys.names.contains(key) else {
                return .error(HTTPStatusCode.badRequest, "missing or unknown key")
            }
            guard let count = self.integer(json["count"]), count > 0 else {
                return .error(HTTPStatusCode.badRequest, "missing or non-positive count")
            }
            return self.tapResultResponse(self.onMainCatching { self.provider.pressKey(key, count: count) })
        }
    }

    // Set a picker wheel to a named row (BE-0356). `handleTap`'s store-lookup handle shape, over the
    // app tree's `store` like every other element actuation, plus a string payload like `handleType`'s
    // `text` — which resolves no handle of its own, since it types into whatever holds focus.
    internal func handleSetPickerValue(_ request: HTTPRequest) -> HTTPResponse {
        self.withJSONBody(of: request) { json in
            guard let handle = json["handle"] as? String else {
                return .error(HTTPStatusCode.badRequest, "missing handle")
            }
            guard let value = json["value"] as? String else {
                return .error(HTTPStatusCode.badRequest, "missing value")
            }
            switch self.store.lookup(handle: handle) {
            case .found(let snapshot):
                let result: TapResult = self.onMainCatching {
                    self.provider.setPickerValue(backingElement: snapshot.backingElement, value: value)
                }
                return self.tapResultResponse(result)

            case .stale:
                return .json(HTTPStatusCode.success, ["status": "stale"])

            case .notFound:
                return .json(HTTPStatusCode.success, ["status": "not-found"])
            }
        }
    }
}
