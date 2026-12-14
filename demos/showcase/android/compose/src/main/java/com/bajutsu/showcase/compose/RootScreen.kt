package com.bajutsu.showcase.compose

import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.BoxWithConstraints
import androidx.compose.foundation.layout.RowScope
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.padding
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Create
import androidx.compose.material.icons.filled.Home
import androidx.compose.material.icons.filled.Lock
import androidx.compose.material.icons.filled.Notifications
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.Button
import androidx.compose.material3.Icon
import androidx.compose.material3.NavigationBar
import androidx.compose.material3.NavigationBarItem
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.vector.ImageVector

// The five-tab main UI (SPEC §5). A bottom NavigationBar is the Android analog of the iOS TabView;
// the tabs that push a detail (Stable, Notices) own their own navigation stack (see the screens).

@Composable
fun RootScreen(model: AppModel) {
    // BE-0270: the SHOWCASE_CONFORMANCE launch env swaps the whole five-tab UI for the driver-
    // conformance screen (mirroring the iOS RootView). Reading the observable `conformanceIds` here is
    // what re-renders the screen on a reseed. Otherwise the normal tab app (BE-0079) is untouched.
    model.conformanceIds?.let { ids ->
        ConformanceScreen(ids)
        return
    }
    // BE-0232: the SHOWCASE_GESTURES launch env swaps the whole five-tab UI for the flat pinch/rotate
    // screen (mirroring the iOS RootView). Otherwise the normal tab app (BE-0079) is untouched.
    if (model.gesturesMode) {
        GestureScreen()
        return
    }
    // BE-0424: the SHOWCASE_CRASH launch env swaps the whole five-tab UI for the crash fixture
    // (mirroring the iOS RootView). Otherwise the normal tab app (BE-0079) is untouched.
    if (model.crashMode) {
        CrashScreen()
        return
    }
    // BE-0447: the SHOWCASE_SAVED_NOTE launch env swaps the whole five-tab UI for the persisted
    // saved-note screen (mirroring the iOS RootView). Otherwise the normal tab app (BE-0079) is untouched.
    if (model.savedNoteMode) {
        SavedNoteScreen()
        return
    }
    // BE-0480: the SHOWCASE_PICKERS launch env swaps the whole five-tab UI for the flat wheel
    // picker screen (mirroring the iOS RootView). Otherwise the normal tab app (BE-0079) is untouched.
    if (model.pickersMode) {
        PickerScreen()
        return
    }
    // BE-0482: the SHOWCASE_WEBVIEW launch env swaps the whole five-tab UI for the hybrid WebView
    // screen (mirroring the iOS RootView). Otherwise the normal tab app (BE-0079) is untouched.
    if (model.webViewMode) {
        HybridScreen()
        return
    }
    // BE-0548: the SHOWCASE_SIGNIN launch env swaps the whole five-tab UI for the sign-in screen
    // (mirroring the iOS RootView). Otherwise the normal tab app (BE-0079) is untouched.
    if (model.signInMode) {
        SignInScreen()
        return
    }
    // BE-0550: the SHOWCASE_MOTION launch env swaps the whole five-tab UI for the screen with a
    // perpetually moving node. Otherwise the normal tab app (BE-0079) is untouched.
    if (model.motionMode) {
        MotionScreen()
        return
    }
    // BE-0562: the SHOWCASE_CYCLE launch env swaps the whole five-tab UI for one repeating screen
    // (mirroring the iOS RootView).
    model.cycleKind?.let { kind ->
        CycleScreen(kind)
        return
    }
    Box(Modifier.fillMaxSize()) {
        TabScaffold(model)
        LandscapeProbe()
    }
}

@Composable
private fun TabScaffold(model: AppModel) {
    Scaffold(
        modifier = Modifier
            .fillMaxSize()
            .enableTestTagsAsResourceId(),
        bottomBar = {
            NavigationBar {
                tab(model, Tab.STABLE, "stable", "Stable", Icons.Filled.Home)
                tab(model, Tab.SEARCH, "search", "Search", Icons.Filled.Search)
                tab(model, Tab.LOG, "log", "Log", Icons.Filled.Create)
                tab(model, Tab.NOTICES, "notice", "Notices", Icons.Filled.Notifications)
                tab(model, Tab.PERMISSIONS, "perm", "Permissions", Icons.Filled.Lock)
            }
        },
    ) { padding ->
        Box(Modifier.padding(padding)) {
            when (model.selectedTab) {
                Tab.STABLE -> StableScreen(model)
                Tab.SEARCH -> SearchScreen(model)
                Tab.LOG -> LogScreen(model)
                Tab.NOTICES -> NoticesScreen(model)
                Tab.PERMISSIONS -> PermissionsScreen(model)
            }
        }
    }
}

@Composable
private fun RowScope.tab(model: AppModel, tab: Tab, id: String, label: String, icon: ImageVector) {
    NavigationBarItem(
        modifier = Modifier.aid(id),
        selected = model.selectedTab == tab,
        onClick = { model.selectedTab = tab },
        icon = { Icon(icon, contentDescription = label) },
        label = { Text(label) },
    )
}

// An element only the landscape layout has (BE-0585, SPEC §5.6), at the trailing edge so that a tap
// on it also proves the driver uses the rotated screen size. Mirrors the SwiftUI app's LandscapeProbe.
@Composable
private fun LandscapeProbe() {
    var tapped by rememberSaveable { mutableStateOf(false) }
    // No semantics on the box itself, so in portrait it adds no node that could read as covering the
    // tab app.
    BoxWithConstraints(Modifier.fillMaxSize()) {
        if (maxWidth > maxHeight) {
            Button(
                onClick = { tapped = true },
                modifier = Modifier
                    .align(Alignment.CenterEnd)
                    .enableTestTagsAsResourceId()
                    .aid("layout.landscape"),
            ) {
                Text(if (tapped) "tapped" else "landscape")
            }
        }
    }
}
