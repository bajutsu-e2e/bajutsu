# iOS Simulator

This page lists the extra prerequisites and commands to run the showcase app on the iOS Simulator.
It needs macOS. The iOS backend drives the app through an XCUITest runner. The steps build the
app and the runner before the run. The web path in the [quickstart](quickstart.md) needs none of this.

## Prerequisites

- macOS with Xcode, which provides `xcodebuild` and `xcrun`.
- [XcodeGen](https://github.com/yonaskolb/XcodeGen), which generates the showcase `.xcodeproj`.
- [uv](https://docs.astral.sh/uv/), as in the quickstart. The iOS backend needs no pip extra ([`pyproject.toml`](../../pyproject.toml)).
- A booted iOS Simulator. The demo Makefile reads the booted device from `xcrun simctl list devices booted` ([`SIM`](../../demos/showcase/Makefile)).

## Steps

1. Install the tools. `make deps` installs what the iOS backend needs. It then runs
   `brew bundle` for XcodeGen when Homebrew is present ([`deps`](../../Makefile)).

    ```bash
    make deps
    make deps-check   # prints ok or MISSING for xcodebuild, xcodegen, and xcrun
    ```

2. Boot a Simulator and leave it running.
3. Build the XCUITest runner ([`runner-build`](../../demos/showcase/Makefile)). One app-agnostic runner can drive any installed app.

    ```bash
    make -C demos/showcase runner-build
    ```

4. Build the showcase app. The SwiftUI build lands where the [`showcase-swiftui`](../../demos/showcase/showcase.config.yaml) target's
   `subject.path` expects it.

    ```bash
    make -C demos/showcase swiftui-build
    ```

5. Run the showcase scenarios on the booted Simulator. This target builds the app and the runner
   first ([`run-swiftui`](../../demos/showcase/Makefile)), so steps 3 and 4 are optional.

    ```bash
    make -C demos/showcase run-swiftui
    ```

    It ends with the same `PASS  <path>/runs/<run-id>/manifest.json` line as the web run, and
    `FAIL` with exit code 1 on an error ([exit codes](../reference/outputs.md#exit-codes)).

6. Run one scenario directly. Always pass the showcase config.

    ```bash
    uv run bajutsu run --target showcase-swiftui --backend ios \
      --scenario demos/showcase/scenarios/modals.yaml \
      --config demos/showcase/showcase.config.yaml
    ```

7. Grade the app's accessibility identifiers. The [Makefile](../../demos/showcase/Makefile) runs it on the identified app and on
   the build with no identifiers. See [onboard your app](onboard-your-app.md#read-the-doctor-score).

    ```bash
    make -C demos/showcase doctor
    ```

## Variants

Each target lives in the [showcase Makefile](../../demos/showcase/Makefile).

| Make target | Runs |
|---|---|
| `run-swiftui` | the SwiftUI app with identifiers |
| `run-uikit` | the UIKit app with identifiers |
| `run-swiftui-noax` | the SwiftUI app with no identifiers, by visible label |
| `run-uikit-noax` | the UIKit app with no identifiers, by visible label |

## A Simulator outside the default device set

Plain `xcrun simctl` and `xcodebuild -destination id=` look in the default device set alone. Two
environment variables point a run at a Simulator in another set. Unset, both change nothing.

| Variable | Effect |
|---|---|
| `BAJUTSU_SIMCTL` | The command run in place of `xcrun simctl`, split like a shell line. It must end in a `simctl` word, for example a wrapper that adds the set ([`simctl/_functions.py`](../../bajutsu/common/backend_cli/simctl/_functions.py)). |
| `BAJUTSU_SIMULATOR_DEVICE_SET` | The device set's path. The runner's `xcodebuild` looks the `--udid` up there ([`xcuitest/_functions.py`](../../bajutsu/common/platform_lifecycle/environments/xcuitest/_functions.py)). |

## Warm runner reuse across scenarios

One `bajutsu run` keeps the XCUITest runner resident between scenarios. The runner stays up, and the app alone relaunches. After twenty-five warm reuses, the next scenario starts a fresh runner. That boundary costs about 3.5 seconds more. A soak of 57 consecutive reuses on a quiet Simulator ran without a runner exit.

| Variable | Effect |
|---|---|
| `BAJUTSU_XCUITEST_MAX_WARM_REUSES` | The warm reuses allowed before a fresh runner starts. The default is 25. A lower value suits a busy machine, and `0` starts a fresh runner for every scenario. A blank or malformed value reads as the default ([`xcuitest/_functions.py`](../../bajutsu/common/platform_lifecycle/environments/xcuitest/_functions.py)). |

Suppose the runner exits mid-scenario. The pipeline then leases a fresh device and re-runs that scenario once (`BAJUTSU_CRASH_RETRIES`).

## Draft from source with Claude Code

`record` needs a running app. Before the app runs, a coding agent can draft from its source instead. Copy Bajutsu's Claude Code skill into the app's repository, then ask Claude Code to draft scenarios.

```bash
uv run bajutsu skill install   # writes .claude/skills/bajutsu-scenario-author/
```

The [skill](../../bajutsu/scenario_author_skill/SKILL.md) reads each `accessibilityIdentifier` value in the Swift source. It drafts from those identifiers alone.
When a goal needs an element with no identifier, it reports the one to add. It never guesses a selector.
It then checks the draft with four commands that need no device.
They are `lint`, `audit`, `trace --explain`, and `doctor --capabilities-only`.

A draft that passes is well-formed, not yet passing.
A `bajutsu doctor` probe and a first `bajutsu run` decide that. See [skill install](../reference/cli-rerun-skill.md#skill-install) and [AI authoring](../guides/ai-authoring.md#draft-from-source-with-claude-code).

## References

- [`demos/showcase/Makefile`](../../demos/showcase/Makefile)
- [`bajutsu/common/backend_cli/simctl/_functions.py`](../../bajutsu/common/backend_cli/simctl/_functions.py)
- [`Makefile`](../../Makefile)
- [`bajutsu/common/drivers/xcuitest/`](../../bajutsu/common/drivers/xcuitest/)
- [`bajutsu/run/cli.py`](../../bajutsu/run/cli.py)
- [`demos/showcase/showcase.config.yaml`](../../demos/showcase/showcase.config.yaml)
- [`bajutsu/cli/commands/skill.py`](../../bajutsu/cli/commands/skill.py)
