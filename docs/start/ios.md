# iOS Simulator

This page lists the extra prerequisites and commands to run the showcase app on the iOS Simulator.
It needs macOS. The iOS backend drives the app through an XCUITest runner. The steps build the
app and the runner before the run. The web path in the [quickstart](quickstart.md) needs none of this.

## Prerequisites

- macOS with Xcode, which provides `xcodebuild` and `xcrun`.
- [XcodeGen](https://github.com/yonaskolb/XcodeGen), which generates the showcase `.xcodeproj`.
- [uv](https://docs.astral.sh/uv/), as in the quickstart. The iOS backend needs no pip extra.
- A booted iOS Simulator. The demo Makefile reads the booted device from `xcrun simctl list devices booted`.

## Steps

1. Install the tools. `make deps` installs what the iOS backend needs. It then runs
   `brew bundle` for XcodeGen when Homebrew is present.

    ```bash
    make deps
    make deps-check   # prints ok or MISSING for xcodebuild, xcodegen, and xcrun
    ```

2. Boot a Simulator and leave it running.
3. Build the XCUITest runner. One app-agnostic runner can drive any installed app.

    ```bash
    make -C demos/showcase runner-build
    ```

4. Build the showcase app. The SwiftUI build lands where the `showcase-swiftui` target's
   `subject.path` expects it.

    ```bash
    make -C demos/showcase swiftui-build
    ```

5. Run the showcase scenarios on the booted Simulator. This target builds the app and the runner
   first, so steps 3 and 4 are optional.

    ```bash
    make -C demos/showcase run-swiftui
    ```

    It ends with the same `PASS  <path>/runs/<run-id>/manifest.json` line as the web run, and
    `FAIL` with exit code 1 on a failure.

6. Run one scenario directly. Always pass the showcase config.

    ```bash
    uv run bajutsu run --target showcase-swiftui --backend ios \
      --scenario demos/showcase/scenarios/modals.yaml \
      --config demos/showcase/showcase.config.yaml
    ```

7. Grade the app's accessibility identifiers. The Makefile runs it on the identified app and on
   the build with no identifiers. See [onboard your app](onboard-your-app.md#read-the-doctor-score).

    ```bash
    make -C demos/showcase doctor
    ```

## Variants

| Make target | Runs |
|---|---|
| `run-swiftui` | the SwiftUI app with identifiers |
| `run-uikit` | the UIKit app with identifiers |
| `run-swiftui-noax` | the SwiftUI app with no identifiers, by visible label |
| `run-uikit-noax` | the UIKit app with no identifiers, by visible label |
