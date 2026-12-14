import SwiftUI

struct RootView: View {
    @EnvironmentObject var model: AppModel

    var body: some View {
        // BE-0114: the SHOWCASE_CONFORMANCE launch env swaps the whole UI for the flat conformance
        // screen; BE-0019: SHOWCASE_GESTURES swaps in the flat pinch/rotate screen; BE-0356:
        // SHOWCASE_PICKERS swaps in the flat wheel-picker screen; SHOWCASE_SIGNIN swaps in the
        // native sign-in screen; BE-0424: SHOWCASE_CRASH swaps in the flat crash-fixture screen;
        // BE-0416: SHOWCASE_NOTIFICATION_BANNER swaps in the flat notification-banner target screen;
        // BE-0447: SHOWCASE_SAVED_NOTE swaps in the persisted saved-note screen; BE-0482:
        // SHOWCASE_WEBVIEW swaps in the hybrid WebView screen; BE-0562: SHOWCASE_CYCLE swaps in one
        // repeating screen; SHOWCASE_DUO swaps in the foldable horse browser.
        // Otherwise the normal tab app (BE-0079) is untouched.
        if let identifiers = model.conformanceIDs {
            ConformanceView(identifiers: identifiers)
        } else if model.gesturesMode {
            GestureView()
        } else if model.pickersMode {
            PickerView()
        } else if model.signInMode {
            SignInView()
        } else if model.crashMode {
            CrashView()
        } else if model.notificationBannerMode {
            NotificationBannerTargetView()
        } else if model.savedNoteMode {
            SavedNoteView()
        } else if model.webViewMode {
            HybridWebView()
        } else if model.duoMode {
            DuoView()
        } else if let kind = model.cycleKind {
            CycleView(kind: kind)
        } else {
            MainTabView()
        }
    }
}

struct MainTabView: View {
    @EnvironmentObject var model: AppModel

    var body: some View {
        // Ids are each tab's own idNamespace (SPEC §9), set on the tabItem Label — the retired idb
        // backend collapsed the tab bar into one opaque group (BE-0107, BE-0290), but the XCUITest
        // backend reads it as the UITabBarItem's accessibilityIdentifier, so a11y builds address tabs
        // by `id` instead of falling back to `label`.
        TabView(selection: $model.selectedTab) {
            StableView()
                .tabItem { Label("Stable", systemImage: "house").accessibilityID("stable") }
                .tag(AppModel.Tab.stable)
            SearchView()
                .tabItem { Label("Search", systemImage: "magnifyingglass").accessibilityID("search") }
                .tag(AppModel.Tab.search)
            LogView()
                .tabItem { Label("Log", systemImage: "square.and.pencil").accessibilityID("log") }
                .tag(AppModel.Tab.log)
            NoticesView()
                .tabItem { Label("Notices", systemImage: "bell").accessibilityID("notice") }
                .tag(AppModel.Tab.notices)
            PermissionsView()
                .tabItem { Label("Permissions", systemImage: "lock.shield").accessibilityID("perm") }
                .tag(AppModel.Tab.permissions)
        }
        .overlay { LandscapeProbe() }
    }
}

/// An element only the landscape layout has (BE-0585), at the trailing edge so that a tap on it also
/// proves the runner and driver use the rotated screen size.
struct LandscapeProbe: View {
    @State private var tapped = false

    var body: some View {
        GeometryReader { screen in
            if screen.size.width > screen.size.height {
                Button(tapped ? "tapped" : "landscape") { tapped = true }
                    .accessibilityID("layout.landscape")
                    .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottomTrailing)
            }
        }
    }
}
