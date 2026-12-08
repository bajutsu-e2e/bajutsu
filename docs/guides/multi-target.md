# Drive several targets in one scenario

Drive an iOS app and a web page in one scenario, or two apps on two devices. Pass a value from one target to another. Get one verdict for the whole run. This guide is the task walkthrough. [Multi-target scenarios](../reference/scenario/multi-target.md) owns the exact semantics of every key.

Source: [`bajutsu/common/scenario/models/scenario/_targets.py`](../../bajutsu/common/scenario/models/scenario/_targets.py).
Also [`bajutsu/common/orchestrator/loop/target_roster.py`](../../bajutsu/common/orchestrator/loop/target_roster.py).
Also [`bajutsu/common/runner/pipeline.py`](../../bajutsu/common/runner/pipeline.py).
Also [`bajutsu/common/orchestrator/loop/_step_runner.py`](../../bajutsu/common/orchestrator/loop/_step_runner.py) and [`demos/showcase/scenarios/`](../../demos/showcase/scenarios/).

## Prerequisites

- One config that declares every environment as its own `targets.<name>`. See [config reference](../reference/config.md).
- A device or browser for each target. The iOS leg needs a booted Simulator on macOS. A web target needs its page served.
- A scenario that works against each target alone. See [first scenario](../start/first-scenario.md).

## 1. Declare one config target per environment

Each environment keeps its own `platform` and `subject`. This excerpt of the [showcase config](../../demos/showcase/showcase.config.yaml) shows an iOS target and a web target:

```yaml
targets:
  showcase-swiftui:
    platform: ios
    subject:
      id: com.bajutsu.showcase.ios.swiftui
      path: ios/swiftui/build/dd/Build/Products/Debug-iphonesimulator/BajutsuShowcaseSwiftUI.app
  web:
    platform: web
    subject:
      url: "http://127.0.0.1:8789/index.html"
```

The platform picks the actuator: `ios` to XCUITest, `web` to Playwright ([CLI reference](../reference/cli.md#shared-flags)).

## 2. Declare the targets in the scenario

List the names under `targets`. Name the first one as `primaryTarget` when most steps run there. The primary must be the first name ([`_targets.py`](../../bajutsu/common/scenario/models/scenario/_targets.py)).

```yaml
- name: search narrows the iOS catalog while the web counter increments independently
  tags: [multi-target]
  targets: [showcase-swiftui, web]
```

Every bare-name target leases a device and launches before the first step. All targets tear down together after the last phase ([`pipeline.py`](../../bajutsu/common/runner/pipeline.py)).

## 3. Route each step

With two or more targets, a step names its `target`. The step must declare it, unless `primaryTarget` supplies the default ([`_targets.py`](../../bajutsu/common/scenario/models/scenario/_targets.py)).

```yaml
steps:
  - target: showcase-swiftui
    type: { text: "Horse 3", into: { id: search.field } }
  - target: web
    tap: { id: counter.increment }
```

Three shortcuts spare you the repeated `target`. See [Setting a target for many steps](../reference/scenario/multi-target.md#setting-a-target-for-many-steps):

- A target group names the target once for a run of steps.
- `use` with a `target` stamps a component's steps. The demo calls a file-scoped `web-sign-in` component this way.
- `setPrimaryTarget` moves the default for every later step.

## 4. Pass a value across targets

One `vars` map serves every target ([`_step_runner.py`](../../bajutsu/common/orchestrator/loop/_step_runner.py)). `extract` on one target's step stores a value. A step or `expect` entry on another target reads it as `${vars.x}`. See [`extract`](../reference/scenario/control-flow.md) for the properties it reads.

From [`cross_platform_search.yaml`](../../demos/showcase/scenarios/cross_platform_search.yaml), the iOS and Android showcase twins:

```yaml
- target: showcase-swiftui
  wait: { for: { id: search.row.3 }, timeout: 5 }
  extract:
    iosCount: { sel: { id: search.count } }
# ... the same search on showcase-compose ...
expect:
  - target: showcase-compose
    value: { sel: { id: search.count }, equals: "${vars.iosCount}" }
```

The `expect` entry is the verdict. The Android count must equal the value read on iOS.

## 5. Assert on each target

A top-level `expect` entry takes a `target`. No other assertion does ([reference](../reference/scenario/multi-target.md#when-target-is-required)). The web and iOS demo asserts one fact per side:

```yaml
expect:
  - target: showcase-swiftui
    count: { sel: { idMatches: "search.row.*" }, equals: 1 }
  - target: web
    value: { sel: { id: counter.value }, equals: "2" }
```

The two sides of [`cross_platform_app_web.yaml`](../../demos/showcase/scenarios/cross_platform_app_web.yaml) share no backend. Each asserts its own fact, and the run still has one verdict.

## 6. Run it

A scenario that declares `targets` needs no `--target`. Pass the config and the scenario ([`run` options](../reference/generated/cli.md#bajutsu-run)):

```bash
bajutsu run --scenario demos/showcase/scenarios/cross_platform_app_web.yaml \
  --config demos/showcase/showcase.config.yaml --udid booted
```

The showcase wraps this in one lane that builds the app and serves the web demo. Then it waits for the page and runs the scenario ([`Makefile`](../../demos/showcase/Makefile)):

```bash
make -C demos/showcase e2e-multi-target-web
```

The `multi-target` tag keeps these scenarios out of the single-platform bulk lanes. Each lane's `--exclude` list names the tag.

## 7. Find the evidence per target

With two or more targets, each target's evidence nests in a subdirectory named for it. The primary gets one too. [Run outputs](../reference/outputs.md) lists the files.

```text
runs/<runId>/00-cross_platform_app_web/
  showcase-swiftui/step0/after.png
  web/step4/after.png
```

[`pipeline.py`](../../bajutsu/common/runner/pipeline.py) builds the path as `<sid>/<target>`. The manifest lists one device row per target under `target_devices`. Each step records its target.

## 8. Put two builds on one device

For an update test, declare a device group: a nested list of targets that share one device. The backend must declare `deviceGroup`. The first name is the primary. Later members start uninstalled. [`device_group_update.yaml`](../../demos/showcase/scenarios/device_group_update.yaml) saves a note on the previous build and installs the current one over it:

```yaml
targets: [[showcase-swiftui-previous, showcase-swiftui]]
primaryTarget: showcase-swiftui-previous
steps:
  - tap: { id: saved.save }
  - installApp: { from: showcase-swiftui }
  - setPrimaryTarget: { target: showcase-swiftui }
  - foreground: {}
```

For two different apps, list the companion under `installs`. It then starts beside the primary.

[`device_group_companion.yaml`](../../demos/showcase/scenarios/device_group_companion.yaml) reads a counter in the companion with `extract`. It then types `Horse ${vars.count}` into the primary. Every hop is an explicit `foreground` step.

The iOS lane is `make -C demos/showcase e2e-device-group`.
The Android lane is `make -C demos/showcase/android e2e-device-group`.

## Common pitfalls

| Symptom | Cause and fix |
|---|---|
| `target is required — the scenario declares 2 targets` | A step or `expect` entry omitted `target` and no `primaryTarget` exists. Name the target or set `primaryTarget` ([`_targets.py`](../../bajutsu/common/scenario/models/scenario/_targets.py)). |
| `target ... is not one of the scenario's declared targets` | The name is missing from `targets`, or misspelled. Declare it in the scenario. |
| `primaryTarget ... must be the first entry of targets` | Reorder `targets` so the primary comes first. |
| A web step fails on launch settings | A browser has no launch environment. Set `runsOn.ignoredSettings.launchEnv` on the web target, as the showcase config does. |
| `target 'x' is not installed yet` | A device-group member was addressed before an `installApp` step installed it, or after a build replaced it. |
| Both legs pass but the run fails | One verdict covers the scenario. The first failing step ends its phase, whatever its target. |
| `${vars.x}` fails to resolve | The `extract` step has not run yet. Order the extracting step before the step or `expect` entry that reads it. |
