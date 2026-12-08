# Android emulator

This page lists the extra prerequisites and commands to run the showcase app on an Android
emulator. The Android backend drives the device through adb. The steps build an APK and run
scenarios against the attached emulator. The web path in the [quickstart](quickstart.md) needs none of this.

## Prerequisites

- A JDK, version 17 or newer, and the Android SDK. The Gradle wrapper is committed, so no separate
  Gradle install is needed.
- `adb` on `PATH`, and a running emulator. Use an API 33 or newer image so the notification
  permission prompt appears.
- [uv](https://docs.astral.sh/uv/), as in the quickstart.

## Steps

1. Install the Python dependencies from the repository root.

    ```bash
    uv sync
    ```

2. Build the showcase app. This builds the Compose product with identifiers.

    ```bash
    make -C demos/showcase/android compose-build
    ```

    The APK is named `compose-a11y-debug.apk`. Its Gradle output folder is the `subject.path` of
    the `showcase-compose` target.

3. Start an emulator and check that `adb` sees it.

    ```bash
    adb devices
    ```

4. Run one scenario. `--udid booted` selects the first ready device.

    ```bash
    uv run bajutsu run --scenario demos/showcase/scenarios/smoke.yaml \
      --target showcase-compose --udid booted --backend android \
      --config demos/showcase/showcase.config.yaml
    ```

    It ends with the same `PASS  <path>/runs/<run-id>/manifest.json` line as the web run, and
    `FAIL` with exit code 1 on a failure.

5. Grade the app's accessibility identifiers. See
   [onboard your app](onboard-your-app.md#read-the-doctor-score).

    ```bash
    uv run bajutsu doctor --target showcase-compose --backend android --udid booted \
      --config demos/showcase/showcase.config.yaml
    ```

## Variants

| Make target | Builds |
|---|---|
| `compose-build` | Compose app with identifiers |
| `compose-noax-build` | Compose app with no identifiers |
| `views-build` | Views app with identifiers |
| `views-noax-build` | Views app with no identifiers |
| `build-all` | all four |

`make -C demos/showcase/android e2e` builds both toolkits and runs the whole lane with `adb root`.
