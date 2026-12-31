package dev.bajutsu.android

import android.content.Context
import android.content.IntentFilter
import android.content.pm.ApplicationInfo
import android.webkit.WebView
import androidx.core.content.ContextCompat

/**
 * Entry point for BajutsuAndroid, the app-side test support library bajutsu drives on Android.
 *
 * It exists for capabilities the platform only exposes from inside the app process. The first is the
 * clipboard (BE-0233): since Android 10 only the foreground app / default IME may read or write the
 * primary clip, so a shell-uid process cannot — bajutsu instead sends an ordered `am broadcast` that
 * an in-app receiver handles from the app process. This mirrors BajutsuKit on iOS, whose `URLProtocol`
 * captures network traffic the driver can't otherwise see. It stays app-agnostic: every app embeds
 * the *same* library, so it is not a per-app difference (`targets.<name>` config), just like BajutsuKit.
 */
object Bajutsu {
    /**
     * Broadcast action bajutsu sends clipboard operations on.
     * Must match `bajutsu/common/backend_cli/adb/_functions.py`.
     */
    const val CLIPBOARD_ACTION: String = "dev.bajutsu.CLIPBOARD"

    /** Broadcast action bajutsu sends location operations on (BE-0481). Must match `adb/_functions.py`. */
    const val LOCATION_ACTION: String = "dev.bajutsu.LOCATION"

    /** Broadcast action bajutsu sends push notifications on (BE-0498). Must match `adb/_functions.py`. */
    const val PUSH_ACTION: String = "dev.bajutsu.PUSH"

    /** Result code the receiver sets so a run can tell "handled" from "no receiver". Must match `adb.py`. */
    const val RESULT_OK: Int = 1

    /**
     * Result code the location receiver sets when the platform refused the mock provider: the app
     * lacks the mock-location app-op bajutsu grants over adb. Must match `adb/_functions.py`.
     */
    const val RESULT_NO_MOCK_PERMISSION: Int = 2

    /**
     * Result code the location receiver sets when the platform rejected the mock itself; the result
     * data carries the platform's message. Must match `adb/_functions.py`.
     */
    const val RESULT_MOCK_FAILED: Int = 3

    /**
     * Result code the push receiver sets when it would post a notification and the app's
     * notifications are not enabled (BE-0498). Must match `adb/_functions.py`.
     */
    const val RESULT_NO_NOTIFICATION_PERMISSION: Int = 4

    /**
     * Result code the push receiver sets when the app's push handler threw; the result data carries
     * the exception message, base64-encoded. Must match `adb/_functions.py`.
     */
    const val RESULT_PUSH_FAILED: Int = 5

    /**
     * Reserved for the clipboard receiver finding `getPrimaryClip()` null: the platform hid the
     * clipboard because the app lacks input focus (Android 10+), which is not an empty clip. Must
     * match `adb/_functions.py`.
     */
    const val RESULT_CLIPBOARD_UNREADABLE: Int = 6

    private var registered = false
    private var locationRegistered = false
    private var pushRegistered = false

    /**
     * Register the clipboard receiver so bajutsu can drive the clipboard through this app.
     *
     * Call once from `Application.onCreate`, in a **test/debug build only** — `if (BuildConfig.DEBUG)
     * Bajutsu.startClipboard(this)`. `Application.onCreate` runs before any Activity (the Android peer
     * of BajutsuKit's `App.init()`), so the receiver is ready whichever screen bajutsu drives first.
     * The receiver is exported with no permission, so *any* local app — adb, but also any other app
     * installed on the device — can send the broadcast and set/read the clipboard; it must never ship
     * in a release build. Idempotent: a second call is a no-op.
     */
    fun startClipboard(context: Context) {
        if (registered) return
        ContextCompat.registerReceiver(
            context.applicationContext,
            ClipboardReceiver(),
            IntentFilter(CLIPBOARD_ACTION),
            ContextCompat.RECEIVER_EXPORTED,
        )
        registered = true // only after a successful registration, so a throw doesn't wedge it off
    }

    /**
     * Register the location receiver so bajutsu can mock the device location through this app
     * (BE-0481) — the route `setLocation` takes on a real device, which has no emulator console.
     *
     * Call once from `Application.onCreate`, in a **test/debug build only**, next to
     * [startClipboard]. The receiver is exported with no permission, so any local app can move the
     * app's location once bajutsu has granted the mock-location app-op; it must never ship in a
     * release build. Idempotent: a second call is a no-op.
     */
    fun startLocation(context: Context) {
        if (locationRegistered) return
        ContextCompat.registerReceiver(
            context.applicationContext,
            LocationReceiver(),
            IntentFilter(LOCATION_ACTION),
            ContextCompat.RECEIVER_EXPORTED,
        )
        locationRegistered = true
    }

    /**
     * Register the push receiver so bajutsu's `push` step reaches this app (BE-0498).
     *
     * With a [handler], each push calls it on the main thread and nothing else, which exercises the
     * app's own foreground handling. Without one, each push posts a local notification on a `bajutsu`
     * channel, which needs `POST_NOTIFICATIONS` declared in the app's debug or test manifest and
     * granted by the scenario's `permissions` precondition.
     *
     * Call once from `Application.onCreate`, in a **test/debug build only**, next to
     * [startClipboard]. A push reaches the app only while its process runs. The receiver is exported
     * with no permission, so any local app can post a notification or call the handler through it;
     * it must never ship in a release build. Idempotent: a second call is a no-op, and keeps the
     * first call's handler.
     */
    @JvmOverloads
    fun startPush(
        context: Context,
        handler: BajutsuPushHandler? = null,
    ) {
        if (pushRegistered) return
        ContextCompat.registerReceiver(
            context.applicationContext,
            PushReceiver(handler),
            IntentFilter(PUSH_ACTION),
            ContextCompat.RECEIVER_EXPORTED,
        )
        pushRegistered = true
    }

    /**
     * Let bajutsu read and tap inside this app's WebViews, for a scenario's `web:` block (BE-0482).
     *
     * Turns on WebView debugging, which opens each WebView's `webview_devtools_remote_<pid>` socket —
     * the Chrome DevTools Protocol channel bajutsu forwards with `adb` to query the DOM and dispatch
     * touches. Whether a WebView in a debuggable app enables this by itself has varied across WebView
     * versions, so the explicit call removes that dependence. Call it before any WebView is created:
     * right before the first one, or from `Application.onCreate`. The call loads the WebView provider,
     * so the earlier placement loads it on every launch, where an update to the WebView package can
     * relaunch an activity mid-test even when no WebView is ever shown.
     *
     * It acts only when the app is debuggable (`android:debuggable`, set by every debug build type),
     * and is a no-op otherwise. While debugging is on, any process on the device can connect to the
     * socket and read or drive every page this app shows, session cookies and form input included, so
     * a release build that calls this by mistake must still not open it. Returns whether it enabled
     * debugging. Idempotent.
     *
     * In an app that hosts its WebViews in a separate `android:process`, call it only in that process
     * (or after `WebView.setDataDirectorySuffix`): `Application.onCreate` runs in every process, and
     * the call loads WebView, which takes the per-process data-directory lock that API 28+ refuses to
     * share between two processes.
     */
    fun enableWebViewDebugging(context: Context): Boolean {
        // The flag itself is the argument, not a literal `true`, so no build can pass debugging on
        // that the manifest does not already mark debuggable.
        val debuggable = context.applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE != 0
        if (debuggable) WebView.setWebContentsDebuggingEnabled(debuggable)
        return debuggable
    }
}
