# BajutsuAndroidUIAutomatorServer — resident UI Automator server

BajutsuAndroidUIAutomatorServer is a self-contained UI Automator instrumentation. bajutsu installs it
on the target device. There it answers screen reads over a local socket. The server keeps one
`UiAutomation` connection alive for the whole run.

The server exists to remove a startup cost. `adb exec-out uiautomator dump` pays that cost on every
invocation, about 2.4 s each at any tree size. It makes the Android adb backend read about ten times
slower than iOS. See the roadmap item
[BE-0245](../roadmaps/BE-0245-adb-resident-uiautomator-server/BE-0245-adb-resident-uiautomator-server.md).

## How it differs from BajutsuAndroid

[`BajutsuAndroid`](../BajutsuAndroid/) is an **app-embedded** library, the Android peer of
BajutsuKit. An app under test includes it by Gradle path. Some capabilities, such as the clipboard
([BE-0233](../roadmaps/BE-0233-adb-clipboard-fidelity/BE-0233-adb-clipboard-fidelity.md)), exist inside the app process alone. The library gives bajutsu access to them.

This server is the opposite, an **app-independent** instrumentation. bajutsu installs and drives it
itself, the way Appium's UiAutomator2 server works. It has no UI and embeds into no app. It reads
whatever app is on screen. For that reason it lives in its own Gradle project, not in an app's build.

## Shape

- The server is an `androidTest` instrumentation. `am instrument -w` runs a single blocking `@Test`
  (`ResidentServerTest.serve`) that never returns. The test opens a socket and serves for as long as
  the instrumentation runs. The `UiAutomation` connection thus stays warm.
- The transport is a hand-rolled HTTP/1.1 over a raw `ServerSocket` bound to loopback (port 6790).
  It has no HTTP or JSON dependency. The server answers a small, fixed set of paths.
- Loopback on a device is open to every app installed on it, so the server authenticates each
  exchange. Bajutsu makes a secret for each launch and passes it as the `bajutsuChannelToken`
  instrumentation argument. Each request carries an HMAC-SHA256 signature over its method, target,
  nonce, and body, and the server signs each answer over that nonce. The secret never crosses the
  socket. The server answers `401` to a request without a valid signature, and it does not start
  without the argument. `GET /health` alone answers an unsigned request, with the protocol number.
- `GET /source` returns the window hierarchy in the `AccessibilityNodeInfoDumper` format that
  bajutsu's `parse_hierarchy` already parses. The XML comes from `UiDevice.dumpWindowHierarchy()`.
  When that call cannot serialize the screen's text, the server walks the accessibility nodes
  itself and writes a `.` for each character XML forbids.
- `POST /act` injects a tap, long press, or double tap on the element the host names by identity,
  never by coordinate: the server re-finds it and reads its bounds just before it injects. A
  gesture the server saw publish an accessibility event is answered with that event and the tree it
  dumped afterwards, which answers the host's next read. When that dump fails, the reply still
  names the event, with a bare `ok` in place of the tree.
  Every other landed gesture, and a request with `tree=0`, gets a bare `ok` alone.
- `POST /keys` types text into the focused editable field as key events, a password field included.
  The text arrives as a base64 request body. The reply names the field's text-change event when the
  server saw one. A focused node that is not editable gets `412`, with nothing injected.
- `POST /type` enters text into the field that holds input focus, for text that
  `adb shell input text` cannot carry. The text arrives as a base64 request body, and the server
  applies it with `ACTION_SET_TEXT`.
- Both text paths type only into an editable node that reports itself focused. The accessibility
  cache can still name the previous field after a tap, so the server never types into an editable
  node without focus. When the focus budget runs out with only such a node found, or with nothing
  focused at all, the server answers `409`.

### Window difference reconciled in Python

`dumpWindowHierarchy()` traverses every window. Its XML thus also carries the SystemUI status bar.
The bar adds 29 nodes of clock, Wi-Fi, battery, and notification icons. The platform `uiautomator dump` scopes
to the active window and omits them. The app content is identical.

`bajutsu.common.backend_cli.adb_resident.narrowed_root` drops each SystemUI decor window. Both paths
then yield the same Elements. Unit 2 of the roadmap item requires this equivalence.

Before dropping a SystemUI window, `narrowed_root` reads a heads-up notification from it. It
takes the frame, title, and text. The adb driver uses that reading to swipe a banner away before a
gesture it covers
([BE-0496](../roadmaps/BE-0496-android-heads-up-notification-dismiss/BE-0496-android-heads-up-notification-dismiss.md)).
The `uiautomator dump` fallback never carries a SystemUI window. The banner guard needs this server.

### Python side

The Python side reaches this socket through three pieces:

- `adb forward`
- the `fetch_hierarchy` wiring
- a lifecycle tied to the device lease

That code lives in
[`bajutsu/common/backend_cli/adb_resident/`](../bajutsu/common/backend_cli/adb_resident/). The
Android environment wires it into the device lease ([BE-0245](../roadmaps/BE-0245-adb-resident-uiautomator-server/BE-0245-adb-resident-uiautomator-server.md)).

The adb backend uses the server when it finds both Android Package Kit (APK) files. They come from
the build in the checkout or from `driver.runner.apkDir`. With no APKs and no `apkDir`, it reads via
`uiautomator dump`. A named `apkDir` that lacks either APK stops the run. Set
`BAJUTSU_ADB_RESIDENT=0` to keep the server off.

## Build

```bash
make -C BajutsuAndroidUIAutomatorServer build   # host APK + instrumentation (androidTest) APK
```

The build is not part of `make check`, because the Python gate builds no Kotlin. It goes through the
committed `./gradlew`. A fresh clone thus needs no system-installed Gradle. It needs the Android
Software Development Kit (SDK) alone.

## Download a prebuilt server

A [runner release](https://github.com/bajutsu-e2e/bajutsu/releases) carries both APKs. With them,
you need neither an Android SDK build nor a checkout of this directory. A runner release is a GitHub Release
whose tag starts with `runner-`.

Download the archive and its checksum file with the GitHub command-line tool, `gh`. First, find the
newest `runner-` tag:

```bash
gh release list --repo bajutsu-e2e/bajutsu --limit 100
```

Then download both Android files into a `runners` directory beside your config file:

```bash
gh release download <tag> --repo bajutsu-e2e/bajutsu --pattern 'bajutsu-runner-android-*' --dir runners
```

You can also download the two files from the release page in a browser. Check the archive against
its checksum. The output ends in `OK` when the archive is intact:

```bash
(cd runners && shasum -a 256 -c bajutsu-runner-android-<date>-<commit>.zip.sha256)
```

Unpack the archive, replacing any older copy:

```bash
unzip -o runners/bajutsu-runner-android-<date>-<commit>.zip -d runners
```

Name the unpacked directory in your target. A relative path resolves against the config file:

```yaml
targets:
  my-app:
    platform: android
    subject: { id: com.example.app }
    driver:
      runner: { apkDir: runners/bajutsu-runner-android }
```

The server and your Bajutsu must speak the same
[protocol number](../docs/internals/drivers.md). On a mismatch the run stops. Each
release's notes state the protocol number of both runners. Pick a release whose number matches, or
update Bajutsu. The
[configuration reference](../docs/reference/config.md) describes `apkDir` in
full.

## Measuring a slow read

These steps measure one `GET /source` on a screen that never goes idle. They show where its time
went. The worst case is a screen that publishes accessibility events less than half a second apart.
There, `UiDevice.waitForIdle()` waits for its full bound. Before the wait budget existed, one read
on this screen took 120.9 seconds. The emulator ran Application Programming Interface (API) level 34.

You need a built server, its two APKs installed, and one booted emulator or device. Bajutsu installs
the APKs itself during a run, so you can skip the install after any Android run.

1. Open the Clock app's Stopwatch tab, and start the stopwatch. The display updates about ten times
   per second.

2. Start the server with a secret of your choice, here `measure`. The command stays attached, so
   run it in its own terminal.

   ```bash
   adb shell am instrument -w -e class dev.bajutsu.android.server.ResidentServerTest#serve -e bajutsuChannelToken measure dev.bajutsu.android.server.test/androidx.test.runner.AndroidJUnitRunner
   ```

3. Forward the server's port.

   ```bash
   adb forward tcp:6790 tcp:6790
   ```

4. Time one signed read with the same secret. An answer in about 3.6 seconds shows the budget
   holding. The read timeout on the computer side is 5 seconds.

   ```bash
   uv run python -c "import time; from bajutsu.common.backend_cli import adb_resident as r; t = time.monotonic(); r.fetch_source(6790, token='measure'); print(f'{time.monotonic() - t:.1f}s')"
   ```

5. Read where the time went. The `source waits` line lists each stage.

   ```bash
   adb logcat -d -s BajutsuResidentServer:D
   ```

   ```text
   source waits: idle=1074ms dump=2140ms idle=330ms dump=25ms total=3570ms budget=3500ms
   ```

6. Clean up.

   ```bash
   adb forward --remove tcp:6790
   ```

   ```bash
   adb shell am force-stop dev.bajutsu.android.server
   ```

`tests/test_adb_resident_budgets.py` keeps these waits inside the Python timeouts. It runs on every
`make check`, with no device. The numbers themselves live in
[`bajutsu/common/backend_cli/adb_resident/budgets.py`](../bajutsu/common/backend_cli/adb_resident/budgets.py).
