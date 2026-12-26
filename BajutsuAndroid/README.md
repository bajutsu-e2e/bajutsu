# BajutsuAndroid

BajutsuAndroid is the in-app device support library for [bajutsu](../) on Android. It is a test/debug-only
Android library that lets bajutsu drive capabilities the platform exposes only from inside the app
process. It backs five capabilities:

- the **clipboard**
- the **location** on a real device
- **push notifications**
- **network capture**
- the **WebView debugging** a `web:` block needs

The library is the Android peer of the iOS [`BajutsuKit`](../BajutsuKit) package.

## Why in-app support

Since Android 10 (API 29), only the **foreground app and the default input method editor (IME)** may
read or write the primary clip. A process running as the shell user therefore cannot do so:

- `cmd clipboard set/get-primary-clip` answers `No shell command implementation`, a silent no-op.
- `service call clipboard` hits `ClipboardService.checkAndSetPrimaryClip` and is brittle across API levels.

While a scenario drives the app under test, that app is the foreground app. So bajutsu sends the
clipboard operation to a receiver **inside** the app, and the receiver performs it from the app process.

This design keeps bajutsu app-agnostic. Every app embeds the *same* library, so the library adds no
per-app difference (`targets.<name>` config). BajutsuKit uses the same model for network capture on iOS.

## How it works

bajutsu sends an ordered broadcast, targeted at the app under test:

```
adb shell am broadcast -a dev.bajutsu.CLIPBOARD -p <package> --es op set --es b64 <base64(text)>
```

`am broadcast` acts as the finish-receiver of the ordered broadcast. The receiver's result therefore
comes back on stdout as `result=<code>, data="<base64>"`.

The receiver base64-decodes the input of `set` and base64-encodes the clip into the result of `get`.
Base64 is a shell-safe alphabet, so the `adb shell` argv needs no quoting and no scenario text can
execute on the device.

The receiver sets `result=1` on success. If the app embeds no receiver, the code stays `0`, and bajutsu
fails loudly rather than reading an empty clipboard as success.
bajutsu reads `result=6` as a hidden clipboard: `getPrimaryClip()` returned null because the app lacks
input focus on Android 10+, which is not the same as an empty clip. bajutsu fails with a message that
names the missing focus, so a receiver must report that code rather than an empty clip.

## Integrate

Add the library, then call these functions once each from `Application.onCreate`:

- `startClipboard(context)`
- `startLocation(context)`
- `startPush(context)`

Call them in a **test/debug build only**. These calls are the Android peer
of BajutsuKit's `App.init()`. Put the calling code in the `debug` source set, such as
`src/debug/java/.../MyApp.kt`, so a release build never sees it.

Register the receiver before any Activity, so it is ready whichever screen bajutsu drives first. A
launcher `Activity.onCreate` can be skipped when a multi-Activity app resumes into another entry.

```kotlin
import android.app.Application
import dev.bajutsu.android.Bajutsu

class MyApp : Application() {
    override fun onCreate() {
        super.onCreate()
        Bajutsu.startClipboard(this)
        Bajutsu.startLocation(this)
        Bajutsu.startPush(this)
    }
}
```

Point the `<application android:name>` of the debug manifest (`src/debug/AndroidManifest.xml`) at
this class. An app that already declares an `android:name` in `src/main` needs
`tools:replace="android:name"` on the debug `<application>`, and `MyApp` then extends that class
(declared `open`) rather than `Application`. Neither manifest declares a receiver. Each `start` function registers its receiver at runtime. A receiver exists once you call its
function, and not before. Each call is idempotent, so it never double-registers. An app that does not need the
location on a real device can skip `startLocation`. An app whose scenarios use no `push` step can
skip `startPush`.

Add the library from Maven Central, which a new Android Studio project already resolves from.
Replace `<version>` with a published version:

```kotlin
debugImplementation("io.github.bajutsu-e2e:bajutsu-android:<version>")
```

Use `debugImplementation`, because this is a test and debug tool. A release build then has no copy
of the library, so code in `src/main` cannot call it. Keep the calls in the `debug` source set, or
give the release build a no-op stand-in.

The library declares OkHttp as `compileOnly`, so its POM does not list OkHttp. An app that calls
`BajutsuNet.interceptor()` brings OkHttp itself.

While you work on the library itself, or when Maven Central lists no version, include it by path
instead. The showcase does this in
[`demos/showcase/android/settings.gradle.kts`](../demos/showcase/android/settings.gradle.kts):

```kotlin
include(":bajutsu-android")
project(":bajutsu-android").projectDir = file("../../../BajutsuAndroid")
```

Then depend on the module: `debugImplementation(project(":bajutsu-android"))`. The showcase itself
declares `implementation`, because it assembles debug variants alone.

## Safety

Every receiver is **exported** with no permission. *Any* local app can send the broadcast, through
adb or as another app installed on the device. Such an app can act in three ways:

- read or write the clipboard
- move the app's location while bajutsu holds the mock-location grant
- post a notification as the app, or call the app's push handler with a payload of its own

Use the library in **test/debug builds only**. Gate the three `start` calls behind
`BuildConfig.DEBUG` or your own test flag. The calls then never run in a release build.

## Location on a real device

This section covers the location route that [BE-0481](../roadmaps/BE-0481-android-device-set-location/BE-0481-android-device-set-location.md)
added. A `setLocation` step needs no library on a local emulator. bajutsu sets the fix there through the
emulator console (`adb emu geo fix`). A real device has no console, and neither has an emulator that
adb reaches with `adb connect`. On those targets bajutsu moves the location through the app instead:

1. It grants the app the mock-location app-op:
   `adb shell appops set <package> android:mock_location allow`.
2. It sends an ordered broadcast with the coordinates as strings:
   `adb shell am broadcast -a dev.bajutsu.LOCATION -p <package> --es op set --es lat <lat> --es lon <lon>`.
3. The receiver registers the `gps` and `network` providers as test providers with
   `LocationManager.addTestProvider`, enables them, and sets the location on each.

bajutsu picks the route on the first `setLocation` of a lease. The console route needs two things:

- an `emulator-<port>` serial
- the `ro.boot.qemu` or `ro.kernel.qemu` property set to `1`

Every other target takes the in-app route.

The receiver answers with one of four result codes:

| Result | Meaning | What bajutsu reports |
|---|---|---|
| `1` | The location is set or cleared | — |
| `2` | `addTestProvider` raised `SecurityException` | The app lacks the mock-location app-op |
| `3` | A provider call raised `IllegalArgumentException` | The platform's message, from the result data |
| `0` | No receiver handled the broadcast | The app does not call `startLocation` |

The test providers may not survive the app process that registered them. They survived a
force-stop and relaunch on an API 34 emulator, but other images and devices may differ. bajutsu sends
the last location again after each launch it makes:

- a `relaunch` step
- the launch after an `installApp` step
- a crawl's reset

When the lease ends, bajutsu runs three steps:

1. It broadcasts `clear`, which removes both test providers. When the app is no longer running,
   bajutsu launches it first, because the providers outlive the process and only the app can remove them.
2. It resets the app-op with `appops set <package> android:mock_location default`.
3. It force-stops the app, as every lease's end does.

The next scenario on the device starts from the device's real location. If the first or second step goes wrong,
bajutsu logs a warning. The scenario's verdict stays as it was.

The library mocks the `gps` and `network` providers alone. It leaves the fused provider of Google
Play services unmocked. The library thus takes no Play services dependency. An app may read the
location through `FusedLocationProviderClient`. Whether that app sees the mock depends on the device
and its Play services version. Nobody has checked that behavior on hardware yet.

The library declares no `ACCESS_MOCK_LOCATION` permission. On the emulator images bajutsu tests,
`appops set` grants the app-op without it.

## Push notifications

This section covers the `push` route that
[BE-0498](../roadmaps/BE-0498-android-push-notification/BE-0498-android-push-notification.md) added.
Android has no command that hands a notification to an app. bajutsu delivers the payload through the
app instead. The scenario keeps the Apple Push Notification service (APNs) payload it uses on iOS.
bajutsu maps that payload to three fields on the machine that runs it:

| APNs payload | Android field |
|---|---|
| `aps.alert` as a string | `body` |
| `aps.alert.title` | `title` |
| `aps.alert.body` | `body` |
| every top-level key other than `aps` | an entry of `data`, a string-to-string map; a non-string value arrives as JSON text |

bajutsu drops the other `aps` keys, such as `badge` and `sound`, which have no Android counterpart.
bajutsu then sends an ordered broadcast with each field base64-encoded:

```
adb shell am broadcast -a dev.bajutsu.PUSH -p <package> --es title <b64> --es body <b64> --es data <b64(json)>
```

The receiver decodes the fields into a `BajutsuPush(title, body, data)`. What it does next depends on
how the app called `startPush`:

| Call | What the receiver does |
|---|---|
| `Bajutsu.startPush(this) { push -> … }` | calls the handler and nothing else |
| `Bajutsu.startPush(this)` | posts a local notification, or nothing when `title` and `body` are both unset |

A handler exercises the app's foreground handling. Take an app that uses Firebase Cloud Messaging
(FCM). Its test code can build a `RemoteMessage` from the `BajutsuPush` and call its own
`onMessageReceived`. The library itself never depends on Firebase. The receiver calls the handler on
the main thread. Like any broadcast receiver, the handler must return at once.

```kotlin
if (BuildConfig.DEBUG) {
    Bajutsu.startPush(this) { push -> model.lastPushTitle = push.title.orEmpty() }
}
```

A handler that throws fails the `push` step. bajutsu writes the exception's message into the run's
report verbatim. The handler receives the payload after bajutsu substitutes any `${secrets.*}` token.
**The exception message must not include the payload**.

Without a handler, the receiver posts the notification on a channel named `bajutsu`. The
notification uses the app's launcher icon. Tapping it opens the app's launch intent, with each `data`
entry as a string extra. A payload with no alert, such as a silent push, posts nothing and succeeds.
Each push posts a separate notification with its own extras, even when the app's process has died and
started again in between. A `relaunch` step force-stops the app, and Android then removes the
notifications the app had posted.

The default path needs the notification permission. The library manifest merges into release builds
and declares nothing. Declare the permission in the app's debug or test manifest:

```xml
<uses-permission android:name="android.permission.POST_NOTIFICATIONS"/>
```

Without that declaration, `pm grant` fails, and notifications stay off on API 33 and later. bajutsu
never grants the permission on its own. A scenario grants it with the `permissions` precondition:
`permissions: { notifications: grant }`. The handler path skips the check. What a handler does with
the payload is the app's decision.

The receiver answers with one of four result codes:

| Result | Meaning | What bajutsu reports |
|---|---|---|
| `1` | The handler returned, or the notification was posted | — |
| `4` | Default path, and the app's notifications are off | The `permissions` precondition to add |
| `5` | The handler threw | The handler's exception message, from the result data |
| `0` | No receiver handled the broadcast | The app does not call `startPush`, or is not running |

A broadcast reaches the receiver while the app's process runs, and at no other time. iOS can deliver
a push to an app that is not running; Android cannot through this route. bajutsu stops waiting for
the receiver after ten seconds and fails the step.

## Network capture ([BE-0283](../roadmaps/BE-0283-android-network-capture/BE-0283-android-network-capture.md))

`request` / `requestSequence` assertions observe traffic through the same in-process collector model
as iOS. When bajutsu runs a scenario with network capture, it does three things:

1. It starts a collector on the host's `127.0.0.1:<port>`.
2. It bridges the collector to the emulator with `adb reverse`.
3. It injects the collector's URL as the `BAJUTSU_COLLECTOR` intent extra.

iOS's `URLProtocol` swizzles into every `URLSession` transparently. Android has no single OS-level HTTP
hook, so the app adds one line to its OkHttp client and enables reporting once at launch:

```kotlin
import dev.bajutsu.android.BajutsuNet

// Once at launch, from the same launch-env map you already read (a no-op unless bajutsu injected a
// collector, so it is safe to call unconditionally in a test/debug build):
BajutsuNet.configure(launchEnv)

// On the OkHttpClient the app under test builds:
val client = OkHttpClient.Builder()
    .addInterceptor(BajutsuNet.interceptor())
    .build()
```

The interceptor is inert until `configure` finds `BAJUTSU_COLLECTOR`. Once enabled, it POSTs each
completed exchange to the collector as JSON matching bajutsu's `NetworkExchange`. The POST goes over a
separate client, so the report is never itself intercepted. OkHttp is a `compileOnly` dependency here,
and the app brings its own version.

The interceptor never reads a response body ahead of the app, so a streaming or long-poll response
reaches the app as it would without bajutsu. The
[Android app contract](../docs/reference/scenario/network.md#the-android-app-contract) states when an
exchange is reported and what its `responseBody` holds.

The [`jvm-test`](jvm-test) project checks this on a plain JVM, without an Android SDK:

```bash
demos/showcase/android/gradlew -p BajutsuAndroid/jvm-test test
```

**Test/debug only.** The interceptor records headers and bodies. Gate the `configure` call behind a
debug flag, as shown above. Also configure bajutsu's `redact` to mask secrets in the written evidence
(`network.json`). [BajutsuKit's Safety note](../BajutsuKit/README.md#safety) states the same caveat for
iOS.

**Cleartext exception required.** `BAJUTSU_COLLECTOR` is a plain-HTTP `127.0.0.1` URL. Android
(API 28+) blocks cleartext traffic by default, unlike iOS, which exempts loopback from App Transport
Security (ATS).

Add a `network_security_config` cleartext exception for `127.0.0.1` to your test/debug build. The
pattern is in `demos/showcase/android/*/src/main/res/xml/network_security_config.xml`. Without the
exception, the interceptor's report POST fails with
`CLEARTEXT communication to 127.0.0.1 not permitted`. The failure is logged but otherwise silent, so no
exchange ever reaches the collector.

## WebView debugging

A scenario's `web:` block reads and taps inside a WebView that the app embeds
([BE-0482](../roadmaps/BE-0482-android-webview-cdp/BE-0482-android-webview-cdp.md)). On Android, bajutsu
reaches the page over the Chrome DevTools Protocol (CDP). With debugging enabled, each WebView
listens on a local socket, `webview_devtools_remote_<pid>`. bajutsu forwards that socket with `adb`
for the length of the block. The app needs no server of its own. It turns debugging on with one
call from `Application.onCreate`, before it creates any WebView:

```kotlin
class MyApp : Application() {
    override fun onCreate() {
        super.onCreate()
        if (BuildConfig.DEBUG) {
            Bajutsu.enableWebViewDebugging(this)
        }
    }
}
```

Calling it right before the app creates its first WebView works too. The call loads the WebView
provider, so an app whose WebViews sit on one screen can defer that cost to the screen. Deferring it
also keeps an update to the WebView package from relaunching an activity mid-scenario in a test that
never opens a WebView. The bajutsu showcase apps call it there for that reason.

`enableWebViewDebugging` turns debugging on when the app is debuggable, and does nothing otherwise.
Every debug build type sets `android:debuggable`. A release build that calls the helper by mistake
thus opens no socket. The check matters. While debugging is on, any process on the device can
connect to the socket. That process can read or drive every page the app shows, cookies and
form input included. The function returns whether it enabled debugging.

An app that runs its WebViews in a separate `android:process` calls the helper in that process
alone. `Application.onCreate` runs in every process, and the call loads WebView. Loading WebView
takes a data-directory lock per process. Android 9 (API 28) and later refuse to share that lock
between two processes.

Without the call, bajutsu fails the `web:` block with a reason that names the helper. The scenario side is in [scenarios](../docs/reference/scenario/steps-app-device.md).

## Coverage

The clipboard support covers set, get, and clear on the app's primary clip. `get` reads the first clip
item coerced to text. Non-text clip content (images, intents) is out of scope.

The location support covers the `gps` and `network` providers. The fused provider is out of scope.

Network capture sees **OkHttp-originated HTTP(S)** traffic alone. This is the same bounded scope as
iOS's `URLSession`-only capture. The following are out of scope:

- Traffic through `HttpURLConnection` directly
- Traffic through a different HTTP client
- Traffic through a `WebView`, which needs its own follow-up, as it did on iOS
