"""The capability names a backend declares, so a step can fail before it runs."""

from __future__ import annotations


class Capability:
    """Capability names returned by Driver.capabilities().

    Used to pick the actuator and resolve fallbacks. A backend with SEMANTIC_TAP
    actuates more stably (no coordinates involved).
    """

    QUERY = "query"
    SEMANTIC_TAP = "semanticTap"  # tap directly by id/label (no coordinates; most stable)
    CONDITION_WAIT = "conditionWait"  # native condition waiting
    NETWORK = "network"  # native network monitoring
    # The whole-scenario interval evidence kinds, one token each (BE-0467). Evidence never decides a
    # verdict, so a route lacking one records a `SkippedCapture` instead of failing; the token is what
    # lets `resolve_evidence_providers` name that gap before the sink tries a recorder that cannot run.
    VIDEO = "video"
    DEVICE_LOG = "deviceLog"
    APP_TRACE = "appTrace"
    SCREENSHOT = "screenshot"
    ELEMENTS = "elements"
    MULTI_TOUCH = (
        "multiTouch"  # two-finger gestures (pinch / rotate); a single-touch backend lacks it
    )
    WEBVIEW = "webView"  # DOM query/tap inside an embedded WKWebView (BE-0037)
    SELECT_OPTION = "selectOption"  # set a native <select> by value; web only (BE-0191)
    # Hand fixture files to a file input without opening the OS dialog (`chooseFiles`); web only
    # (BE-0535)
    CHOOSE_FILES = "chooseFiles"
    URL_NAVIGATION = "urlNavigation"  # open a URL mid-scenario (`navigate`); web only (BE-0464)
    # Resize the page mid-scenario (`setViewport`); web only, and not under a device preset (BE-0528)
    VIEWPORT_RESIZE = "viewportResize"
    # Hand a URL to the OS for the app the driver addresses (`openUrl`); iOS and Android (BE-0487)
    OPEN_URL = "openUrl"
    ELEMENT_ATTRIBUTE = "elementAttribute"  # read one named HTML attribute; web only (BE-0466)
    # Resolve a standard CSS selector against the page, in the positions an `ElementSelector` takes
    # (BE-0525, BE-0542); web only. A WebView context also has a DOM, but advertising it there is a later, additive step.
    CSS_SELECTOR = "cssSelector"
    # Match any visible element by its HTML tag name, through a tagged snapshot layer (BE-0577); web only.
    TAG_SELECTOR = "tagSelector"
    # Capture the whole scrollable page for a `visual` assertion with `fullPage: true`; web only
    # (BE-0536). `capabilities_for_run` narrows it per browser kind, keeping only the bundled engines
    # whose measured full-page capture neither relays out the page nor starts a lazy load.
    FULL_PAGE_SCREENSHOT = "fullPageScreenshot"
    # `select`/`copy` on the focused field (BE-0265). A backend that can select and copy natively
    # advertises this; a coordinate-only backend with no select-all handle does not and raises
    # UnsupportedAction — the same actuate-or-raise promise as MULTI_TOUCH (BE-0280). `delete` needs
    # no token: every backend actuates `delete_text` (a run of backspaces). `clear` needs no token
    # either — it opportunistically selects-all-then-backspaces-once where this is advertised, and
    # falls back to a counted `delete_text` run everywhere else.
    TEXT_SELECTION = "textSelection"
    # Tap a button on an out-of-process iOS SpringBoard permission prompt by a native accessibility
    # query, deterministically (BE-0316). Only the resident-runner XCUITest backend advertises it:
    # SpringBoard alert access is an on-device XCUITest capability, not a simctl operation, so it is a
    # top-level token like MULTI_TOUCH rather than a `deviceControl.*` one. Android reaches a system
    # dialog through an ordinary `tap`, and the web backend has no OS-level prompt, so neither needs it.
    HANDLE_SYSTEM_ALERT = "handleSystemAlert"
    # Answer the system alert the pushed policy names inside the request that reads the screen
    # (BE-0461): a resolving `/elements`, and `/systemAlert/resolve` for a `handleSystemAlert` step.
    # Only the resident-runner XCUITest backend advertises it, the one backend whose runner holds the
    # Simulator connection the alert lives behind; every other backend keeps the collapsed-tree proxy.
    RESOLVE_ALERTS = "resolveAlerts"
    # Set a wheel-style picker (`UIPickerView`, a wheel-mode `UIDatePicker`) to an exact value
    # (BE-0356). Only the resident-runner XCUITest backend advertises it: a picker wheel is an
    # iOS control, and XCUITest's `adjust(toPickerWheelValue:)` is what makes landing on a named
    # row deterministic — the mirror image of SELECT_OPTION, which only the web backend can honor.
    PICKER_WHEEL = "pickerWheel"
    # Activate an app the test target never started, by bundle id, and drive it until a matching
    # leave (the `app:` step). Only the resident-runner XCUITest backend advertises it: a
    # feasibility spike confirmed `XCUIApplication(bundleIdentifier:).activate()` reliably
    # foregrounds an uncooperative app with no per-run configuration (unlike WEBVIEW, whose DOM
    # bridge availability is a per-run fact, not a fixed backend property) — a real Simulator
    # capability, not a live-grid one, so `xcuitest_live` does not advertise it either (first slice).
    APP_CONTEXT = "appContext"
    # Pick images from an open system photo picker grid by ordinal position. Two backends advertise
    # it: the resident-runner XCUITest backend for `PHPickerViewController`, and adb for Android's
    # `ACTION_PICK_IMAGES` picker, which it finds by resource id and checks for API 33+ when the step
    # runs. On XCUITest the picker is tapped the same handle-based way `tap` addresses any other
    # element. `capabilities_for_run` narrows
    # this static declaration further, dropping it on an Apple Silicon Simulator specifically: that
    # one Simulator/host combination cannot register a synthetic tap against the grid's recycled
    # cells (a measured, externally-corroborated platform limitation), while a real device or an
    # Intel Simulator — indistinguishable from the driver's own host-architecture check — actuates
    # through the identical mechanism every other element already uses.
    SELECT_PHOTOS = "selectPhotos"
    # Dismiss a blocking Apple TipKit tip — an in-app popover the framework, not the app, builds —
    # by its TipKit-internal dismiss region. Only the XCUITest backend advertises it: TipKit is an
    # iOS framework, and the identifier it exposes is the driver's knowledge to hold, not the
    # orchestrator's. Unlike HANDLE_SYSTEM_ALERT the tip is in-process, so this needs no runner route
    # — but it stays a token so an iOS-only identifier never reaches the backend-agnostic core.
    HANDLE_TIPKIT_TIP = "handleTipkitTip"
    # Report a foreground notification banner's own frame, when one is showing (BE-0416). Only the
    # resident-runner XCUITest backend advertises it: the banner is a SpringBoard element, on-device
    # XCUITest access the same way HANDLE_SYSTEM_ALERT is, and no other backend has an equivalent
    # foreground-banner surface to report. The interruption-monitor path that answers a banner
    # blocking an in-flight interaction (BE-0416 Unit 4) needs no token of its own — it already holds
    # the element XCUITest handed it — so this token gates only the proactive presence query and the
    # swipe it feeds (Units 2/3/8), used opportunistically between interactions.
    HANDLE_NOTIFICATION_BANNER = "handleNotificationBanner"
    # Bring a second app up on a device another target already holds, and drive it through the same
    # driver (BE-0447): what a device group in a scenario's `targets` needs from every member's
    # backend. A token rather than a runtime refusal so preflight names the group before any device is
    # leased; a backend advertises it once its environment implements `start_member`.
    DEVICE_GROUP = "deviceGroup"
    # Capture the rendered screen as a small luminance grid (`RenderGridProvider`, BE-0547), the
    # signal behind a render-based settle. No backend advertises it until its device-side capture
    # route lands, so a scenario that needs it fails preflight rather than settling on a weaker signal.
    RENDER_GRID = "renderGrid"
    # The `DeviceControl` family, one token per operation (BE-0212, split from the coarse
    # `deviceControl` of BE-0128). A backend advertises exactly the operations it can honor, so
    # preflight gates each device-control step on its own operation — a backend that backs only part
    # of the family passes for that part and fails fast for the rest. Operations that always ship together share a token
    # (the clipboard read/write/clear trio; background/foreground; the status-bar override/clear pair).
    DC_SET_LOCATION = "deviceControl.setLocation"
    DC_CLIPBOARD = "deviceControl.clipboard"  # setClipboard / getClipboard / clearClipboard
    DC_PUSH = "deviceControl.push"
    DC_CLEAR_KEYCHAIN = "deviceControl.clearKeychain"
    # `background` and `foreground` were one `deviceControl.appLifecycle` token until BE-0447: a
    # device group's later member comes up at its `foreground`, which the Android emulator backs
    # (`am start`) while it still has no faithful `background`, so each gates its own step.
    DC_BACKGROUND = "deviceControl.background"
    DC_FOREGROUND = "deviceControl.foreground"
    DC_STATUS_BAR = "deviceControl.statusBar"  # overrideStatusBar / clearStatusBar
    # `setPosture` (BE-0582) poses a foldable simulator or emulator's hinge. It stays out of `DEVICE_CONTROL_ALL`:
    # only the iOS Simulator and Android emulator routes back it (BE-0584), so a route that drops the
    # whole family does not name it.
    DC_POSTURE = "deviceControl.posture"
    # `setOrientation` (BE-0585) rotates a simulator or emulator. Outside `DEVICE_CONTROL_ALL` for
    # the same reason: only the routes that can rotate name it.
    DC_ORIENTATION = "deviceControl.orientation"
    # `permissions` (BE-0276) is gated per-service, not by one token: iOS and Android honor
    # different subsets of the shared vocabulary (iOS has no TCC service for `notifications`), so a
    # single `deviceControl.permissions` token could not tell preflight which services are actually
    # supported. See `permission_capability` / `PERMISSION_SERVICES` below.
