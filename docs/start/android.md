# Android emulator

This page lists the extra prerequisites and commands to run the showcase app on an Android
emulator. The Android backend drives the device through adb. The steps build an APK. Then they run
scenarios against the attached emulator. The web path in the [quickstart](quickstart.md) needs none of this.

## Prerequisites

- A JDK 17 and the Android SDK ([demo README](../../demos/showcase/android/README.md)). The repository
  commits the Gradle wrapper, so you need no separate Gradle install.
- `adb` on `PATH`, and a running emulator ([`adb` driver](../../bajutsu/common/drivers/adb/)).
- [uv](https://docs.astral.sh/uv/), as in the quickstart.

## Steps

1. Install the Python dependencies from the repository root.

    ```bash
    uv sync
    ```

2. Build the showcase app. [`compose-build`](../../demos/showcase/android/Makefile) builds the Compose product with identifiers.

    ```bash
    make -C demos/showcase/android compose-build
    ```

    The APK file is `compose-a11y-debug.apk`. Its Gradle output folder is the `subject.path` of
    the [`showcase-compose`](../../demos/showcase/showcase.config.yaml) target.

3. Start an emulator and check that `adb` sees it.

    ```bash
    adb devices
    ```

4. Run one scenario. `--udid booted` selects the first ready device ([`resolve_serial`](../../bajutsu/common/backend_cli/adb/_functions.py)).

    ```bash
    uv run bajutsu run --scenario demos/showcase/scenarios/smoke.yaml \
      --target showcase-compose --udid booted --backend android \
      --config demos/showcase/showcase.config.yaml
    ```

    It ends with the same `PASS  <path>/runs/<run-id>/manifest.json` line as the web run, and
    `FAIL` with exit code 1 on an error ([exit codes](../reference/outputs.md#exit-codes)).

5. Grade the app's accessibility identifiers. See
   [onboard your app](onboard-your-app.md#read-the-doctor-score).

    ```bash
    uv run bajutsu doctor --target showcase-compose --backend android --udid booted \
      --config demos/showcase/showcase.config.yaml
    ```

## Variants

Each target lives in the [Android Makefile](../../demos/showcase/android/Makefile).

| Make target | Builds |
|---|---|
| `compose-build` | Compose app with identifiers |
| `compose-noax-build` | Compose app with no identifiers |
| `views-build` | Views app with identifiers |
| `views-noax-build` | Views app with no identifiers |
| `build-all` | all four |

[`make -C demos/showcase/android e2e`](../../demos/showcase/android/Makefile) builds both toolkits and runs the whole lane with `adb root`.

## Draft from source with Claude Code

`record` needs a running app. Before the app runs, a coding agent can draft from its source instead. Copy Bajutsu's Claude Code skill into the app's repository, then ask Claude Code to draft scenarios.

```bash
uv run bajutsu skill install   # writes .claude/skills/bajutsu-scenario-author/
```

The [skill](../../bajutsu/scenario_author_skill/SKILL.md) reads each `android:id` value. It also reads each Compose test tag that the app exposes as a resource id. It drafts from those identifiers alone.
When a goal needs an element with no identifier, it reports the one to add. It never guesses a selector.
It then checks the draft with four commands that need no device.
They are `lint`, `audit`, `trace --explain`, and `doctor --capabilities-only`.

A draft that passes is well-formed, not yet passing.
A `bajutsu doctor` probe and a first `bajutsu run` decide that. See [skill install](../reference/cli-rerun-skill.md#skill-install) and [AI authoring](../guides/ai-authoring.md#draft-from-source-with-claude-code).

## References

- [`demos/showcase/android/Makefile`](../../demos/showcase/android/Makefile)
- [`bajutsu/common/drivers/adb/`](../../bajutsu/common/drivers/adb/)
- [`bajutsu/run/cli.py`](../../bajutsu/run/cli.py)
- [`demos/showcase/showcase.config.yaml`](../../demos/showcase/showcase.config.yaml)
- [`bajutsu/cli/commands/skill.py`](../../bajutsu/cli/commands/skill.py)
