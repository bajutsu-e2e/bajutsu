import CoreLocation
import XCTest
import BajutsuRunner

/// The concrete `ElementProviding` (BE-0019): the only XCTest-touching piece of the runner.
///
/// Walks `XCUIApplication` into the normalized `Element` shape the Python driver expects
/// (identifier / label / value / traits / frame, matching what the backend-agnostic `Element`
/// produces) and actuates the exact `XCUIElement` a snapshot handle maps back to.
///
/// BE-0105 makes the query cheap: instead of materializing an `XCUIElement` per node and reading
/// each attribute over its own XCUITest round-trip (elements × attributes ≈ 600 trips for one
/// screen), `queryElements()` takes **one** `app.snapshot()` and reads every attribute from that
/// tree. The trade-off is that snapshot nodes are values, not tappable elements, so each element's
/// backing records its identity and root-relative position path. `tap` / `gesture` re-derive the
/// live `XCUIElement` from that position path — one cheap resolution — and fall back to a narrow
/// identity query only when the path no longer resolves, which also reaches system-owned sheets
/// whose snapshot hierarchy cannot be replayed through live direct-child queries.
/// Backs a SpringBoard alert button by its ordinal within `springboard.alerts.buttons` (BE-0316).
///
/// The out-of-process alert is not part of the app snapshot the `PositionPathBacking` walk records,
/// so its buttons address by ordinal instead: `querySystemAlertButtons` reads them in order, and
/// `tapSystemAlertButton` re-derives the same live element by that ordinal. A permission prompt
/// carries a fixed, small set of buttons, so the ordinal is stable between the query and the tap.
private final class SystemAlertButtonBacking {
    let ordinal: Int
    init(ordinal: Int) { self.ordinal = ordinal }
}

/// An alert title's backing. Inert: a title is read for matching, never acted on, so a tap by its
/// handle fails the `SystemAlertButtonBacking` cast in `tapSystemAlertButton` and reports not found.
private final class SystemAlertTitleBacking {}

/// The notification banner's backing (BE-0416). Inert: nothing ever acts on a banner by handle —
/// Unit 3's dismiss is a raw-coordinate swipe through the existing `/swipe` route, not a tap
/// resolved from this snapshot — but `ElementSnapshot.backingElement` still needs some identity.
private final class NotificationBannerBacking {}

final class XcuitestElementProvider: ElementProviding {
    // The app every other method addresses: the test target, seeded in `init`, with one more
    // `XCUIApplication` pushed for each `enterApp` not yet matched by a `leaveApp`. `targetApp`
    // swaps the base for a device-group member's app (BE-0447); `enterApp`/`leaveApp` are the only
    // mutators above it; every existing method below still just
    // reads `app` and is unaffected by which bundle id that resolves to right now.
    private var appStack: [XCUIApplication]
    private var app: XCUIApplication { appStack[appStack.count - 1] }
    // A second, on-demand handle for SpringBoard — which owns the out-of-process permission prompt
    // (BE-0316) — built lazily so every other query and tap stays scoped to the app under test.
    private lazy var springboard = XCUIApplication(bundleIdentifier: springboardBundleID)
    // A third handle for the process that draws `SFSafariViewController` (BE-0396), built lazily for
    // the same reason: a run that never opens a browser never touches it.
    private lazy var safariViewService = XCUIApplication(bundleIdentifier: Self.safariViewServiceID)

    private static let safariViewServiceID = "com.apple.SafariViewService"

    // The application window's frame, in points, read once and cached (BE-0407 Unit 7). The window
    // fills the screen for the whole resident lease — see `screenSize()`'s own rationale — so only a
    // rotation changes it, and the `/orientation` routes drop the cache (BE-0585). Re-reading it live
    // on every `tap` / `isHittable` bought nothing but a repeated round trip.
    // Guarded against caching `.zero`, though: `app.frame` reads `.zero` while the app is not yet
    // (or no longer) foreground, and this provider outlives a warm resume's own terminate + launch
    // — locking in a `.zero` seen at the wrong moment would poison `screenSize()` and make
    // `isReachable` below refuse every tap for the rest of the lease, where a live read self-corrects
    // on the very next call. Read live until a genuine frame is observed once, then fixed forever.
    // A foldable is the exception to the cache: it changes display and shape under a resident
    // runner, and its `app.frame` keeps portrait axes on the open display (BE-0582's unit 1), so the
    // window is read live there. The largest one, because an alert or a sheet can add windows.
    private var _appFrame: CGRect?
    private var appFrame: CGRect {
        if isFoldable {
            // Skip a window that left between the query and the read: reading it would fail the test.
            let frames = app.windows.allElementsBoundByIndex
                .compactMap { $0.exists ? $0.frame : nil }.filter { $0 != .zero }
            if let widest = frames.max(by: { $0.width * $0.height < $1.width * $1.height }) {
                return widest
            }
        }
        if let cached = _appFrame { return cached }
        let frame = app.frame
        if frame != .zero { _appFrame = frame }
        return frame
    }

    // Two displays mark a foldable. The hinge API would miss a runner built before Xcode 27.3,
    // which the `runner-hid` posture strategy serves.
    private lazy var isFoldable = XCUIScreen.screens.count > 1

    // How every point tap is delivered, chosen once at startup (BE-0409). `public` until
    // `selectTapSynthesis` names another, so a provider built without one behaves as it always has.
    private var synthesizer: TapSynthesizing!
    // `XCUICoordinate.tap()`, for the taps `routeSynthesizer`'s rule sends through XCUITest.
    private var publicTap: PublicTapSynthesizer!
    // Whether the app at the bottom of the stack is still the one the runner launched, the only app
    // the `inApp` channel lives in.
    private var baseIsLaunchedApp = true

    init(app: XCUIApplication) {
        self.appStack = [app]
        publicTap = PublicTapSynthesizer(app: { [unowned self] in self.app })
        synthesizer = publicTap
    }

    /// Switches every tap to *mode*'s route for the rest of the runner's life.
    ///
    /// Throws: `TapSynthesisUnavailable` when this runner cannot deliver taps that way.
    func selectTapSynthesis(_ mode: TapSynthesisMode, launchEnvironment: [String: String]) throws {
        synthesizer = try makeTapSynthesizer(
            mode: mode, app: { [unowned self] in self.app },
            screenSize: { [unowned self] in self.screenSize() }, launchEnvironment: launchEnvironment
        )
    }

    var tapSynthesis: TapSynthesisMode { synthesizer.mode }

    /// Waits for the launched app to answer the `inApp` channel; a no-op for every other mode.
    ///
    /// Throws: `TapSynthesisUnavailable` when it never does.
    func awaitTapSynthesis(within timeout: TimeInterval) throws {
        try (synthesizer as? InAppTapSynthesizer)?.awaitApp(within: timeout)
    }

    /// The route a tap starts on: the chosen one, except that the in-app channel lives only in the
    /// app the runner launched, so under `inApp` a tap inside an `enterApp` block or on a device
    /// group's other app goes through XCUITest.
    ///
    /// The whole routing rule for a fast mode (BE-0409), every branch decided before a touch is
    /// sent, never by trying one route and retrying on another:
    ///
    /// 1. XCUITest's own pre-event work runs first, as inside `tap()`: the wait for the app to go
    ///    idle, then the check for an interrupting system alert, which hands one to the
    ///    interruption monitors. When that check leaves an interruption unhandled, the tap goes
    ///    through XCUITest, which reports it exactly as `public` does.
    /// 2. A handle tap aims at XCUITest's own hit point behind `isReachable`'s refusal. An element
    ///    of a presented browser, or one whose hit point XCUITest cannot read, goes through XCUITest.
    /// 3. `inApp` sends a tap only to a view the app itself draws, while it is the active app; the
    ///    app answers any other target (a system alert in front, the keyboard, a view another
    ///    process draws) as out of reach without delivering, and that tap goes through XCUITest.
    /// 4. Neither fast route sends a tap on TipKit's dismiss scrim (`TapSynthesisMode.takesOwnRoute`).
    private var routeSynthesizer: TapSynthesizing {
        if synthesizer.mode == .inApp, appStack.count > 1 || !baseIsLaunchedApp { return publicTap }
        return synthesizer
    }

    /// Rule 1's pre-event work for a fast tap on *element*, read against *snapshot*. False when
    /// XCUITest left an interruption unhandled, and when a monitor answered one: answering an alert
    /// can move or replace what the tap aims at, and XCUITest's own `tap()` resolves it again, so
    /// that tap goes through XCUITest too.
    private func preparedForEvent(_ element: XCUIElement, snapshot: AnyObject) -> Bool {
        let monitorRuns = InterruptionMonitorActivity.runs
        var failure: NSString?
        guard BJPrivateXCTest.interruptionsClear(for: element, snapshot: snapshot, failure: &failure) else {
            Self.logRoute("the interruption check did not clear (\(failure ?? "no reason")); tapping through XCUITest")
            return false
        }
        guard InterruptionMonitorActivity.runs == monitorRuns else {
            Self.logRoute("an interruption monitor answered an alert; tapping through XCUITest")
            return false
        }
        return true
    }

    private static func logRoute(_ message: String) {
        FileHandle.standardError.write(Data("bajutsu runner: tap route: \(message)\n".utf8))
    }

    func queryResolvableElements() -> [ElementSnapshot] {
        // Only the attributes a selector reads, in one request, for the executor's polls (BE-0409).
        // An in-app browser's tree lives in another process this read does not visit, which the
        // `tapSynthesis` docs record; a failed read takes the full one rather than report no screen.
        guard synthesizer.mode != .public, let lean = BJPrivateXCTest.leanSnapshot(of: app) as? NSObject else {
            return queryElements()
        }
        let root = RawSnapshotNode(lean)
        return normalizeBackButton(flattenSnapshot(root: root), root: root)
    }

    func queryElements() -> [ElementSnapshot] {
        // One accessibility round-trip for the whole attribute-bearing tree; the tabs a coordinate backend collapses
        // into an opaque "Tab Bar" group surface here as individual buttons, the point of the richer
        // actuator. A snapshot failure yields an empty screen rather than a crash — the run fails
        // loudly downstream when nothing resolves.
        guard let root = try? app.snapshot() else { return [] }
        let rootNode = SnapshotNodeAdapter(root)
        func walkApp(prune: (SnapshotNode) -> Bool = { _ in false }) -> [ElementSnapshot] {
            normalizeBackButton(flattenSnapshot(root: rootNode, prune: prune), root: rootNode)
        }
        // `safariViewService.state` is a cross-process (XPC) query paid on every read, browser or
        // not. BE-0407 Unit 9 gated it on the app's own snapshot carrying the remote-view boundary
        // node, but measured on an iOS 26.5 Simulator that node never reaches the app's snapshot at
        // all — only the service's — so the gate kept every browser element out of the tree there.
        guard safariViewService.state == .runningForeground else {
            return walkApp()
        }
        // A presented `SFSafariViewController` is drawn by another process, and the app's own
        // snapshot reports it differently per iOS version: through iOS 18 it mirrors the whole
        // browser subtree, from iOS 26 it stops at the remote-view boundary and reports nothing
        // below it. Reading the browser from the service that owns it makes the two versions agree —
        // one tree, complete on both — and the mirror is pruned so the versions that do carry it
        // don't report every browser element twice, which would read as an ambiguous selector.
        let appElements = walkApp {
            ($0.nodeIdentifier ?? "").hasPrefix(BrowserChrome.browserViewIDPrefix)
        }
        guard let browserRoot = try? safariViewService.snapshot() else {
            // The prune only pays off when the service's own tree replaces the mirror. Without that
            // tree in hand, report the app's own walk whole: on the iOS versions that do mirror the
            // browser, returning the pruned walk would hand back a screen the browser was cut out
            // of, and a scenario would time out on elements the app was still carrying.
            return walkApp()
        }
        // The two versions also name the browser's own chrome differently in one place, which
        // `normalizeBrowserChrome` repairs so a scenario's selector travels between them (BE-0396).
        let browser = SnapshotNodeAdapter(browserRoot)
        let browserElements = normalizeBrowserChrome(
            flattenSnapshot(root: browser, in: .safariViewService), root: browser
        )
        // An alert the *app* raises over the browser — iOS's "Save Password" offer after a web
        // sign-in is the one that matters — is drawn by the app process and mirrored into the
        // service's tree as well, so concatenating the two walks reports each of its buttons twice.
        // The identifier-prefix prune above cannot reach it: the alert is not browser chrome and
        // carries no `browserViewIDPrefix`. A duplicate like that is one control seen twice rather
        // than an ambiguity — the same reading `uniquelyIdentifiedElement` already applies to
        // XCUITest's duplicate registration of an alert button — but the *tree* must say so too,
        // because a selector resolves over the tree: left in, the pair fails `resolve_unique` and
        // the guard's in-tree dismissal correctly declines to guess, so the alert is never cleared.
        // Matched on the whole reported identity, frame included: two genuinely distinct controls do
        // not share every attribute *and* occupy the same rectangle, so this drops mirrors and
        // nothing else.
        let appIdentities = Set(appElements.map(Self.identity))
        return appElements + browserElements.filter { !appIdentities.contains(Self.identity($0)) }
    }

    /// Everything the tree reports about one element, as a comparable key — the test for "the same
    /// control reported twice" in `queryElements`.
    private static func identity(_ element: ElementSnapshot) -> String {
        let frame = element.frame
        return [
            element.identifier ?? "", element.label ?? "", element.value ?? "",
            element.traits.joined(separator: ","),
            "\(frame.x),\(frame.y),\(frame.width),\(frame.height)",
        ].joined(separator: "\u{1F}")
    }

    func screenSize() -> (width: Double, height: Double) {
        // The application window's frame in points — the coordinate space the snapshot frames use — so
        // an on-screen element's frame center falls within it (BE-0326). The window fills the screen
        // and its frame is stable regardless of a scroll view's buffered off-screen children, unlike
        // the element tree's extent. (`XCUIScreen` has no frame/bounds; `appFrame` is the window.)
        (Double(appFrame.width), Double(appFrame.height))
    }

    // Whether a tap would reach `el` right now: its frame's center — the point the orchestrator's
    // own on-screen test aims at, matching the web guard's point-based question (`_point_hits`,
    // playwright.py) — must be inside `appFrame`, the stable window/screen bounds `screenSize()`
    // above already uses, *and* XCUITest's own `isHittable` must agree nothing covers it. (Only the
    // browser route below taps that geometric center; `el.tap()` uses XCUITest's own hit point, as
    // `tap`'s BE-0407 Unit 8 note records.)
    //
    // A center past the screen edge is refused rather than handed to `XCUIElement.tap()`, whose own
    // scroll-into-view then taps at the end of a scroll it does not let settle. Measured on an
    // iPhone 17 Pro iOS 26.5 Simulator: a List row whose center sat 2 pt below the 874-pt screen,
    // behind the floating tab bar, was scrolled ~400 pt by XCUITest and the tap was lost in 2 of 3
    // runs, while the manifest recorded one accepted tap. Refused here, the driver's bounded
    // scroll-and-retry (`_tap_with_recovery`, whose `scroll_until_tappable` stop condition already
    // requires a center inside the viewport) reaches the same row deterministically — the path an
    // on-screen, covered target already takes, so the two cases no longer depend on where the fold
    // happens to fall.
    //
    // One shared predicate, not one copy per caller, so `tap` and `isHittable(backingElement:)` —
    // which the recovery loop requires to agree — cannot drift apart on this question.
    private func isReachable(_ el: XCUIElement) -> Bool {
        let f = el.frame
        return appFrame.contains(CGPoint(x: f.midX, y: f.midY)) && el.isHittable
    }

    func tap(backingElement: AnyObject, taps: Int, duration: TimeInterval) -> TapResult {
        guard let backing = backingElement as? PositionPathBacking else { return .notFound }
        let route = routeSynthesizer
        if backing.root == .app, route.mode.takesOwnRoute(forHandleTapOn: backing.recorded.identifier) {
            switch fastTap(backing, route: route, taps: taps, duration: duration) {
            case .done(let result): return result
            case .throughXCUITest: break
            }
        }
        guard let el = liveElement(for: backing) else { return .stale }
        guard isReachable(el) else { return .notHittable }
        // A browser element is actuated at its own point rather than through the element (BE-0396).
        // `XCUIElement.tap()` reaches the page content across the process boundary but is silently
        // dropped by the browser's own chrome — a resolved, hittable Close button simply does not
        // dismiss — whereas the coordinate tap the element's frame yields lands on both. The frame
        // is read live here, not from the snapshot, so a browser still animating in is tapped where
        // it now is; the coordinate space is the app's own, which the guard above already tests
        // against `appFrame`.
        //
        // BE-0407 Unit 8 proposed generalizing this route to every element, on the premise that
        // `liveElement(for:)`'s own verification above made the coordinate substitution free of
        // staleness risk. Two review rounds found that premise incomplete: `el.isHittable` above
        // checks XCUITest's own hit point for the element (which honours a custom
        // `accessibilityActivationPoint` and can differ from the frame's geometric center under
        // partial occlusion), while a coordinate tap always lands on that geometric center — a
        // silent `.ok` for a tap that actually landed on whatever covers the center, on an element
        // whose real hit point was clear. Reverted to the Safari-only route pending a design that
        // reconciles the two points, rather than risking a silent mis-tap on every element.
        let target: Tappable = backing.root == .safariViewService
            ? coordinate(Double(el.frame.midX), Double(el.frame.midY))
            : el
        synthesize {
            if duration > 0 {
                target.press(forDuration: duration)
            } else if taps >= 2 {
                target.doubleTap()
            } else {
                target.tap()
            }
        }
        return .ok
    }

    func isHittable(backingElement: AnyObject) -> TapResult {
        guard let backing = backingElement as? PositionPathBacking else { return .notFound }
        guard let el = liveElement(for: backing) else { return .stale }
        // The same question the tap above asks in its own mode, so the recovery loop's check and
        // the tap it guards cannot disagree.
        if synthesizer.mode != .public, backing.root == .app, let snapshot = try? el.snapshot() {
            switch reachableHitPoint(el, snapshot: snapshot) {
            case .unreachable: return .notHittable
            case .gone: return .stale
            case .at, .unreadable: break
            }
        }
        return isReachable(el) ? .ok : .notHittable
    }

    /// XCUITest's hit point for `el` when `isReachable` would accept it (BE-0409), by the rule
    /// `HandleTapAim.decide` states.
    ///
    /// *snapshot* is the one `liveElement` already took. Occlusion is XCUITest's own `isHittable`:
    /// the hit point a snapshot computes alone does not hit-test, and measured on an iPhone 17 Pro
    /// Simulator it called a list row under the tab bar hittable where `isHittable` did not.
    private func reachableHitPoint(_ el: XCUIElement, snapshot: any XCUIElementSnapshot) -> HandleTapAim {
        // Kept outside `decide`: the private read's own reason names the symbol an Xcode update broke.
        var failure: NSString?
        let aim = HandleTapAim.decide(
            own: snapshot as AnyObject,
            resolved: { BJPrivateXCTest.resolvedSnapshot(of: el) as AnyObject? },
            centerInApp: { own in
                guard let frame = (own as? any XCUIElementSnapshot)?.frame else { return false }
                return self.appFrame.contains(CGPoint(x: frame.midX, y: frame.midY))
            },
            isHittable: { el.isHittable },
            exists: { el.exists },
            inOwnFrame: { own, point in
                (own as? any XCUIElementSnapshot)?.frame.contains(CGPoint(x: point.x, y: point.y)) ?? false
            },
            hitPoint: { resolved in
                var point = CGPoint.zero
                var hittable: ObjCBool = false
                guard BJPrivateXCTest.hitPoint(of: resolved, point: &point, hittable: &hittable, failure: &failure) else {
                    return nil
                }
                return (Double(point.x), Double(point.y))
            }
        )
        if case .unreadable(let reason) = aim {
            FileHandle.standardError.write(
                Data("bajutsu runner: no hit point for a hittable element (\(failure.map { $0 as String } ?? reason)); tapping through XCUITest\n".utf8))
        }
        return aim
    }

    private enum FastTap {
        case done(TapResult)
        case throughXCUITest
    }

    /// A handle tap through a fast route, by the rule `routeSynthesizer` states. The order is
    /// `public`'s: `isReachable`'s refusal first, then what `tap()` does before it synthesizes.
    private func fastTap(_ backing: PositionPathBacking, route: TapSynthesizing, taps: Int, duration: TimeInterval) -> FastTap {
        guard let (el, snapshot) = liveElementWithSnapshot(for: backing) else { return .done(.stale) }
        let x: Double, y: Double
        switch reachableHitPoint(el, snapshot: snapshot) {
        case .unreachable: return .done(.notHittable)
        case .gone: return .done(.stale)
        case .unreadable: return .throughXCUITest
        case .at(let px, let py): (x, y) = (px, py)
        }
        BJPrivateXCTest.waitForIdleBeforeEvent(of: app)
        // `isHittable` above resolved the element against the app's whole tree; that snapshot knows
        // the element's ancestors, which `el.snapshot()` does not, so an alert the element sits in
        // is not taken for one over it.
        guard let resolved = BJPrivateXCTest.resolvedSnapshot(of: el) as AnyObject?,
              preparedForEvent(el, snapshot: resolved)
        else { return .throughXCUITest }
        switch route.tap(x: x, y: y, taps: taps, duration: duration) {
        case .delivered: return .done(.ok)
        case .failed: return .done(.stale)
        case .outOfReach(let reason):
            Self.logRoute("\(reason); tapping through XCUITest")
            return .throughXCUITest
        }
    }

    func tapPoint(x: Double, y: Double) -> TapResult {
        tapPoint(x: x, y: y, taps: 1, duration: 0)
    }

    func tapPoint(x: Double, y: Double, taps: Int, duration: TimeInterval) -> TapResult {
        let route = routeSynthesizer
        guard route.mode != .public else { return Self.result(of: publicTap.tap(x: x, y: y, taps: taps, duration: duration)) }
        BJPrivateXCTest.waitForIdleBeforeEvent(of: app)
        // A coordinate tap is checked against the app as a whole, as `XCUICoordinate.tap()` does,
        // on the app's snapshot as XCUITest last resolved it, or a fresh lean one when it has none.
        guard let appSnapshot = (BJPrivateXCTest.resolvedSnapshot(of: app) as AnyObject?)
                ?? BJPrivateXCTest.leanSnapshot(of: app).map({ $0 as AnyObject }),
              preparedForEvent(app, snapshot: appSnapshot)
        else { return Self.result(of: publicTap.tap(x: x, y: y, taps: taps, duration: duration)) }
        let delivery = route.tap(x: x, y: y, taps: taps, duration: duration)
        if case .outOfReach(let reason) = delivery {
            Self.logRoute("\(reason); tapping through XCUITest")
            return Self.result(of: publicTap.tap(x: x, y: y, taps: taps, duration: duration))
        }
        return Self.result(of: delivery)
    }

    private static func result(of delivery: TapDelivery) -> TapResult {
        switch delivery {
        case .delivered: return .ok
        case .outOfReach, .failed: return .stale
        }
    }

    func gesture(backingElement: AnyObject, kind: String, scale: Double, radians: Double) -> TapResult {
        guard let backing = backingElement as? PositionPathBacking else { return .notFound }
        guard let el = liveElement(for: backing) else { return .stale }
        let actuate: () -> Void
        // Each attempt is marked on its own, so the opt-in retry below never puts two touches inside
        // one verdict; the reply reports the last attempt (BE-0462).
        switch kind {
        case "pinch":
            // velocity sign must match the scale direction (zoom in vs out) or XCUITest rejects it.
            actuate = { synthesize { el.pinch(withScale: CGFloat(scale), velocity: scale >= 1 ? 1 : -1) } }
        case "rotate":
            actuate = { synthesize { el.rotate(CGFloat(radians), withVelocity: 1) } }
        default:
            return .notFound
        }
        // XCUITest occasionally synthesizes a two-finger gesture the Simulator drops before the app's
        // recognizer fires, leaving no effect and a red `expect`. Re-issuing helps only when a landing
        // is *observable*, because pinch and rotate are accumulating: re-applying one that already
        // landed zooms/rotates again. The single app-agnostic signal a landing left is the actuated
        // element's own value — and only an app that mirrors its gesture result there (as the showcase
        // GestureView does) exposes it; a plain image / map / scroll view does not. So the retry is
        // opt-in: a scenario whose target self-mirrors sets BAJUTSU_GESTURE_RETRY=1 in its launchEnv,
        // and the retry re-issues until `el.value` moves (nil = unreadable, never a landing). Without
        // the opt-in the gesture is actuated exactly once — the deterministic default for an arbitrary
        // app, where re-applying an accumulating gesture a drop-dependent number of times would make
        // the magnitude non-deterministic (prime directive 2).
        if RunnerServer.forwardedLaunchEnvironment["BAJUTSU_GESTURE_RETRY"] == "1" {
            actuateUntilStateChanges(
                maxAttempts: Self.maxGestureAttempts,
                signature: { el.value as? String },
                actuate: actuate
            )
        } else {
            actuate()
        }
        return .ok
    }

    /// The most times `gesture` re-issues a dropped pinch/rotate before giving up (a genuinely
    /// no-op gesture then still returns, and the run's `expect` fails loudly rather than looping).
    private static let maxGestureAttempts = 4

    func swipe(fromX: Double, fromY: Double, toX: Double, toY: Double) -> TapResult {
        synthesize { coordinate(fromX, fromY).press(forDuration: 0.1, thenDragTo: coordinate(toX, toY)) }
        return .ok
    }

    /// How fast the scroll drag traverses, in points per second — the whole of what makes the
    /// gesture non-inertial (BE-0400).
    ///
    /// A drag traversed fast enough lifts with the momentum that speed implies, and iOS carries the
    /// scroll view on past the endpoints: measured on an iPhone 17 Pro (iOS 26.5), `.default`
    /// overshot a request by +133 points on a full-size step and by +225 on a small one, leaving a
    /// floor of ~269 points below which no step travelled however little it asked for.
    ///
    /// The speed that fails first is the one a *short* drag fails at, not a long one, which is why
    /// this is set well under where a full-size step still looks correct. At 400 an 875-point
    /// viewport's 0.6 step was exact while its 0.05 step flung 5x; at 300 the 0.05 step was exact
    /// while a 17-point drag flung 9x and a 26-point one flung on some repeats and not others. At
    /// 200 and at 100, every step from 17 points to 525 came back exactly 10.0 points short of its
    /// request, and the two speeds agreed to the point. Small steps are precisely what `scroll`'s `amount` and the overshoot recovery ask
    /// for, so the value is chosen where they hold, at a cost of ~0.9s on a full-size step.
    ///
    /// The drag is the whole gesture. An earlier `thenHoldForDuration`, meant to settle the view
    /// before lift, changed nothing at 0.0, 0.3, or 1.0 seconds, at this speed or at `.default`, so
    /// it is not part of the contract and is not spent.
    private static let scrollVelocity = XCUIGestureVelocity(rawValue: 200)

    /// How long the scroll drag presses before it starts travelling. Held at the value the gesture
    /// has always used: dropping it to zero measurably widened the shortfall below (BE-0400).
    private static let scrollPressDuration: TimeInterval = 0.1

    func scroll(fromX: Double, fromY: Double, toX: Double, toY: Double) -> TapResult {
        // Unlike `swipe` (a plain press-and-drag traversed at `.default`, which lifts with residual
        // velocity so iOS flings the scroll view onward), traverse slowly enough that the content
        // stops where the gesture ended. The content still falls ~10 points short of the request —
        // the pan recognizer's slop, which the driver conformance suite's realized-travel tolerance
        // names rather than the gesture compensating for one device's constant.
        synthesize {
            coordinate(fromX, fromY).press(
                forDuration: Self.scrollPressDuration,
                thenDragTo: coordinate(toX, toY),
                withVelocity: Self.scrollVelocity,
                // No hold: the only press overload that takes a velocity also requires a hold duration,
                // and every duration measured the same, so this spends none.
                thenHoldForDuration: 0
            )
        }
        return .ok
    }

    func typeText(_ text: String) -> TapResult {
        // BE-0407 Unit 15 proposed pasting via the system pasteboard instead of per-character
        // synthesis. An on-device run of `text_editing.yaml` (the scenario pairing `type` with
        // `copy`/`clipboard`) showed why not: `app.typeKey("v", modifierFlags: .command)` triggers
        // iOS's cross-app "Allow Paste" consent alert on *every* paste — "\"BajutsuRunnerUITests-
        // Runner\" would like to paste from \"Showcase SwiftUI\" — Do you want to allow this?" — which
        // blocks the main thread indefinitely with no button this runner's own interruption
        // monitor is registered to dismiss, timing out `POST /type` and crashing the runner. Reverted
        // to plain per-character synthesis; a paste route would need either a way to suppress or
        // auto-answer that consent alert, or confirmation it does not fire on some other iOS version,
        // before it can land.
        app.typeText(text)
        return .ok
    }

    func deleteText(count: Int) -> TapResult {
        // Type the delete key `count` times on the focused field; XCUITest maps `.delete` to a real
        // backspace, so this is agnostic to what the field held (BE-0265). The orchestrator focuses
        // the field first, so the deletes land in it.
        app.typeText(String(repeating: XCUIKeyboardKey.delete.rawValue, count: count))
        return .ok
    }

    func pressKey(_ key: String, count: Int) -> TapResult {
        // Typed on the app, like `deleteText`: the orchestrator taps a `press` step's `into` first,
        // so the key lands on whatever that left focused (BE-0527).
        guard let mapped = Self.pressKeys[key] else { return .notFound }
        app.typeText(String(repeating: mapped.rawValue, count: count))
        return .ok
    }

    // The `XCUIKeyboardKey` for each `press` name. `Enter` is `.return`, not `.enter` (the keypad's
    // Enter), and `Backspace` is `.delete`, the backspace `deleteText` types; `Delete` is the forward
    // delete.
    private static let pressKeys: [String: XCUIKeyboardKey] = [
        "Enter": .return,
        "Escape": .escape,
        "Tab": .tab,
        "Space": .space,
        "Backspace": .delete,
        "Delete": .forwardDelete,
        "ArrowUp": .upArrow,
        "ArrowDown": .downArrow,
        "ArrowLeft": .leftArrow,
        "ArrowRight": .rightArrow,
        "Home": .home,
        "End": .end,
        "PageUp": .pageUp,
        "PageDown": .pageDown,
    ]

    func setPickerValue(backingElement: AnyObject, value: String) -> TapResult {
        guard let backing = backingElement as? PositionPathBacking else { return .notFound }
        guard let el = liveElement(for: backing) else { return .stale }
        // `liveElement(for:)` deliberately excludes `value` from its identity check, precisely because
        // a wheel legitimately changes value between the snapshot and the actuation — which is what
        // makes it safe to reuse here.
        // One window around the whole adjustment: XCUITest drives the wheel inside this one call,
        // so the drags it makes are not the runner's to mark one by one (BE-0462).
        synthesize { el.adjust(toPickerWheelValue: value) }
        // The call reports nothing: it returns Void, never throws, and a value it could not reach is
        // recorded as a soft XCTIssue that `RunnerUITest.continueAfterFailure` swallows (BE-0356). So
        // read the wheel back, bounded, and decide here — otherwise a wheel with no such row would
        // answer `ok` and the run would assert against whatever value it happened to stop on.
        let landed = settlesTo(
            value, maxSamples: Self.maxPickerValueSamples, sample: { el.value as? String }
        )
        return landed ? .ok : .valueNotFound
    }

    /// The most times `setPickerValue` re-reads the wheel before calling the value absent. A wheel
    /// decelerating through rows needs more than one look, and `settlesTo` spends two of these
    /// confirming the value holds, so the cap leaves room for a few passing rows before the run that
    /// counts. Each read is a real query, so this bounds observations rather than standing in for a
    /// sleep (BE-0356).
    private static let maxPickerValueSamples = 5

    func appState() -> AppRunState {
        // One property read, no query: `XCUIApplication.state` is the process's own state, which is
        // why it distinguishes what an element tree cannot. A `background` step leaves the app in one
        // of the two background cases, never `notRunning` (BE-0424).
        switch app.state {
        case .notRunning: return .notRunning
        case .runningBackgroundSuspended: return .runningBackgroundSuspended
        case .runningBackground: return .runningBackground
        case .runningForeground: return .runningForeground
        default: return .unknown
        }
    }

    func querySystemAlertButtons() -> [ElementSnapshot] {
        // Read the buttons of whatever SpringBoard alert is up, in order; empty when no alert is
        // present, which the Python driver polls against the step's timeout. `alerts.buttons.count`
        // alone is already a full SpringBoard query, paid on every poll regardless of whether one is
        // up — the overwhelmingly common case. `firstMatch.exists` answers the same "is one up at
        // all" question and short-circuits on the first match rather than counting every button
        // (BE-0407 Unit 13), so it never runs the enumeration below for nothing. A permission prompt
        // has a couple of buttons, so reading each one's label/frame directly (rather than one
        // whole-tree snapshot) is cheap, and the ordinal is the tappable backing.
        guard springboard.alerts.firstMatch.exists else { return [] }
        let buttons = springboard.alerts.buttons
        let count = buttons.count
        let snapshots = (0..<count).map { i in
            let button = buttons.element(boundBy: i)
            return ElementSnapshot(
                identifier: nil,
                label: nonEmpty(button.label),
                value: nil,
                traits: ["button"],  // base.Trait.BUTTON
                frame: frameTuple(button.frame),
                backingElement: SystemAlertButtonBacking(ordinal: i)
            )
        }
        // One untappable entry per alert carrying its title, so the driver can tell apart prompts
        // whose buttons match (Local Network and notifications). The driver keeps it out of every
        // button list by this identifier.
        let alerts = springboard.alerts
        let titles = (0..<alerts.count).compactMap { i -> ElementSnapshot? in
            let alert = alerts.element(boundBy: i)
            guard let title = nonEmpty(alert.label) else { return nil }
            return ElementSnapshot(
                identifier: systemAlertTitleIdentifier,
                label: title,
                value: nil,
                traits: [],
                frame: frameTuple(alert.frame),
                backingElement: SystemAlertTitleBacking()
            )
        }
        return snapshots + titles
    }

    func tapSystemAlertButton(backingElement: AnyObject) -> TapResult {
        guard let backing = backingElement as? SystemAlertButtonBacking else { return .notFound }
        let button = springboard.alerts.buttons.element(boundBy: backing.ordinal)
        guard button.exists else { return .stale }  // the alert dismissed itself between query and tap
        synthesize { button.tap() }
        return .ok
    }

    func queryNotificationBanner() -> [ElementSnapshot] {
        // The identifier the interruption monitor already recognizes (`InterruptionPolicy.swift`),
        // matched against SpringBoard's whole tree rather than `alerts` — a banner is not an alert
        // element, so `querySystemAlertButtons`'s query never matches one. `firstMatch` alone is a
        // full SpringBoard query, so this pays exactly one round trip whether or not a banner is up.
        let banner = springboard.descendants(matching: .any)
            .matching(identifier: notificationBannerIdentifier)
            .firstMatch
        guard banner.exists else { return [] }
        return [
            ElementSnapshot(
                identifier: notificationBannerIdentifier,
                label: nonEmpty(banner.label),
                value: nil,
                traits: [],
                frame: frameTuple(banner.frame),
                backingElement: NotificationBannerBacking()
            )
        ]
    }

    func screenshot() -> Data? {
        // A device-group member that is not in front still gets the screen as it is (BE-0447): the
        // evidence for its `AppNotInFront` failure is whatever app was in front instead.
        // A landscape app is captured from the screen too: `app.screenshot()` crops it against the
        // portrait bitmap, keeping a corner of the UI on a black canvas (BE-0585). The window's
        // shape decides, since a half turn can leave the app in landscape. A foldable's open display
        // held in portrait is wide too, and the screen capture saves it upright as well.
        _appFrame = nil  // an app that rotates itself moves the window with no `/orientation` call
        guard app.state == .runningForeground, appFrame.width <= appFrame.height else {
            return Self.uprightPNG(XCUIScreen.main.screenshot())
        }
        return Self.uprightPNG(app.screenshot())
    }

    // `pngRepresentation` drops the image's orientation, so a foldable's inner display, whose bitmap
    // is rotated, would be saved on its side (BE-0582). An upright capture is passed through as is.
    private static func uprightPNG(_ screenshot: XCUIScreenshot) -> Data {
        let image = screenshot.image
        guard image.imageOrientation != .up else { return screenshot.pngRepresentation }
        let format = UIGraphicsImageRendererFormat()
        format.scale = image.scale
        format.opaque = true
        return UIGraphicsImageRenderer(size: image.size, format: format).pngData { _ in
            image.draw(at: .zero)
        }
    }

    func renderGrid(cellPoints: Int) -> RenderGridCapture? {
        let capturedAt = RunnerClock.nowMs()
        // The whole screen, whichever app is in front: the wait judges what a user sees.
        let image = XCUIScreen.main.screenshot().image
        // Redrawing bakes the image's orientation in and fixes the pixel layout, which the capture's
        // own `cgImage` guarantees neither of.
        let width = Int((image.size.width * image.scale).rounded())
        let height = Int((image.size.height * image.scale).rounded())
        let bytesPerRow = width * 4
        var pixels = [UInt8](repeating: 0, count: bytesPerRow * height)
        let drawn = pixels.withUnsafeMutableBytes { buffer -> Bool in
            guard
                let context = CGContext(
                    data: buffer.baseAddress, width: width, height: height,
                    bitsPerComponent: 8, bytesPerRow: bytesPerRow,
                    space: CGColorSpaceCreateDeviceRGB(),
                    bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue)
            else { return false }
            // UIKit draws top-down; a bitmap context counts from the bottom.
            context.translateBy(x: 0, y: CGFloat(height))
            context.scaleBy(x: 1, y: -1)
            UIGraphicsPushContext(context)
            image.draw(in: CGRect(x: 0, y: 0, width: width, height: height))
            UIGraphicsPopContext()
            return true
        }
        guard drawn else { return nil }
        let cell = max(1, Int((CGFloat(cellPoints) * image.scale).rounded()))
        guard
            let grid = LumaGrid.compute(
                pixels: pixels, width: width, height: height, bytesPerRow: bytesPerRow, cell: cell)
        else { return nil }
        return RenderGridCapture(
            columns: grid.columns, rows: grid.rows, luma: grid.luma, capturedAt: capturedAt)
    }

    func enterApp(bundleId: String) -> AppActivationResult {
        let target = XCUIApplication(bundleIdentifier: bundleId)
        target.activate()
        guard waitForForeground(target) else {
            // `target` never reached the foreground, so what the device settled into is unknown —
            // re-activate the app already on the stack top (never popped, since `target` was never
            // pushed) so every step after this failure still has a known foreground to act
            // against, the same guarantee `leaveApp` gives on its own failure path.
            app.activate()
            return .notForeground
        }
        appStack.append(target)
        return .ok
    }

    func leaveApp() -> AppActivationResult {
        guard appStack.count > 1 else { return .ok }  // no matching enterApp; see the protocol doc
        appStack.removeLast()
        app.activate()
        return waitForForeground(app) ? .ok : .notForeground
    }

    func targetApp(bundleId: String) {
        // The base only: an open `enterApp` block keeps addressing its own app above it, and
        // nothing is activated, so the app in front is still whatever the scenario put there.
        appStack[0] = XCUIApplication(bundleIdentifier: bundleId)
        // A device group's turn back to the launched app takes its channel again; an unknown
        // launched bundle (the scheme's default app) keeps every other app on XCUITest.
        baseIsLaunchedApp = bundleId == RunnerServer.forwardedBundleId
    }

    func openUrl(_ url: String) -> AppOpenResult {
        guard let parsed = URL(string: url) else { return .notOpened("not a URL: \(url)") }
        guard #available(iOS 16.4, *) else { return .unsupported }
        // Mid-scenario `app` is usually in front already, so the foreground wait below cannot show
        // the system accepted the URL. A failure `open(_:)` records is a soft XCTIssue
        // `continueAfterFailure` swallows, so collect it around the call and report it as the reason;
        // a raised exception reaches `APIHandler.openUrl`'s catch instead (BE-0487).
        let target = app
        let issues = RecordedIssues.shared.collect { target.open(parsed) }
        if let first = issues.first { return .notOpened(first) }
        return waitForForeground(target) ? .ok : .notForeground
    }

    func setLocation(lat: Double, lon: Double) -> LocationResult {
        assignLocation(CLLocation(latitude: lat, longitude: lon))
    }

    func clearLocation() -> LocationResult {
        assignLocation(nil)
    }

    func setOrientation(_ orientation: DeviceOrientationName) -> OrientationResult {
        let target: UIDeviceOrientation
        switch orientation {
        case .portrait: target = .portrait
        case .portraitUpsideDown: target = .portraitUpsideDown
        case .landscapeLeft: target = .landscapeLeft
        case .landscapeRight: target = .landscapeRight
        }
        let issues = RecordedIssues.shared.collect { XCUIDevice.shared.orientation = target }
        if let first = issues.first { return .failed(first) }
        return readOrientation()
    }

    func readOrientation() -> OrientationResult {
        // Dropped on every read, not only after the assignment: a read taken mid-rotation would
        // otherwise pin the old size for the rest of the lease (BE-0585).
        _appFrame = nil
        let name: String
        switch XCUIDevice.shared.orientation {
        case .portrait: name = DeviceOrientationName.portrait.rawValue
        case .portraitUpsideDown: name = DeviceOrientationName.portraitUpsideDown.rawValue
        case .landscapeLeft: name = DeviceOrientationName.landscapeLeft.rawValue
        case .landscapeRight: name = DeviceOrientationName.landscapeRight.rawValue
        default: name = "unknown"
        }
        // A warm runner's pre-launch reset rotates while the app is not running, and reading a
        // stopped app's frame records a test failure ("Failed to get matching snapshot") that ends
        // the request. The size is then unknown and answered as zero; only the orientation is read.
        let running = app.state == .runningForeground || app.state == .runningBackground
        let frame = running ? appFrame : .zero
        _appFrame = nil
        return .ok(
            orientation: name, width: Double(frame.width), height: Double(frame.height),
            foldable: isFoldable, interface: interfaceOrientationName(),
            turnsUpsideDown: UIDevice.current.userInterfaceIdiom == .pad
        )
    }

    // The app's own UI orientation, which the app process reports to XCUITest once it turns. No
    // public API says this, so read `XCUIApplication`'s private property and report nothing when an
    // Xcode drops it: the host then judges the rotation without it.
    private func interfaceOrientationName() -> String? {
        let key = "interfaceOrientation"
        guard app.responds(to: NSSelectorFromString(key)),
            let raw = app.value(forKey: key) as? Int,
            let orientation = UIInterfaceOrientation(rawValue: raw)
        else { return nil }
        switch orientation {
        case .portrait: return DeviceOrientationName.portrait.rawValue
        case .portraitUpsideDown: return DeviceOrientationName.portraitUpsideDown.rawValue
        case .landscapeLeft: return DeviceOrientationName.landscapeLeft.rawValue
        case .landscapeRight: return DeviceOrientationName.landscapeRight.rawValue
        default: return nil
        }
    }

    func setPosture(angle: Double) -> PostureResult {
        #if canImport(XCUIAutomation, _version: 25511)
        guard let hinge = XCUIDevice.shared.hinge else {
            return .unsupported("the device has no hinge")
        }
        // `hinge` is not nil on the iOS 27.2 runtime, whose setter and getter both record a failure,
        // so the runtime version decides availability and the failure only backs it up.
        guard #available(iOS 27.3, *) else {
            return .unsupported("the iOS runtime predates the hinge setter (it needs 27.3)")
        }
        // A runtime without the setter records an XCTest failure instead of raising, and the
        // resident runner keeps going after it; collect it so the reply does not read as success.
        let issues = RecordedIssues.shared.collect { hinge.angle = CGFloat(angle * .pi / 180) }
        if let first = issues.first {
            return first.contains("unsupported") ? .unsupported(first) : .failed(first)
        }
        return .ok(angle: Double(hinge.angle) * 180 / .pi)
        #else
        return .unsupported("the runner was built without XCUIHinge")
        #endif
    }

    func readPosture() -> PostureResult {
        #if canImport(XCUIAutomation, _version: 25511)
        guard let hinge = XCUIDevice.shared.hinge else {
            return .unsupported("the device has no hinge")
        }
        guard #available(iOS 27.3, *) else {
            return .unsupported("the iOS runtime predates the hinge getter (it needs 27.3)")
        }
        var degrees = 0.0
        let issues = RecordedIssues.shared.collect { degrees = Double(hinge.angle) * 180 / .pi }
        if let first = issues.first {
            return first.contains("unsupported") ? .unsupported(first) : .failed(first)
        }
        return .ok(angle: degrees)
        #else
        return .unsupported("the runner was built without XCUIHinge")
        #endif
    }

    func setPostureHID(angle: Double) -> PostureResult {
        do {
            // The sweep starts where the hinge reads now, so a jump across the travel is walked. A
            // read that fails assumes the far end, so the move is still swept rather than jumped.
            let from = (try? HingeHID.readAngle()) ?? (angle < 90 ? 180 : 0)
            try HingeHID.send(angles: HingeSweep.angles(from: from, to: angle))
            return .ok(angle: try HingeHID.readAngle())
        } catch let failure as HingeHID.Failure {
            return .unsupported(failure.description)
        } catch {
            return .failed("\(error)")
        }
    }

    func readPostureHID() -> PostureResult {
        do {
            return .ok(angle: try HingeHID.readAngle())
        } catch let failure as HingeHID.Failure {
            return .unsupported(failure.description)
        } catch {
            return .failed("\(error)")
        }
    }

    /// `XCUIDevice.location` arrived with the iOS 16.4 SDK (Xcode 16.3). The runner builds in Swift
    /// 5.9 language mode, so `#if swift(>=6.1)` would compile the call out on every toolchain; the
    /// compiler check tracks the toolchain itself (BE-0475).
    private func assignLocation(_ location: CLLocation?) -> LocationResult {
        #if compiler(>=6.1)
        guard #available(iOS 16.4, *) else { return .unsupported }
        XCUIDevice.shared.location = location.map { XCUILocation(location: $0) }
        return .ok
        #else
        return .unsupported
        #endif
    }

    /// Wait for `target` to reach `.runningForeground`, within the bounded window the spike
    /// measured as generous. XCTest's own wait rather than a `Thread.sleep` poll: this runs on the
    /// main thread, and a sleeping main thread can keep the state change from ever reaching
    /// `target.state`, so an app already in front is reported as not.
    private func waitForForeground(_ target: XCUIApplication) -> Bool {
        target.wait(for: .runningForeground, timeout: Self.appForegroundTimeout)
    }

    private static let appForegroundTimeout: TimeInterval = 10

    // MARK: - Helpers

    /// Recover the live `XCUIElement` for a snapshot backing, or nil if the screen no longer matches.
    ///
    /// The recorded position path is the primary path: it is a single element resolution, not a
    /// re-walk of the whole tree, so it keeps the per-interaction cost off the ~600-round-trip scale
    /// the class's one-`snapshot()` design (BE-0105) exists to avoid. When it resolves and the
    /// attributes still match, that element wins.
    ///
    /// A narrow flat query is the recovery step, reached only when the position path fails — the
    /// element moved, or its snapshot child indices cannot be replayed through a live hierarchy with
    /// different system-owned wrapper nodes, as happens for the iOS Save Password sheet and for a
    /// presented `UIAlertController`. The query must yield one identity match, or several that also
    /// agree on value and frame — XCUITest registers an alert's button twice at one place, and that
    /// pair is one control rather than an ambiguity. Matches that disagree on either, and anonymous
    /// elements, have no identity to recover by, so a position-path miss on them is a genuine stale.
    /// Frame is deliberately excluded from the recorded-against-live identity check (BE-0287), and
    /// value with it, for its own reason — a slider or text field legitimately changes value between
    /// the snapshot and the tap; both decide only between candidates read from one live query.
    private func liveElement(for backing: PositionPathBacking) -> XCUIElement? {
        let root = application(for: backing.root)
        let el = element(at: backing.path, from: root)
        // One `el.snapshot()` (BE-0407 Unit 7) stands in for the `exists` check and every attribute
        // this compares against `backing.recorded`: a snapshot throws exactly where `exists` would
        // read false, and its properties are already in hand rather than each its own round trip —
        // the ~7 XCUITest round trips this resolution used to cost on every normal-path actuation.
        if let snapshot = pathSnapshot(el), attributesMatch(
            recorded: backing.recorded,
            current: recordedAttributes(of: snapshot, includingValue: false)
        ) {
            return el
        }
        return uniquelyIdentifiedElement(matching: backing.recorded, in: root)
    }

    /// *el*'s snapshot, or nil when its position path reaches no element.
    ///
    /// `exists` answers from one resolution of the query, where `snapshot()` first retries a query
    /// that matches nothing for about two seconds. The path comes from a tree read moments ago, so a
    /// miss is a path XCUITest's query walks differently, which waiting does not change, and the
    /// identity fallback after it finds the element: a presented sheet's Close button is one.
    ///
    /// Public API in every tap synthesis mode, so `public` calls no private symbol. The snapshot's hit
    /// point is then in the app's own points, which the fast routes take: a snapshot read through
    /// XCUITest's private query call reports it in the portrait screen's points instead, and a fast
    /// tap on a rotated app would land elsewhere (BE-0409).
    private func pathSnapshot(_ el: XCUIElement) -> (any XCUIElementSnapshot)? {
        guard el.exists else { return nil }
        return try? el.snapshot()
    }

    /// `liveElement(for:)`, keeping the snapshot it verified against so a fast tap reads the frame
    /// and hit point without a second round trip (BE-0409).
    private func liveElementWithSnapshot(
        for backing: PositionPathBacking
    ) -> (element: XCUIElement, snapshot: any XCUIElementSnapshot)? {
        let root = application(for: backing.root)
        let el = element(at: backing.path, from: root)
        if let snapshot = pathSnapshot(el), attributesMatch(
            recorded: backing.recorded,
            current: recordedAttributes(of: snapshot, includingValue: false)
        ) {
            return (el, snapshot)
        }
        guard let found = uniquelyIdentifiedElement(matching: backing.recorded, in: root),
              let snapshot = try? found.snapshot()
        else { return nil }
        return (found, snapshot)
    }

    /// The application handle an element's position path is relative to (BE-0396). Both recovery
    /// steps below must query the same one the snapshot was read from: the app's own tree does not
    /// carry the browser's elements from iOS 26, so resolving a browser element against it would
    /// report a perfectly live control as stale.
    private func application(for root: ElementRoot) -> XCUIApplication {
        switch root {
        case .app: return app
        case .safariViewService: return safariViewService
        }
    }

    /// Resolve one semantic identity without depending on snapshot hierarchy shape.
    private func uniquelyIdentifiedElement(
        matching recorded: RecordedAttributes, in root: XCUIApplication
    ) -> XCUIElement? {
        guard recorded.identifier != nil || recorded.label != nil else { return nil }
        var query = root.descendants(matching: .any)
        if let identifier = recorded.identifier {
            query = query.matching(identifier: identifier)
        }
        if let label = recorded.label {
            query = query.matching(NSPredicate(format: "label == %@", label))
        }
        let candidates = query.allElementsBoundByIndex.filter { $0.exists }
        let attributes = candidates.map { recordedAttributes(of: $0, includingValue: true) }
        guard let index = resolvableMatchingIndex(recorded: recorded, candidates: attributes) else {
            return nil
        }
        return candidates[index]
    }

    /// Read the identity fields for the flat-query recovery path (`uniquelyIdentifiedElement`) — the
    /// rare case, reached only once the position path has already missed.
    ///
    /// Always called with `includingValue: true` there: `resolvableMatchingIndex`'s group check needs
    /// `value` alongside identifier/label/traits/frame, the same fields the host's
    /// `_collapse_identical_duplicates` keys on. `includingValue` carries no default on purpose, so a
    /// caller states its choice and the compiler asks a new one rather than silently reporting `value`
    /// as `nil` throughout — which `resolvableMatchingIndex` would read as every candidate agreeing,
    /// collapsing the ambiguity the field exists to preserve. Unlike `identifier` and `label`, `value`
    /// is read straight off the optional rather than through `nonEmpty`: the host's key keeps an
    /// absent value and an empty one apart (the reply omits the key entirely for `nil`, so Python sees
    /// `None` against `""`), and `flattenSnapshot` records it unnormalized as well. Normalizing here
    /// alone would collapse a pair those two keep apart.
    ///
    /// Each property here is its own XCUITest round trip on a live `XCUIElement` — acceptable on this
    /// path since it runs only on a position-path miss, unlike the overload below that the common,
    /// normal-path resolution uses instead.
    private func recordedAttributes(
        of el: XCUIElement, includingValue: Bool
    ) -> RecordedAttributes {
        RecordedAttributes(
            identifier: nonEmpty(el.identifier),
            label: nonEmpty(el.label),
            value: includingValue ? el.value as? String : nil,
            traits: traitTokens(
                elementType: el.elementType, isEnabled: el.isEnabled, isSelected: el.isSelected
            ),
            frame: frameTuple(el.frame)
        )
    }

    /// The same identity fields, off an already-fetched `el.snapshot()` (BE-0407 Unit 7) rather than a
    /// live `XCUIElement` — every field below is already in hand, at the cost of the one round trip
    /// the snapshot itself paid, rather than one round trip per property. `liveElement(for:)` calls
    /// this with `includingValue: false` on every actuation that resolves normally: the
    /// recorded-against-live identity check deliberately excludes `value` (a slider or text field
    /// legitimately changes value between the snapshot and the tap), so there is nothing for a caller
    /// on this path to ask for — unlike the flat-query recovery overload above, this one is never
    /// called with `true`.
    private func recordedAttributes(
        of snapshot: any XCUIElementSnapshot, includingValue: Bool
    ) -> RecordedAttributes {
        RecordedAttributes(
            identifier: nonEmpty(snapshot.identifier),
            label: nonEmpty(snapshot.label),
            value: includingValue ? snapshot.value as? String : nil,
            traits: traitTokens(
                elementType: snapshot.elementType,
                isEnabled: snapshot.isEnabled,
                isSelected: snapshot.isSelected
            ),
            frame: frameTuple(snapshot.frame)
        )
    }

    /// Resolve a root-relative index path back to an `XCUIElement` by descending direct children —
    /// the inverse of the position path `flattenSnapshot` records over `app.snapshot()`.
    private func element(at path: PositionPath, from root: XCUIApplication) -> XCUIElement {
        path.reduce(root as XCUIElement) { parent, index in
            parent.children(matching: .any).element(boundBy: index)
        }
    }

    /// An absolute screen point as an `XCUICoordinate` (offset from the app's origin).
    private func coordinate(_ x: Double, _ y: Double) -> XCUICoordinate {
        app.coordinate(withNormalizedOffset: CGVector(dx: 0, dy: 0))
            .withOffset(CGVector(dx: x, dy: y))
    }
}

// MARK: - Actuation surface

/// The tap operations `XCUIElement` and `XCUICoordinate` already share, so `tap` picks its target
/// once — the element itself, or the point its frame yields for a browser element (BE-0396) — and
/// keeps one copy of the taps / duration branch rather than one per target kind.
private protocol Tappable {
    func tap()
    func doubleTap()
    func press(forDuration duration: TimeInterval)
}

extension XCUIElement: Tappable {}
extension XCUICoordinate: Tappable {}

// MARK: - Snapshot bridging

/// Bridge XCTest's snapshot into the pure `SnapshotNode` the flatten walk consumes, so the whole tree
/// comes from a single `app.snapshot()` (BE-0105) with attributes normalized the same way the
/// per-element walk did. `XCUIElementSnapshot` is a protocol, not a concrete type, so it is wrapped
/// rather than conformed by extension.
private struct SnapshotNodeAdapter: SnapshotNode {
    private let snapshot: any XCUIElementSnapshot

    init(_ snapshot: any XCUIElementSnapshot) {
        self.snapshot = snapshot
    }

    var nodeIdentifier: String? { nonEmpty(snapshot.identifier) }
    var nodeLabel: String? { nonEmpty(snapshot.label) }
    var nodeValue: String? { snapshot.value as? String }
    var nodeTraits: [String] {
        traitTokens(
            elementType: snapshot.elementType, isEnabled: snapshot.isEnabled, isSelected: snapshot.isSelected
        )
    }
    var nodeFrame: (x: Double, y: Double, width: Double, height: Double) { frameTuple(snapshot.frame) }
    var nodeChildren: [SnapshotNode] { snapshot.children.map(SnapshotNodeAdapter.init) }
    // The public snapshot protocol has no raw trait mask. The concrete XCTest class does, already
    // fetched with the tree, so reading it costs no round trip.
    var nodeIsBackButton: Bool {
        guard let object = snapshot as AnyObject as? NSObject,
              object.responds(to: NSSelectorFromString("traits")),
              let mask = object.value(forKey: "traits") as? NSNumber
        else { return false }
        return BackButton.isMarked(rawTraits: mask.uint64Value)
    }
}

// MARK: - Attribute normalization (shared by the snapshot walk and the tap-time re-check)

private func nonEmpty(_ s: String) -> String? {
    s.isEmpty ? nil : s
}

private func frameTuple(_ f: CGRect) -> (x: Double, y: Double, width: Double, height: Double) {
    (Double(f.origin.x), Double(f.origin.y), Double(f.size.width), Double(f.size.height))
}

private func traitTokens(
    elementType: XCUIElement.ElementType, isEnabled: Bool, isSelected: Bool
) -> [String] {
    var out = [typeName(elementType)]
    if !isEnabled { out.append("notEnabled") }  // base.Trait.NOT_ENABLED
    if isSelected { out.append("selected") }  // base.Trait.SELECTED
    return out
}

/// Map `XCUIElement.ElementType` to the same lower-camel token the backend-agnostic trait vocabulary uses
/// (`AXButton` -> `button`), so a `traits:` selector resolves identically across backends.
private func typeName(_ t: XCUIElement.ElementType) -> String {
    switch t {
    case .button: return "button"
    case .staticText: return "staticText"
    case .cell: return "cell"
    case .tabBar: return "tabBar"
    case .navigationBar: return "navigationBar"
    case .toolbar: return "toolbar"
    case .image: return "image"
    case .textField: return "textField"
    case .secureTextField: return "secureTextField"
    case .searchField: return "searchField"
    case .textView: return "textView"
    case .switch: return "switch"
    case .link: return "link"
    case .slider: return "slider"
    case .table: return "table"
    case .collectionView: return "collectionView"
    case .scrollView: return "scrollView"
    case .alert: return "alert"
    case .sheet: return "sheet"
    case .pageIndicator: return "pageIndicator"
    case .segmentedControl: return "segmentedControl"
    case .picker: return "picker"
    case .pickerWheel: return "pickerWheel"
    case .keyboard: return "keyboard"
    case .other: return "other"
    default: return "other"
    }
}

/// Marks *touch* as one synthesis in the process-wide ledger the interruption monitor also marks
/// into, so the host can verify the Simulator delivered it (BE-0462).
private func synthesize(_ touch: () -> Void) {
    SynthesisLedger.shared.mark(touch)
}

/// The selector-facing attributes of a raw `XCElementSnapshot`, read by key, for the reduced
/// snapshot `queryResolvableElements` requests (BE-0409), which comes back without the
/// `XCUIElementSnapshot` wrapper `SnapshotNodeAdapter` reads; normalized the same way.
private struct RawSnapshotNode: SnapshotNode {
    let node: NSObject
    init(_ node: NSObject) { self.node = node }

    private func string(_ key: String) -> String? {
        (node.value(forKey: key) as? String).flatMap { $0.isEmpty ? nil : $0 }
    }
    var nodeIdentifier: String? { string("identifier") }
    var nodeLabel: String? { string("label") }
    var nodeValue: String? { node.value(forKey: "value") as? String }
    var nodeTraits: [String] {
        let type = XCUIElement.ElementType(rawValue: (node.value(forKey: "elementType") as? UInt) ?? 0) ?? .any
        return traitTokens(
            elementType: type, isEnabled: (node.value(forKey: "enabled") as? Bool) ?? true,
            isSelected: (node.value(forKey: "selected") as? Bool) ?? false)
    }
    var nodeFrame: (x: Double, y: Double, width: Double, height: Double) {
        frameTuple((node.value(forKey: "frame") as? CGRect) ?? .zero)
    }
    var nodeChildren: [SnapshotNode] {
        ((node.value(forKey: "children") as? [NSObject]) ?? []).map(RawSnapshotNode.init)
    }
    // The reduced request asks for the trait mask, so this read agrees with the full one's.
    var nodeIsBackButton: Bool {
        guard node.responds(to: NSSelectorFromString("traits")),
              let mask = node.value(forKey: "traits") as? NSNumber
        else { return false }
        return BackButton.isMarked(rawTraits: mask.uint64Value)
    }
}
