**English** · [日本語](BE-0452-target-config-restructure-ja.md)

# BE-0452 — Reorganize target settings by purpose, and declare each target's runtime environment

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0452](BE-0452-target-config-restructure.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0452") |
| Implementing PR | [#2191](https://github.com/bajutsu-e2e/bajutsu/pull/2191) (Units 1–3), [#2193](https://github.com/bajutsu-e2e/bajutsu/pull/2193) (Unit 4), [#2194](https://github.com/bajutsu-e2e/bajutsu/pull/2194) (Unit 5), [#2195](https://github.com/bajutsu-e2e/bajutsu/pull/2195) (Units 6–7), [#2196](https://github.com/bajutsu-e2e/bajutsu/pull/2196) (Units 8–9), [#2200](https://github.com/bajutsu-e2e/bajutsu/pull/2200) (Units 10–12), [#2201](https://github.com/bajutsu-e2e/bajutsu/pull/2201) (Unit 13) |
| Topic | Driver & backend architecture |
| Related | [BE-0126](../BE-0126-per-platform-effective-config/BE-0126-per-platform-effective-config.md), [BE-0358](../BE-0358-device-os-as-a-first-class-fact/BE-0358-device-os-as-a-first-class-fact.md), [BE-0228](../BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation.md), [BE-0076](../BE-0076-web-cross-browser-engines/BE-0076-web-cross-browser-engines.md), [BE-0392](../BE-0392-scenario-before-after-hooks/BE-0392-scenario-before-after-hooks.md), [BE-0236](../BE-0236-device-cloud-provider-abstraction/BE-0236-device-cloud-provider-abstraction.md), [BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch.md), [BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md), [BE-0447](../BE-0447-install-app-step/BE-0447-install-app-step.md), [BE-0320](../BE-0320-ios-system-alert-locale-determinism/BE-0320-ios-system-alert-locale-determinism.md) |
<!-- /BE-METADATA -->

## Introduction

A target under `targets.<name>` is a flat list of over forty keys today. Keys for every platform
sit side by side: `browser` and `deviceMode` are read by the web backend alone, `nativeZ` by
Android alone, and `bundleId` and `xcuitest` by iOS alone. The schema does not know which keys
belong to which platform, and no key can state which device or operating system (OS) a target
expects.

This item replaces the flat list with eleven keys. Each key covers one purpose. For example, `app`
covers the app under test, `runsOn` the device it runs on, and `driver` how Bajutsu drives it.
The value of `platform` decides the shape of four of them: `app`, `runsOn`, `driver`, and `run`,
which gains fields on iOS. The other seven, `platform` among them, keep one shape across platforms.

`runsOn` states the environments a target runs in: device, OS, and browser. A scenario can state
its own `runsOn` under `preconditions`, and the scenario's value takes precedence over the
target's.

A list (of models, AVDs, or browser engines), or a version range bounded on both sides, asks for one
run per value or per major version. A run that no available device can take fails. A scenario whose
open condition, such as `>=18`, no available device meets is recorded as not applicable instead of
being run.

The change drops backward compatibility on purpose: an old config fails to load and names the key it
no longer accepts.

## Motivation

A key that belongs to another platform loads without complaint and does nothing. An iOS target
with `browser: firefox` passes validation, and the run ignores the setting.
[`docs/configuration.md`](../../docs/reference/config.md) patches over the gap by repeating "iOS
ignores it" in its key table. A reader has to look up that table to know whether a key takes effect.

The shared namespace also forces awkward names. `device` in
[`defaults.py`](../../bajutsu/common/config/schema/defaults.py) is an iOS Simulator model, yet as a
default it overlays every web and Android target too. The web backend's `deviceMode` got a
different name because `device` was already taken.

No key says where a target is meant to run. The Simulator chosen by `--udid` decides the iOS
version, and the adb serial decides the Android application programming interface (API) level.
`device` takes effect in one case alone: creating a replacement for a Simulator that vanished
mid-run. A run records the OS it observed as `device_runtime`
([BE-0358](../BE-0358-device-os-as-a-first-class-fact/BE-0358-device-os-as-a-first-class-fact.md)).
A scenario that fails on an unintended OS therefore surfaces after the run, not before it, and the
result then lands in the flakiness history as noise.

Nor can a scenario say where it applies, or ask to run on several screen sizes. Take a scenario
that exercises an iOS 18 feature, or a screen that exists on iPad alone. Today the way to keep it
off other devices is to split the target into `showcase-iphone` and `showcase-ipad`, or to keep
separate scenario lists by hand. Running one suite across iOS 17 and iOS 18, or across a small and
a large phone, then means choosing devices and scenarios for each run.

Settings for one purpose are scattered, too. Launching the app spans `launchEnv`, `launchArgs`,
and `readyWhen`. Where a run happens spans `deviceProvider`, `cloudBatch`, `cloudBatchBudget`, and
`requires`, although that choice belongs to whoever operates the machines, not to the team that
writes the target. Steps that run before every scenario come from three keys, the target's `setup`,
the scenario's `preconditions.setup`, and `before`, whose differences the docs keep explaining.
Deciding the platform takes a precedence chain over `platform`, `backend`, and whichever identifier
is present (`_effective_platform` in [`resolve.py`](../../bajutsu/common/config/resolve.py)). Adding
a backend such as Flutter would add more flat keys and another branch in that chain.

Once this item ships, a reader can check three outcomes:

- A key written under the wrong platform fails at config load, naming the platform's own fields.
- A suite run over a pool that mixes iOS 17 and iOS 18 Simulators, with a scenario that lists two
  models and a range `>=17 <19`, prints a model × OS matrix with one run per cell.
- A misspelled model fails its run with "no available device for model …", rather than quietly
  dropping coverage.

## Detailed design

### Prerequisites

This item starts after [BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch.md)
and [BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md) have landed. Landed
means every unit of those items has merged except two final removals, which stay deprecated but
accepted: unit 5 of [BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch.md) removing `cloudBatchBudget` and the server-side budget machinery
(`deviceBudget`, `max_concurrent_batch`, and `try_register(device_budget=…)`), and [BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md) removing
`requires`. Unit 4 of this item removes them all, which ends the deprecation window of `deviceBudget`
on the fan-out request at the switch-over, earlier than [BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch.md) alone would.

[BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch.md) and [BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md) provide the worker capability file, `worker.yaml`, and the `environment:<name>`
routing that the keys leaving the target move onto (see *Where a run happens*). Starting earlier
would leave `deviceProvider` and `cloudBatch` with no destination at the atomic schema switch-over.

### The eleven keys

A target accepts these keys and no others. `platform` is required; `defaults.platform` and the
inference from `backend` or from the identifier present go away.

| Key | Purpose | Shape depends on `platform` |
|---|---|---|
| `platform` | Which backend drives the target | — (the discriminator) |
| `app` | What is under test: identifier, how to obtain and launch it, readiness, and id contract | Yes |
| `runsOn` | What the target runs on: device and OS conditions, browser, and device state | Yes |
| `driver` | How Bajutsu drives the target | Yes |
| `services` | Which servers the run starts or stands in for | No |
| `run` | The policy of a run | iOS adds fields |
| `hooks` | Steps that wrap every scenario | No |
| `evidence` | What a run keeps, and what it masks | No |
| `paths` | Where files live | No |
| `ai` | Which provider backs the AI paths | No |
| `notify` | Where results are reported | No |

A key goes into the group for its purpose, whatever platform uses it. `nativeZ`, for example, is
Android-specific, yet it answers how Bajutsu drives the device, so it lives in `driver`.

```yaml
targets:
  showcase-swiftui:
    platform: ios
    app:
      id: com.bajutsu.showcase.ios.swiftui
      path: build/Showcase.app
      build: make -C demos/showcase swiftui-build
      launch: { env: { SHOWCASE_UITEST: "1" } }
      startWhen: { exists: { id: home.title } }
    runsOn:   { kind: simulator, locale: en_US }
    driver:   { runner: { testRunner: build/Runner.xctestrun } }
    run:      { erase: true, secrets: [LOGIN_PASSWORD], tipKitHandling: true }
    hooks:    { setup: [{ use: { component: components/login.yaml } }] }
    paths:    { scenarios: demos/showcase/scenarios }

  site:
    platform: web
    app:      { url: "http://127.0.0.1:8787/index.html" }
    runsOn:   { browser: { engine: webkit }, emulate: iPhone 13 }
    driver:   { headless: false }
    services: { server: { cmd: "python -m http.server 8787", readyUrl: "http://127.0.0.1:8787/" } }

  showcase-android:
    platform: android
    app:    { id: com.example.showcase, grantPermissions: [android.permission.POST_NOTIFICATIONS] }
    runsOn: { avd: Pixel_8, apiLevel: ">=33" }
    driver: { nativeZ: true }
```

The same `site` target in today's notation reads as follows:

```yaml
  site:
    platform: web
    backend: [web]
    baseUrl: "http://127.0.0.1:8787/index.html"
    launchServer: { cmd: "python -m http.server 8787", readyUrl: "http://127.0.0.1:8787/" }
    browser: webkit
    deviceMode: "iPhone 13"
    headless: false
```

Top-level `notify` stays at the top level. A target's `notify` overrides it, and `[]` turns it off
for that target, as today.

### Platform-shaped groups

| Group | iOS | Android | Web |
|---|---|---|---|
| `app` | `id`, `path`, `build`, `reinstall`, `launch.env`, `launch.args`, `launch.deeplink` | `id`, `path`, `build`, `reinstall`, `launch.env`, `launch.deeplink`, `grantPermissions` | `url`, `launch.env` |
| `app`, iOS, Android, and web | `startWhen`, `idNamespaces` | same | same |
| `runsOn` | `model`, `os`, `kind`, `locale`, `seedPhotos` | `avd`, `apiLevel` | `browser.engine`, `browser.version`, `emulate` |
| `driver` | `runner.testRunner`, `runner.build`, `runner.hostAddress` | `nativeZ` | `headless` |
| `run`, extra fields | `tipKitHandling` | — | — |

Every placement follows a reader found in today's code. Android reads `launchEnv` as intent extras
and opens a scenario's `deeplink`. The web Playwright code generator reads `launchEnv`, but a web
run itself passes it nowhere, so on the web `launch.env` is a code-generation input alone. iOS
alone reads `launchArgs` and `locale`. `runsOn.locale` keeps today's built-in `en_US` on iOS, which
the Simulator language pin of
[BE-0320](../BE-0320-ios-system-alert-locale-determinism/BE-0320-ios-system-alert-locale-determinism.md)
depends on.

The test-only `fake` platform registers minimal models. Its `app` takes an optional `id` and
nothing else, and its `runsOn` and `driver` take no fields, so a `fake` target declares no
condition to check. A `fake` target still resolves to the iOS-shaped `Effective`, as it does today.

`startWhen` replaces `readyWhen`. It takes a condition in the form an `interrupts` entry already
uses for its `condition`, so the config has one way to say "this element is on screen":
`startWhen: { exists: { id: home.title } }`. Before the first step, and again whenever a
run relaunches the app mid-scenario, the run waits until the condition holds. The wait polls the
condition and uses no fixed sleep. Leaving `startWhen` out keeps
today's readiness chain: screen transitions first, then `idNamespaces`, then the element count. This
item accepts `exists` without `negate`, which is what today's readiness gate evaluates. When the
wait times out, the run continues as it does today when the gate reports not ready.

Four placements needed a judgment call:

- **`locale` and `seedPhotos` sit in `runsOn`.** On iOS, `locale` pins the Simulator's own system
  language, and `seedPhotos` fills its photo library. Both are device state, not launch arguments.
- **The web browser and `emulate` sit in `runsOn`.** For a web target the browser is what the
  target runs on. `headless` sits in `driver`: a headed run changes how Bajutsu shows the browser,
  not what the target runs on.
- **`secrets` sits in `run`.** A secret is an input injected as `${secrets.X}`; masking the value in
  evidence follows from that role.
- **`launchServer` becomes `services.server`.** Today it works on every platform once it has a
  readiness URL, so it belongs with the other servers a run starts or stands in for, not with the
  web app.

### Setup and cleanup

`hooks` holds `setup`, `cleanup`, and `interrupts`. `setup` and `cleanup` replace `before` and
`after`, in the target and in the scenario alike, so one pair of words names the phases at both
levels. The report labels the two phases `setup` and `cleanup`.

`cleanup` keeps the rules `after` has today. Each entry pairs `on` with steps, and `on` takes
`always`, `success`, or `failure`, which replaces `error`. The `result: error` trigger of
`capturePolicy` becomes `result: failure` as well, so one word names a failed outcome everywhere.

Cleanup runs on every path out of a scenario: after a failed setup, after a failed step, and after
a cancelled run. A failing cleanup entry does not stop the others, and its failure is appended
behind an earlier failure, as today.

The two levels keep today's order for the hook phases. The target's `setup` runs before the
scenario's, and the target's `interrupts` are checked before the scenario's. The scenario's
`cleanup` runs before the target's, so a scenario releases what it created before the app-wide
teardown closes around it.

The prelude files fold into `setup` as components. Today the target's `setup` and a scenario's
`preconditions.setup` each name a prelude scenario file, whose steps are spliced onto `steps`, and
the scenario's value replaces the target's. Both keys go away:

- A target's hook steps (`setup`, `cleanup`, and `interrupts`) may call a component with
  `use: { component: <file>, with: … }`. Components are resolved at config load for target hooks,
  which lifts today's rule that target hooks reject `use:`. The component path resolves against
  the config file and must stay inside the suite root: the materialized checkout for a Git source,
  the bundle root for an upload or a composition, or the config file's directory for a local file.
  A reference outside it fails with the same error `contained_ref` raises today
  ([BE-0174](../BE-0174-scenario-ref-path-containment/BE-0174-scenario-ref-path-containment.md)), so a
  config that serve receives untrusted cannot read beyond its tree. Loading therefore takes the
  config's path and the suite root along with its text. `with` values substitute at load, while
  `${secrets.*}` and `${vars.*}` still resolve when the step runs. `group:` and `setMocks` stay
  rejected there.
- A scenario calls a component with `use:` inside its own `setup`, as it can today.
- Every target the scenario declares contributes its setup. Today only the primary target's prelude
  is spliced in, so a multi-target scenario now also runs the preludes of its other targets. The
  change is intended: a target's setup is what using that target needs.
- A scenario that must not run the targets' setup sets `preconditions.run.inheritSetup: false`.
  It skips the setup of every target the scenario declares. A scenario that declares no `targets`
  counts the target it runs against as declared. The target's cleanup still runs, since cleanup
  runs on every path. Today a scenario can replace the target's prelude while keeping the target's
  `before`, and that combination goes away.
- Each prelude file is rewritten once as a component file, since the two formats differ. A prelude
  that uses `group:`, `setMocks`, or data-row placeholders cannot become a target-hook component;
  each scenario that needs it calls it with `use:` in its own `setup`. Unit 2 found no prelude
  outside the test fixtures. The log names those fixtures.
- The prelude's reference base changes. Today a target's `setup:` resolves against each scenario
  file's directory, so one reference can name different preludes in different directories. The
  component path resolves against the config file. Each scenario of such a target calls its own
  prelude with `use:` instead. Unit 2 found no such target in the tree.
- The prelude's place in the order changes. Today it splices onto `steps`, so it runs after the
  scenario's `before`. As a component appended last to the target's `setup`, after the target's
  former `before` steps, it runs before the scenario's `setup`. A scenario's own prelude, converted
  to `use:`, is appended last to the scenario's `setup`, which keeps it after that scenario's
  former `before` steps as today.

A scenario keeps `setup`, `cleanup`, and `interrupts` at its top level, beside `steps`, while a
target groups them under `hooks`. The field names are the same at both levels.

The cost: prelude steps used to splice onto `steps` and run as ordinary steps. They now run as the
report's setup phase, and a failure there counts as a setup failure.

### A registry of platform schemas

Each backend registers the models for its `app`, `runsOn`, `driver`, and `run` extension in a
registry under `bajutsu/common/config/schema/platform/`. `TargetConfig` reads `platform`, looks up
the registry, and validates the four groups with the registered models. Every model forbids extra
keys, so a key from another platform fails as unknown. Pydantic's own error names the unknown key
but not the allowed ones, so `TargetConfig` rewrites that error into one that lists the model's
fields, and unit 3 pins the message in a test. The registry keeps config loading free of
Playwright and simctl imports, the same property that lets `deviceMode` resolve lazily today. The
core stops naming platforms in its schema, so adding Flutter means registering one more entry.

`Config` merges `defaults` into each target before validating it with the registered models, so a
required field such as `app.id` may come from `defaults.platforms.<platform>`. Explicit `platform`
replaces the precedence chain. `backend` goes away: every platform has a single
actuator today, so the ordered fallback list has nothing to choose between within a platform. A
list that falls back across platforms, such as `[ios, web]` resolving to `playwright` on a Linux
host, goes away deliberately. A target names one platform, and a run that should also cover the
web uses a second target. `_effective_platform`, `_PLATFORM_IDENTIFIER`, and the cross-check in
`Config` go with it, since each `app` model makes its own identifier required. If a platform gains a second actuator later, `driver` gains an `actuator`
field.

`bajutsu config schema` prints a JavaScript Object Notation (JSON) Schema generated from the
registry, with `platform` as the discriminator of a `oneOf`, so an editor can complete keys per
platform.

### A scenario's preconditions

A scenario's `preconditions` uses the target's group names, so a field has one spelling at both
levels. It holds three groups: `app`, `runsOn`, and `run`. A field written in a scenario overrides
the same field in the target, with three exceptions kept from today: `launch.env` merges key by key,
`launch.args` appends the scenario's arguments after the target's, and the rules of
`run.systemAlertHandling` concatenate, with the scenario's rules checked before the target's.

```yaml
preconditions:
  app:
    reinstall: overwrite
    launch: { env: { FEATURE_X: "1" }, args: ["-debug"], deeplink: "showcase://cart" }
  runsOn:
    ios: { model: iPhone 16, os: ">=18", locale: ja_JP, seedPhotos: [photos/cat.jpg] }
  run: { erase: true, tipKitHandling: true }
```

| Today's scenario field | New location |
|---|---|
| `preconditions.launchEnv`, `launchArgs`, `deeplink` | `preconditions.app.launch.env`, `.args`, `.deeplink` |
| `preconditions.reinstall` | `preconditions.app.reinstall` |
| `preconditions.erase` | `preconditions.run.erase` |
| `preconditions.locale`, `seedPhotos` | `preconditions.runsOn.ios.locale`, `preconditions.runsOn.ios.seedPhotos` |
| `preconditions.setup` | removed (see *Setup and cleanup*) |
| top-level `systemAlertHandling`, `iosTipKitHandling` | `preconditions.run.systemAlertHandling`, `.tipKitHandling` |
| top-level `before`, `after` | top-level `setup`, `cleanup` |

The scenario's top-level `network` stays where it is. It filters which requests the report's
timeline shows, an evidence setting, while the target's `run.network` turns collection on or off.

`preconditions.run` accepts `erase`, `systemAlertHandling`, `inheritSetup`, and, on iOS,
`tipKitHandling`. It does not accept `secrets`, which stays a target-level union. An iOS-only field
such as `tipKitHandling` in a scenario that drives no iOS target fails before any device work, by
the same rule as an `app` field no driven target has.

`runsOn` alone is keyed by platform, because its fields differ by platform. The fields of
`app.launch` keep one meaning wherever they apply, so `app` is not keyed. Each target of a
scenario applies the `app` fields its platform has, so an iOS-and-web scenario can still set
`launch.args` for its iOS side. When no target the scenario drives has the field, such as
`launch.args` in a web-only scenario or `reinstall` against a web target alone, the run fails before
any device work, naming the field. It never ignores the field.

This differs on purpose from `runsOn`, whose block for a platform the run does not drive has no
effect. A `runsOn` block is keyed by platform and so says which platform it is for, while an
unkeyed `app` or `run` field reads as meant for every target the scenario drives.

The cost is accepted. A scenario file that several single-platform targets pick up through
`paths.scenarios`, such as an iOS scenario with `tipKitHandling` in a directory an Android target
also reads, fails on the target that lacks the field, where today that target ignores it. Such a
scenario names its `targets`, or moves to a directory that only the matching targets read.

A scenario cannot set a field that identifies or builds the app, such as `id`, `path`, `build`,
`startWhen`, or `idNamespaces`. The target owns those.

`seedPhotos` paths resolve against the file that declares them: the scenario file, or the config
file for a target-level value. Seeding still needs a wiped device, so the run checks after merging
that the effective `run.erase` is true. A target-level `erase: true` satisfies it.

### A scenario's own `runsOn`

A scenario declares its own conditions under `preconditions.runsOn`, keyed by platform. Each block
goes through the platform's registered `runsOn` model, restricted to the fields a scenario may set
(listed below), so a misspelled field fails at load.

```yaml
# a scenario for a screen that iPad alone has
preconditions:
  runsOn:
    ios: { model: "iPad Pro 13-inch (M4)", os: ">=18" }
```

```yaml
# one scenario run against an iOS target and against an Android target
preconditions:
  runsOn:
    ios:     { os: ">=18" }
    android: { apiLevel: ">=34" }
```

```yaml
# a multi-target scenario: showcase runs on iOS, site on the web
targets: [showcase, site]
preconditions:
  runsOn:
    ios: { os: ">=18" }
    web: { browser: { version: ">=120" } }
```

For each target a scenario drives, the effective `runsOn` starts from the target's `runsOn`. The
scenario's block for that target's platform then overrides it field by field, so the scenario wins.
A scenario may widen the target's value, as `os: ">=16"` over a target's `>=17` does. That
follows from the scenario taking precedence.

A block for a platform the run does not drive has no effect, which lets one scenario serve several
platforms. Two targets of one platform on different devices share the block, and each takes its own
device from the pool. A combination that needs more devices of a kind than the pool has fails like
a missing device. A scenario that needs different conditions for the two targets splits into two
scenarios.

A scenario block accepts the condition fields (`model`, `os`, `avd`, `apiLevel`, `browser.engine`,
and `browser.version`) and, on iOS, `locale` and `seedPhotos`. `kind` and `emulate` stay on the
target. [BE-0228](../BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation.md) keeps
the device mode a property of how a target is driven; a scenario that needs both faces runs under
two targets.

### Matching devices

`runsOn` describes the environments a scenario runs in. It never creates a device, with one
exception: a replacement for a Simulator that vanished mid-run, which keeps the vanished device's
model and runtime (see *Defaults*).

Bajutsu reads each available device: every udid of a `--udid` pool, every serial of the `--udid`
pool on Android, or the browser a web lane launched. The default `--udid booted` names the one
Simulator simctl resolves, so its pool has one device.

A URL is no longer accepted as a udid. The `appium` environment of *Where a run happens* replaces
that path. A physical Android device in the pool is matched like an emulator: its API level is read
through `getprop`, and it never matches an `avd`.

| Condition | Read from | Comparison |
|---|---|---|
| iOS `runsOn.os` | the Simulator's runtime label, parsed by `DeviceOS` | version range |
| iOS `runsOn.model` | the simctl device-type name of the udid | exact |
| Android `runsOn.apiLevel` | `ro.build.version.sdk` | version range on an integer |
| Android `runsOn.avd` | the emulator's Android Virtual Device (AVD) name, from `ro.boot.qemu.avd_name`, else `ro.kernel.qemu.avd_name` | exact; a physical device never matches |
| Web `runsOn.browser.version` | Playwright's `browser.version` | version range |

Matching covers devices the invocation drives on its own host. A target whose `runsOn.kind` is
`device` (a physical iPhone), or a run that goes to a device cloud or an Appium grid, has no pool
to read before the run.

Such a target may not declare `model`, `os`, or a list. The loader rejects them for `kind: device`,
after merging defaults.

A scenario whose effective `runsOn` declares conditions, from the target or from the scenario, and
that runs against such a target or in a remote environment, fails before any device work and names
the field. The run never ignores the field.

The check is per target. In a scenario that mixes a grid target with a local target, the check
looks only at the grid target's effective `runsOn`, and the local target's conditions are matched
as usual.

For a remote environment, the check runs where the job is dispatched. The worker of [BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch.md) fails
such a scenario before it submits anything, so the plain `bajutsu run` on the Device Farm host never
needs to know where it runs. `locale` and `seedPhotos` are device state rather than conditions, so
they stay allowed there.

Reading facts off a reserved remote device is left to a later item. Until then, a suite that adopts
conditions cannot run on Device Farm or on a physical iPhone, which is a cost this item accepts.

A version range uses npm's [node-semver range grammar](https://github.com/npm/node-semver#ranges)
in full, rather than a notation of Bajutsu's own. Many teams already write it, and adopting all of
it leaves nothing Bajutsu-specific to explain:

| Form | Example | Meaning |
|---|---|---|
| comparators, space-separated for "and" | `>=17 <19` | 17.0 up to, not including, 19 |
| x-range or partial version | `18`, `18.x` | any 18.x release |
| hyphen range | `33 - 35` | 33 through 35 inclusive |
| caret | `^17` | at least 17, below 18 |
| tilde | `~17.4` | at least 17.4, below 17.5 |
| union | `17 \|\| 19` | 17 or 19 |

Every version compares on three components. A shorter version gains zeros: an iOS runtime label
carries major and minor, such as `18.2`, so its patch reads as zero, and an API level such as `34`
reads as `34.0.0`. A longer one, such as Chrome's `130.0.6723.31`, drops the rest. Prerelease tags
are not used: a range that names one is rejected at load, and a beta runtime compares by its
numbers alone.

A new `VersionSpec` in `bajutsu/common/devices/version.py` parses ranges, compares
versions, and lists the major versions a range covers. Unit 1 either adopts a maintained Python
implementation of the grammar or implements it, and pins npm's own examples in tests. `DeviceOS`
keeps its deliberate lack of comparison operators, because this item selects devices by
declaration and adds no per-OS branching.

### Runs and their outcomes

Below, a *run* is one cell of the matrix: a scenario on one set of coordinates. The command as a
whole is the *invocation*. A scenario's effective `runsOn` decides how many runs it makes, and what
happens when a run finds no device. Two kinds of field multiply runs, and nothing else does:

| Field | Runs | When no available device fits a run |
|---|---|---|
| a list on `model` (iOS), `avd` (Android), or `browser.engine` (web) | one per listed value | the run **fails**, naming the value |
| a range on `os` (iOS) or `apiLevel` (Android) bounded on both sides, such as `>=17 <19`, `18`, `^17`, or `33 - 35` | one per major version the range covers, 17 and 18 for `>=17 <19` | the run **fails**, naming the major version |
| a range open on either side, such as `>=18`, `<19`, or `<=17.4` | one per major version the available devices have within the range; beside a model list, computed per listed value from that model's devices, and a listed model with no device at all fails | when no device is in range, one **not applicable** record |
| a union, such as `17 \|\| >=19` | each side by its own rule, with the major versions combined | as for each side |
| a single `model` or `avd`, alone or beside a range | does not add runs | the run **fails** when no device has that model; only the version part of a run can be not applicable |
| no condition at all | one | any device of the pool may run it, as today; the eligible set below does not apply |

On Android each API level counts as one major version. A web `browser.version` range never
multiplies runs, because Playwright brings one version per engine. It narrows instead, and it
follows the same outcome rule by its shape. A run that a range bounded on both sides excludes
fails once, naming the range and the launched version. Engines number their versions differently,
so a `browser.version` range together with an engine list fails at load, and the same pair formed
at run time by `--browsers` fails before any device work with exit code 2. The web backend installs
a missing engine on demand, so an engine list never lacks a device.

A multi-target scenario runs every combination of its targets' runs.

A union whose sides overlap, such as `>=17 <19 || >=18`, runs each major version once, and a major
version that a bounded side covers keeps the must-run outcome. A combination fails when any of its
target runs fails; otherwise it is not applicable when any of them is.

A range that matches everything, such as `*` or `>=0`, runs once per major version the pool has.

```yaml
preconditions:
  runsOn:
    ios:
      model: ["iPhone SE (3rd generation)", "iPad Pro 13-inch (M4)"]
      os: ">=17 <19"
```

This block makes four runs, one for each model on iOS 17 and on iOS 18. The report shows a matrix
of those runs against scenarios, the same shape `--browsers` already produces
([BE-0076](../BE-0076-web-cross-browser-engines/BE-0076-web-cross-browser-engines.md)):

```
                  SE / iOS 17   SE / iOS 18   iPad Pro / iOS 17   iPad Pro / iOS 18
login             pass          pass          pass                pass
checkout          fail          fail          pass                pass
```

The split between failure and not applicable follows what the author asked for. A list or a bounded
range names runs that must happen, so a missing device, often a misspelled model, fails rather than
quietly dropping coverage. An open range such as `>=18` says where a scenario applies, so a pool
with no iOS 18 device makes it not applicable there.

A target-level range multiplies every scenario of the target. A bounded one fails each run a small
pool cannot serve, and an open one still multiplies by the major versions the pool has:
`os: ">=17"` on a pool with iOS 17 and iOS 18 runs every scenario twice. A target that wants one run
per scenario names one major version, such as `os: "18"`, or leaves `os` out, as the example above
does.

**Which device a run takes.** A run with at least one condition takes a device from its eligible
set, formed in three steps:

1. Keep the available devices that meet the run's conditions. For a version range, keep those whose
   release falls in the range and in the run's major version.
2. If the run fixes no `model` (iOS) or `avd` (Android), keep the devices of the first remaining
   model in pool order that still has as many devices as the targets of one combination that
   draw on this set, that is, the same-platform targets whose run coordinates are equal. A fixed
   model must meet the same count.
3. Keep the devices at the newest remaining release that still has that many devices.

A device's *model* is its simctl device-type name on iOS. On Android it is the AVD name for an
emulator and `ro.product.model` for a physical device, which has no AVD. A device's *release* is
its runtime label on iOS and its API level on Android. A web lane's engine and version are fixed by
the invocation, so steps 2 and 3 do not narrow web lanes.

When a step leaves fewer devices than targets, the run fails like a missing device.

Every member of the set then shares model and release, so any idle member may take the run, and
`--workers` spreads runs over identical devices without changing what a run observes. A device
group of [BE-0447](../BE-0447-install-app-step/BE-0447-install-app-step.md), whose member targets
share one device, forms its runs once as a unit. Its members' effective conditions must agree, and
a conflict fails when the scenario loads. Targets of one actuator share one pool, as today.

`--browser` and `--browsers` override the web list for one run. The flag wins over the scenario,
and the scenario wins over the target.

**Not applicable.** A not-applicable record is neither a pass nor a failure. Its reason names the
unmet condition and the devices the run saw:

```
not applicable: showcase/ipad-split-view
  runsOn.ios.os  ">=18"  available: iOS 17.5 "iPhone 15" (5A3F...), iOS 17.5 "iPhone 16" (7B21...)
```

The report lists it apart, and the flakiness history leaves it out.

When every record is not applicable and no run executes, the invocation exits with code 1, as a
failed invocation does, with "no run executed", so an empty invocation never reports green.

Failures, including preflight and capability failures, already exit non-zero: 1, or 2 when the
capability check of [BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md) leaves no scenario runnable. A filter that selects no scenario keeps
today's behavior.

A serve job whose every run is not applicable reports a failed job for the same reason.

Together with the failure of a missing listed value, this answers the main concern of
[BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md): a misconfigured pool cannot
turn an entire invocation green by skipping it.

A pool that lacks one OS version can still leave some scenarios not applicable while the rest pass,
so the summary line prints the count of not-applicable records beside the passes and failures.

**History and other commands.** Today the flakiness history keys a verdict by the scenario's
content fingerprint and the device OS. The new key adds the target and the run's coordinates: the
listed values and the major version per target. A layout failure on one model therefore never reads
as a flaky scenario. Existing histories carry no coordinates, so they start fresh under the new key.

The run manifest records each run's coordinates and the OS it observed.

`record`, `crawl`, and `repl` never multiply runs. They take the first run's coordinates, which
are the first listed value and the newest major version the pool has within the range, and fail
when no device fits.

Code generation emits no device conditions. A generated test runs wherever it is launched, which
the codegen documentation states.

`bajutsu doctor` lists, for each scenario, its runs and the available devices that fit each one.
With no pool to read, it reports the declared runs alone, and lists an open range as "one run per
available major version", since those runs depend on the pool.

The comparison, the run counts, and the eligible sets are deterministic and involve no model call.
Creating a matching device on demand stays out of scope (see *Alternatives considered*).

### Where a run happens

A target no longer says where it runs. The target states what is under test, what it runs on, and
how Bajutsu drives it. Where the run happens is a fact about the machines, which their operator
knows. [BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md) draws the same line when
it keeps `worker.yaml` out of `bajutsu.config.yaml`. Four of today's keys leave the target:

| Old key | Where it goes | Why |
|---|---|---|
| `cloudBatchBudget` | `maxJobConcurrency` in `worker.yaml` | [BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch.md) replaces it, because the worker that reserves the device counts the budget |
| `cloudBatch` | an `environment` on the serve fan-out request (`run-set`) | [BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch.md) runs the same target locally or on Device Farm, so the destination is a choice per run, not a property of the target |
| `deviceProvider` | an `appium` environment in `worker.yaml`, carrying the grid's `endpoint` | Which grid serves the devices is infrastructure, like a device cloud |
| `requires` | removed | [BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md) replaces free-form routing tokens with what a worker's inventory has |

Three changes outside this item's schema follow, and unit 4 lands them with the switch-over, in
coordination with [BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch.md) and [BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md).

First, two serve endpoints take an `environment`, which feeds the `environment:<name>` routing of
[BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch.md). The fan-out request (`run-set`) keeps today's role: it accepts a batch-provider kind alone,
and rejects `appium` or a missing value with a 400 response, since it packages the app for a device
cloud. The plain run request gains an optional `environment` that accepts `appium` alone. A job
made from it requires `environment:appium`, and a request without it stays local, as today. No
command-line command dispatches Device Farm today, so no CLI option is added. Any other value is
rejected with a 400 response.

Second, `worker.yaml` accepts `appium` as an environment with an `endpoint`, which widens [BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md)'s
environment vocabulary beyond batch providers. The `appium` environment names the platform its grid
serves (`platform: ios`, the one value today). Targets of that platform go to the grid, and other
targets of the same scenario stay local. In `worker.yaml` the `appium` environment behaves like a
device-cloud one. `maxJobConcurrency` may exceed one, `drivers` lists the drivers its local targets
need along with the grid's driver, and the host rule of [BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md) applies to the local targets alone.
The endpoint counts as one device, as the URL udid does today, so a scenario with more than one grid
target is rejected at load. Defining how many sessions one endpoint can hold is left to a later
item.

Third, every command that drives a device (`run`, `record`, `crawl`, `repl`, `audit`, and `doctor`),
and the Model Context Protocol (MCP) server at startup, accepts `--worker-config` with that
environment, so each can still reach a grid as the URL udid lets it today. `triage --rerun` forwards
`--worker-config` to the `run` it starts, as it forwards `--udid` today. Commands other than `run`
turn `Effective.device_provider` into the udid spec through the same `acquire_device` that `run`
uses, and run [BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md)'s capability check on drivers and host, as `run` does. This item rejects every
other non-local environment for these commands.

A hosted job routes by `environment:appium` alone, so a scenario that mixes a grid target with a
local target is refused at dispatch. Such a scenario runs through `--worker-config` on a machine
that has both. An `appium` worker advertises `environment:appium` alone, and a job that requires it
carries no `platform:*` or `host:*` token, since the grid owns the device and its host, as for a
Device Farm job. The worker runs such a job through the slot model of [BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch.md), but a slot starts a
local `bajutsu run` with `--worker-config` instead of submitting to Device Farm, and reports the
result through the same route.

Removing `requires` has a cost that this item accepts. [BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md) keeps `requires` until a later item
derives the iOS runtime and device-class requirement for routing. This item removes it with the new
schema, so until the derivation lands, a hosted job cannot ask for an iOS runtime or a device class.
The derivation reads each scenario's effective `runsOn`, the merge of the target's and the
scenario's `os` and `model`. A range such as `>=17 <19` cannot be expressed by the all-of token
match that routing uses today, so the derivation stays with that later item.

### Defaults

`defaults` holds a target's keys other than `platform` and `notify`, which stays top-level. The
shared groups go directly under `defaults`. The platform-shaped groups (`app`, `runsOn`, `driver`,
and the iOS fields of `run`) go under `defaults.platforms.<platform>`, which applies to targets of
that platform alone, so one file can hold defaults for several platforms at once.

Dictionaries merge key by key, with the target winning, and a target clears an inherited value by
writing `null`. A physical-device target clears a team-wide `model` default that way. Lists
replace, except two that keep today's union: `evidence.redact` and `run.secrets`. Replacing
`run.secrets` would let a target that adds one secret stop masking every team-wide one. `ai` keeps
today's field-by-field merge. `evidence.capture` and `app.reinstall` become target-level fields.
Today `capture` lives in `defaults` alone and `reinstall` in the scenario alone. A scenario's
`app.reinstall` is unset unless written, and the built-in `clean` applies last, so a target-level
value takes effect.

The built-in `device: "iPhone 15"` default goes away. Kept as a `runsOn.model` default, the value
would turn into a requirement that every config without `defaults` silently enforces. A replacement
Simulator keeps the vanished device's own device type and runtime, which is today's first choice.
Today's later fallbacks go away: the configured `device`, and the newest iPhone. They could change
the model a run observes. So does today's retry without a pinned runtime, which could change the
OS a matched run sees. A replacement that cannot keep the type and runtime fails the run. The
built-in `locale: en_US` stays, as `runsOn.locale` on iOS.

### Where each old key goes

| Old key | New location |
|---|---|
| `platform` | `platform`, now required on every target |
| `backend`, `defaults.platform` | removed; `platform` decides the actuator |
| `bundleId`, `package` / `baseUrl` | `app.id` / `app.url` |
| `appPath`, `build`, `launchEnv`, `launchArgs` | `app.path`, `app.build`, `app.launch.env`, `app.launch.args` |
| `deeplinkScheme` | removed; no code reads it today |
| `readyWhen`, `idNamespaces`, `grantPermissions` | `app.startWhen` (the selector moves under `exists`), `app.idNamespaces`, `app.grantPermissions` |
| `device` | `runsOn.model`; the meaning changes from a hint for a replacement Simulator to a condition every run must meet |
| `locale`, `xcuitest.deviceType` | `runsOn.locale`, `runsOn.kind` |
| `browser`, `deviceMode` | `runsOn.browser.engine`, `runsOn.emulate` (omitted means desktop) |
| `headless`, `nativeZ`, `xcuitest.testRunner`, `xcuitest.build`, `xcuitest.hostAddress` | `driver.headless`, `driver.nativeZ`, `driver.runner.*` |
| `launchServer`, `mockServer`, `mailbox` | `services.server`, `services.mockServer`, `services.mailbox` |
| `deviceProvider`, `cloudBatch`, `cloudBatchBudget`, `requires` | removed from the target (see *Where a run happens*) |
| `erase`, `network`, `visualCompare`, `secrets`, `systemAlertHandling`, `iosTipKitHandling` | `run.*` (the last as `run.tipKitHandling`) |
| `setup`, `before`, `after`, `interrupts` | `hooks.setup` (the prelude becomes a component called with `use:`), `hooks.setup`, `hooks.cleanup` (`on: error` becomes `on: failure`), `hooks.interrupts` |
| `capture`, `redact` | `evidence.*` |
| `scenarios`, `baselines`, `schemas`, `goldens` | `paths.*` |
| `defaults.device`, `defaults.locale` | `defaults.platforms.ios.runsOn.model`, `defaults.platforms.ios.runsOn.locale` |
| `ai`, `notify` | unchanged |
| `defaults.reservedNamespaces`, `defaults.doctor` | top-level `reservedNamespaces` and `doctor`; both are team-wide, not per target |
| scenario fields | see *A scenario's preconditions* |

The resolved `Effective` keeps its attribute names, except those whose source key goes away:
`device`, `cloud_batch`, `cloud_batch_budget`, `requires`, `setup`, `ready_when`, and
`IosConfig.deeplink_scheme`. Readiness reads the selector under `startWhen`'s `exists` in place of
`ready_when`. Their readers move with the keys, so `serve/helpers.py` reads the request's
`environment` instead.

`Effective.device_provider` stays. The `--worker-config` of an `appium` environment fills it for the
targets of the grid's platform, so `acquire_device` keeps handing the endpoint to the run as its
udid spec. Only the command-line `--udid` stops taking a URL, and inside, the endpoint still routes
to the live driver as today. `Effective.backend` stays as well, derived from `platform` as a
one-entry list, so its readers (`provision`, `serve/operations/doctor.py`, and the actuator
selection) keep working. Renaming them would touch several hundred call sites and can proceed apart
from the config's shape, so `resolve` builds today's `Effective` from the new dictionary.

The fields new at target level gain `Effective` attributes, since today's names have no slot for
them: `startWhen` and a target's `evidence.capture` in unit 4, and `app.reinstall`,
`app.launch.deeplink`, and `runsOn.seedPhotos` in unit 7, together with their scenario merge. Until
unit 7 those three fail at load as unknown keys, so none of them is written and ignored.

A few readers use the raw schema instead of `Effective`, such as `serve/operations/reads.py`,
`capture.py`, `enrich.py`, `doctor.py`, `config.py`, and `codegen.py`, `serve/helpers.py`, the
Device Farm batch provider that packages `launchEnv`, `common/report/rows.py`,
`templates/serve.html.j2`, and `analysis/impact`, `serve/operations/dispatch.py`, which reads and
reports `cloudBatch` and `cloudBatchBudget`, and `triage/cli.py`, which builds an `Effective`
directly. Unit 4 updates them.

### Command-line flags

- `--backend` becomes a check. It accepts the target's `platform`, that platform's actuator name
  (such as `xcuitest`), or `fake`. Any other value, or a comma list, exits with code 2. The ordered
  fallback list and the cost-ordered actuator selection in `backends.py` go away with `backend`.
  `fake` stays allowed as an override, so any target can still run on the fake driver. Under `fake`,
  conditions are not evaluated and runs do not multiply, because the fake driver has no device to
  read. The invocation prints one notice saying so, the single place where a condition is skipped.
  The same rule holds for the commands that drive a target: `record`, `crawl`, `repl`,
  `triage --rerun`, `audit`, the MCP tools, and the `backend` of a serve request body.
  `serve --backend`, which picks the server's seams, and `provision --backend`, which forces a
  backend for installing dependencies, name no target and keep their meaning. A scenario whose
  targets span platforms therefore accepts `fake` alone as `--backend`, which is intended.
- `--browser`, `--browsers`, and `--headed` override `runsOn.browser.engine` and `driver.headless`.
- `--erase`, `--system-alert-handling`, and `--ios-tipkit-handling` keep their names and override
  the matching `run` fields; a flag wins over the scenario, and the scenario over the target.
- `--scenarios`, `--baselines`, and `--goldens` keep overriding the matching `paths` fields.
- `--udid` still names the pool; matching then picks devices from it.

### Prime-directive compliance

- **AI never judges.** Matching, run counts, eligible sets, and outcomes are deterministic functions
  of the config, the scenario, and the devices read. No model call is involved.
- **Determinism first.** For a run with any condition, every member of its eligible set shares
  model and release, so the device it takes does not change what it observes. A scenario with no
  condition keeps today's freedom to run on any pool device. Condition waits stay; `startWhen` polls.
- **App-agnostic.** Per-app differences stay in `targets.<name>`, and the platform registry keeps
  the core free of platform names.

### Out of scope

- Reading the old keys, and a migration command.
- One target spanning several platforms; a multi-target scenario still covers that case.
- Registering a platform from an external package through an entry point.
- Recording the declared conditions in the run manifest, which records each run's coordinates and
  observed OS instead.
- Picking a browser version outside what Playwright launched.
- The top-level `orgs` and `ui` blocks, which this item leaves unchanged.
- Declaring the host OS in the target. [BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md) reads the host from the machine, lets each driver
  state which hosts it runs on, and routes on `host:<os>`, so a target-side declaration would be a
  second source for the same fact.
- Matching a physical iPhone or a remote environment by `runsOn` conditions.
- Deriving a routing requirement from `runsOn` (see *Where a run happens*).

### Work breakdown

1. **`VersionSpec`.** Parse npm range syntax, compare versions on three components, reject
   prerelease tags, and list the major versions a range covers, in
   `bajutsu/common/devices/version.py`.
2. **Confirm the open facts.** Confirm that the AVD name is readable (for example through
   `ro.boot.qemu.avd_name`) across supported API levels, and check which scenarios and demos depend
   on a prelude splicing onto `steps`, and which target `setup:` references resolve to different files
   from different scenario directories. Update the tables before code lands.
3. **Platform registry and models.** Add the registry and the per-platform models, leaving out the three
   target-level fields that unit 7 adds (`app.reinstall`, `app.launch.deeplink`, and
   `runsOn.seedPhotos`), rewrite the
   extra-field error to list the allowed fields, and pin in a test that the registry's keys equal
   `backends.PLATFORMS`.
4. **Schema switch-over.** Replace `TargetConfig`, `Defaults`, `Config`, and `resolve`, keep the
   `redact` and `secrets` unions, and update the raw-schema readers.

   Land the execution placement with it. Remove `deviceProvider`, `cloudBatch`, `cloudBatchBudget`,
   and `requires`, and the server-side budget machinery (`deviceBudget`, `max_concurrent_batch`, and
   `try_register(device_budget=…)`). Add `environment` to the serve fan-out request (batch kinds)
   and to the plain run request (`appium`), and route both. Accept an `appium` environment in
   `worker.yaml` and in `--worker-config` on `run`, `record`, `crawl`, `repl`, `audit`, `doctor`, and
   the MCP server.

   Resolve components in target hooks, rewrite the prelude files as components, map the target's
   `hooks.setup` and `hooks.cleanup` onto today's `before` and `after` phases, and apply the
   `--backend` rules of *Command-line flags*, including the serve request body. Change the config
   loader to take the config's path and suite root, and update every caller (about twenty, among
   them the MCP tools, `provision`, serve's uploads, orgs, compositions, and operations, triage,
   coverage, and `cli/_shared.py`).

   A target prelude that cannot become a target-hook component gets a `use:` in the `before` of
   every scenario under that target's `paths.scenarios`. Remove the scenario's `preconditions.setup`
   here too, converting each use to a `use:` appended to the scenario's `before`. Add
   `preconditions.run.inheritSetup`, the first field of the scenario's `run` group, and set it to
   `false` where the scenario replaced the target's prelude. Copy every declared target's former
   `before` steps, each stamped with its `target:`, to the front of that scenario's `before`. A
   scenario that declares no `targets` takes the steps of the target whose `paths.scenarios` holds
   it without a `target:`, since such a scenario cannot name one and today's hooks run unstamped
   there. When several targets with different steps hold it, the migration stops and names the
   scenario for a hand fix. Copying keeps the steps in today's order, so no scenario points at a
   prelude file after this unit.

   Add the `Effective` attributes for `startWhen` and a target's `evidence.capture`, and drop the
   replacement Simulator's configured-`device` and newest-iPhone fallbacks and its unpinned retry.
   Remove the URL form of the command-line `--udid`, fill `Effective.device_provider` from
   `--worker-config`, and route every device-driving command through `acquire_device`. Update
   `scripts/serve.sh`, which loads the config to stage the runner, and turn
   `demos/showcase/live/showcase.live.config.yaml` into a target plus a `worker.yaml` with an
   `appium` environment. Until unit 5, `hooks.cleanup` keeps `on: error`.

   Convert the test fixtures, the nine `demos/` configs, and the root `bajutsu.config.yaml`. A
   `device:` key there becomes nothing, since `model` is now a condition.

   Until unit 9 lands, a run of `run`, `record`, `crawl`, `repl`, `audit`, or the MCP tools, and the
   device path of `doctor`, fails with "not yet supported" when its effective `runsOn` holds a
   condition (`model`, `os`, `avd`, `apiLevel`, `browser.version`, or a list), so no condition is
   written and ignored. The check is skipped under `--backend fake`, which evaluates no condition,
   and an engine list formed by `--browsers` keeps today's matrix path outside the check.

   Splitting the switch-over would leave the gate red between commits, because the loader and every
   config break together.
5. **Setup and cleanup.** Rename the phases and the scenario's `before` and `after` to `setup` and
   `cleanup`, rename `on: error` and capturePolicy's `result: error` to `failure`, convert the
   scenario files and test fixtures that use them (such as
   `demos/showcase/scenarios/before_after.yaml`), and relabel the report phases. Rename the stored
   `after_verdict` value `error` to `failure`, and have `report/load.py` read `error` from older
   manifests as `failure`, so earlier runs still load.
6. **Command-line flags.** Point `--browser`, `--browsers`, and `--headed` at `runsOn.browser.engine`
   and `driver.headless`, `--erase`, `--system-alert-handling`, and `--ios-tipkit-handling` at the
   `run` fields, and `--scenarios`, `--baselines`, and `--goldens` at `paths`. Unit 4 keeps these
   flags working through the unchanged `Effective` names, and this unit moves their parsing onto the
   new fields and their help text. These apply to `run`, `record`, `crawl`, `repl`,
   `triage --rerun`, `audit`, and the MCP tools.
7. **Scenario preconditions.** Regroup `preconditions` into `app`, `runsOn`, and `run`, move the
   top-level run-policy fields under `run`, key `runsOn` by platform, and merge every group over the
   target's. Add the target-level `app.reinstall`, `app.launch.deeplink`, and `runsOn.seedPhotos`
   with their `Effective` attributes, make the scenario's `reinstall` unset by default, and check the
   merged `seedPhotos` erase rule. Check `app` fields and iOS-only `run` fields against the driven
   targets' platforms at run resolution. Update the scenario readers: the Device Farm batch provider's
   `launchEnv`, the `analysis/impact` deeplink reads, and code generation.
8. **Reading devices.** Read the model and OS (iOS), the API level and AVD name (Android), and the
   browser version (web) from each available device, and reject conditions for `kind: device` and
   remote environments. Before relying on the AVD name, verify the read on a real emulator at each
   supported API level. Unit 2 could not, so this check stays open.
9. **Runs and outcomes.** Form runs from lists and ranges, combine them across a multi-target
   scenario's targets and device groups, and assign each run from its eligible set. Fail a run with
   no device, record not applicable for an open range, and exit 1 when no run executed. Store each
   run's coordinates and verdict in the run manifest and in a new column of the hosted runs table,
   with its migration, and key the flakiness history by them. Until unit 10, the console and the
   manifest list not-applicable records, and other outputs show each run as its own entry, named by
   the scenario with its coordinates appended so JUnit and CTRF test names stay unique. Then give
   `record`, `crawl`, and `repl` the first run, let `audit` and the MCP tools form runs as `run`
   does, and lift unit 4's "not yet supported" check for every command except `doctor`, whose device
   path keeps it until unit 11.
10. **Reporting.** Show the run matrix and the not-applicable status in the HTML report, JUnit and
    CTRF output, notification payloads, and the serve Web UI.
11. **`doctor`.** List each scenario's runs and the devices that fit them, and lift the remaining
    "not yet supported" check on its device path.
12. **`bajutsu config schema`.** Add a `config` command group whose `schema` command prints the
    config's JSON Schema from the registry, and update the
    existing `bajutsu schema` command, whose scenario schema changes shape with `preconditions`,
    `setup`, and `cleanup`.
13. **Docs.** Update `docs/configuration.md`, `docs/scenarios.md`, `docs/drivers.md`, `docs/cli.md`,
    `docs/run-loop.md`, `docs/reporting.md`, `docs/evidence.md`, `docs/dsl-grammar.md`,
    `docs/codegen.md`, `docs/cookbook.md`, `docs/showcase.md`, `docs/devicefarm.md`,
    `docs/ios-device-cloud.md`, `docs/self-hosting.md`, `docs/ci.md`, `docs/recording.md`,
    `docs/selectors.md`, `docs/web-ui.md`, `docs/developer-guide.md`, `docs/architecture.md`, `DESIGN.md`,
    `docs/glossary.md`, `docs/getting-started/index.md`, `docs/getting-started/web.md`,
    `docs/api/scenario.md`, `docs/ai-development.md`, and their `docs/ja/` mirrors, as well as
    `README.md`, `README.ja.md`, `deploy/self-host/README.md`, and the demos' READMEs. In
    `DESIGN.md` this includes the `deeplinkScheme` examples.

## Alternatives considered

| Alternative | Why we did not take it |
|---|---|
| Keep the flat list and reject keys from another platform | Catches typos, yet leaves the `device` name clash, adds no place for conditions, and keeps the settings for one purpose scattered |
| Make the platform name the key (`ios: {…}`, exactly one) | Nests the same word twice, as in `targets.web.web:`. A variable key name also forces the JSON Schema to express "exactly one" through a separate rule |
| Pair `platform` with a `configuration` block holding every platform-specific key | Groups keys by which platform uses them rather than by purpose, so app, device, and driver settings mix inside one block, one level deeper |
| A `driver: { kind: xcuitest \| adb \| playwright }` union | Each platform has one actuator today, so a second layer buys nothing. Revisit if a platform gains a second actuator |
| A closed union of platform models in the core | Every new backend would edit the core schema, which contradicts the backend-agnostic design |
| One shared `runsOn` shape for all platforms | Leaves fields no platform can use — a browser on iOS, an AVD on the web — which recreates the flat-list problem |
| Keep `deviceProvider` and `cloudBatch` in the target | Duplicates what [BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch.md) and [BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md) move onto the worker and the run request, and makes the target team decide where a run happens |
| Start before [BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch.md) and [BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md), with an interim home for the removed keys | Avoids the wait, at the cost of a temporary schema that every config would migrate through twice |
| Rename the target's hooks alone | The scenario would keep `before` and `after` for the same phases, so one concept would carry two names |
| Keep both a prelude key and `setup` | Preserves today's splicing, at the cost of two keys serving one purpose |
| Keep a target-level reference to a default prelude file | Keeps the per-scenario override without component resolution in config, yet leaves the duplication with `setup` |
| Fail every run whose device does not match | Running one suite across several OS versions would fail every scenario whose open condition excludes a version |
| Record a run that lacks a listed value as not applicable | A misspelled model would quietly drop coverage while the suite stays green |
| Create a matching device on demand | Bajutsu would own runtime installation, time, and cleanup |
| A range narrows to one device and runs once | Leaves no way to cover several OS versions in one run, which is the reason to write a range |
| Run every minor and patch release a range covers | Multiplies runs by releases that rarely differ in behavior; one run per major version keeps the count bounded |
| Treat a listed `model` as any one of the values | Matches the narrowing meaning of a single value, yet cannot test several screen sizes, which is the reason to list models |
| A separate `matrix` key beside the narrowing fields | Tells the meanings apart by key, at the cost of one more key; one list field per platform already leaves no ambiguity |
| Multiply ranges open on one side by every major version they cover | `<19` would cover majors 0 through 18 and fail nearly every run |
| Let an eligible set mix models when the run fixes none | Which idle device takes the run would change the layout it observes |
| Read device facts off a remote or physical device before this item ships | Keeps Device Farm and physical devices usable with conditions, yet needs a read path per provider; a later item can add it |
| Pin each run to one device by pool order | Deterministic down to the udid, yet serializes `--workers`, since every run of a major version would wait for the same device |
| Key a scenario's conditions by target name | The key's shape would change with whether `targets` is declared, and a scenario run against an iOS target and an Android target could not state both |
| List a scenario's condition fields flat | The file would not show which field applies to which platform, which brings back the flat config's written-but-ignored problem |
| A notation of Bajutsu's own (a subset of comparators) | Readers would have to learn which forms work; npm's grammar is already known and documented |
| PEP 440 specifiers (`>=17,<19`, `==18.*`) | Python's `packaging` handles them, including four-component versions, yet app teams rarely know them, and "the 18 line" needs `==18.*` |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1: `VersionSpec`
- [x] Unit 2: confirm the open facts
- [x] Unit 3: platform registry and models
- [x] Unit 4: schema switch-over, fixtures, and `demos/` configs
- [x] Unit 5: setup and cleanup
- [x] Unit 6: command-line flags
- [x] Unit 7: scenario preconditions
- [x] Unit 8: reading devices
- [x] Unit 9: runs and outcomes
- [x] Unit 10: reporting
- [x] Unit 11: `doctor`
- [x] Unit 12: `bajutsu config schema`
- [x] Unit 13: docs

### Log

- [#2191](https://github.com/bajutsu-e2e/bajutsu/pull/2191) (Units 1–3) — the
  first three units land. No existing config changes behavior.
  - `VersionSpec` in `bajutsu/common/devices/version.py` implements npm's range grammar in-house.
    Adopting a package would have added a dependency for one small parser. Its tests pin the
    desugaring examples of the node-semver README. npm ignores build metadata, and so does
    `VersionSpec`; a prerelease tag fails at load. `majors()` lists the majors that the bounded sides
    of a union cover. An open side adds none, because the pool decides its majors.
  - The registry sits in `bajutsu/common/config/schema/platform/`, one module per platform.
    `validate_group` checks one group against its platform's model. On an unknown key, its message
    lists the fields the block accepts, for a nested block too. The loader does not call it yet;
    unit 4 wires it into `TargetConfig`. A test pins the registry's keys to `backends.PLATFORMS`.
  - Unit 2 found no prelude in the tree outside the tests. No config or scenario sets one.
    Test fixtures in eight files use one: `tests/config/test_config.py`, `tests/test_run_lanes.py`,
    `tests/scenario/test_inline_components.py`, `tests/scenario/test_components.py`, and `tests/analysis/test_impact.py`,
    plus `test_loading.py`, `test_primary_target.py`, and `test_target_groups.py` under
    `tests/scenario/`. `DESIGN.md`, `docs/configuration.md`, and `docs/dsl-grammar.md` describe the
    prelude. Since no tracked config sets a target's `setup:`, no reference resolves to different
    files from different scenario directories.
  - Unit 2 also checked the AVD name. Nothing in the repository reads it yet, and Android CI boots
    API level 34 alone. This unit had no emulator to read. The emulator passes the name on its
    kernel command line. Images from API level 31 expose it as `ro.boot.qemu.avd_name`. Older
    images expose it as `ro.kernel.qemu.avd_name`. That split rests on known emulator
    behavior, not a device read. Our confidence in the split is medium. Unit 8 should read both
    properties, and fail when an emulator reports neither. An `avd` condition then never misses
    without a message. The read stays an open item. Unit 8 must verify it on a real emulator at each
    supported API level.
    For a local emulator, `adb emu avd name` asks the emulator console as a
    further fallback.
  - Two departures from the design text. The design predates `xcuitest.hostAddress`. That key
    moves to `driver.runner.hostAddress` with the rest of the runner block. Both tables now list it.
    The web engine list `WEB_ENGINES` moves beside the web model. Today's loader imports it from
    there.
- [#2193](https://github.com/bajutsu-e2e/bajutsu/pull/2193) (Unit 4) — the schema switch-over lands. The loader reads the eleven grouped
  keys alone, and every config, demo, and test fixture moved with it.
  - `Config` merges `defaults` into each raw target before validation. `TargetConfig` then
    validates `app`, `runsOn`, and `driver` through `validate_group`. A target's `run` uses one
    model per platform: the shared `RunPolicy` joined to the platform's fields. An unknown run key
    lists both sets. Ranges stay strings. `resolve` applies the iOS `en_US` default.
  - The loader takes the config's path and suite root:
    `load_config(text, path=, root=)` and `load_config_file(path, root=)`. A `--config` naming a
    Git source passes its checkout as the root. Every other caller passes the file alone, and the
    root is then the config's own directory.
  - A target may not write `null` on `run.secrets`, an `evidence.redact` list, or a block that
    holds one. The load fails and names the path, so a target never wipes the team's masking.
  - Behaviour change: a config's `evidence.redact.unmaskSecureFields` and
    `unmaskCredentialNames` now take effect. The old resolver dropped both, so masking stayed on.
    A value in `defaults` reaches every target.
  - Serve checks a request's `backend` against the target for run, record, and crawl, and
    answers a mismatch with a 400. Routing never widens such a pair to any worker. An
    `environment: appium` run of a scenario that mixes a grid target with a local one gets a 400 at
    dispatch, as the design asks.
  - A run with no `--target` takes its primary target from the first file's first declared name.
    `--tag` or `--exclude` can drop every scenario on that target. `run` then infers the primary
    again, from the first scenario left. The showcase's Android device-group lane needs this fix: its
    files list the iOS scenario first. The stale iOS primary was still acquired, and the stricter
    `--backend android` check then exited 2. The check itself keeps its rule.
  - This unit removes `deviceProvider`, `cloudBatch`, `cloudBatchBudget`, `requires`, and the
    server's budget machinery. `run-set` requires a batch-provider `environment`. A request that
    still names `deviceBudget` gets a 400. The plain run request accepts
    `environment: appium`. Every device-driving command takes `--worker-config` with an `appium`
    environment, and `triage --rerun` forwards it. `--udid` no longer accepts a URL.
  - Not yet supported: `_select_actuator_or_exit` refuses a target with a `runsOn` condition for
    `run`, `record`, `crawl`, `repl`, and `audit`. The MCP doctor tool and `doctor`'s screen probe
    refuse it too. `--backend fake` skips the check with one notice. `Effective.conditions` carries
    the declared fields for unit 9.
  - This unit removes `preconditions.setup` and `apply_setups`, and adds
    `preconditions.run.inheritSetup`.
    No prelude existed outside the eight test files unit 2 named. Those tests now cover component
    resolution instead. Target hooks resolve `use:` at load through the new `expand_steps`.
    `hooks.cleanup` still takes `on: error`.
  - A replacement Simulator keeps the captured device type and runtime, or fails the run.
    `simctl.create_device` no longer retries unpinned. Neither the configured device nor the
    newest iPhone stands in any more.
  - Ten departures from the design text, each recorded here:
    - `worker.yaml` names the grid in an `appium:` block beside `environment: appium`, because
      `environment` is a scalar today. The block holds `endpoint` and `platform`.
    - A serve request's `backend` is one token. Capture, enrich, and doctor check it in process.
      Run, record, and crawl leave the check to the spawned command. Routing reads the checked
      value. A `backend: fake` job thus needs no macOS host, like a former `backend: [fake]`.
    - The cost-ordered selection in `backends.py` stays, with `doctor`'s actuator-resolution
      disclosure. With one token per backend, both take the hard-pin path. Removing them changes
      no behavior, so a later cleanup can do it.
    - The `fake` platform's `app` also accepts `startWhen` and `idNamespaces`. The fake driver
      reads the id contract for readiness and for `doctor`'s score.
    - The readiness signal stays `readyWhen` in the run manifest, so older manifests read the same.
    - Doctor's config gate (`preflight.config_checks`) stays as a defensive check. The schema now
      keeps the command line from reaching it. Its remedies name `app.id` and `app.url`.
    - The full docs pass stays with unit 13. This unit rewrote `docs/configuration.md` and
      updated the other pages that still described a removed key as current.
    - Serve's config views take the config's own directory as the suite root, not the upload's
      bundle root or the binding's directory. The run that serve spawns reads the config as a local
      file, so both sides then accept the same hook components.
    - A component file's path refs resolve against the calling scenario's directory, as for any
      component. A prelude rewritten as a component therefore loses its own directory as a base.
      Unit 2 found no prelude outside the tests, so no config changes.
    - `serve --backend` keeps its meaning; [BE-0449](../BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs.md) already deprecated it.
- [#2194](https://github.com/bajutsu-e2e/bajutsu/pull/2194) (Unit 5) — a scenario's phases take the words a target's hooks use: `setup` and
  `cleanup`. The failed outcome is `failure` everywhere.
  - The scenario's `before` and `after` became `setup` and `cleanup`. A cleanup rule's `on` and a
    `capturePolicy` trigger's `result` take `failure` in place of `error`. The loader reads no old
    name, as *Out of scope* says. A scenario that writes `before` or `after`, and a rule or trigger
    that writes `error`, fail at load with a message that names the replacement.
  - The code names follow: `CleanupRule` replaces `AfterRule`, and `RunDefaults` holds `setup` and
    `cleanup`. The showcase fixture moved to `demos/showcase/scenarios/setup_cleanup.yaml`.
  - The report labels the two phases `setup` and `cleanup`: the HTML blocks and their
    `data-phase`, the failure prefix (`setup: …`, `cleanup: …`), and the JUnit body. The evidence
    directory of a hook step takes the same prefix, and `codegen` writes a `// setup` divider.
  - `RunResult.after_verdict` stores `failure` in place of `error`. `report/load.py` reads `error`
    from an older manifest as `failure`. A fixture run from before the rename pins that read.
  - Three departures from the design text:
    - The stored keys `before_outcomes`, `after_outcomes`, and `after_verdict` keep their names.
      The design renames the stored value alone. Keeping the keys lets an older reader still parse
      the manifest; its offline re-render falls back to the baked report.
    - `report/load.py` also rewrites a stored `scenario.yaml` that uses `before`, `after`, or
      `error`. The scenario model now rejects those names, so without this rewrite an earlier run
      would fail to load in spite of its manifest.
    - The CTRF record's `extra` names the phases `setup` and `cleanup`, so a CTRF consumer that read
      `extra.before` or `extra.after` must switch to the new keys.
  - This unit updated the pages that describe these names. The full docs pass stays with unit 13.
- [#2195](https://github.com/bajutsu-e2e/bajutsu/pull/2195) (Units 6–7) — the command-line flags read the regrouped fields, and a scenario's
  `preconditions` takes the target's group names.
  - Unit 6: `parse_engine_flag` reads `--browser` and each `--browsers` entry. It uses the model
    of `runsOn.browser.engine`. A `--browser` replaces that field, and so does a `--browsers`
    matrix. A listed engine then stops counting as a condition. Each flag's help text names the field the flag overrides. That holds
    for `run`, `record`, `crawl`, and `repl`. The `triage --rerun` and MCP run docstrings name it
    too. The flags still act through the unchanged `Effective` names.
  - Behaviour change: `record` and `crawl` default `--system-alert-handling` to the target's
    `run.systemAlertHandling`. A target that writes `false` thus turns the guard off there too.
    Their `--erase`, and that of `repl`, keep their own default. The help says `run.erase` does not
    apply.
  - Unit 7: `preconditions` holds `app`, `runsOn`, and `run`. The top-level `systemAlertHandling`
    moved to `run.systemAlertHandling`. The top-level `iosTipKitHandling` moved to
    `run.tipKitHandling`. An old key fails at load, and the message names its new home. A
    scenario's `app.reinstall` is unset by default.
  - Behaviour change: the crash-retry recovery reads the merged `reinstall`. A target that writes
    `app.reinstall: overwrite` thus turns off the forced erase on a retry for its scenarios. The
    same holds for the device replacement that follows that erase. A scenario that writes its own
    `reinstall: clean` keeps both. The target field is the default for its scenarios, and
    `overwrite` declares that the app data must survive a lease.
  - The target gains `app.reinstall` and `app.launch.deeplink` on iOS and Android. It gains
    `runsOn.seedPhotos` on iOS. They resolve onto `Effective.reinstall`, `.deeplink`, and
    `.seed_photos`. The seeded photos rebase against the config file.
  - `resolve_preconditions` merges a scenario over one target. The result is a
    `ResolvedPreconditions`, which the platform environments read in place of the scenario model.
    `record`, `crawl`, and `repl` build theirs from the target and their own `--erase`.
  - `run` and `audit` check each selected scenario against the targets it drives. The check comes
    before any device work, and before the command fills in run defaults. Four cases fail:
    - an `app` field no driven platform has;
    - an iOS field of `run` with no iOS target driven;
    - a malformed `runsOn` block;
    - a merged `seedPhotos` without an effective `run.erase`.
  - A condition in a scenario's `runsOn` meets the refusal of unit 4, "not yet supported". The
    `--backend fake` flag skips the refusal with one notice.
  - `load_stored_scenario_file` also regroups the flat keys of a stored plan. It moves the
    top-level run fields too, so earlier runs still load.
  - Four readers moved to the new groups: the Device Farm `launchEnv` collision check, the
    `analysis/impact` deeplink read, code generation, and the report's preconditions table. Every
    scenario under `demos/` moved, as did every test fixture.
  - Five departures from the design text:
    - The scenario model keeps each `runsOn` block as written. The import contract keeps the
      scenario schema off the config. A malformed block thus fails at `run`, `audit`, and
      `bajutsu lint` (and the serve editor's lint), not when the scenario loads.
    - `Effective` gains `declared_platform` and the `schema_platform` property. A `fake` target
      resolves to the iOS-shaped sub-config. Its `platform` thus cannot pick the models to check.
    - `ResolvedPreconditions` keeps the scenario's launch environment and arguments apart. The
      environments merge and append them over the target's as before. No launch path changed.
    - `_filter_scenarios` writes `run.tipKitHandling` when the guard ends on or a flag names it.
      A scenario that drives no iOS target never gains the iOS field in its stored plan.
    - Unit 6 changes no `--scenarios` flag. `run` takes `--scenario` files. `serve` alone has
      `--scenarios`, which names no target field. `crawl` has no `--browser`.
  - Two further refusals keep a seeded photo from going ignored. A non-primary target of a
    multi-target scenario with a merged `seedPhotos` fails, because the run stamps `run.erase` and
    seeds for the primary alone. `record`, `crawl`, and `repl` exit 2 on `--no-erase` against a
    target that seeds photos. A `fake` target keeps reading the scenario's iOS locale, as the flat
    `locale` let it.
  - This unit updated the pages that describe these names. The full docs pass stays with unit 13.
- [#2196](https://github.com/bajutsu-e2e/bajutsu/pull/2196) (Units 8–9) — `run` reads each available device and forms its runs.
  Every command except `doctor` drops the "not yet supported" refusal.
  - Unit 8: `bajutsu/common/devices/facts.py` reads each device through the simctl and adb layers.
    On iOS it reads the device-type name from `simctl list devicetypes` and the runtime version. A
    device's own name is free-form, so the read never compares it. On Android it reads
    `ro.build.version.sdk` and, for an emulator, the AVD name. On the web it reads the version of a
    brief headless Playwright launch. A device the read cannot answer for fails the run with exit
    code 2.
  - The AVD name reads `ro.boot.qemu.avd_name`, then `ro.kernel.qemu.avd_name`, then
    `adb emu avd name`. An emulator that reports none fails. The tests use fake adb output alone.
    The read on a real emulator at each supported API level is still unverified, so it stays open.
  - A target an `appium` grid serves fails on any effective condition. A physical iPhone does too.
    The check covers each target alone and runs before any device work. The Device Farm provider
    refuses a job whose target or scenario declares a condition. It refuses before any upload.
  - Unit 9: `bajutsu/common/devices/runs.py` forms a target's runs and combines them. It picks
    each run's eligible set too. `bajutsu/run/device_matrix.py` merges each scenario's block over
    its targets. It reads each pool once, then groups the runs that take the same devices into
    cells. `run` keeps today's path when no scenario runs under a condition.
  - Each run's result carries `coordinates` and `run_coordinates`. JUnit and CTRF names append the
    coordinates. The manifest, schema version 14, lists not-applicable records under
    `notApplicable`. An invocation where every record is not applicable exits with code 1 and
    prints `no run executed`. A line before the verdict counts passes, failures, and not-applicable
    records.
  - The hosted runs table gains `run_coordinates` (migration `0024`). The flakiness history keys an
    invocation by its target and coordinates beside its OS.
  - `record`, `crawl`, and `repl` take the first run's device. `audit --repeat` forms runs as `run`
    does, and an MCP run is a `bajutsu run`. The MCP doctor tool and `doctor`'s screen probe keep
    the refusal until unit 11.
  - Seven departures from the design text:
    - Cells run one after another, each on pools narrowed to its eligible sets. `--workers` spreads
      a cell's runs over its identical devices.
    - Participants on one pool never share a device. The conditioned sets take their devices
      first, in declared order. An unconditioned target on the same pool takes the devices left.
    - Existing histories continue rather than start fresh. A null row reads as the empty key. An
      older manifest without coordinates does too. No run before this unit could carry a
      condition. An unconditioned scenario thus keeps one history across the upgrade.
    - An invocation's hosted row holds the coordinates all its results share. A row whose results
      ran on two or more coordinates holds the distinct key `*`. It never merges with an
      unconditioned history. A history per run needs a row per run, which unit 10 can add.
    - A scenario's single `browser.engine` replaces the target's engine for its runs. `--browsers`
      beside any remaining condition exits 2, `browser.version` or another.
    - `--step` exits 2 when the conditions form more than one run.
    - `audit --repeat` reports every run it can, then exits 1 when a run had no device.
  - This unit updated the pages that describe these behaviors. The full docs pass stays with unit
    13.
- [#2200](https://github.com/bajutsu-e2e/bajutsu/pull/2200) (Units 10–12) — the reports show the run matrix and the not-applicable records.
  `doctor` lists each scenario's runs, and `bajutsu config schema` prints the config's
  JSON Schema.
  - Unit 10: the manifest, schema version 15, gains `runMatrix`. That grid keys each cell by
    scenario and coordinates. A cell holds a run or a not-applicable record. The HTML report renders
    the grid and counts the records in a header chip. It lists each reason apart, and each scenario
    card names its coordinates.
  - JUnit lists each not-applicable record as a `<skipped>` case, and CTRF as a `skipped` test. CTRF
    carries a run's coordinates under `extra.coordinates`. The webhook payload counts the records
    and names the coordinates of a run in error. The serve run history shows the count as `N n/a`.
  - A run that no condition formed keeps the shape of every output. A test pins each output for
    that case.
  - Unit 11: `doctor` prints a `runs:` section when a condition applies. It reads the `--udid` pool
    as `run` does and forms the same runs. Each run lists its eligible devices, or the reason it
    has none.
  - With no pool to read, `doctor` lists the declared runs alone. An open range then reads as "one
    run per available major version". A grid target, a physical device, and an unreadable pool all
    take this path.
  - The screen probe of `doctor` and the MCP doctor tool score the device of the first run. That
    device is the one `record` takes. No command refuses a condition as "not yet supported" now.
  - Unit 12: `bajutsu config schema` prints a JSON Schema built from the config models. The
    registry supplies each platform's groups. Each target is a `oneOf` keyed by `platform`.
    `defaults.platforms` lists every platform's groups with each field optional. `bajutsu schema`
    now states a scenario's `preconditions.runsOn` per platform from the registry.
  - The `exists` assertion now states its inline form in both schemas, as files write it. The model
    stores the selector under `sel`, which no file writes.
  - A test pins both schemas to the models, and validates every config the repository ships.
  - Two departures from the design text:
    - The `runs:` section is informational. A run with no device does not change the exit code of
      `doctor`.
    - The hosted runs table keeps one row per invocation. Unit 9's note left a row per run to this
      unit. The design does not ask for one, so the row stays as unit 9 made it.
  - This change updated `docs/cli.md` and `docs/reporting.md` in both languages. The full docs pass
    stays with unit 13.
- [#2201](https://github.com/bajutsu-e2e/bajutsu/pull/2201) (Unit 13) — the docs pass. Every page unit 13 lists now matches the code, in both
  languages. This unit completes the item.
  - Units 4–12 had already rewritten the old keys and scenario fields on the pages they touched. This
    unit checked every listed page for the keys of *Where each old key goes*. It loaded each config
    and scenario example in them through the loader. Two examples did not load, and
    this unit fixed both. The `interrupts` target in `docs/scenarios.md` lacked `platform` and
    `app.id`. The physical-device target in `docs/ios-device-cloud.md` lacked `app.id`.
  - The pages now describe the behavior units 8–12 added:
    - `docs/configuration.md`: a run-matrix example, the outputs that list a not-applicable record,
      `doctor`'s `runs:` section, and `bajutsu config schema`.
    - `docs/scenarios.md`: a scenario's own device conditions.
    - `docs/run-loop.md`: how `device_matrix.py` plans cells, and the new `RunResult` fields.
    - `docs/cli.md`: the not-applicable exit code, and coordinates in the flakiness key.
    - `docs/recording.md`: the device `record` takes.
    - `docs/codegen.md`: a generated test carries no condition.
    - `docs/devicefarm.md`: a Device Farm job refuses a condition.
    - `docs/web-ui.md`: the `N n/a` count.
    - `docs/drivers.md`: the notice under `--backend fake`.
    - `docs/glossary.md`: matching, in the `device` entry.
    - `docs/architecture.md`: the `config` command, and the `preconditions` and `json_schema`
      modules.
    - `DESIGN.md` §3.3: the run matrix and its determinism. `README.md` and `README.ja.md` list device conditions.
  - Two statements units 4 and 9 left behind were stale. `doctor`'s screen probe no longer refuses
    a condition, as unit 11 changed. The glossary no longer says that conditions go unmatched.
  - One example stays illustrative. The `DESIGN.md` §8 config names a hook component,
    `./scenarios/showcase/_setup.yaml`. The tree holds no such file, so that example loads only
    once someone adds one.

## References

- [BE-0126](../BE-0126-per-platform-effective-config/BE-0126-per-platform-effective-config.md): the per-platform split of the resolved `Effective`.
- [BE-0358](../BE-0358-device-os-as-a-first-class-fact/BE-0358-device-os-as-a-first-class-fact.md): `DeviceOS` and the recorded `device_runtime`.
- [BE-0228](../BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation.md) and [BE-0076](../BE-0076-web-cross-browser-engines/BE-0076-web-cross-browser-engines.md): `deviceMode` and `browser`, which move into `runsOn`.
- [BE-0392](../BE-0392-scenario-before-after-hooks/BE-0392-scenario-before-after-hooks.md): the `before` and `after` phases that become `setup` and `cleanup`.
- [BE-0236](../BE-0236-device-cloud-provider-abstraction/BE-0236-device-cloud-provider-abstraction.md): `deviceProvider`, which moves out of the target into an `appium` environment of `worker.yaml`.
- [BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch.md) and [BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md): the prerequisites that take over where a run happens.
- `bajutsu/common/config/schema/target_config.py` and `bajutsu/common/config/resolve.py`: the schema and resolution this item replaces.
