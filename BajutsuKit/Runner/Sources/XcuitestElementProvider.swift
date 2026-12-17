import BajutsuRunner
import XCTest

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
internal final class XcuitestElementProvider: ElementProviding {
    internal static let safariViewServiceID: String = "com.apple.SafariViewService"

    // The app every other method addresses: the test target, seeded in `init`, with one more
    // `XCUIApplication` pushed for each `enterApp` not yet matched by a `leaveApp`. `targetApp`
    // swaps the base for a device-group member's app (BE-0447); `enterApp`/`leaveApp` are the only
    // mutators above it; every existing method below still just
    // reads `app` and is unaffected by which bundle id that resolves to right now.
    internal var appStack: [XCUIApplication]
    internal var app: XCUIApplication { self.appStack[self.appStack.count - 1] }
    // A second, on-demand handle for SpringBoard — which owns the out-of-process permission prompt
    // (BE-0316) — built lazily so every other query and tap stays scoped to the app under test.
    internal lazy var springboard = XCUIApplication(bundleIdentifier: springboardBundleID)
    // A third handle for the process that draws `SFSafariViewController` (BE-0396), built lazily for
    // the same reason: a run that never opens a browser never touches it.
    internal lazy var safariViewService = XCUIApplication(bundleIdentifier: Self.safariViewServiceID)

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
    internal var cachedAppFrame: CGRect?
    internal var appFrame: CGRect {
        if self.isFoldable {
            // Skip a window that left between the query and the read: reading it would fail the test.
            let frames: [CGRect] = self.app.windows.allElementsBoundByIndex
                .compactMap { $0.exists ? $0.frame : nil }.filter { $0 != .zero }
            if let widest = frames.max(by: { $0.width * $0.height < $1.width * $1.height }) {
                return widest
            }
        }
        if let cached = self.cachedAppFrame {
            return cached
        }
        let frame: CGRect = self.app.frame
        if frame != .zero { self.cachedAppFrame = frame }
        return frame
    }

    // Two displays mark a foldable. The hinge API would miss a runner built before Xcode 27.3,
    // which the `runner-hid` posture strategy serves.
    internal lazy var isFoldable: Bool = XCUIScreen.screens.count > 1

    // How every point tap is delivered, chosen once at startup (BE-0409). `public` until
    // `selectTapSynthesis` names another, so a provider built without one behaves as it always has.
    internal lazy var synthesizer: TapSynthesizing = self.publicTap
    // `XCUICoordinate.tap()`, for the taps `routeSynthesizer`'s rule sends through XCUITest.
    // The provider owns the closure's holder, so it cannot outlive it; `weak` would need an invented fallback.
    // swiftlint:disable:next unowned_variable_capture
    internal lazy var publicTap: PublicTapSynthesizer = .init { [unowned self] in self.app }
    // How fast every scroll drag traverses, fixed at startup like the tap route (BE-0587).
    internal var scrollVelocity: ScrollVelocity = .init()
    // Whether the app at the bottom of the stack is still the one the runner launched, the only app
    // the `inApp` channel lives in.
    internal var baseIsLaunchedApp: Bool = true

    internal init(app: XCUIApplication) {
        self.appStack = [app]
    }

    deinit {
        // Declared for `required_deinit`; there is nothing to release by hand.
    }
}
