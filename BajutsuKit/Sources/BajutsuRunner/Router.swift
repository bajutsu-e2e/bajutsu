import Foundation
import ObjCExceptionCatcher

/// The hand-rolled router BE-0381 replaces.
///
/// `RunnerServer` no longer serves through it: every route
/// is a generated handler as of Unit 4. It stays because it is the reference the generated path is
/// checked *against*: `APIHandlerParityTests`, `TransportParityTests`, and the reply-side half of
/// `ContractConformanceTests` all read the shipped behavior off this implementation and compare. Its
/// deletion and theirs are the same change. `ContractConformanceTests`'
/// `testGeneratedRequestTypesDecodeTheDriversBodies` is *not* part of it: it pins the generated
/// request types against the bodies the Python driver sends and never touches this type, so it
/// would outlive the comparisons.
internal final class Router {
    internal static let knownGestureKinds: Set<String> = ["pinch", "rotate"]

    internal let provider: ElementProviding

    internal let store = SnapshotStore()

    // A separate handle store for SpringBoard alert buttons (BE-0316), so their handles never
    // collide with the app tree's and a `/systemAlert/query` never disturbs the app snapshot.
    internal let alertStore = SnapshotStore()

    // A separate handle store for the notification banner (BE-0416), for the same reason.
    internal let bannerStore = SnapshotStore()

    // Serializes every XCUITest-touching operation so no two run — or *re-enter* — concurrently.
    // `app.snapshot()` / `app.screenshot()` / an `XCUIElement` interaction pumps the main run loop
    // internally while it waits on the app over XPC, and that run-loop spin drains the main dispatch
    // queue. Two concurrent `DispatchQueue.main.sync` handlers (e.g. a scenario `/elements` and an
    // evidence `/screenshot`, which the concurrent HTTP server delivers at once) would then re-enter —
    // the second XCUITest call starts on the main thread *inside* the first's snapshot — and XCUITest
    // is not re-entrant, so the XCTest host aborts (the CI-only mid-run crash: slower/contended hosts
    // widen the re-entrancy window). Held on the *connection* thread before dispatching to main, this
    // lock means a second operation never even enqueues onto main while the first is in flight, so the
    // run-loop spin has nothing re-entrant to drain. `/health` never takes it (it touches no XCUITest
    // state), so it stays answerable during a long operation — the concurrent server's whole purpose.
    internal let actuationLock = NSLock()

    internal init(provider: ElementProviding) {
        self.provider = provider
    }

    internal func handle(_ request: HTTPRequest) -> HTTPResponse {
        self.readResponse(request)
            ?? self.actuationResponse(request)
            ?? self.editingResponse(request)
            ?? .error(HTTPStatusCode.notFound, "unknown endpoint")
    }

    private func readResponse(_ request: HTTPRequest) -> HTTPResponse? {
        switch (request.method, request.path) {
        case ("GET", "/health"):
            return self.handleHealth()

        case ("GET", "/elements"):
            return self.handleElements()

        case ("GET", "/screen"):
            return self.handleScreen()

        case ("GET", "/screenshot"):
            return self.handleScreenshot()

        case ("POST", "/systemAlert/query"):
            return self.handleSystemAlertQuery()

        case ("POST", "/notificationBanner/query"):
            return self.handleNotificationBannerQuery()

        default:
            return nil
        }
    }

    private func actuationResponse(_ request: HTTPRequest) -> HTTPResponse? {
        switch (request.method, request.path) {
        case ("POST", "/tap"):
            return self.handleTap(request)

        case ("POST", "/isHittable"):
            return self.handleIsHittable(request)

        case ("POST", "/gesture"):
            return self.handleGesture(request)

        case ("POST", "/swipe"):
            return self.handleSwipe(request)

        case ("POST", "/scroll"):
            return self.handleScroll(request)

        case ("POST", "/systemAlert/tap"):
            return self.handleSystemAlertTap(request)

        default:
            return nil
        }
    }

    private func editingResponse(_ request: HTTPRequest) -> HTTPResponse? {
        switch (request.method, request.path) {
        case ("POST", "/type"):
            return self.handleType(request)

        case ("POST", "/deleteText"):
            return self.handleDeleteText(request)

        case ("POST", "/pressKey"):
            return self.handlePressKey(request)

        case ("POST", "/setPickerValue"):
            return self.handleSetPickerValue(request)

        case ("POST", "/interruptionPolicy"):
            return self.handleSetInterruptionPolicy(request)

        case ("POST", "/interruptionPolicy/drain"):
            return self.handleDrainInterruptions()

        default:
            return nil
        }
    }

    private func handleDrainInterruptions() -> HTTPResponse {
        let drained: InterruptionRecords = InterruptionPolicyStore.shared.drain()
        return .json(
            HTTPStatusCode.success,
            [
                "labels": drained.tapped, "unmatched": drained.declined,
                "banners": drained.banners, "tappedAlerts": drained.tappedAlerts,
                "tappedSurfaces": drained.tappedSurfaces.map(\.rawValue),
                "unidentified": drained.unidentified,
                "tappedSynthesisIds": drained.tappedSynthesisIds,
                "bannerSynthesisIds": drained.bannerSynthesisIds,
                "gaveUp": drained.gaveUp.map { record in
                    ["identify": record.identify, "surface": record.surface.rawValue, "tap": record.tap]
                },
            ]
        )
    }

    /// Stores which button the interruption monitor presses (see `InterruptionPolicy`).
    ///
    /// Like
    /// `/health`, it never takes `actuationLock`: it touches no XCUITest state, and it has to stay
    /// answerable while the interaction an alert is interrupting is still in flight.
    private func handleSetInterruptionPolicy(_ request: HTTPRequest) -> HTTPResponse {
        self.withJSONBody(of: request) { json in
            // `governs` decides whether a declined alert gets reported at all (BE-0406 Unit 2b), so a
            // missing or mistyped value is rejected rather than defaulting to `false` — silently
            // reinstating, for this legacy transport alone, the unrecorded grant the field exists to
            // close. The generated `APIHandler` path already enforces this via `openapi.yaml`'s
            // `required: [rules, governs]`; this mirrors that here.
            guard let governs = json["governs"] as? Bool else {
                return .error(HTTPStatusCode.badRequest, "missing or invalid \"governs\"")
            }
            let rules: [InterruptionRule] = (json["rules"] as? [[String: Any]] ?? []).compactMap { entry in
                guard let identify = entry["identify"] as? [String], let tap = entry["tap"] as? String else {
                    return nil
                }
                return InterruptionRule(
                    identify: identify,
                    tap: tap,
                    exclude: entry["exclude"] as? [String] ?? []
                )
            }
            InterruptionPolicyStore.shared.setPolicy(InterruptionPolicy(rules: rules, governs: governs))
            return .json(HTTPStatusCode.success, ["status": "ok"])
        }
    }

    private func handleHealth() -> HTTPResponse {
        .json(HTTPStatusCode.success, ["status": "ready", "protocol": RunnerProtocol.version])
    }

    // The device screen size, for the `scroll` action's on-screen stop condition (BE-0326). The
    // element tree excludes the app window and can hold buffered off-screen ScrollView children, so
    // the Python side cannot infer the true viewport from the tree — it reads it here instead.
    private func handleScreen() -> HTTPResponse {
        let size: (width: Double, height: Double) = self.onMain { self.provider.screenSize() }
        return .json(HTTPStatusCode.success, ["width": size.width, "height": size.height])
    }

    private func handleElements() -> HTTPResponse {
        // A raised snapshot failure (UI in flux) maps to an empty screen, the same as the provider's
        // `try? app.snapshot()` handles a *thrown* one (BE-0105): the run fails loudly downstream when
        // nothing resolves, and the runner keeps serving rather than aborting on the raise.
        let elements: [ElementSnapshot] = self.caughtOnMain([]) { self.provider.queryElements() }
        return self.elementsResponse(store: self.store, elements: elements)
    }

    // The SpringBoard system-alert query (BE-0316): the same element+handle contract as `/elements`,
    // but sourced from the out-of-process permission prompt and keyed into `alertStore`. Empty when no
    // alert is up, so the Python driver polls it against the step's timeout — a condition wait.
    private func handleSystemAlertQuery() -> HTTPResponse {
        let elements: [ElementSnapshot] = self.caughtOnMain([]) { self.provider.querySystemAlertButtons() }
        return self.elementsResponse(store: self.alertStore, elements: elements)
    }

    // The notification-banner presence query (BE-0416): the same element+handle contract as
    // `/systemAlert/query`, sourced from a different SpringBoard element and keyed into its own
    // store. Empty when no banner is up.
    private func handleNotificationBannerQuery() -> HTTPResponse {
        let elements: [ElementSnapshot] = self.caughtOnMain([]) { self.provider.queryNotificationBanner() }
        return self.elementsResponse(store: self.bannerStore, elements: elements)
    }

    /// Serialize a fresh element snapshot into the `{status, elements:[…handle…]}` reply both the app
    /// tree (`/elements`) and the SpringBoard alert (`/systemAlert/query`) share (BE-0316).
    private func elementsResponse(store: SnapshotStore, elements: [ElementSnapshot]) -> HTTPResponse {
        let entries: [(handle: String, snapshot: ElementSnapshot)] = store.refreshSnapshot(elements: elements)
        let jsonElements: [[String: Any]] = entries.map { entry in
            var dict: [String: Any] = [
                "traits": entry.snapshot.traits,
                "frame": [
                    entry.snapshot.frame.x,
                    entry.snapshot.frame.y,
                    entry.snapshot.frame.width,
                    entry.snapshot.frame.height,
                ],
                "handle": entry.handle,
            ]
            dict["identifier"] = entry.snapshot.identifier
            dict["label"] = entry.snapshot.label
            dict["value"] = entry.snapshot.value
            return dict
        }
        return .json(HTTPStatusCode.success, ["status": "ok", "elements": jsonElements])
    }

    private func handleScreenshot() -> HTTPResponse {
        guard let png = self.caughtOnMain(Data?.none, self.provider.screenshot) else {
            return .error(HTTPStatusCode.internalServerError, "screenshot failed")
        }
        return .png(png)
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
