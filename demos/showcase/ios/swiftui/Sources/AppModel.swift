import Foundation
import UIKit

/// A catalog horse. `id` is data-derived and drives the `*.row.<id>` identifiers.
struct Horse: Identifiable, Hashable {
    let id: Int
    let name: String
}

/// A stable notice. Twenty are seeded; `id` drives the `notice.row.<id>` identifiers.
struct Notice: Identifiable, Hashable {
    let id: Int
    let title: String
    let body: String
}

/// The seeded notices (shared verbatim with the UIKit app — SPEC §5.5). Intentionally
/// longer than one screen so the bottom rows start *off-screen*: reaching `notice.row.20`
/// requires scrolling, the canonical scroll-to-element target.
let showcaseNotices: [Notice] = (1 ... 20).map {
    Notice(id: $0, title: "Notice \($0)", body: "Details for stable notice number \($0).")
}

/// App state plus the launch-env hooks Bajutsu drives (SPEC §3). Plain ObservableObject;
/// delayed mutations hop to the main actor. The app launches straight into the tab UI, so
/// the always-present main UI never gets rebuilt out from under a tap.
final class AppModel: ObservableObject {
    enum Tab: Hashable {
        case stable, search, log, notices, permissions
    }

    // Tab selection + per-tab navigation paths (deeplinks pop these to root)
    @Published var selectedTab: Tab
    @Published var stablePath: [Int] = []  // pushed horse ids
    @Published var noticesPath: [Int] = []  // pushed notice ids

    // The seeded notices (Notices tab list → detail).
    let notices = showcaseNotices

    // Shared catalog (Stable + Search both filter this). Fixed at launch — no launch-env seed
    // knob (BE-0079): a scenario cannot inject a data state, only observe the app's own.
    @Published var horses: [Horse] = (1 ... 5).map { Horse(id: $0, name: "Horse \($0)") }

    // Driver-conformance mode (BE-0114): a test-only affordance, entirely gated on the
    // SHOWCASE_CONFORMANCE launch env. nil = the normal observe-only app (BE-0079, untouched);
    // non-nil = render exactly these identifiers (duplicates / the empty set included). The suite
    // reseeds the screen by writing the spec file this polls (see startConformancePolling), never by
    // relaunching — the resident XCUITest runner can't survive the suite's many app.launch() cycles.
    @Published var conformanceIDs: [String]?

    private var conformanceTimer: Timer?

    // Two-finger gesture mode (BE-0019): a test-only affordance gated on the SHOWCASE_GESTURES
    // launch env, mirroring conformance above. When set, the app renders a flat, scroll-free
    // pinch/rotate screen so the on-device `gestures (xcuitest)` run can resolve and actuate the
    // targets without depending on scroll — two-finger gestures are the one class the retired idb backend could not drive (BE-0290).
    let gesturesMode: Bool

    // Wheel-picker mode (BE-0356): a test-only affordance gated on the SHOWCASE_PICKERS launch env,
    // mirroring gestures above. When set, the app renders a flat, scroll-free screen holding a
    // `UIPickerView` and a wheel-mode `UIDatePicker`, so the on-device `setPickerValue` run resolves
    // both without depending on scroll — and the multi-component `UIDatePicker` gives the
    // `within` / `traits` / `index` addressing a real set of sibling wheels to separate.
    let pickersMode: Bool

    // TipKit tip mode: a test-only affordance gated on the SHOWCASE_TIPKIT launch env, mirroring
    // pickers above. When set, the Stable tab anchors a `.popoverTip()` to its Refresh button, so a
    // run can exercise the guard against a real blocking tip. Gated rather than always-on because a
    // TipKit tip hides the content it covers from the accessibility tree, which would break every
    // other Stable-tab scenario.
    let tipKitMode: Bool

    let animationsDisabled: Bool
    /// Swaps the whole UI for the native sign-in screen (`SHOWCASE_SIGNIN`), the route iOS
    /// raises its "Save Password" alert from without a browser. A launch-env swap like
    /// `SHOWCASE_GESTURES` rather than a tab, so no existing scenario's tab bar moves.
    let signInMode: Bool

    /// Swaps the whole UI for the crash fixture (`SHOWCASE_CRASH`, BE-0424), whose one button
    /// faults the process on demand. A launch-env swap like `SHOWCASE_GESTURES` rather than a build
    /// configuration: a Release build would compile a `#if DEBUG` affordance out, and the
    /// expected-to-fail scenario would then fail on a missing selector rather than on a crash.
    let crashMode: Bool

    /// Swaps the whole UI for the saved-note screen (`SHOWCASE_SAVED_NOTE`, BE-0447), the one note
    /// that persists across launches and installs. A launch-env swap like `SHOWCASE_SIGNIN`, so the
    /// in-memory tab app every other scenario drives stays untouched.
    let savedNoteMode: Bool

    /// Swaps the whole UI for the hybrid screen (`SHOWCASE_WEBVIEW`, BE-0482): a native title over a
    /// `WKWebView` that renders a bundled page, so a scenario's `web:` block has one WebView to
    /// enter. A launch-env swap like `SHOWCASE_PICKERS`, so the tab app stays untouched.
    let webViewMode: Bool

    /// A test-only affordance gated on the SHOWCASE_NOTIFICATION_BANNER launch env, mirroring
    /// gestures above (BE-0416 Unit 5). When set, the app renders a flat screen with one target
    /// pinned at a known point near the top of the screen — inside the frame Unit 1 measured for a
    /// foreground notification banner on a 6.3-inch device — so a `push`-raised banner overlaps the
    /// tap under test by construction rather than by the Stable tab's own (title-mode-dependent,
    /// unpredictable) list layout.
    let notificationBannerMode: Bool

    /// Swaps the whole UI for one repeating screen (`SHOWCASE_CYCLE=blink|pulse|progress|fade`,
    /// BE-0562), the screens a settle wait is checked and measured on.
    let cycleKind: String?

    /// Swaps the whole UI for the foldable screen (`SHOWCASE_DUO`), which follows the hinge.
    let duoMode: Bool

    private let env: [String: String]

    init(env: [String: String]) {
        self.env = env
        animationsDisabled = env["SHOWCASE_UITEST"] != nil

        // Always launch on the Stable tab; every other tab is reached by tapping the native tab
        // bar under the XCUITest backend (BE-0107 retired the SHOWCASE_TAB launch-env shortcut).
        selectedTab = .stable
        gesturesMode = env["SHOWCASE_GESTURES"] != nil
        pickersMode = env["SHOWCASE_PICKERS"] != nil
        signInMode = env["SHOWCASE_SIGNIN"] != nil
        crashMode = env["SHOWCASE_CRASH"] != nil
        savedNoteMode = env["SHOWCASE_SAVED_NOTE"] != nil
        webViewMode = env["SHOWCASE_WEBVIEW"] != nil
        notificationBannerMode = env["SHOWCASE_NOTIFICATION_BANNER"] != nil
        tipKitMode = env["SHOWCASE_TIPKIT"] != nil
        cycleKind = env["SHOWCASE_CYCLE"]
        duoMode = env["SHOWCASE_DUO"] != nil
        conformanceIDs = Self.conformanceIDs(env["SHOWCASE_CONFORMANCE"])
        if conformanceIDs != nil {
            startConformancePolling()
        }
    }

    /// Parse the `SHOWCASE_CONFORMANCE` id spec. nil (env unset) leaves conformance mode off;
    /// a present-but-empty spec is the empty (zero-match) screen.
    private static func conformanceIDs(_ spec: String?) -> [String]? {
        guard let spec else { return nil }
        return spec.isEmpty ? [] : spec.components(separatedBy: ",")
    }

    /// The file the conformance suite writes to reseed the on-screen identifiers, in the app's
    /// Documents directory (the suite locates it via `simctl get_app_container … data`).
    private static var conformanceSpecURL: URL {
        FileManager.default.urls(for: .documentDirectory, in: .userDomainMask)[0]
            .appendingPathComponent("conformance-spec.txt")
    }

    /// Poll the spec file and re-render on change — the on-device reseed channel (BE-0114). Polling
    /// (not a relaunch) is what lets the resident XCUITest runner survive the suite's many screens;
    /// a missing/unreadable file just leaves the current screen in place.
    private func startConformancePolling() {
        conformanceTimer = Timer.scheduledTimer(withTimeInterval: 0.1, repeats: true) { [weak self] _ in
            guard let self,
                  let raw = try? String(contentsOf: Self.conformanceSpecURL, encoding: .utf8)
            else { return }
            let ids = Self.conformanceIDs(raw.trimmingCharacters(in: .whitespacesAndNewlines))
            if self.conformanceIDs != ids { self.conformanceIDs = ids }
        }
    }

    // Networking config (SPEC §3, §6).
    var apiURL: String { env["SHOWCASE_API_URL"] ?? "https://example.com" }
    // The page the in-app browser opens (SPEC §5.4). `browser.yaml` points this at a page its own
    // Makefile lane serves, so the scenario asserts fixed content rather than a live site's.
    var browserURL: String { env["SHOWCASE_BROWSER_URL"] ?? "https://example.com" }
    // Seconds after the in-app browser opens before the notification authorization request is
    // raised, or nil to leave it to its own button. Only the two save-password scenarios set it,
    // and the delay is what picks which prompt lands first: a scenario cannot tap its way into
    // either ordering, since every element tap made while a system alert is up fails by design, so
    // the app has to arm the second prompt itself. save_password_browser.yaml sets it short, to put
    // the save-password alert *under* a SpringBoard alert; save_password_interrupts_step.yaml sets
    // it long enough to outlast the sign-in, so the save alert holds the screen alone while a
    // handleSystemAlert step waits behind it (BE-0406).
    var notifyAfterBrowser: Double? { env["SHOWCASE_NOTIF_AFTER_BROWSER"].flatMap(Double.init) }
    var httpBase: String { env["SHOWCASE_HTTP_BASE"] ?? "https://httpbin.org" }

    func horses(matching query: String) -> [Horse] {
        query.isEmpty ? horses : horses.filter { $0.name.localizedCaseInsensitiveContains(query) }
    }

    func horse(id: Int) -> Horse? { horses.first { $0.id == id } }

    func notice(id: Int) -> Notice? { notices.first { $0.id == id } }

    // Deeplinks (SPEC §4): select a tab (and pop it to root). A deeplink no longer pushes a
    // detail screen (BE-0079): a detail is reached only by tapping its catalog row, so the app
    // has no launch-env shortcut straight onto a pushed screen.
    func handleDeepLink(_ url: URL) {
        stablePath = []
        noticesPath = []

        switch url.host {
        case "stable": selectedTab = .stable
        case "search": selectedTab = .search
        case "log": selectedTab = .log
        case "notices": selectedTab = .notices
        case "permissions": selectedTab = .permissions
        default: break
        }
    }
}
