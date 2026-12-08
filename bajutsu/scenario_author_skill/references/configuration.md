**English** · [日本語](ja/configuration.md)

# Configuration, onboarding a target, and doctor

The tool core is app-agnostic. All app-specific differences belong in config, so the same binary and the same drivers run multiple apps. Adding a target means adding one `targets.<name>` entry.

Implementation: `bajutsu/common/config/resolve.py` (resolution) · `bajutsu/common/doctor.py` (convention score). No config ships in the repo root; pass one with `--config` (default filename `bajutsu.config.yaml`) — the demos ship ready-to-run configs, e.g. [`demos/showcase/showcase.config.yaml`](../demos/showcase/showcase.config.yaml) (iOS) and [`demos/web/demo.config.yaml`](../demos/web/demo.config.yaml) (web).

Related: [app-agnostic in concepts](concepts.md#6-app-agnostic-push-differences-into-config) · [drivers](drivers.md) · [scenarios](scenarios.md)

---

## Config layering (defaults × targets)

`bajutsu.config.yaml` has three layers. The resolution order is **defaults < templates < target <
scenario** (the one closer to the test wins). A template is optional. It joins the chain when a
target names one ([below](#templates-templates-be-0471)).

A target accepts eleven keys. Each key groups the settings for one purpose
([BE-0452](../roadmaps/BE-0452-target-config-restructure/BE-0452-target-config-restructure.md)).
Every target must name its `platform`. The loader fails on a key outside these eleven and lists the
keys a target accepts. It never reads the flat keys of earlier releases, such as `bundleId` or
`appPath`.

[BE-0473](../roadmaps/BE-0473-config-run-group-and-interrupts/BE-0473-config-run-group-and-interrupts.md)
removed the `run` group. A target, `defaults`, and `defaults.platforms.<platform>` all refuse it.
Each of its fields moved to the group that already answers the same question. A config that still
writes `run` fails to load. The error names the new location of each field it carries:

| Old key | New location |
|---|---|
| `run.erase: true` | `subject.reinstall: erase` |
| `run.network`, `run.visualCompare`, `run.secrets` | `evidence.collectNetwork`, `evidence.visualCompare`, `evidence.secrets` |
| `run.systemAlertHandling` | one `- systemAlert: <prompt>` entry with its `choice` per rule, in `hooks.interrupts` ([below](#system-alerts-and-tipkit-in-hooksinterrupts)) |
| `run.tipKitHandling: true` | `- tipKit: dismiss` in `hooks.interrupts` |
| `run.ignoredSettings` | `runsOn.ignoredSettings` ([below](#environment-specific-settings-runsonignoredsettings-be-0467)) |

The [`subject`](glossary.md#subject) group was named `app` until
[BE-0470](../roadmaps/BE-0470-subject-group-rename/BE-0470-subject-group-rename.md). A config that
still writes `app`, in a target, a template, or `defaults.platforms.<platform>`, fails to load, and
the error names `subject`. The fields inside the group keep their names, so renaming the key is
the whole edit.

| Key | Purpose | Shape depends on `platform` |
|---|---|---|
| `platform` | Which backend drives the target: `ios`, `android`, `web`, or `fake` | — |
| `subject` | What is under test (an app or a site): its identifier, how to build and launch it, readiness, and the id contract | Yes |
| `runsOn` | Where the target runs: one block per destination, holding device conditions and device state | Yes |
| `driver` | How Bajutsu drives the target | Yes |
| `services` | The services a run depends on: the ones it starts and the ones it reaches | No |
| `hooks` | Steps that wrap every scenario, and what the run clears on its own when it surfaces | No |
| `evidence` | What a run keeps, how it compares, and what it masks | No |
| `paths` | Where files live | No |
| `ai` | Which provider backs the AI paths | No |
| `renderSettle` | Thresholds of the rendered-screen settle signal ([below](#render-settle)) | No |
| `cycleSettle` | When a repeating screen counts as settled ([below](#cycle-settle)) | No |

`bajutsu config schema` prints the JavaScript Object Notation (JSON) Schema of this file
([cli](cli.md#config-schema)). Each target in the schema is a `oneOf` keyed by `platform`. An
editor thus completes the keys of the platform a target names.

```yaml
defaults:                         # shared across all targets
  evidence:
    capture: [screenshot.after, elements, actionLog]
    redact:  { headers: [Authorization, Cookie], fields: [token, password] }
    secrets: [LOGIN_PASSWORD]     # env var names usable as ${secrets.X} (values masked in evidence)
  ai:      { provider: api-key, keyEnv: ANTHROPIC_API_KEY }   # the AI paths' provider/model/endpoint/key (below)
  platforms:                      # the platform-shaped groups, per platform
    ios:
      runsOn: { ios: { locale: en_US } }
reservedNamespaces: [auth, nav]   # team-wide: the id contract for shared flows / components (informational)

targets:
  showcase-swiftui:               # ← selected by --target showcase-swiftui
    platform: ios
    subject:
      id: com.bajutsu.showcase.ios.swiftui
      path: ios/swiftui/build/Showcase.app     # installed before each scenario when present
      build: make swiftui-build                # builds `path` on demand
      launch: { env: { SHOWCASE_UITEST: "1" } }
      startWhen: { exists: { id: [stable.row.1, stable_row_1] } }
      idNamespaces: [stable, horse, search, log, notice, perm, sys, net]
    driver:
      runner: { testRunner: ../../BajutsuKit/Runner/build/dd/Build/Products/BajutsuRunner.xctestrun }
    hooks:
      interrupts:
        - systemAlert: notifications           # answer the notification prompt; --no-system-alert-handling turns the guard off
          choice: grant
        - tipKit: dismiss                      # iOS only: dismiss a blocking TipKit tip (built-in off)
    paths: { scenarios: scenarios }            # this target's scenarios dir (run reads it; record writes here)

  web:                            # a web target (Playwright backend) is identified by URL
    platform: web
    subject: { url: "http://127.0.0.1:8787/index.html" }
    runsOn:
      browser:
        kind: chromium                         # chromium / chrome / edge / firefox / webkit; --browser overrides per run
        emulate: iPhone 13                     # omitted = a desktop context; else a Playwright device preset
        # viewport: { width: 768, height: 1024 }  # a desktop context at this size; refused beside a preset
        # deviceScaleFactor: 1                    # the context's device scale; refused beside a preset
    driver:
      headless: true                           # false = a visible (headed) browser; --headed overrides per run
      # idAttributes: [data-testid, id]        # which HTML attributes name an element, first match wins (BE-0543)
    hooks:
      beforeRun:
        - { name: server, cmd: "./scripts/serve-demo.sh", timeout: 30 }   # exits once :8787 answers
      afterRun:
        - { cmd: "./scripts/stop-demo.sh" }
    paths: { scenarios: demos/web/scenarios }
```

The shape of four groups depends on the platform. Each platform registers its own models for them,
so a key another platform takes fails as unknown on this one, with the accepted fields listed:

| Group | iOS | Android | Web |
|---|---|---|---|
| `subject` | `id`, `path`, `build`, `sourceRoot`, `reinstall`, `launch.env`, `launch.args`, `launch.deeplink`, `startWhen`, `idNamespaces` | `id`, `path`, `build`, `sourceRoot`, `reinstall`, `launch.env`, `launch.deeplink`, `grantPermissions`, `startWhen`, `idNamespaces` | `url`, `launch.env`, `startWhen`, `idNamespaces` |
| `runsOn` | `ios.model`, `ios.os`, `ios.kind`, `ios.family`, `ios.locale`, `ios.seedPhotos` | `android.avd`, `android.apiLevel`, `android.kind`, `android.locale`, `android.seedPhotos` | `browser.kind`, `browser.version`, `browser.emulate`, `browser.viewport`, `browser.deviceScaleFactor` |
| `driver` | `runner.testRunner`, `runner.build`, `runner.hostAddress` | `runner.apkDir`, `nativeZ`, `residentRecovery.readRetries`, `residentRecovery.restart` | `headless`, `idAttributes` |

`runsOn` also takes `ignoredSettings` on every platform. That key names no destination. It lists
the settings the target's environment cannot apply
([below](#environment-specific-settings-runsonignoredsettings-be-0467)).

The test-only `fake` platform takes an optional `subject.id`, `subject.startWhen`, and `subject.idNamespaces`,
and nothing in `runsOn` or `driver`. A `fake` target resolves to the iOS-shaped sub-config.

The shared groups hold the same fields on every platform:

| Group | Fields |
|---|---|
| `services` | `mailbox` (an external inbox the run polls and never starts, [below](#mailbox-the-email-step)) |
| `hooks` | `setup`, `cleanup`, `interrupts` (screens, system alerts, and TipKit, [below](#system-alerts-and-tipkit-in-hooksinterrupts)), and the four external-command lists `beforeRun` / `afterRun` / `beforeScenario` / `afterScenario` with their `sandbox` block ([below](#external-commands-around-a-run-and-each-scenario-hooks-be-0491)) |
| `evidence` | `capture`, `redact`, `collectNetwork`, `visualCompare`, `secrets` |
| `paths` | `scenarios`, `baselines`, `schemas`, `goldens` |

### Choosing the id attributes on the web (`driver.idAttributes`)

A web target reads `data-testid` as an element's identifier. Some pages lack that attribute. On such a
page, a form field, a container, or an unnamed icon button has no stable handle. The
`idAttributes` key lists the attributes to read, in priority order. An element's identifier is the
value of the first listed attribute that the element carries.

```yaml
targets:
  web:
    platform: web
    subject: { url: "http://127.0.0.1:8787/ids.html" }
    driver:
      idAttributes: [data-testid, id]   # default: [data-testid]
```

With this list, the selector `id: foo` matches an element whose `data-testid` is `foo`. It also
matches an element with no `data-testid` whose `id` is `foo`. An element with both attributes answers
to its `data-testid` alone. A selector that matches zero elements, or two or more, still stops the
step with an error. The default list leaves every existing scenario unchanged.

Config load refuses an empty list and a repeated name. Names that differ in letter case count as
repeated. Config load also refuses a name outside `[A-Za-z_][A-Za-z0-9_-]*`. The page query splices
each name into a CSS selector. A bracket or a quote would break that selector.

An element that a listed attribute brings into the snapshot gets its identifier. It gets no label,
unless the snapshot already reports it as a plain text element. A wrapper `<div id="save-row">` around
a button would otherwise repeat the button's label. A `label: Save` selector that passes today would
then turn ambiguous after the list grows.

The Playwright code generator emits `getByTestId` for the default list. For any other list, it emits
a CSS locator that accepts every listed attribute. A generated test can then differ from the run for
one kind of element. That element carries two listed attributes with different values.

Tools can generate unstable `id` values. The determinism audit cannot tell a hand-written `id` from a
generated one. It keeps grading every `id` selector as stable.

### Recording the deployed version of a web target (`subject.version`)

A web run exercises a deployed build, which `manifest.json` cannot name unless the target says where
to read it
([BE-0532](../roadmaps/BE-0532-web-app-version-provenance/BE-0532-web-app-version-provenance.md)).
The optional `subject.version` block has two forms, chosen by `from`. The first reads a JSON document
that the site serves.

```yaml
targets:
  web:
    platform: web
    subject:
      url: https://app.example.test/
      version:
        from: url
        url: https://app.example.test/version.json
        jsonPath: version        # a dotted path into the JSON body
        commitPath: commit       # optional
```

The second reads a value that a `beforeRun` entry of the same target wrote to `$BAJUTSU_OUTPUT`.

```yaml
      version:
        from: hook
        hook: env                # the name of a hooks.beforeRun entry of this target
        key: app_version
        commitKey: app_commit    # optional
```

Config load refuses a block on a platform other than `web`, and a `from: hook` block whose `hook`
names no `beforeRun` entry of the target or an entry that sets `mask: true`. It also refuses a
`from: url` block whose `url` differs from `subject.url` in protocol, server name, or port, or that
carries credentials. A version hosted elsewhere goes through `from: hook`.

The runner reads the value once per run, after the target's `beforeRun` entries. The `url` form sends
one `GET` request with no credentials. The whole read, redirects included, has a 10-second timeout.
It follows at most five redirects, all inside the origin. It reads at most 64 KiB. A number keeps its
digits as written, so `1.10` stays `1.10`. The value only becomes metadata. It never enters a verdict,
and a read that fails leaves a gap with a reason. The keys and the reason codes are in
[the provenance stamp](reporting.md#the-deployed-version-of-a-web-target).

### Defaults

`defaults` holds the shared groups directly. The platform-shaped groups sit under
`defaults.platforms.<platform>`, and apply to that platform's targets alone. One file can hold
defaults for each platform at once. The loader merges `defaults` into a target before it validates
the target. A field the platform requires, such as `subject.id`, may therefore come from the defaults.
The merge follows five rules:

- A dictionary merges key by key, and the target's value wins.
- A target clears an inherited value by writing `null`.
- A list replaces the inherited one, except `evidence.secrets` and each `evidence.redact` list,
  which union (`redact.patterns` [by rule name](#merging-redact)). Replacing them would let a target that adds one secret stop masking every team-wide
  one. `hooks.interrupts` merges form by form, since one list holds three forms: the screen entries
  replace the inherited ones when the target writes any, a `systemAlert` entry replaces the
  inherited entry for the same prompt, and a `tipKit` entry replaces the inherited one. A target
  that adds one screen handler therefore keeps the prompts `defaults` answers. An empty
  `hooks.interrupts: []` still clears every inherited entry. `hooks.use` joins too, by component
  ([below](#reusable-hooks-components-hooksuse-be-0512)).
- A target may not write `null` on those union lists, nor on `evidence` or `evidence.redact`. The load fails and names the path, so a target never wipes the team's masking.
- `ai` merges field by field, as described [below](#ai-provider-ai-be-0047).

`reservedNamespaces` and `doctor` apply to the whole team, so they sit at the top level of the file.
`notify` stays at the top level too. A target has no `notify` of its own, so the top-level list
alone says where results go ([below](#webhook-notifications-notify-be-0099)).

### Sharing a block between targets (`x-` keys)

`defaults` covers a value every target, or every target of one platform, shares. Two variants of one
app often share more than that, such as most of their `subject` block. A YAML anchor covers that case.
The loader ignores any top-level key whose name starts with `x-`, so such a key can host the anchor,
and a target merges it with YAML's `<<` key:

```yaml
x-swiftui-app: &swiftui-app
  launch: { env: { SHOWCASE_UITEST: "1" } }
  idNamespaces: [stable, horse, search, log, notice, perm, sys, net]

targets:
  showcase-swiftui-noax:
    platform: ios
    subject:
      <<: *swiftui-app
      id: com.bajutsu.showcase.ios.swiftui.noax
      idNamespaces: []                  # a key written here wins over the anchor's
```

The `<<` key merges one level deep. A nested block written in the target, such as `launch`,
replaces the anchor's whole `launch` block rather than merging into it. Place the anchor at the
level of the block that differs, here `subject`, not at the level of the whole target. The `x-` prefix
follows the extension-field convention of Docker Compose files. Every other unknown top-level key
still fails to load.

### Templates (`templates:`, BE-0471)

A template is a named, partial target block. A target pulls one in with `extends`. A setting that
targets would otherwise repeat then sits in one place. `defaults` applies to every target, and
`defaults.platforms.<platform>` to every target of one platform. A template fills the gap between
those two layers and a single target. It covers, for example, the targets that build one app in
different ways.

```yaml
templates:
  showcase-ios:                    # any target key, none required
    platform: ios
    subject:
      launch: { env: { SHOWCASE_UITEST: "1" } }
  masked-password:
    evidence: { redact: { fields: [password] } }

targets:
  showcase-swiftui:
    extends: [showcase-ios, masked-password]     # later entries win over earlier ones
    subject: { id: com.bajutsu.showcase.ios.swiftui }
  showcase-uikit:
    extends: ./templates/uikit.template.yaml     # a template kept in its own file
    subject: { id: com.bajutsu.showcase.ios.uikit }
```

A template lives under its own top-level key `templates:`, never under `targets:`. `--target` and
every server endpoint refuse a template's name. `--target` and most endpoints say the name is a
template. Four endpoints refuse it earlier in their scenarios check: `run`, `run_set`, `record`,
and `triage`. Their error reads `target '<name>' has no scenarios dir`. The CLI also lists the
targets. A server error leaves the list out, because one config can hold the targets of other orgs.
A template and a target may share a name, since `extends` looks up templates alone.

The layers fold from the weakest to the strongest:

1. `defaults`
2. `defaults.platforms.<platform>`
3. each `extends` entry, in listed order
4. the target itself

A template may extend other templates. The base folds first, so the extending template wins over
it. A template that two entries both reach, such as a shared base, folds once, at its first position.
A base thus stays weaker than every template that extends it.

Each layer merges under the five rules of [Defaults](#defaults). The `hooks.use` lists of the layers
join in the order above, and a later entry replaces an earlier one with the same component and
`as` ([below](#reusable-hooks-components-hooksuse-be-0512)). A template can clear a value
`defaults` supplies with `null`. `evidence.secrets` and the `evidence.redact` lists union across every
layer. A template's `ai` folds into the target's `ai` first. The result then merges with
`defaults.ai` field by field.

`platform` may come from a template, so a target can omit the key. Every layer that declares
`platform` must agree, the target included. The target cannot override a template's platform.
`platform` decides the shape of `subject`, `runsOn`, and `driver`. A web target must never receive a
template's iOS-shaped blocks. The load fails and names both layers when two of them differ.

An `extends` entry that contains `/` or ends in `.yaml` or `.yml` names a file. Any other entry
names a template under `templates:`. A component's `use` step tells a name from a path the same way
([Scenarios](scenarios.md)). A template file holds one template block, and its rules follow those of
a component file:

- The path resolves against the directory of the file that holds the `extends`.
- The file must stay inside the suite root. A component that its `hooks` call must stay inside the
  [config directory](scenarios.md#where-a-component-file-may-live).
- A relative value inside the file resolves against the file's own directory. The value can be a
  nested `extends` entry, a path field, or a component its `hooks` call with `use`. The path fields
  are `subject.path`, `subject.sourceRoot`, `runsOn.ios.seedPhotos`, `driver.runner.testRunner`, `driver.runner.apkDir`, and `paths.*`.
- A build command (`subject.build`, `driver.runner.build`) is not rewritten. It runs in the config
  file's directory, as a target's own does. Keep a build command and the path it produces in the
  same place. Split across files, the build writes to one directory and the path points at another.
- The file's `extends` names other files alone, since the file has no `templates:` of its own.

A config read from a document with no file may name inline templates alone.

The load fails on an unknown template name, and lists the known ones. It fails on a cycle too, and
prints the cycle's path (`a → b → a`). A key outside the eleven target keys and `extends` also fails, on any template, extended or not.
The loader checks a template's nested fields through the targets that extend it. A template that no
target extends keeps its nested fields unchecked. `bajutsu config schema` narrows that gap for an
editor. It states each template as a partial target of the template's own platform. A template
that omits `platform` gets any platform's partial shape.

### Device conditions (`runsOn`)

A target's `runsOn` says where the target runs. Its fields sit in one block named for the
destination: `runsOn.ios`, `runsOn.android`, or `runsOn.browser`
([BE-0469](../roadmaps/BE-0469-runson-destination-blocks/BE-0469-runson-destination-blocks.md)).
Each field thus names what it limits, so `runsOn.ios.os` reads as an iOS version.

| Platform | Destination block | Fields |
|---|---|---|
| iOS | `runsOn.ios` | `model`, `os`, `kind`, `family`, `locale`, `seedPhotos` |
| Android | `runsOn.android` | `kind`, `avd`, `apiLevel`, `locale`, `seedPhotos` |
| Web | `runsOn.browser` | `kind`, `version`, `emulate`, `viewport`, `deviceScaleFactor` |
| fake | none | none |

`platform` and `runsOn` are separate settings. `platform` names the kind of app under test, which
decides the shape of `subject` and `driver`. `runsOn` limits where that app runs. The loader checks
that the pair is one the table allows, rather than that the two names match. A
`platform: ios` target with `runsOn.browser` fails and names the destinations iOS allows. A `fake`
target has no destination, so any key under its `runsOn` fails. Team defaults hold the same block
under `defaults.platforms.<platform>.runsOn`.

```yaml
targets:
  app-sim:                     # a Simulator
    platform: ios
    subject: { id: com.example.app }
    runsOn:
      ios: { model: "iPhone 16", os: "18" }

  app-device:                  # a real device, taken from --udid
    platform: ios
    subject: { id: com.example.app }
    runsOn:
      ios: { kind: device }

  site:                        # a browser
    platform: web
    subject: { url: https://example.com }
    runsOn:
      browser: { kind: firefox, emulate: "iPhone 15" }
```

Earlier releases wrote these fields flat under `runsOn`. The loader reads no flat spelling. A flat
key fails the load and names the path it moved to:

| Old key | New key |
|---|---|
| `runsOn.model`, `os`, `kind`, `locale`, `seedPhotos` | `runsOn.ios.<same field>` |
| `runsOn.avd`, `apiLevel` | `runsOn.android.<same field>` |
| `runsOn.emulate` | `runsOn.browser.emulate` |

`runsOn.browser.engine` gave way to `runsOn.browser.kind`
([BE-0468](../roadmaps/BE-0468-runson-family-and-any-of/BE-0468-runson-family-and-any-of.md)). An
`engine` key fails the load and names `kind`. Renaming the field keeps every run: a `kind` list runs
once per listed browser, as an `engine` list did.

Some `runsOn` fields are device conditions:

| Platform | Conditions |
|---|---|
| iOS | `ios.model`, `ios.os`, `ios.family`, and a list or `any` on `ios.kind` |
| Android | `android.avd`, `android.apiLevel`, and a list or `any` on `android.kind` |
| Web | `browser.version`, and a list on `browser.kind` |

A list on `model` or `avd` counts as a condition too. A version range uses npm's
[node-semver range grammar](https://github.com/npm/node-semver#ranges), such as `">=17 <19"`.
The loader refuses a malformed range. Quote a decimal version: YAML reads `18.10` as `18.1`.

Bajutsu reads each available device before the run and matches it against these conditions. See
[BE-0452](../roadmaps/BE-0452-target-config-restructure/BE-0452-target-config-restructure.md).
What it reads depends on the platform:

| Condition | Read from | Comparison |
|---|---|---|
| iOS `model` | the simctl device-type name of the udid | exact |
| iOS `os` | the Simulator's runtime version | version range |
| iOS `family` | the `productFamily` of a Simulator's device type, or the `deviceType` that `devicectl` reports for a real device | `iphone` or `ipad`; the first listed family the run's devices have |
| Android `avd` | the emulator's Android Virtual Device (AVD) name, from `ro.boot.qemu.avd_name`, then `ro.kernel.qemu.avd_name`, then `adb emu avd name` | exact; a physical device never matches |
| Android `apiLevel` | `ro.build.version.sdk` | version range on an integer |
| Web `browser.version` | the version of the browser Playwright launches | version range |

The pool is every udid of `--udid`. An emulator that reports no AVD name fails the run. An `avd`
condition thus never misses a device without a message.

A run is one scenario on one set of coordinates. Two kinds of condition multiply runs:

| Field | Runs | When no available device fits |
|---|---|---|
| a list on `kind`, `model`, `avd`, or `browser.kind` | one per listed value | the run fails, naming the value |
| a range bounded on both sides, such as `">=17 <19"`, `"18"`, or `"33 - 35"` | one per major version the range covers | the run fails, naming the major version |
| a range open on a side, such as `">=18"` | one per major version the available devices have in the range | one record is **not applicable** |
| a single `model` or `avd` | no extra run | the run fails |
| `family`, a single value or a list | no extra run | the run fails, naming the families |

On Android each API level counts as one major version. A `browser.version` range never multiplies
runs: it narrows the launched browser instead. A not-applicable record carries no verdict of its
own. Every output lists it apart from the passes and failures ([reporting](reporting.md)):

- the console and the manifest
- the HTML report's run matrix
- JUnit and Common Test Report Format (CTRF), as a skipped test
- the webhook payload

An invocation where every record is not applicable exits with code 1 and prints `no run executed`.
A multi-target scenario runs every combination of its targets' runs.

The target below lists two models over a range bounded on both sides. Each of its scenarios makes
four runs, one for each model on iOS 17 and on iOS 18:

```yaml
targets:
  app:
    platform: ios
    subject: { id: com.example.app }
    runsOn:
      ios:
        model: ["iPhone SE (3rd generation)", "iPad Pro 13-inch (M4)"]
        os: ">=17 <19"
```

A scenario declares no condition of its own. A scenario that needs an iPad names a target that runs
on one, such as `targets: [app-ipad]` ([scenarios](scenarios.md#preconditions-environment-setup)).
A range on a target thus multiplies every scenario of the target. Take a pool with iOS 17 and iOS 18:
`os: ">=17"` then runs every scenario twice. For one run per scenario, a target names one major
version, such as `os: "18"`. It may also leave `os` out.

Each run takes a device from its eligible set. The set keeps the devices that meet the run's
conditions. When the run fixes no model, the set then keeps the first model in pool order with
enough devices at one release. Within that model, it keeps the newest release that has enough. Every member shares one
model and one release, so `--workers` spreads runs over identical devices.

A target can name a device family instead of a model. Apple renames device types with each Xcode
release. An exact `model` then stops matching on a host whose Xcode lacks that type. `family` takes
`iphone`, `ipad`, or a priority list of both, and a list never multiplies runs. Each run takes the
first listed family that its devices have. The order in the list alone decides the winner. The same
pool thus always resolves the same way. The eligible set then narrows to the winning family. A
winner with too few devices fails the run, which never falls back to the next family. A list of two
or more families adds the winner to the run's coordinates (`family=ipad`). The run label, the
manifest, and the flakiness history then keep the runs on each family apart. `family` and `model`
both name the device a run takes, so declaring both fails the load.

A list on `kind` runs each scenario once per listed kind. `kind: [simulator, device]` runs it on a
Simulator and on a real device. Each run adds its kind to the coordinates (`kind=device`). The run
then drives the XCUITest destination of that kind. The pool must hold both kinds. Bajutsu reads each
udid of `--udid` through the listing that shows it:

- `simctl` for a Simulator
- `devicectl` for a real device

A udid that neither listing shows fails the read. A listed kind that the pool lacks fails its run.
The message names the kind, so no run goes missing without a word.

```yaml
targets:
  app:
    platform: ios
    subject: { id: com.example.app }
    runsOn:
      ios:
        kind: [simulator, device]   # one run on each
        family: [ipad, iphone]      # each run takes an iPad when its pool has one
```

`record`, `crawl`, and `repl` never multiply runs. Each takes the first listed value, the first
listed family a fitting device has, and the newest major version the pool has within the range. Each
exits 2 when no device fits. `doctor` lists the
target's own runs, and each scenario's runs when `--scenario` names a file, with the devices that
fit each one ([doctor output](#output)). Its screen probe
scores the device of the first run. `--backend fake` matches no condition, and says so once. A
target whose `runsOn.ios.kind` includes `device` may not declare `model` or `os`. Bajutsu does not
compare a real device's model or release. A real device does report its family, so
`family` stays allowed there. A target an `appium` grid serves has no pool to read, and neither does
a Device Farm job. A condition there fails before any device work and names the field.

An Android target names its kind of device with `runsOn.android.kind`
([BE-0518](../roadmaps/BE-0518-android-routes-and-kind-any/BE-0518-android-routes-and-kind-any.md)).
The field takes `emulator`, `device`, or a list of both, and defaults to `emulator`. A target that
drives a real Android device must declare `kind: device`. Before any device work, the run reads
whether its device is an emulator. A device of another kind stops the run, and the message names
the `runsOn.android.kind` field. A list runs each scenario once per listed kind, as on iOS. A target
whose kind includes `device` may not declare `avd`. A real device has no Android Virtual Device
(AVD) to match. `apiLevel` stays allowed.

`kind: any` lets a target accept either kind, on iOS and on Android alike. Every run still lands on
one concrete kind. A list may not contain `any`, because a list means one run per kind. An `any`
target may not declare the conditions a `device` target may not declare. An iOS `any` target also
may not set `driver.runner.testRunner` to a prebuilt runner. A prebuilt runner fits one kind, and
the free devices would pick the kind.

Before a run leases a device, Bajutsu judges each kind's route against the scenario. A kind is a
candidate when its route advertises every capability the target's steps need, lifecycle hooks
included, and supports every setting in effect that the target does not declare under
`runsOn.ignoredSettings`. A scenario with a device-control step such as `push` leaves an iOS target
with `simulator` alone. A pool that holds a free device of more than one candidate kind takes the
virtual one. A run with no candidate kind, or a pool with no device of any candidate kind, fails
before any device work and names what each route lacks. The kind that a run took joins its
coordinates, so a virtual and a real run keep two flakiness histories. `record`, `crawl`, and `repl`
have no scenario, so they judge the target's settings alone. `--kind` names the one kind to run on.
A device group shares one device, so it keeps the kinds that every member accepts. A target an
`appium` grid serves ignores `kind`, because the grid is one environment.

Three `runsOn.ios` fields are device state rather than conditions. A single `kind` (`simulator` or
`device`) selects the XCUITest destination. `locale` pins the language a run applies. iOS keeps the built-in
`en_US` when `locale` is unset. `seedPhotos` lists the images seeded into the photo library. A
scenario may replace `locale` and `seedPhotos` under `preconditions.device.ios`. On Android,
`runsOn.android.locale` and `runsOn.android.seedPhotos` are device state in the same way, and a
scenario may replace either under `preconditions.device.android`. The web block's
`emulate` likewise selects a device mode rather than matching a device, and `viewport` and
`deviceScaleFactor` set the size the browser context is created with.

#### Web viewport size

`runsOn.browser.viewport` takes a positive integer `width` and `height` in CSS pixels, and
`runsOn.browser.deviceScaleFactor` takes a positive number. Every scenario on the target then starts
at that size with the desktop user agent and pointer input, so a team can check the layout at a
chosen breakpoint without the mobile user agent a device preset brings. Either key may appear alone.
A target with neither key gets the browser's own default size, as before.

```yaml
runsOn:
  browser:
    kind: [chromium, firefox, webkit]   # each browser of the matrix gets the same size
    viewport: { width: 768, height: 1024 }
    deviceScaleFactor: 1
```

The two keys cannot be combined with a device preset in `emulate`. A preset sets its own size and
scale, so config load fails on the combination with an error that names both keys. The default
`emulate: desktop` combines freely with them. A scenario can still resize the page mid-run with the
[`setViewport`](scenarios.md#setviewport) step; the next scenario starts at the target's size again.

A baseline image records one size, so a `visual` assertion compared at another size reports a size
mismatch. Give a target that sets `viewport`, or a preset in `emulate`, its own `paths.baselines`
when another target runs the same scenarios.

#### Web sign-in state

A web target's `subject.context` block starts every browser context signed in. The scenario needs no
login step. The block holds Cookies, a Playwright storage-state file, or both
([BE-0529](../roadmaps/BE-0529-web-browser-context-auth-injection/BE-0529-web-browser-context-auth-injection.md)).

```yaml
subject:
  url: http://127.0.0.1:8787/
  context:
    storageState: auth/state.json        # a Playwright storage-state file, inside the suite
    cookies:
      - name: session
        value: "${secrets.session_token}"  # a secret or a hook output, never a literal credential
        httpOnly: true
        sameSite: Lax
```

A Cookie takes these keys:

- `name` and `value`
- `domain`, which defaults to the hostname of `subject.url`
- `path`, which defaults to `/`
- `secure`, `httpOnly`, `sameSite`, and `expires`

The listed Cookies overlay the Cookies of the state file.

A value may name `${secrets.<name>}` or `${hooks.<name>.<key>}`. The runner substitutes it after the
setup commands finish and before the browser starts. The recorded scenario keeps the token. A token
that names nothing the run provides fails the scenario before the first step.

A literal `storageState` path resolves against the directory of the config file. The file must stay
inside that directory. A reset context and a relaunched browser apply the same block again.

A command can also generate the state file. It writes the file into the directory that
`BAJUTSU_SCRATCH_DIR` names, and reports the path through its output file:

```yaml
subject:
  url: http://127.0.0.1:8787/
  context:
    storageState: "${hooks.login.statePath}"
hooks:
  beforeRun:
    - name: login
      cmd: "./scripts/sign-in.sh"   # writes $BAJUTSU_SCRATCH_DIR/state.json and statePath=...
```

A path built from a `${hooks.*}` token must resolve inside a scratch directory: the run's, or the
scenario's. Any other result fails the scenario before the launch. The path accepts no other token.

Before any device work, the load checks each `${hooks.*}` token of the block that a scenario ends up
with. A token must name a `beforeRun` or `beforeScenario` entry the scenario can read. A target token
that the scenario overrides does not count. The `record`, `crawl`, and `repl` commands run no
`beforeScenario` entry, so a target they use reads a `beforeRun` entry instead.

A scenario writes the same block under `preconditions.subject.context`. Cookies merge with the
target's by `name`, `domain`, and `path`, and the scenario's entry wins. A scenario's `storageState`
replaces the target's. The value `context: null` drops the target's block. A target of any other
platform fails at load when it declares the block.

The report names what a scenario started with. It lists the Cookie names of each web target. It
also says whether a storage-state file seeded the context. It records no value
([reporting](reporting.md)).

A `context` value can read the output of a `hooks` entry. Bajutsu masks the outputs of that entry,
as if it set `mask: true`. A literal value gets no such masking: the run copies the scenario or
config text into its evidence. Write a credential as a `${...}` token.

Request headers have their own group, described next.

#### Web request headers

The `headers` group of `subject.context` adds request headers to chosen origins
([BE-0565](../roadmaps/BE-0565-web-scoped-request-headers/BE-0565-web-scoped-request-headers.md)).
Use it when a header switches the app's behavior. Examples are a feature flag, an A/B bucket, and a tenant.

```yaml
subject:
  url: http://127.0.0.1:8787/
  context:
    headers:
      values: { X-Feature-Variant: mobile }
      scope: sameOrigin        # sameOrigin (default) | all | ["https://api.example.test"]
```

| Scope | Requests that get the headers |
|---|---|
| `sameOrigin` | Requests to the origin of `subject.url` |
| `all` | Every request |
| A list | The `sameOrigin` requests, plus the requests to each listed origin |

- An origin is a protocol, a hostname, and a port. A list entry is the URL of an origin. An entry with a path or a query fails at load.
- The scope tests the address of each request, not the page that sends it. A redirect from the app to another origin carries no injected header.
- A name that a browser never lets a page set, such as `Cookie` or `Host`, fails at load. Set a Cookie under `cookies`.
- A value takes the same tokens as a Cookie value: `${secrets.*}`, `${hooks.*}`, and `${row.*}`.
- A listed origin gets the header even when its server never allowed that header name. The scope is the single barrier.

A scenario writes the same group under `preconditions.subject.context`. The `values` map merges by
name, ignoring case. The scenario's entry wins. A `scope` governs the headers written at its own
level alone. A scenario thus cannot widen where an inherited header travels. The value
`context: null` drops the whole block, Cookies included.

The group works on `chromium`, `chrome`, `edge`, and `firefox`. Chromium-based browsers use the Chrome
DevTools Protocol. Firefox uses a WebDriver BiDi connection that the driver opens on a local debugging
port ([BE-0568](../roadmaps/BE-0568-web-headers-firefox-webkit/BE-0568-web-headers-firefox-webkit.md)).
A run on `webkit` fails before the browser starts and names the field and the browser. WebKit has no
request interception that keeps the scope, and a local proxy there would need the browser to ignore
certificate errors. We measured the group on headless and headed Chromium, on an installed Chrome,
and on headless Firefox. We have not measured Edge yet.

The run records each injected header name and its scope in `manifest.json`. The key is
`requestHeaders`, and a value never appears. Each `network.json` exchange lists the added names under
`injectedHeaders`, with a masked value. The names join the run's masked-header set. Bajutsu masks a
value that reads a `${hooks.*}` output, as if the command entry set `mask: true`.

Some limits remain. A request from a Service Worker or a popup gets the header but never becomes
an exchange. A `sleep` step and the email wait keep the browser's events flowing. A paused request thus never waits for the pause to end. Any
other call that blocks without touching the browser still holds a matching request until it
returns. A slow `command` hook is one example, and an `http` step waiting on its timeout is
another.

A WebSocket handshake carries no injected header, whether the page or a Web Worker opens the socket.
We measured the Chromium mechanisms that could reach the handshake. None adds a header inside the
scope alone ([BE-0569](../roadmaps/BE-0569-web-headers-websocket-handshake/BE-0569-web-headers-websocket-handshake.md)).
A context-wide header would reach the handshake, but it would also reach every other origin. A
scenario can still check how the server answers a header. The `websocket` step opens a separate
socket from the runner and sends its own `headers`
([`websocket`](scenarios.md#websocket-send-messages-and-wait-for-a-reply)). The page's socket
still carries no injected header.

#### Android app locale (`runsOn.android.locale`, BE-0478)

`runsOn.android.locale` sets the language of the app under test. It takes the spelling of
`runsOn.ios.locale`, such as `ja_JP`. The run converts it to a Best Current Practice 47 (BCP 47)
language tag (`ja-JP`). Before every launch, the run sets the tag with `cmd locale set-app-locales`
and reads it back. A mismatch fails the start and names the package and the locale.

```yaml
targets:
  shop-android:
    platform: android
    subject: { id: com.example.shop }
    runsOn:
      android: { apiLevel: ">=33", locale: ja_JP }
```

The per-app language differs from the iOS locale in three ways:

- **Unset keeps the device's language.** iOS falls back to a built-in `en_US`; Android sets none.
  An earlier run may have left a per-app language on the reused emulator. On API level 33 and later,
  the run clears it, so the app follows the device's own language.
- **It needs API level 33.** `cmd locale` exists from API level 33. Two checks enforce that:
  - When `runsOn.android.apiLevel` admits an earlier level, the run fails before any device work.
    The message suggests narrowing `apiLevel`.
  - When `apiLevel` is unset, the run reads the device's level at start and fails there.

  A run that sets no locale merely logs a warning when it cannot read the level.
- **System dialogs keep the emulator's language.** The per-app language reaches the app alone. A
  runtime permission prompt stays in the language of the emulator image. iOS, by contrast, also pins
  the Simulator's system language. Address a system dialog's buttons with an `id` selector, because
  their text follows the image.

### Resolution (`resolve` → `Effective`)

`resolve(config, target)` builds the effective values `Effective` (a frozen dataclass) for one target.
An undefined target raises `KeyError` (the CLI exits with code 2). The platform-specific knobs below
— each platform's own identifier plus the web-only `headless` / `browser` / `device_mode` — are not
flat `Effective` attributes: `Effective.platform_config` narrows to one of three mutually exclusive
sub-configs (`IosConfig` / `WebConfig` / `AndroidConfig`) keyed by the target's `platform`
([BE-0126](../roadmaps/BE-0126-per-platform-effective-config/BE-0126-per-platform-effective-config.md)).
Read them through `bajutsu/common/config/accessors.py`'s narrowing helpers — `require_ios` / `require_web` /
`require_android` for code already committed to one platform, or the "soft" `ios_bundle_id` /
`web_base_url` / `web_engine` / `android_package` for code that reads a value defensively across
platforms — rather than `effective.bundle_id` directly, which does not exist.

| `Effective` field | Source | Notes |
|---|---|---|
| `platform` | `platform` | the target's platform (`ios`/`android`/`web`); a `fake` target reads as `ios`, since it resolves to the iOS-shaped sub-config |
| `backend` | `platform` | the target's platform as a one-entry list, from which the actuator is selected ([drivers](drivers.md#backend-selection-and-the-actuator)); `--backend` may replace it, but only with the same platform, its actuator, or `fake` |
| `platform_config.bundle_id` (`IosConfig`) | `subject.id` | iOS target identifier |
| `platform_config.base_url` (`WebConfig`) | `subject.url` | web target URL (Playwright backend) |
| `platform_config.package` (`AndroidConfig`) | `subject.id` | Android target identifier |
| `platform_config.app_path` / `.build` (`IosConfig`, `AndroidConfig`) | `subject.path` / `subject.build` | the built app a run installs before each scenario (if missing), and the shell command that builds it on demand |
| `platform_config.source_root` (`IosConfig`, `AndroidConfig`) | `subject.sourceRoot` | optional: the app's source repository, whose commit the manifest records ([reporting](reporting.md#build-and-source-identity)) |
| `platform_config.xcuitest` (`IosConfig`) | `driver.runner` + `runsOn.ios.kind` | the XCUITest runner: `testRunner` (a prebuilt `.xctestrun`), `build` (the command that builds it), `hostAddress` ([below](#real-device-host-address-driverrunnerhostaddress)), and the destination `kind` |
| `platform_config.grant_permissions` (`AndroidConfig`) | `subject.grantPermissions` | Android only: runtime permissions granted before launch (`pm grant`), so a permission prompt never blocks a scenario |
| `platform_config.native_z` (`AndroidConfig`) | `driver.nativeZ` | Android only: `nativeZ: true` asks the device for each opted-in view's own `View.getZ()`, which `elements.json` reports as the diagnostic `nativeZ` field ([BE-0355](../roadmaps/BE-0355-native-z-position/BE-0355-native-z-position.md)). Off by default, because the node walk that answers it runs on every screen read — 20-100 ms — and reports nothing at all unless the app under test links `BajutsuAndroid` and opts views in. A target that turns it on also gives up the round trip a confirmed gesture's own reply would otherwise have saved: that reply cannot carry a `nativeZ` reading, so such a target asks the device not to build the tree at all rather than take one whose positions would all read absent ([BE-0407](../roadmaps/BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) units 18-19). iOS needs no such flag: its responder answers only for an app that linked BajutsuKit |
| `platform_config.resident_read_retries`, `platform_config.resident_restart` (`AndroidConfig`) | `driver.residentRecovery.readRetries`, `driver.residentRecovery.restart` | Android only: what a timed-out read through the resident UI Automator server tries before the lease falls back to `uiautomator dump`. `readRetries` (0 to 5, default 1) repeats the read on a fresh connection. `restart` (default `true`) then restarts the server, and it also allows a later non-ASCII `type` step to start a lost server again. A refused or closed connection takes neither route, because it shows that the server cannot answer |
| `platform_config.resident_apk_dir` (`AndroidConfig`) | `driver.runner.apkDir` | Android only: a directory holding a prebuilt resident UI Automator server ([below](#prebuilt-android-runner)) |
| `platform_config.headless` (`WebConfig`) | `driver.headless` | web only: `true` (default) runs headless; `false` shows a visible (headed) browser, in slow-motion. `bajutsu run --headed / --no-headed` and the Web UI's "show browser" toggle override per run |
| `platform_config.browser` (`WebConfig`) | `runsOn.browser.kind` | web only: the browser to drive — `chromium` (default), `chrome`, `edge`, `firefox`, or `webkit`. `chrome` and `edge` launch the Google Chrome or Microsoft Edge installed on the host, through Playwright's `chromium` engine on a channel; `webkit` stands in for Safari, which Playwright cannot drive. `bajutsu run/record --browser <kind>` overrides per run (flag > config > default), and `bajutsu run --browsers <list>` runs the cross-browser matrix (below). A missing Playwright engine is installed on demand; a missing Chrome or Edge fails the run, because installing one would change the host's own browser. An unknown value is rejected at config load ([BE-0468](../roadmaps/BE-0468-runson-family-and-any-of/BE-0468-runson-family-and-any-of.md)) ([BE-0076](../roadmaps/BE-0076-web-cross-browser-engines/BE-0076-web-cross-browser-engines.md)) |
| `platform_config.device_mode` (`WebConfig`) | `runsOn.browser.emulate` | web only: the device mode a browser context is created with — omitted for a desktop context, or a Playwright device preset name (e.g. `iPhone 13`) that emulates its viewport / touch / device scale / user agent, driving the web target as that mobile device. It is desktop-browser emulation (Chrome DevTools' device toolbar), not a real device ([drivers → Playwright](drivers.md#playwright-web)). Resolved **lazily** against `playwright.devices` in the driver, so config load never imports Playwright; an unknown preset fails loudly at driver start, not at config load ([BE-0228](../roadmaps/BE-0228-web-device-mode-emulation/BE-0228-web-device-mode-emulation.md)) |
| `platform_config.viewport` / `.device_scale_factor` (`WebConfig`) | `runsOn.browser.viewport` / `runsOn.browser.deviceScaleFactor` | web only: the `(width, height)` and the scale every browser context is created with, keeping the desktop user agent and pointer input; `None` leaves the browser's default. Refused at config load beside a device preset ([BE-0528](../roadmaps/BE-0528-web-explicit-viewport/BE-0528-web-explicit-viewport.md)) |
| `conditions` | `runsOn` | the device conditions the target declares ([above](#device-conditions-runson)), ranges as written; `run` forms its runs from them, and `doctor` lists those runs |
| `device_provider` | `--worker-config` | where this target's devices come from. The config no longer names it: an `appium` environment in the `worker.yaml` the command runs under hands the grid's endpoint to the targets of the grid's platform ([what a machine can run](#what-a-machine-can-run-outside-the-config-be-0450)). A `leased` environment lends the targets of its `platforms` a device from a [lease broker](self-hosting.md#borrowing-devices-from-a-lease-broker-be-0511). Every other target takes the built-in `local` provider (the `--udid` path). Bajutsu drives that endpoint end to end over a live W3C WebDriver transport ([iOS device cloud](ios-device-cloud.md#live--an-appium-endpoint-provider), [BE-0236](../roadmaps/BE-0236-device-cloud-provider-abstraction/BE-0236-device-cloud-provider-abstraction.md), [BE-0238](../roadmaps/BE-0238-ios-device-cloud-execution/BE-0238-ios-device-cloud-execution.md)) |
| `hooks.before_run` / `.after_run` / `.before_scenario` / `.after_scenario` / `.sandbox` | `hooks.beforeRun` / `.afterRun` / `.beforeScenario` / `.afterScenario` / `.sandbox` | the external commands that run around the run and around each scenario, each entry `{cmd | use, name, cwd, env, timeout, on, mask}` ([below](#external-commands-around-a-run-and-each-scenario-hooks-be-0491)). A command hands values back through `$BAJUTSU_OUTPUT`, which a scenario reads as `${hooks.<name>.<key>}`. Whether a command runs, and where, is the decision of the worker that executes the run: the `commandExecution` block of its `worker.yaml` sets a mode per config source, and an uploaded bundle's commands run in one Docker container per run by default ([self-hosting](self-hosting.md#which-config-commands-a-worker-runs-be-0492), [BE-0492](../roadmaps/BE-0492-worker-command-execution-policy/BE-0492-worker-command-execution-policy.md)). These lists replaced `services.server`, whose readiness probe now lives in the script that starts the server ([BE-0491](../roadmaps/BE-0491-target-command-hooks/BE-0491-target-command-hooks.md)) |
| `run_defaults.system_alerts` / `.ios_tip_kit_handling` | the `systemAlert` and `tipKit` entries of `hooks.interrupts` | per-app defaults for the system-alert guard and the TipKit guard, which a scenario's own `interrupts` layers over ([BE-0177](../roadmaps/BE-0177-run-behavior-target-config/BE-0177-run-behavior-target-config.md), [BE-0473](../roadmaps/BE-0473-config-run-group-and-interrupts/BE-0473-config-run-group-and-interrupts.md)). A `systemAlert` entry answers its prompt even inside a scenario that declares entries for other prompts; the run prints a notice when it does, and the scenario overrides it with its own entry for that prompt. The layering rules are [below](#system-alerts-and-tipkit-in-hooksinterrupts) and in [scenarios](scenarios.md#layering-a-key-reaches-a-run-from-three-places). `tipKit: dismiss` defaults the TipKit guard (iOS only, built-in **off**); `--ios-tipkit-handling`/`--no-ios-tipkit-handling` override it for every scenario |
| `run_defaults.setup` / `.cleanup` / `.interrupts` | `hooks.setup` / `hooks.cleanup` / `hooks.interrupts` | steps that wrap every scenario of the target: `setup` runs ahead of a scenario's own `setup`, `cleanup` behind its own `cleanup` (a rule takes `on: always`, `success`, or `failure`, the words a scenario's `cleanup` rule uses), and `interrupts` are checked before the scenario's. A hook step may call a component with `use: { component: <file>, with: … }`: the loader resolves it when the config loads, against the config file's directory, and refuses a reference that leaves that directory ([BE-0549](../roadmaps/BE-0549-component-config-directory/BE-0549-component-config-directory.md)). `group:` and `setMocks` stay rejected there. A scenario skips every declared target's `hooks.setup` with `preconditions.inheritSetup: false`; the cleanup still runs. A `hooks.setup` entry may be a conditional block of `when` and `steps`, and a `hooks.cleanup` rule may carry `when`; both judge this target ([scenarios](scenarios.md#conditional-setup-blocks-and-cleanup-rules)). The `systemAlert` and `tipKit` entries of `hooks.interrupts` resolve into the two fields of the row above, so `.interrupts` holds the screen entries alone |
| `locale` | `runsOn.ios.locale` | iOS: applied at launch (`simctl` launch args), built-in `en_US`. On the XCUITest backend it also pins the **Simulator's own system language** on every cold spawn — written to the device's global preference domain, then rebooted so SpringBoard renders it — so an out-of-process permission prompt's button text is the one this `locale` predicts rather than whatever language the Simulator happened to carry; a scenario whose `preconditions.device.ios.locale` differs from the pinned one forces a cold respawn rather than reusing a warm runner ([BE-0320](../roadmaps/BE-0320-ios-system-alert-locale-determinism/BE-0320-ios-system-alert-locale-determinism.md)). A `handleSystemAlert` step under a language outside the label table (English and Japanese) answers by the button's position instead; a `systemAlert` entry in `interrupts` under such a language still fails the scenario before any device work ([BE-0445](../roadmaps/BE-0445-system-alert-locale-agnostic-answer/BE-0445-system-alert-locale-agnostic-answer.md)) |
| `launch_env` / `launch_args` | `subject.launch.env` / `subject.launch.args` | a scenario's `preconditions.subject.launch.env` merges over the environment key by key, and its `.args` append after the arguments; `launch.args` is iOS only |
| `reinstall` | `subject.reinstall` | iOS and Android: how much state is reset before each scenario, as one ladder from weakest to strongest. `overwrite` installs over the app and keeps its data; `clean` uninstalls, then installs; `erase` wipes the whole device, then installs (on Android, which has no device-wide wipe, the same as `clean`). The install itself needs `subject.path`. A scenario's `preconditions.subject.reinstall` wins; unset on both, the built-in `clean` applies ([BE-0452](../roadmaps/BE-0452-target-config-restructure/BE-0452-target-config-restructure.md)). `bajutsu run --erase` raises every scenario to `erase`, and `--no-erase` lowers an `erase` to `clean`. `erase` replaces the removed `run.erase: true`, which now fails at load naming this key; in `defaults`, which has no `subject` group, write it as `defaults.platforms.<platform>.subject.reinstall: erase` ([BE-0473](../roadmaps/BE-0473-config-run-group-and-interrupts/BE-0473-config-run-group-and-interrupts.md)) |
| `deeplink` | `subject.launch.deeplink` | iOS and Android: a URL the app opens once it has launched; a scenario's `preconditions.subject.launch.deeplink` replaces it |
| `seed_photos` | `runsOn.ios.seedPhotos` / `runsOn.android.seedPhotos` | Images seeded before launch, in order, so a photo picker shows a known set. Paths resolve against the config file, and a scenario's `preconditions.device.<platform>.seedPhotos` replaces the list. iOS seeds the Simulator's photo library on the erase path, so `selectPhotos` addresses a known library; after merging, a non-empty list needs an effective `subject.reinstall: erase` (the scenario's, else the target's, then moved by `--erase` / `--no-erase`), or the run exits 2 before any device work. Android has no device-wide wipe, so it seeds a directory of its own instead (`/storage/emulated/0/Pictures/Bajutsu`): each scenario empties that directory, pushes the images with ascending modification times from 2037-01-01 (so the set sorts ahead of the device's own images), and asks the media scanner to rescan it. Android therefore needs no `erase`, and leaves every other image on the device alone. An empty list still empties a directory an earlier seed created. The media store prefers an image's EXIF capture date to its modification time, so the order holds for images without one. The scan finishes after launch, so a scenario waits for a seeded image before it selects one |
| `start_when` | `subject.startWhen` | optional `startWhen: { exists: { id: … } }` — a selector the launch waits for before the run starts, instead of the default "the app rendered any 2+ elements". It takes the form an `interrupts` entry uses for its `condition`, without `negate`. Use it for an app whose first interactive screen is a modal over always-present chrome (the element-count heuristic can return before the modal presents). Its `id` / `idMatches` accept an OR candidate list like a scenario selector (`startWhen: { exists: { id: [stable.row.1, stable_row_1] } }`, BE-0221), so one `startWhen` covers a target whose native id syntax differs. A condition wait, never a fixed sleep. Set it only when **every** scenario for the target starts on that same screen; when first screens vary per scenario, lead each scenario with a `wait` step instead. `startWhen` stays the strongest readiness signal: on iOS, a target linking `BajutsuKit`'s screen-transition observer (BE-0310) gets a reported-screen-change rung above the namespace/count heuristics for free, but an explicit `startWhen` still outranks it. The observer signal governs only when no `startWhen` is set |
| `id_namespaces` | `subject.idNamespaces` | referenced by doctor |
| `reserved_namespaces` | top-level `reservedNamespaces` | informational (doctor scores against the app's `idNamespaces` only) |
| `evidence_dirs.scenarios` | `paths.scenarios` | this target's scenarios dir — `run --target` loads every `*.yaml` here; `record` writes new ones here. Relative to the config file's own directory (like `subject.path` and the sibling `paths.baselines` / `.schemas` / `.goldens`), so the config behaves the same wherever `bajutsu` runs from (BE-0242). `run --scenario` / `record --out` override it |
| `capture` | `evidence.capture` | the default evidence ([the note in evidence](evidence.md#three-ways-to-request-evidence)) |
| `redact` | `evidence.redact` (defaults ∪ target) | merged (below) |
| `run_defaults.network` | `evidence.collectNetwork` | whether the run collects the app's network exchanges for `request` assertions; resolves **`--network`/`--no-network` > this > built-in on** |
| `visual_compare` | `evidence.visualCompare` | how a `visual` assertion compares when it names no `compare` of its own, `exact` or `pixelmatch`; built-in `exact` |
| `secrets` | `evidence.secrets` (defaults ∪ target) | env var names declaring `${secrets.X}`; values are masked in evidence ([evidence](evidence.md#masking-redact)) |
| `ai` | `ai` (defaults < target, field by field) | the AI paths' provider/model/endpoint/key ([below](#ai-provider-ai-be-0047)); `None` (omitted) = the environment alone decides |
| `doctor_thresholds` | top-level `doctor.idCoverageOk` / `doctor.idCoverageFail` | id-coverage thresholds for doctor grading ([below](#configurable-thresholds-doctor-be-0024)); default 0.9 / 0.7 |

### Merging redact

`defaults.evidence.redact` and `targets.<name>.evidence.redact` are **union**ed list by list
(`labels`, `headers`, `fields`, and `unmaskHeaders` each). The scenario's `redact`
([evidence](evidence.md#masking-redact)) layers on top.

`patterns` ([evidence](evidence.md#masking-by-shape-with-redactpatterns)) merges by rule `name` instead:

- A target adds rules to the inherited ones. An empty list keeps them.
- A target may repeat an inherited name with the same `regex` and `replace`. The merge keeps one copy.
- A different definition under an inherited name stops the load and names the rule.
- A `null` stops the load.

Two targets of one run may not define one name differently. Such a run exits with code 2 before any
device work and names both targets. Each target's lease evidence uses its own rules. The run-level
artifacts use every rule. A scenario's `redact` cannot declare `patterns`.

### Secrets (`evidence.secrets`)

`evidence.secrets` (a list of **environment-variable names**, declared in `defaults.evidence` and/or
`targets.<name>.evidence`, unioned when the loader merges them) is the declaration site for the
`${secrets.X}` variables a scenario can input.
At run time `bajutsu run` resolves each declared name from the environment, interpolates its value
into the action (`${secrets.X}`), and **masks the literal value everywhere it would appear in
evidence** ([evidence](evidence.md#masking-redact)). The scenario source keeps the `${secrets.X}`
token, never the value.

### System alerts and TipKit in `hooks.interrupts`

`hooks.interrupts` lists what a run clears on its own when it surfaces mid-scenario. One list holds
three forms of entry
([BE-0473](../roadmaps/BE-0473-config-run-group-and-interrupts/BE-0473-config-run-group-and-interrupts.md)).
The key an entry writes decides its form, so a reader never infers the form from a value's type:

| Form | Required keys | Optional keys | What it clears |
|---|---|---|---|
| Screen | `condition` | `steps` | An interstitial screen in the app's own tree ([scenarios](scenarios.md#interrupts-handling-unpredictable-interstitial-screens)) |
| System alert | `systemAlert`, `choice` | `pollInterval`, `frozenScreenTimeout` | An operating-system prompt, answered by the system-alert guard ([scenarios](scenarios.md#systemalert-the-system-alert-guard)) |
| TipKit | `tipKit` | none | Apple's TipKit popover, on an iOS target alone ([scenarios](scenarios.md#tipkit-a-blocking-tipkit-tip)) |

```yaml
targets:
  showcase-swiftui:
    platform: ios
    subject: { id: com.bajutsu.showcase.ios.swiftui }
    hooks:
      interrupts:
        - condition: { exists: { id: [aerr_wait] } }   # an in-app screen
          steps:
            - tap: { id: [aerr_close] }
        - systemAlert: notifications                   # an OS prompt
          choice: grant
        - systemAlert: savePassword
          choice: deny
          frozenScreenTimeout: 20                      # tuning that belongs to this prompt alone
        - tipKit: dismiss                              # Apple's TipKit popover
```

The values each form takes:

- `systemAlert` names one of five prompts: `notifications`, `tracking`, `paste`, `savePassword`,
  or `localNetwork`.
- `choice` is `grant`, `deny`, or `leave`. `leave` answers nothing for that prompt.
- `pollInterval` sets how often, in seconds, the guard checks SpringBoard while a wait is pending.
  The built-in value is one second.
- `frozenScreenTimeout` sets how long, in seconds, a guarded wait tolerates a frozen screen before
  it stops. `0` turns the stop off, and the built-in value is 10 seconds. The loader accepts the key
  on a prompt raised into the app's own tree alone, which today means `savePassword`. On any other
  prompt the load fails, because nothing would read the value.
- `tipKit` is `dismiss` or `leave`. A `tipKit` entry on a target whose platform is not iOS fails at
  load.

The loader refuses three mistakes, each with an error that names it. An entry that mixes keys of
two forms fails and names both forms. Two entries for the same prompt fail, and so do two `tipKit`
entries, in one list. A target-level entry may not set `target`, and its steps may not use `group`
or `setMocks`.

The guard itself has no on/off key in the config. The guard runs unless `bajutsu run` gets
`--no-system-alert-handling`. A target that used to write `systemAlertHandling: false` now writes
`choice: leave` on each prompt it leaves. The config no longer takes `visionInstruction` either.
`run` never reads a model, and `record` and `crawl` take `--alert-vision-instruction` instead.

A scenario's own `interrupts` takes the same three forms and layers over the target's entries:

| Form | How the target's and the scenario's entries combine |
|---|---|
| Screen | Concatenated, the target's entries first |
| System alert | Per prompt: the scenario's entry replaces the target's `choice` and inherits an omitted `frozenScreenTimeout` from the target's entry for that prompt; the other prompts from both apply |
| TipKit | The scenario's entry, else the target's; absent from both means off |

`pollInterval` resolves by layer instead: the scenario, then `--alert-poll-interval`, then the
target. Within one layer, the smallest value wins. A shorter interval satisfies every entry that
asked for a longer one. The guard has one frozen-screen bound. That bound is the most tolerant
value among the entries that answer a prompt: the largest, with `0` (the stop off) over any value.
[Scenarios](scenarios.md#layering-a-key-reaches-a-run-from-three-places) walks through each rule.

### External commands around a run and each scenario (`hooks`, BE-0491)

Test data a scenario depends on has to come from somewhere. Four lists under
`targets.<name>.hooks` run external commands that prepare it. The same lists tear it down
afterwards. A command can seed data through a web application programming interface (API). It can
place a file, or start the app's own server. A command can also hand values back to the scenario
through an output file.

The scenario domain-specific language (DSL) gains no `shell` step from this.
[BE-0036](../roadmaps/BE-0036-utility-steps/BE-0036-utility-steps.md) rejected one. A scenario that
runs any command stops being portable. A reviewer can no longer read what it does either. The
commands live in the target's config instead, where an operator owns them. A scenario's own `hooks`
block keeps the same distance: it sits apart from the steps.

| List | Runs | Scope of its outputs |
|---|---|---|
| `beforeRun` | once, before the first scenario | the whole run |
| `afterRun` | once, after the last scenario, on every path out of the run | — |
| `beforeScenario` | before each scenario, ahead of the app launch | that scenario |
| `afterScenario` | after each scenario, once its verdict exists | — |

```yaml
targets:
  web:
    platform: web
    subject: { url: "http://127.0.0.1:8787/index.html" }
    hooks:
      beforeRun:
        - name: server
          cmd: "./scripts/start-server.sh"    # starts the server, waits until it answers, exits
          timeout: 60
      beforeScenario:
        - name: user
          cmd: "./scripts/create-user.sh"     # writes userId=... to $BAJUTSU_OUTPUT
      afterScenario:
        - cmd: "./scripts/delete-user.sh"     # reads $BAJUTSU_HOOK__user__userId
      afterRun:
        - cmd: "./scripts/stop-server.sh"
```

A scenario then reads the seeded value with no preparation step of its own:

```yaml
- name: sign in as a seeded user
  steps:
    - type: { text: "${hooks.user.userId}", into: { id: login.username } }
```

#### Fields of one entry

| Field | Lists | Meaning |
|---|---|---|
| `cmd` | all | The command. Bajutsu splits it like a shell would, then runs it without a shell. A pipe or a redirect needs `sh -c` or a script |
| `use` | all | The name of a command the worker lists in `namedCommands`, in place of `cmd`. An entry sets exactly one of `cmd` and `use`. With `use`, `env` may set purely the variables the worker lists for that command, and `cwd` is ignored ([self-hosting](self-hosting.md#which-config-commands-a-worker-runs-be-0492)) |
| `name` | all | An identifier, `[A-Za-z][A-Za-z0-9_]*` without `__`, unique across the four lists of every target the run drives. Required on an entry whose outputs are read |
| `cwd`, `env` | all | The working directory and extra environment. A relative `cwd` resolves against the config file's own directory |
| `timeout` | all | Seconds the command may take. Default 300 |
| `on` | `afterRun`, `afterScenario` | `always`, `success`, or `failure`. Default `always`. The same words a scenario's `cleanup` rule uses |
| `mask` | all | When true, this entry's output values are masked in evidence, as a `${secrets.*}` value is. Default false |
| `when` | all | Where and for which scenarios the entry runs: scenario tags, targets, platforms, routes, and environment variables ([below](#running-an-entry-for-some-scenarios-when-be-0497)). Absent, the entry always runs |
| `annotate` | `afterRun`, `afterScenario` | A name for the report's annotation panel. The command's exit code and timeout then leave the verdict alone ([below](#annotations-outside-the-verdict-annotate-be-0546)) |
| `files` | entries with `annotate` | Paths of files to copy into the run directory and link from the annotation. Default none |

#### Lifecycle and order

Each entry runs to completion before the next entry starts. A non-zero exit or an expired `timeout`
fails the entry. On a timeout, Bajutsu stops the command's whole process group.

A script may leave a process running after the script exits. One example is a server started in
the background. Bajutsu neither tracks nor stops that process. Two duties therefore fall to the
script that starts a server:

- **Readiness.** The script exits once the server accepts requests. Each script picks the check its
  own server needs: an HTTP probe, a port check, or a line in a log. The entry's `timeout` bounds
  the wait. The readiness check stays a condition wait rather than a fixed sleep.
- **Teardown.** An `afterRun` or `afterScenario` entry stops the server.

One scenario runs in this order:

1. The `beforeScenario` entries, in declaration order.
2. The device lease and the app launch.
3. The `setup` steps, then `steps` and `expect`, then the `cleanup` rules.
4. The `afterScenario` entries whose `on` matches the verdict, in declaration order.

The `beforeScenario` entries run ahead of the launch, which lets the app read seeded data at
startup. A scenario that sets `preconditions.inheritSetup: false` skips the target's `setup`, and
both scenario lists. The two lists form a pair. An `afterScenario` script typically tears down what
a `beforeScenario` script created. The target's `cleanup` still runs.

A scenario can drive more than one target. The run then executes the hooks of every target it
drives. Within each list the targets run in the order the scenario declares them. The `after` lists
run in the reverse order, so the last target prepared is the first one torn down.

A scenario may declare commands of its own, which run inside the target's
([scenarios](scenarios.md#hooks-external-commands-around-one-scenario),
[BE-0501](../roadmaps/BE-0501-scenario-command-hooks/BE-0501-scenario-command-hooks.md)). Keep a
command here when every scenario of the target needs it.

#### Running an entry for some scenarios (`when`, BE-0497)

Preparation in a real suite often concerns some of the scenarios. It may also concern some of the
places a scenario runs on. A `when` block on an entry states both. Bajutsu skips the entry when the
condition does not hold.

```yaml
defaults:
  hooks:
    beforeRun:
      - name: mock
        cmd: "./scripts/start-mock.sh"
        when: { tags: [offline], env: { CI: null } }   # an offline scenario, outside CI
    beforeScenario:
      - cmd: "./scripts/trust-certificate.sh"
        when: { platforms: [ios], routes: [ios-device] }
      - name: account
        cmd: "./scripts/create-payment-account.sh"
        when: { tags: [payments], exclude: [readonly] }
```

| Field | The condition holds when |
|---|---|
| `when.tags` | the scenario carries at least one of these tags |
| `when.exclude` | the scenario carries none of these tags. `exclude` wins over `tags` |
| `when.targets` | a judged target is listed. A name the config does not declare fails to load |
| `when.platforms` | a judged target has a listed platform: `ios`, `android`, `web`, or `fake` |
| `when.routes` | a judged target runs on a listed route: `ios-simulator`, `ios-managed-simulator`, `ios-device`, `ios-live`, `android-emulator`, `android-device`, or `web` |
| `when.env` | every listed variable of the `bajutsu run` process matches |

Values inside one list combine with "or". Different fields combine with "and". A `when` block with
every field empty fails to load.

`tags` and `exclude` follow the rule `bajutsu run --tag` and `--exclude` apply to select scenarios. A
tag matches as a whole string, case included. The condition reads a scenario's tags after component
and data expansion. A `${row.*}` token in `tags` then gives each data row its own tags.

A *route* is the kind of destination a target runs on. The names are those of the settings support
table ([BE-0467](../roadmaps/BE-0467-environment-specific-settings/BE-0467-environment-specific-settings.md)).
The `--backend` and `--udid` flags and the `environment` of the `worker.yaml` the command runs under
([what a machine can run](#what-a-machine-can-run-outside-the-config-be-0450)) decide the route. An
iOS target runs on one of four routes:

- `ios-simulator` on a Simulator
- `ios-managed-simulator` on a Simulator an AWS Device Farm host booted with the app installed
  ([BE-0557](../roadmaps/BE-0557-devicefarm-ios-simulator/BE-0557-devicefarm-ios-simulator.md))
- `ios-device` on a real device
- `ios-live` on a WebDriver endpoint

An Android target runs on `android-emulator` or `android-device`, as its `runsOn.android.kind`
decides. `routes: [android]` still loads and names both Android routes. Android had one route
named `android` until BE-0518 split it.

The `fake` backend has no route. A `routes` condition never holds there.

##### Which target a condition judges

`targets`, `platforms`, and `routes` describe one and the same judged target. The place of the
condition decides which target that is:

| Where the condition sits | Judged target |
|---|---|
| an entry, setup block, or cleanup rule under `targets.<name>.hooks` | `<name>`, the owner |
| a setup block that names `target` | that target |
| an entry, setup block, or cleanup rule of a scenario | any target the scenario drives |

An entry merged from `defaults` or a template belongs to the target that received it. Suppose
`defaults.hooks` holds an entry with `when: { targets: [ios] }`. The copy the `android` target
received never runs, even in a scenario that drives both targets.

A condition written under `targets.<name>.hooks` fails to load when it can never hold. Its
`targets` or `platforms` may leave out its owner. Its `routes` may name no route of the owner's
platform. The check reads the target's own block, before `defaults` or a template merges in. A
merged copy that never runs then stays valid.

##### Environment variables

`env` maps a variable name to a string or to null. A string asks for an exact match, case
included. A null asks for an unset variable. A variable set to the empty string counts as set. Quote
every value. The YAML parser reads an unquoted `true` or `1` as a boolean or a number, which fails
to load.

`env` reads the environment of the `bajutsu run` process. Under `serve`, that process runs on the
worker, so the worker's environment decides. The entry's own `env` field plays no part. Reports
print the condition as written, never the value a variable holds.

##### Which scenarios an entry reads

- **`beforeScenario` and `afterScenario`** read the scenario they wrap. An `afterScenario` entry
  needs both `when` and `on` to hold.
- **`beforeRun` and `afterRun`** read the run's scenario set. Their `tags` hold when any scenario in
  the set matches. An `exclude` without `tags` fails to load there. Such a condition would skip the
  entry merely when every scenario carried an excluded tag.

The scenario set holds the scenarios that drive the entry's target:

| Command | Scenario set |
|---|---|
| `run` | the scenarios left after `--tag` and `--exclude`, across every worker lane of that run |
| a job `serve` hands to a worker | that job's own scenarios. A run set starts one job per scenario file, and each job is a run of its own |
| `audit` | the scenarios `audit` replays |
| `record`, `crawl`, `repl` | empty, since these commands run no scenario file |

A condition with `tags` or `exclude` never holds for an empty set. The other fields need no
scenario. A condition made of them alone can hold under `record`, `crawl`, and `repl` too. Each
command learns the owner's route before its first command runs. Before the first `beforeRun` entry,
Bajutsu fixes three facts:

- the scenario set
- the route of each target
- a snapshot of the environment

Each `afterRun` entry decides from the same facts, after a cancellation too.

Bajutsu does not link a `beforeScenario` entry to the `afterScenario` entry that cleans up after it.
Copy the same `when` to both. A cleanup entry with a broader condition still runs. It finds the
`BAJUTSU_HOOK__<name>__<key>` variables of the skipped entry unset.

##### Reading the output of a conditional entry

A scenario that reads `${hooks.<name>.<key>}` must meet the `when` of the entry it reads. A mismatch
exits 2. The message names the entry and its condition. It also names the tags of the scenario and
the targets the scenario drives. The check runs in two stages:

| Fields in the condition | Which scenarios Bajutsu checks | When |
|---|---|---|
| `tags`, `exclude`, `targets`, `platforms` | every expanded scenario, whatever `--tag` and `--exclude` select | at load |
| `env`, `routes` | the selected scenarios | once each route is known, before the first hook |

A condition that names `env` or `routes` waits for the second stage as a whole. The files alone
cannot decide it. The `env` field depends on the machine. A route depends on the backend and
device flags.

A deselected scenario that names no `targets` fails the first stage in one case alone. No target of
the config lets the scenario run. The check also reads the tokens in a target's own
`setup` and `cleanup` steps. It skips a token inside a setup block or cleanup rule that does not run.

A skipped entry writes no log and no output file. The report shows it as `skipped (when)` with its
condition. The [`commandExecutions`](self-hosting.md#the-command-record) list records the decision
`skipped`. The worker's command policy still checks an entry whose condition does not match.

#### Failures and the verdict

A hook never judges the app. A hook failure fails a run or a scenario because the precondition or
the teardown did not hold. No command decides what passes.

| Failure in | Effect |
|---|---|
| `beforeRun` | No scenario runs. The `afterRun` entries for `always` and `failure` run. The run exits 2 |
| `beforeScenario` | The scenario fails with `beforeScenario: <name>: …` and skips its launch and steps. Its `afterScenario` entries still run |
| `afterScenario` | The rule a scenario `cleanup` follows: the failure becomes the verdict on a passing scenario, and is appended behind an existing failure |
| `afterRun` | Every scenario keeps its verdict. The report records the failure, and the run exits 2 |

A later `afterScenario` or `afterRun` entry still runs after an earlier entry fails. Skipping the
rest of a teardown is the outcome teardown exists to avoid. A cancelled run still runs both `after`
lists — a `SIGTERM`, or the Web UI's Cancel button. The slice of the cancellation grace window a
scenario's own `cleanup` uses bounds them.

The table has one exception. An entry that carries
[`annotate`](#annotations-outside-the-verdict-annotate-be-0546) may exit nonzero or time out, and
the verdict stays the same.

#### Passing values: the output file and the environment

Each entry runs with an environment variable `BAJUTSU_OUTPUT` naming a fresh, empty file. The
command writes one `key=value` line per value. A key follows the same pattern as `name`. A
malformed line fails the entry. A typo never turns into a value that goes missing without a
word.

A scenario reads a value as `${hooks.<name>.<key>}`. The run loop substitutes the token at action
time, as it does for `${secrets.*}`. A scenario sees the outputs of `beforeRun` and of its own
`beforeScenario` entries. The run refuses a token that can never resolve, before any device work.
Two shapes cannot resolve. One names no `beforeRun` or `beforeScenario` entry at all. The other
names a `beforeScenario` entry the scenario skips through `inheritSetup: false`. A key the command
never wrote fails the scenario and names both the hook and the key.

Every later command in scope reads earlier outputs as environment variables. Each carries the name
`BAJUTSU_HOOK__<name>__<key>`. The double underscore keeps the mapping unambiguous. That is why
`name` and the key forbid `__`. Each command also receives context variables:

| Variable | Set for |
|---|---|
| `BAJUTSU_RUN_ID`, `BAJUTSU_RUN_DIR`, `BAJUTSU_TARGET` | every entry, under every command (`BAJUTSU_RUN_DIR` is unset under `sandbox`, where the run directory has no mount) |
| `BAJUTSU_SCENARIO`, `BAJUTSU_SCENARIO_FILE`, `BAJUTSU_WORKER` | `beforeScenario` and `afterScenario` |
| `BAJUTSU_SCRATCH_DIR` | every entry: the run's scratch directory for `beforeRun` and `afterRun`, the scenario's for `beforeScenario` and `afterScenario` |
| `BAJUTSU_VERDICT` (`success` or `failure`) | `afterRun` and `afterScenario` |

A scratch directory is a place for generated credentials. It sits under the system temporary
directory, outside the suite and the run directory. The scenario's directory lasts for one scenario,
and the run's lasts from before `beforeRun` to after `afterRun`. Bajutsu deletes both. A later run
also deletes the directories that a killed run left behind.

`BAJUTSU_WORKER` is the worker index under `run --workers`. A scenario's hooks run in the worker
that runs the scenario itself. Parallel scenarios run their hooks in parallel. A script that
touches shared state can pick its data or its port by that index. So can one that starts a server
per scenario.

#### Where the commands run, and whether they may

The commands run on the machine that runs the scenarios:

| How the run starts | Where the hooks run |
|---|---|
| `bajutsu run` from a terminal or continuous integration (CI) | that machine |
| the `serve` Web UI | the `bajutsu worker` that leased the job |
| a device-cloud batch | the device-cloud host, where the batch runs `bajutsu run` |

A seed API a hook calls, or a file a hook places, must be reachable from that machine.

Whether a given machine runs a given config's commands at all is a separate decision. That machine
owns it. The `commandExecution` block of the worker's `worker.yaml` sets a mode per config source
([self-hosting](self-hosting.md#which-config-commands-a-worker-runs-be-0492)). An entry with `use`
names a script the worker installed. Such an entry runs even where a `named` mode refuses every
command line from an untrusted config.

Each Bajutsu command runs the lists that fit it:

| Command | `beforeRun` / `afterRun` | `beforeScenario` / `afterScenario` |
|---|---|---|
| `run` (and the jobs `serve` hands to workers) | yes | yes |
| `audit` | yes | yes, since it replays scenarios through the run loop |
| `record`, `crawl`, `repl` | yes | no; these commands run no scenario file |

#### The sandbox container (`hooks.sandbox`)

Under the worker's `sandbox` mode, a target's hook entries run in one container. That container
lives for the whole run. A server a `beforeRun` script starts keeps serving until `afterRun`. The
target declares the container in a `hooks.sandbox` block:

```yaml
hooks:
  sandbox:
    dockerImage: "node:20-slim"   # or dockerfile: a path inside the config's directory
    ports: [8787]                 # published to the worker's loopback interface
```

- **One container per run.** Bajutsu starts it before `beforeRun`, with an idle command of its own
  in place of the image's default. Each entry then runs inside it with `docker exec`. Bajutsu
  removes the container once `afterRun` is done.
- **Ports.** Bajutsu publishes each port in `ports` to the same port on the worker's loopback
  interface. The browser or the app on the worker then reaches the server at `127.0.0.1:<port>`.
- **Files.** Bajutsu mounts the config's directory read-only, as the worker prepared it. The
  directory holding the output files is mounted writable instead. Bajutsu rewrites
  `BAJUTSU_OUTPUT` to that file's path inside the container. The scratch directories are mounted
  writable too, and `BAJUTSU_SCRATCH_DIR` names the path inside the container. A `storageState` path
  under it maps back to the file outside. `BAJUTSU_RUN_DIR` stays unset there: the run directory has
  no mount.

A target whose hooks meet the `sandbox` mode needs that block. Without one the run fails before any
device work, and the message names the block.

#### Evidence

A command's standard output and standard error go to the run directory. The run-level lists write
to `hooks/<list>/<target>/<name-or-index>.log`. The scenario-level lists write to
`hooks/<list>/<target>/<scenario-index>/<name-or-index>.log`. The report shows each hook phase as
its own block, apart from the scenario's numbered steps. The same holds for `setup` and `cleanup`
already.

Masking applies to the logs. Each command writes to a raw file outside the run directory. Bajutsu
then copies that file in, replacing `${secrets.*}` values and the values of an entry with
`mask: true`. The raw area carries owner-only permissions, and goes at the end of the run. The copy
refuses a symbolic link, and any file that is not a regular one. That bound keeps a sandboxed
command from pulling content off the machine into the run's evidence.

#### Annotations outside the verdict (`annotate`, BE-0546)

Teams review a run in ways that its assertions do not cover. Examples are an accessibility checker
and a perceptual comparison of screenshots. An `afterScenario` or `afterRun` entry with `annotate`
runs such a tool and reports what it left behind. The tool needs no change.

```yaml
targets:
  web:
    hooks:
      afterScenario:
        - cmd: "sh -c 'a11y-check --out /tmp/a11y-$BAJUTSU_WORKER.html'"
          annotate: Accessibility
          files: ["/tmp/a11y-$BAJUTSU_WORKER.html"]
```

`report.html` shows each such entry in a panel titled "Annotations (not part of the verdict)". An
`afterScenario` entry appears in its scenario's section, and an `afterRun` entry at run level. A row
holds the name, the entry's label, how the command ended, and links to the log and the files.
Bajutsu reads neither the log nor the files. The JUnit and Common Test Report Format (CTRF) outputs
carry no annotation. An entry that `on` or `when` skipped, or that a spent teardown budget left out,
has no row.

| What happened | Effect on the verdict |
|---|---|
| Exit code 0, a nonzero exit code, or a `timeout` | None |
| The worker's policy refuses the command, or `use` names no command | The entry fails |
| The command cannot start, for example because the executable is missing | The entry fails |
| The `$BAJUTSU_OUTPUT` file is malformed or unreadable | The entry fails |

A broken reviewing tool thus leaves the run passing. A reader notices it through the exit code and
the log. A team that requires the tool to run checks that in a separate entry without `annotate`.

`files` takes file paths alone, with these rules:

| Aspect | Rule |
|---|---|
| Path | A file anywhere. The entry's `cwd` is the base of a relative path. Without one, and for a `use` entry, the base is the declaring file's directory |
| Variables | A path expands the `BAJUTSU_*` variables of the entry. Parallel workers can thus avoid one shared path. A path naming any other one collects nothing, and the row names it. Examples are the output file's variable and the worker's own |
| Kind | Regular files alone. No symbolic link, directory, or glob |
| Size | 32 MiB per file at most. The row shows why a larger one was left out |
| Missing file | The row shows why. The verdict stays the same |
| Old file | Bajutsu copies what sits at the path, so the command removes any earlier output |
| Masking | A UTF-8 text file gets secrets masked. Any other file stays as it is, and the row says "not masked" |

The worker copies the files into `annotations/` in the run directory. Its policy must run command
lines of the entry's source outside any container
([self-hosting](self-hosting.md#which-config-commands-a-worker-runs-be-0492)). Otherwise the worker
collects nothing, even for a `use` entry. Examples are `sandbox` and a mode that refuses command
lines. The row says why.

An attached file may hold any HTML. The `serve` command sends such a file with a
`Content-Security-Policy: sandbox` header. Its scripts thus cannot act with the authority of the
server.
Object storage cannot set that header, so a file served from there downloads instead of opening.

#### Reusable hooks components (`hooks.use`, BE-0512)

A `hooks` component packages one preparation and its teardown in a file. The file holds the
command that creates data. It also holds the steps that use the data and the command that deletes
it. A target or a scenario applies the file with `hooks.use`, and the whole set comes along. No
config repeats the six lists side by side.

A component file is one mapping. Every field is optional, but at least one of the six lists must
hold an entry:

| Field | Content |
|---|---|
| `params` | The names a caller supplies, read inside the file as `${params.<name>}` |
| `beforeRun`, `afterRun` | Command entries, with the fields of [one entry](#fields-of-one-entry) |
| `beforeScenario`, `afterScenario` | Command entries with the same fields |
| `setup` | Steps, as in a scenario's `setup` |
| `cleanup` | Cleanup rules, as in a scenario's `cleanup` |

```yaml
# hooks/seeded-user.hook.yaml
params: [plan]
beforeScenario:
  - name: user
    cmd: "./create-user.sh ${params.plan}"   # writes userId=... to $BAJUTSU_OUTPUT
setup:
  - type: { text: "${hooks.user.userId}", into: { id: login.username } }
  - tap: { id: login.submit }
cleanup:
  - on: always
    steps:
      - tap: { id: session.logout }
afterScenario:
  - cmd: "./delete-user.sh"                  # reads $BAJUTSU_HOOK__user__userId
```

A step in the file may call a step component with `use`. The file cannot apply another `hooks`
component. It holds no `interrupts` and no `sandbox`. `group` and `setMocks` stay rejected, as in a
target's `setup`.

Bajutsu substitutes `${params.*}` when the config loads. The substitution covers `cmd`, the values
of `env`, and steps. It splits `cmd` into arguments first. A value with a space or a quote thus
stays inside one argument. The load stops on a missing or unknown parameter.

A relative `cwd` resolves against the directory of the component file. An entry without `cwd` runs
there. The component and its scripts can then move together. The file must stay inside the config
directory. It must not sit directly in the scenarios directory. Every top-level `.yaml` file there
loads as a scenario.

A target or a scenario applies the file with a `use` list under its `hooks`:

```yaml
targets:
  web:
    hooks:
      use:
        - hook: ./hooks/seeded-user.hook.yaml
          with: { plan: free }
```

```yaml
- name: upgrade offer
  hooks:
    use:
      - hook: ../hooks/seeded-user.hook.yaml
        with: { plan: premium }
        as: premium
        when: { tags: [payments] }
```

| Field | Meaning |
|---|---|
| `hook` | The component file, resolved from the file that holds the entry |
| `with` | The parameter values |
| `as` | An alias that keeps two applications apart |
| `when` | A tag condition for the whole application, with `tags` and `exclude` |

A scenario is not a run, so it cannot apply a component that holds `beforeRun` or `afterRun`. The
load stops and names the field. A `when` on a component with either list needs a non-empty `tags`,
as a run-level entry does. An entry inside the component may carry its own `when`. Both conditions
must then match. A scenario that reads a component's output must meet the `when` of the application.

A component wraps the entries written directly beside it:

| Lists | Order |
|---|---|
| `beforeRun`, `beforeScenario`, `setup` | Components in `use` order, then direct entries |
| `cleanup`, `afterScenario`, `afterRun` | Direct entries, then components in reverse `use` order |

Teardown thus runs in the reverse order of preparation. Take the seeded-user component above.
One scenario runs `create-user.sh`, launches the app, and signs in. It then runs its own steps and
signs out. `delete-user.sh` runs last. The target's entries and components stay outside those of the
scenario, as the [lifecycle](#lifecycle-and-order) describes.

A scenario with `preconditions.inheritSetup: false` skips the `setup`, `beforeScenario`, and
`afterScenario` of a target's component. It skips the direct ones too. The `cleanup` of that
component still runs.

One exception holds. A component that also adds a `setup` or a `beforeScenario` loses its
`cleanup`. That teardown would read data that nothing prepared.

A name that a component declares gets one scope per target. Two targets can thus share a
component through a template. `${hooks.user.userId}` reads the value of the target that owns the
step or assertion. A direct entry keeps its rule: the name is unique across the run.

Write `as` when two entries would otherwise answer to one name. One scenario that applies the same
component twice is an example. With `as: premium`, a step outside the component reads
`${hooks.premium.user.userId}`. A command outside it reads `BAJUTSU_HOOK__premium__user__userId`.
Inside the component, the names stay `user`. The load stops on a clash and names both entries.
Bajutsu never picks one of the two values.

`defaults`, templates, and the target each may carry `hooks.use`. The lists join in layer order.
They do not replace one another, because a replaced list would drop a shared component without
notice.

A later entry replaces an earlier one when its resolved `hook` path and `as` both match. To keep
both, write an `as` on the later one. A `null` clears the whole list. A path in a template
file resolves against that file.

A report names the component file beside each command and step that it added. Bajutsu checks each
added command before any device work, as it checks direct entries. The
[self-hosting](self-hosting.md#which-config-commands-a-worker-runs-be-0492) guide gives the rules.
The design is in
[BE-0512](../roadmaps/BE-0512-reusable-hook-components/BE-0512-reusable-hook-components.md).

### Environment-specific settings (`runsOn.ignoredSettings`, BE-0467)

Some settings reach the device before the first step, and not every environment can apply them. The
iOS Simulator wipes a device with `simctl erase`, which a real iPhone or a WebDriver endpoint cannot
run; a browser has no app launch to pass `subject.launch.env` to. One table per environment route (the
iOS Simulator, a Device Farm managed Simulator, an iOS real device, a live WebDriver endpoint, an
Android emulator, an Android real device, and the web) decides how each setting is handled. The two
Android tables hold the same values today. Each table puts a setting in one of three states:

| Support | Meaning | Run behavior |
|---|---|---|
| `supported` | The route applies the setting | Apply it |
| `satisfied` | The route already guarantees what the setting asks for (a web run's fresh browser context is already erased) | Do nothing |
| `unsupported` | The route cannot apply the setting | Fail before any device work, unless the target declares it ignored |

The settings, each with the field it comes from:

- `erase`: `subject.reinstall: erase`
- `install`: the `subject.path` install (`subject.reinstall` is its mode)
- `permissions.<service>`: each service in the scenario's `permissions`
- `seedPhotos`: `runsOn.ios.seedPhotos` or `runsOn.android.seedPhotos`
- `locale`: `runsOn.ios.locale` or `runsOn.android.locale`
- `launchEnv`, `launchArgs`, `deeplink`: `subject.launch.env`, `subject.launch.args`, `subject.launch.deeplink`

A setting the route cannot apply fails the scenario in the
run preflight, which names the setting, the target, and the declaration that would ignore it. Each
environment refuses an unsupported setting again as it launches, so a lease driven directly, as
`record` or `crawl` takes one, cannot apply it either.

The one opt-out is the target's `runsOn.ignoredSettings`: the setting key, and the reason the run goes
without it. The map sits in `runsOn` beside the destination blocks, because it describes the same
environment. The key was `run.ignoredSettings` until
[BE-0473](../roadmaps/BE-0473-config-run-group-and-interrupts/BE-0473-config-run-group-and-interrupts.md)
removed the `run` group.

```yaml
targets:
  iphone-device:
    platform: ios
    subject: { id: com.example.app }
    runsOn:
      ios: { kind: device }
      ignoredSettings:
        erase: "A real device keeps app data; this lane accepts state from earlier runs"
```

An ignored setting is not applied. The run's reports list it with its target and reason, beside the
verdict and never part of it: `ignored_settings` in each scenario of `manifest.json`, an "ignored
settings" table in the HTML report's Environment panel, a `bajutsu.ignoredSettings` property on the
JUnit testcase, and `ignoredSettings` in the CTRF test's `extra` ([reporting](reporting.md)). The
launch also logs a warning naming it — the only trace for a lease that writes no report, such as
`record` or `crawl`. The map is checked when the config loads: an unknown key or a
blank reason fails, and `defaults.platforms.<platform>.runsOn` may not carry it, because an ignored
setting belongs to one environment. A stale declaration fails the run preflight. It thus cannot hide
a regression once a route gains the setting. A declaration is stale when every kind in the target's
kind set supports or satisfies the setting. Take a target with `kind: [simulator, device]` that
ignores `erase`. The real-device kind cannot erase, so the declaration is not stale. Its Simulator run
thus passes this check too. A route
with no kind (`web`, `ios-live`, or the managed Simulator) answers from its own table.
A scenario never declares a setting ignored; it stays one definition of the test for every
environment.

The same table answers in two more places, both before any device work. With `--config` and
`--target`, `bajutsu lint` runs the settings check beside the step check, with no device
([cli](cli.md#lint)). serve routes each job by the settings it puts in effect. A job thus reaches a
worker whose route can apply them, and no other
([self-hosting](self-hosting.md#capability-routed-queues-be-0166)).

### Device runner signing (outside the config, BE-0456)

A real iOS device needs an XCUITest runner signed by the user's own Apple Developer team. The target
config carries none of that signing by design. The config travels with the repository, so a team ID
written there would reach every other user. A per-user signing file holds those settings instead,
outside the repository.

`bajutsu runner build --device` reads that file. A target with `runsOn.ios.kind: device` and no
`driver.runner.testRunner` then resolves to the build.
[iOS on a real device](ios-device-cloud.md#the-signing-file) gives the file format and its lookup
order.

### What a machine can run (outside the config, BE-0450)

The config describes targets, and an application team writes it. What one machine can run is a
different fact, which the machine's operator knows. A separate file, `worker.yaml`, states that
fact. The file names the worker's environment and the drivers it offers. It also caps the targets
one scenario may hold. The config never carries those keys. A server worker reads the config after
it leases a job. That point comes too late to decide what the worker advertises. `bajutsu run` and
`bajutsu worker` both name the file with `--worker-config <path>`. Without the flag, the shipped
default applies.
[What this machine can run](drivers.md#worker-capability-check-be-0450) gives the file format and
the check.

Where a run happens is that same kind of fact, so it moved out of the target too
([BE-0452](../roadmaps/BE-0452-target-config-restructure/BE-0452-target-config-restructure.md)). An
Appium grid that serves one platform's devices is an `appium` environment in `worker.yaml`:

```yaml
version: 1
environment: appium
appium:
  endpoint: https://grid.example.com/wd/hub   # the grid's Appium / WebDriver address
  platform: ios                               # the one value today
drivers: [xcuitest, adb, playwright, fake]
```

Each command that drives a device takes `--worker-config` with such a file: `run`, `record`,
`crawl`, `repl`, `audit`, `doctor`, and `bajutsu mcp`. The targets of the grid's platform take the
endpoint as their device. The other targets of the same scenario stay on this machine. The endpoint
counts as one device, so the run refuses a scenario with two grid targets. `--udid` no longer
accepts a URL. A Device Farm fan-out names no batch provider, and no target carries the former
`cloudBatch`. The server routes each fan-out job by its target's platform ([Device Farm](devicefarm.md)).

### Prebuilt Android runner

The adb backend reads the screen faster through the resident UI Automator server
([drivers](drivers.md#adb-android)). The server ships as two app files in the Android Package Kit
(APK) format. `driver.runner.apkDir` names a directory that holds a prebuilt pair of them. The
files are `server-debug.apk` and `server-debug-androidTest.apk`. A relative path resolves against
the config file.

```yaml
targets:
  showcase-android:
    platform: android
    subject: { id: com.example.app }
    driver:
      runner: { apkDir: runners/bajutsu-runner-android }
```

| Setting | Behavior |
|---|---|
| `apkDir` unset | the build output of a checkout, when present |
| `apkDir` set, both files present | Bajutsu installs those two files |
| `apkDir` set, a file missing | the run stops with an error that names the file |
| `BAJUTSU_ADB_RESIDENT=0` | the resident server stays off, whatever `apkDir` says |

The server must speak the same protocol number as your Bajutsu
([drivers](drivers.md#runner-protocol-number)).

### Real-device host address (`driver.runner.hostAddress`)

A real iOS device does not share the host's loopback. An app on one reaches the network collector on
a host address instead. By default, each run offers the app every routable address of the host's
active interfaces. The app keeps the first one that answers. Some host interfaces can be out of the
device's reach. `driver.runner.hostAddress` narrows the list to the addresses it names,
comma-separated:

```yaml
targets:
  my-app:
    platform: ios
    subject: { id: com.example.app }
    runsOn: { ios: { kind: device } }
    driver:
      runner: { hostAddress: 192.168.1.20 }
```

The `BAJUTSU_HOST_ADDRESS` environment variable overrides the key. A host whose address changes with
each job can set it per run, without editing the config. The key has no effect on the Simulator.
[iOS on a real device](ios-device-cloud.md#device-to-host-an-exchanged-host-address) describes the
exchange.

### AI provider (`ai:`, BE-0047)

The AI paths — `record`, `crawl`, and `triage --ai` — reach the model through
one provider configured by an optional `ai` block, declared in `defaults` and/or `targets.<name>`
and merged **field by field** (the target's value wins per field). The block resolves into
`Effective.ai`, so the CLI and `serve` agree on one source of truth. This is the enforcement behind
"your AI, your key, your data": every AI path runs under the key and endpoint you configure, and the
deterministic `run` gate still calls no model at all
([BE-0047](../roadmaps/BE-0047-ai-data-sovereignty/BE-0047-ai-data-sovereignty.md)).

```yaml
defaults:
  ai:
    provider: api-key                        # a registered provider name; api-key (default), bedrock, ant, claude-code, or none (disables every AI path)
    model:    claude-opus-4-8                 # optional: override the path's default model (or the BAJUTSU_AI_MODEL env)
    effort:   high                            # optional: reasoning effort — low/medium/high/xhigh/max (or BAJUTSU_AI_EFFORT); claude-code
    language: auto                            # optional: AI output language for the generated prose — ja/en/auto (or BAJUTSU_AI_LANGUAGE)
    baseUrl:  https://ai-gateway.internal/v1  # optional: a self-hosted gateway / enterprise proxy (anthropic provider)
    keyEnv:   ANTHROPIC_API_KEY               # the NAME of the env var holding the key — never the key itself
```

- **Model and effort are config-first with an env fallback.** `model` (or `BAJUTSU_AI_MODEL`)
  overrides the default model on any provider. `effort` (or `BAJUTSU_AI_EFFORT`) sets the reasoning
  effort, one of `low`/`medium`/`high`/`xhigh`/`max`. The `claude-code` provider honors it and
  passes it to the CLI as `--effort`. An unrecognized `effort` from config or the env var falls back
  to the model's default. The `serve` **Settings** panel instead validates its input and rejects an
  unknown value (HTTP 400) rather than falling back. The panel exposes both fields.

  On **local** `serve`, the saved provider, model, and effort persist to a serve-owned file, and the
  next start restores them
  ([BE-0184](../roadmaps/BE-0184-persist-serve-ai-provider-settings/BE-0184-persist-serve-ai-provider-settings.md)).
  A restart no longer resets them to the launch environment. A config `ai:` block still wins over
  a restored value.

  On a **hosted, multi-tenant** `serve`, the selection resolves and persists **per organization**
  ([BE-0229](../roadmaps/BE-0229-per-org-provider-settings-resolution/BE-0229-per-org-provider-settings-resolution.md)).
  Each org's `record` / triage / draft paths therefore use that org's own saved choice. The selection
  reaches a spawned job as a per-job environment overlay rather than the shared process environment,
  so one org's save never changes another org's AI runs.

  `record` prints the resolved choice up front, as `🤖 AI: <provider> · model <model> · effort <effort>`.

- **Output language is a separate, config-first knob**
  ([BE-0188](../roadmaps/BE-0188-configurable-ai-output-language/BE-0188-configurable-ai-output-language.md)).
  `language` (or `BAJUTSU_AI_LANGUAGE`) fixes the language the AI writes its *own generated prose* in:
  `record`'s `from:` provenance and `crawl`'s streamed reasoning. It is one of `ja` / `en` / `auto`,
  and `auto` (the default) keeps today's behavior — `record` follows the goal's language and `crawl`
  stays English. Set it per invocation with `--language` on `record` / `crawl` (flag > config >
  `auto`), or from the `serve` **Settings** panel's *Output language* dropdown; an unrecognized value
  falls back to `auto` (the panel instead rejects it with HTTP 400). This governs authoring and
  investigation prose only — never the deterministic `run` verdict — and is distinct from a target's
  device `locale` below, which sets the app/UI language rather than the AI's.

- **A provider is a backend behind one interface**
  ([BE-0104](../roadmaps/BE-0104-vendor-neutral-ai-backend/BE-0104-vendor-neutral-ai-backend.md)).
  The AI paths reach a model only through a vendor-neutral seam (`bajutsu/ai`), mirroring how a
  platform is a backend behind the `Driver` interface. `provider` is therefore an **open,
  registry-validated** value, not a fixed set: `api-key`, `bedrock`, `ant`, and `claude-code` are the
  adapters that ship today. The first three share one Anthropic adapter — the name states the *auth
  method*: a direct API key, AWS credentials for Bedrock, or the `ant` CLI's OAuth token, BE-0163;
  the legacy name `anthropic` still resolves to `api-key`. `claude-code`
  ([BE-0176](../roadmaps/BE-0176-claude-code-ai-backend/BE-0176-claude-code-ai-backend.md)) is a
  separate adapter that shells out to the local `claude` CLI. An unknown name fails closed with a
  clear error the first time an AI path resolves the provider. (The check lives
  in the AI layer, not at config load: the deterministic core must not import the AI provider stack
  ([BE-0112](../roadmaps/BE-0112-layer-boundary-enforcement/BE-0112-layer-boundary-enforcement.md)),
  so config accepts the name and the registry that owns the valid names rejects an unregistered one.)
  Adding a model family (e.g. an OpenAI-compatible endpoint) is *registering an adapter*, and it
  inherits the redaction and fail-closed guarantees below by construction. One further name,
  `none`, is a switch rather than a vendor. The two bullets below cover it.
- **`none` states that no AI path may run**
  ([BE-0394](../roadmaps/BE-0394-ai-provider-none-kill-switch/BE-0394-ai-provider-none-kill-switch.md)).
  The `none` provider's adapter does nothing at all, so writing `provider: none` disables every
  AI path at once. `record` / `crawl` / `triage --ai` exit 2 naming the setting, and no code path can
  construct an AI backend, because the provider's factory raises instead of returning one. `run` is
  outside its reach in both directions: since
  [BE-0402](../roadmaps/BE-0402-run-alert-guard-drop-vision-fallback/BE-0402-run-alert-guard-drop-vision-fallback.md)
  it has no AI path to disable.

  Leaving the provider's key out of the environment already produces most of the same behavior. The
  setting adds a policy a reviewer can read. An absent key records the intent nowhere in the
  repository, and a key exported to author one scenario with `record` is enough to put the authoring
  paths on a model in every later shell. Because config wins over the environment, a committed
  `provider: none` survives `BAJUTSU_AI_PROVIDER` on a continuous-integration runner whose
  environment nobody controls. `BAJUTSU_AI_PROVIDER=none` still works for a one-off run on a machine
  whose config names no provider.

  This provider changes nothing about the `defaults` / `targets.<name>` merge rule. A repository can
  disable AI in `defaults` and re-enable it for one target, on a line a reviewer reads in the same
  file, rather than an environment variable nobody sees.
- **`serve` never offers `none` in its Settings dropdown.** The registry knows the provider but
  never lists it as *selectable*, so `/api/provider` answers HTTP 400 for it. An organization's
  Settings selection reaches a spawned job as `BAJUTSU_AI_PROVIDER`, which a project's own
  `ai.provider` outranks. So a `none` picked there would have no effect at all on a repository whose
  config names a provider: the jobs would keep calling the model behind a switch labeled off. One
  limitation follows, and this design accepts it rather than closing it. The settings endpoint
  resolves Claude reachability from the organization's saved selection rather than the target's `ai`
  block, so a repository that sets `provider: none` still reports `claudeAvailable: true` and the
  web UI leaves the record and crawl tabs enabled. The switch itself holds — a job started from one
  of those tabs resolves the repository configuration itself and exits 2 before reaching a model —
  but the pre-flight signal that would grey the tab out first is missing.
- **Keys never live in config.** `keyEnv` names an environment variable; the value is read from the
  environment at call time, so a secret never lands in the repo or an uploaded bundle. `baseUrl`
  points the Anthropic SDK at a self-hosted gateway / proxy (`Anthropic(base_url=…,
  api_key=os.environ[keyEnv])`), so your screenshots and element trees only ever reach the endpoint
  you set, never a vendor default. Bedrock keeps the standard AWS credential chain (`AWS_REGION` +
  env / shared profile / instance or task role) and needs a provider-prefixed `model`.
- **`ant` bills a subscription/SSO seat, no API key (BE-0163).** The `ant` provider reaches the model
  through the official [Anthropic CLI](https://github.com/anthropics/anthropic-cli): install it and
  run `ant auth login` (a browser-based OAuth/SSO sign-in against the Claude Console). Bajutsu reads a
  bearer token from the CLI at call time and passes it to the SDK as `auth_token` (rather than an API
  key), so a Claude Pro/Max/Console seat is billed. `ANTHROPIC_PROFILE` selects a named CLI profile;
  no API key is needed, and every AI path (authoring, the alert guard, `triage --ai`) keeps full
  vision. `ant` is an external binary you install yourself — Bajutsu neither vendors nor installs it.
- **`claude-code` bills a Claude Code subscription via the local CLI (BE-0176).** The `claude-code`
  provider shells out to the [`claude` CLI](https://github.com/anthropics/claude-code) (`claude -p`,
  print mode) instead of the Anthropic SDK, so authoring / investigation draw on the Claude Code
  Pro / Max / Console seat you already have signed in (`claude setup-token`, or an interactive
  login). Every AI path keeps full vision: each screenshot is written to a per-call scratch file
  whose path the prompt names, and the CLI is allowed only `Read` (scoped to that directory) to view
  it — every other tool is denied and permission prompts fail closed, since on-screen text is
  untrusted input
  ([BE-0125](../roadmaps/BE-0125-authoring-agent-tool-restriction/BE-0125-authoring-agent-tool-restriction.md)).
  Any `ANTHROPIC_API_KEY` is stripped from the CLI call so billing stays on the subscription rather
  than the API. `claude` is an external binary you install yourself — Bajutsu neither vendors nor
  installs it. On a **headless host** — a CI runner, a container, a remote `serve` — that can't run
  `claude setup-token`'s interactive browser flow, mint the long-lived token once on a machine that
  can and set `CLAUDE_CODE_OAUTH_TOKEN` (in your shell, a `.env`, or `serve`'s Settings panel, which
  holds it write-once alongside the API key)
  ([BE-0215](../roadmaps/BE-0215-claude-code-oauth-token-credential/BE-0215-claude-code-oauth-token-credential.md));
  the `claude` CLI reads it from the environment, so no interactive login is needed there.
- **Config first, environment fallback.** Any field you omit falls back to today's environment
  variables — `BAJUTSU_AI_PROVIDER`, `ANTHROPIC_API_KEY`, `BAJUTSU_BEDROCK_MODEL` (the `ant` provider
  reads its credential from the CLI, honoring `ANTHROPIC_PROFILE`) — so a config with no `ai` block
  behaves exactly as before.
- **Fail closed.** `record`, `crawl`, and `triage --ai` exit with a clear, provider-specific error
  when the selected provider has no usable credential — they never construct a client that quietly
  falls back to a hosted default. `run` asks about no credential at all (BE-0402).
- **The textual inputs are redacted; screenshots cannot be.** The element trees, failure text, and
  the (possibly user-supplied) alert instruction sent to the model are scrubbed by the same run-scoped
  redaction as written evidence (the target's `redact` keys + resolved secret values). Screenshots
  are images and `redaction` masks text, not pixels — so the second guarantee carries them: every
  input, screenshots included, goes only to the provider/endpoint you configured.
  Enrichment in the web UI runs inside the server and applies the same redaction, including the
  secrets stored through the UI.
- **On-screen secrets stay in the pixels (BE-0151).** Because images cannot be masked, a secret the
  app *displays* — a typed password, an OTP, PII on screen — stays verbatim in the raw pixels of the
  screenshot the AI sees: the live screen every turn during `record`, and the captured failure
  screenshot (if any) during `triage --ai`, read from the run's `runs/` evidence. That image goes to
  the AI provider you configured. Redaction covers the `${secrets.X}`
  *value* wherever it appears in text (network, element tree, logs), not what the app renders on
  screen. So that the exposure is never a surprise, `record` and `triage --ai` print a one-time warning when
  the target binds `secrets:`. This warning is a disclosure, not a mitigation (visual evidence is the point):
  to avoid the exposure entirely, skip AI-driven authoring for a secret-bearing flow, or keep the
  secret off-screen in the app under test.
- **Usage and cost are recorded to an attributed ledger**
  ([BE-0196](../roadmaps/BE-0196-ai-usage-cost-ledger/BE-0196-ai-usage-cost-ledger.md)). Every AI call
  appends one line to a JSON Lines (JSONL) ledger tagged with what its tokens were spent on (command,
  provider, model, scenario) and priced in dollars where the provider has per-token pricing. It is
  reporting only — recording is best-effort and never touches the deterministic `run` verdict. Two
  optional fields under `ai` tune it:

  ```yaml
  defaults:
    ai:
      usageLedger: runs/usage.jsonl              # optional: ledger path (default runs/usage.jsonl; "" disables)
      pricing:                                   # optional: override the shipped per-token rates (USD per million tokens)
        api-key/sonnet: { input: 3.0, output: 15.0, cacheWrite: 3.75, cacheRead: 0.3 }
  ```

  `usageLedger` sets the JSONL path — the default is `runs/usage.jsonl` (under the gitignored `runs/`
  tree), and an explicit empty string turns persistence off. `pricing` overrides the shipped default
  rate table, keyed by `"provider/model"` (the model part matches a model id by family, e.g.
  `api-key/sonnet` prices any `claude-sonnet-*`); a subscription provider with no per-token price
  (`ant`, `claude-code`) records the token counts with a null cost rather than a fabricated dollar
  figure. Like the textual inputs above, the ledger stores counts, prices, and labels only — never
  prompt or response content.

### Mailbox (the `email` step)

`targets.<name>.services.mailbox` describes a mail server for the
[`email`](scenarios.md#email-poll-a-mailbox-for-a-received-code) step. The server speaks Internet
Message Access Protocol (IMAP) or Post Office Protocol version 3 (POP3). The server and the
credentials stay in config, so a scenario names neither.

```yaml
targets:
  myapp:
    platform: ios
    subject: { id: com.example.myapp }
    services:
      mailbox:
        kind: imap                          # required: imap or pop3
        host: "${secrets.MAIL_HOST}"
        port: 993                           # optional
        security: tls                       # tls (default) or starttls
        username: "${secrets.MAIL_USER}"
        password: "${secrets.MAIL_PASSWORD}"
        folder: INBOX                       # imap only; default INBOX
```

The `host`, `username`, `password`, and `folder` values accept `${secrets.*}` references. The
default port follows from `kind` and `security`.

| `kind` | `tls` | `starttls` |
|---|---|---|
| `imap` | 993 | 143 |
| `pop3` | 995 | 110 |

Both `security` modes use Transport Layer Security (TLS). Both verify the server certificate and the
server name on it. We offer no clear-text mode.

Under `starttls`, the step sends no credential before the upgrade succeeds. The step stops when the
server offers neither `STARTTLS` (IMAP) nor `STLS` (POP3). Login uses a user name and a password.
We do not support a server that requires OAuth.

A `folder` under `kind: pop3` is a config error, because POP3 has a single inbox.

`kind` selects an adapter from a registry
([BE-0186](../roadmaps/BE-0186-mailbox-provider-registry/BE-0186-mailbox-provider-registry.md)).
The built-in adapters are `imap` and `pop3`
([BE-0514](../roadmaps/BE-0514-email-imap-pop3/BE-0514-email-imap-pop3.md)). An unknown `kind` stops
the run with a config error.

The step no longer reads mail over Hypertext Transfer Protocol (`HTTP`). A block that still has `url`, `headers`, `messages`, or
`fields` does not load. Read an `HTTP` mailbox with the [`http`](scenarios.md#http-request-for-test-data-setup) step instead. That step
cannot yet wait for a status, so mail that arrives late needs
[BE-0515](../roadmaps/BE-0515-http-status-wait/BE-0515-http-status-wait.md).

### Webhook notifications (`notify:`, BE-0099)

`notify:` is a top-level list of webhook endpoints `bajutsu run` posts to as a post-verdict side
effect — a Slack-first delivery path with no LLM and no way to affect the deterministic verdict
([BE-0099](../roadmaps/BE-0099-webhook-run-notifications/BE-0099-webhook-run-notifications.md)):

```yaml
notify:
  - format: slack                              # renderer; slack is the only one shipped today
    url: "${secrets.SLACK_WEBHOOK_URL}"         # webhook URL; ${secrets.*} resolved at run time
    on: [failure]                               # failure (default) / change / recovery / always / start
    targets: []                                 # optional: only these scenario names; empty = every scenario
```

- `on` selects which events fire this endpoint: `failure` (any scenario failed, the default),
  `always` (every run), `change` / `recovery` (the run's overall verdict flipped since the previous
  run of the same config source, read from that run's `manifest.json` under the runs dir), and
  `start` (fired once, before the run starts, with its own message — an endpoint whose `on` is
  `[start]` alone fires only there, never post-verdict).
- `targets` (unrelated to the top-level config `targets.<name>` map) narrows the notification to
  scenarios whose name is in the list; empty (the default) covers every scenario in the run.
- A target accepts no `notify` of its own
  ([BE-0473](../roadmaps/BE-0473-config-run-group-and-interrupts/BE-0473-config-run-group-and-interrupts.md)).
  Every target's run posts to the top-level list; a `targets.<name>.notify` fails to load and names
  that list.
- Delivery is best-effort: a bounded timeout, a couple of retries, and a failure only logs a warning
  — it can never flip the verdict or exit code, the same after-the-verdict discipline `--zip` and
  `--evidence-store` follow. Only `format: slack` renders today (a Block Kit message, listing up to
  five failing scenarios with a "…and N more" tail); an unrecognized `format`, or a `url` with an
  unresolved `${secrets.*}` token, is skipped with a logged warning rather than posting a broken
  payload.

### Orgs (`orgs:`, the multi-tenant server backend)

`orgs:` declares tenants for the hosted server backend ([BE-0015](../roadmaps/BE-0015-web-ui-public-hosting/BE-0015-web-ui-public-hosting.md)).
Each org lists its members — explicit GitHub logins (`members`), whole GitHub orgs (`githubOrgs`),
and/or single GitHub Teams (`githubTeams`) — the GitHub Teams whose members may write
(`editorTeams`),
and the targets it owns:

```yaml
orgs:
  acme:
    members: [alice, bob]                   # explicit GitHub logins
    githubOrgs: [acme-gh]                    # everyone in this GitHub org (needs the read:org OAuth scope)
    githubTeams: [acme-gh/qa]                # direct members of these Teams, without the whole GitHub org
    editorTeams: [acme-gh/scenario-maintainers] # direct members of these Teams become editors — and may sign in
    allowedRepositories: [acme/app]          # CI jobs in these repositories may act as this org
    targets: [demo, checkout]
```

`allowedRepositories` is the org's **machine** roster, beside the human ones
([BE-0414](../roadmaps/BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md)): the
repositories whose continuous-integration (CI) jobs may exchange an OpenID Connect (OIDC) token for
a short-lived session acting as this org. It grants no role — a pipeline is governed by its own
endpoint allowlist, never by viewer / editor / admin. An entry is the bare `"<owner>/<repo>"` name,
or an object carrying that name plus an `environment`, `ref`, or `workflowRef` bound that narrows it
further. Setting it up — the audience an operator must configure, the exchange endpoint, and the
name-recycling and fork hazards — is covered in
[Self-hosting](self-hosting.md#authenticating-a-ci-job-be-0414).

At OAuth login users are assigned their org — an explicit `members` entry first, then a `githubOrgs`
match from their GitHub org memberships, then a `githubTeams` or `editorTeams` match from their direct
Team memberships. Teams rank last, so adding one to an org never moves a login that a `members` or
`githubOrgs` entry already placed. Afterward they see only that org's targets, and a run's
artifacts/scenarios/baselines live under the org's own object-store prefix. A target named in no org
falls into the single `default` org, so a config **without** an `orgs:` block is single-tenant — the
CLI and local `serve` ignore `orgs:` entirely.

Once GitHub OAuth is configured, org membership also decides access
([BE-0313](../roadmaps/BE-0313-github-org-team-rbac/BE-0313-github-org-team-rbac.md)). Signing in
requires membership in a configured org, through `members`, `githubOrgs`, `githubTeams`, or
`editorTeams`. That membership grants the **viewer** role. A member of a configured admin Team signs
in regardless (below). The roles above viewer come from Team membership:

- A direct member of any of the org's `editorTeams` is promoted to **editor**.
- A member of one of the server-wide admin Teams (`BAJUTSU_OAUTH_ADMIN_TEAMS`) is **admin**.
  [Self-hosting](self-hosting.md#2-add-github-oauth) describes the setting.

`editorTeams` admits as well as promotes, so a Team that may write never has to be repeated under
`githubTeams` to be able to sign in. `editorTeams` is a list because one org may span more than one
GitHub organization, and a single slot could not then name the writing Team of each. A configuration
still on the older singular `editorTeam` keeps working: `serve` folds that key into `editorTeams`,
and folds both in when a partial rename leaves the singular name behind. Rename it anyway; the plural
name is the documented one.

Each `githubTeams` entry, each `editorTeams` entry, and each `BAJUTSU_OAUTH_ADMIN_TEAMS` entry is one
flat Team, written as `"<github-org>/<team-slug>"`. A nested Team beneath any of them does not match.
All three are compared case-insensitively, as GitHub itself resolves an org login and a Team slug. A
Team-declared org depends on GitHub's Teams API answering. That API fails closed and never invents a
Team, so while it errors, a login whose only membership is a Team is turned away rather than
admitted.

An OAuth deployment must declare an `orgs:` block, or every login other than an admin Team
member is turned away. A member of a configured admin Team can still sign in unless GitHub's Teams
API is itself erroring, so a broken or missing `orgs:` block never locks every admin out on its own.
An admin admitted only by their Team is placed in the `default` org, since no `orgs:` entry claims
them. A deployment relying on that recovery should avoid declaring a real org named `default`. If it
does, the recovering admin's user row, audit entries, and object-storage prefix land inside that
tenant instead of a neutral catch-all.

**A deployment with a database reads five of these six fields only once**
([BE-0375](../roadmaps/BE-0375-serve-org-lifecycle-management/BE-0375-serve-org-lifecycle-management.md)).
On the one boot that finds the `orgs` table still empty, `serve` copies each org's `members`,
`githubOrgs`, `githubTeams`, `editorTeams`, and `allowedRepositories` into it from the
configuration this server was **launched** with;
every sign-in after that resolves against the database alone. That copy happens once for the life of
the deployment: a boot that finds any org already there — a retired one included — copies nothing,
so no later configuration edit, and no restart carrying one, can add or reshape a tenant behind an
admin's back. A configuration bound afterwards through the web UI or `POST /api/config` never
copies at all, whatever its `orgs:` block says.
An admin edits the membership from the Orgs page from then on, and an edit to those five fields
here has no effect: `serve` records a warning naming the org whose entry still declares them, so an
operator learns the file stopped deciding rather than watching an edit vanish.
`allowedRepositories` is the one of the five the Orgs page does not show — it is edited through
`POST /api/orgs/<slug>/membership` instead, and a save from that page leaves it untouched rather
than clearing it. `targets` is the
field that keeps working, so an entry pared down to `targets:` alone is the expected end state on
such a deployment. Paring an entry down before that first boot is safe too, since the order is not
yours to get wrong: an entry declaring only `targets` is skipped rather than copied, so it never
locks an org at "admits nobody".
Two orgs may each claim a target of the same name, and each is authorized for it; under a single
bound configuration they share the one `targets:` definition that name resolves to.

**A configuration bound through the API — an uploaded bundle, a composed triple, or a Git source —
has its `orgs:` block ignored for target ownership entirely.** It was bound *as* an org, so every
target it declares belongs to that org and to no other, whatever the block says. Reading ownership
out of a file the deployment does not control is the same trust problem that keeps such a file from
seeding membership, and it failed quietly: a bundle whose `orgs:` claimed its only target for an org
you are not in left you with an empty target list and nothing explaining why. Leave `orgs:` out of
an uploaded bundle — it decides nothing there. A deployment
with no database keeps reading every field from this file, none of the above applying to it.

<a id="render-settle"></a>

## Rendered-screen settle (`renderSettle`, BE-0547)

`targets.<name>.renderSettle` holds two sets of thresholds. One set belongs to
[`wait until: renderSettled`](scenarios.md#rendersettled). The other belongs to a `scroll` that has
to judge the rendered screen. Every key is optional. The defaults come from
[measurements on the showcase app](../roadmaps/BE-0547-rendered-screen-settle-signal/misc/render-settle/README.md).

```yaml
targets:
  showcase-swiftui:
    renderSettle:
      quietArea: 0.02        # raise it for a screen with a large spinner
      onsetTimeout: 2
```

| Key | Default | Meaning |
|---|---|---|
| `cellSize` | 4 | The edge of one grid cell, in points on iOS and dp on Android |
| `tolerance` | 4 | A cell counts as changed above this luminance difference |
| `onsetArea` | 0.0025 | The changed fraction of the screen that ends the onset phase |
| `quietArea` | 0.01 | The changed fraction the quiet phase must stay below |
| `quietWindow` | 0.5 | Seconds without such a change |
| `minSamples` | 3 | Comparisons the quiet phase needs since the last change |
| `onsetTimeout` | 2 | Seconds the onset phase may spend, at most 10 |
| `regionOnsetArea` | 0.01 | `scroll`: the changed fraction of the scrolled region that counts as motion |
| `regionQuietArea` | 0.01 | `scroll`: the changed fraction of the region below which it is still |

<a id="cycle-settle"></a>

## Repeating-screen settle (`cycleSettle`, BE-0562)

`targets.<name>.cycleSettle` decides when a screen that repeats the same states counts as settled,
for `wait until: settled` and `wait until: renderSettled` ([scenarios](scenarios.md#a-repeating-screen)).
Every key is optional. The defaults come from
[measurements on the showcase app](../roadmaps/BE-0562-cycle-aware-settle/misc/cycle-settle/README.md).

```yaml
targets:
  showcase-swiftui:
    cycleSettle:
      enabled: false         # a blink counts as unsettled for this app
```

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `true` | Whether a repeating screen can settle `settled` and `renderSettled` |
| `window` | 2 | Seconds without a new state, at most 10 |
| `minRecurrences` | 2 | Returns to another seen state needed after the last new one |
| `maxStates` | 16 | The largest set of states kept; outgrowing it restarts the count |

Under `renderSettled`, the window is never shorter than `renderSettle.quietWindow`, and the wait
also needs `renderSettle.minSamples` observations after the last new state. Two grids are the same
state when they differ by less than `renderSettle.onsetArea`.

A `settled` wait on a repeating screen returns after about `window` rather than spending its whole
timeout. A step that relied on that long wait must wait for an element instead. A screen at rest is
not a loaded screen: a spinner settles too.

## Selecting from the CLI

Every command in the CLI (command-line interface) selects one app with `--target <name>` and points at
config with `--config` (default `bajutsu.config.yaml`). `--backend` checks rather than overrides
the target's platform: it accepts that platform, its actuator (such as `xcuitest`), or `fake`, and
any other value, or a comma list, exits with code 2 ([cli](cli.md)).
[BE-0452](../roadmaps/BE-0452-target-config-restructure/BE-0452-target-config-restructure.md)
removed the ordered fallback list, because a target now names one platform.

### Cross-browser matrix (`--browsers`, BE-0076)

`bajutsu run --browsers chromium,firefox,webkit` runs the selected scenarios once per engine and
emits a single **engine × scenario pass/fail matrix** — the multi-engine spelling of the `--browser`
axis (web backend only; `--browsers chromium` is exactly `--browser chromium`, and a single engine
takes the ordinary single-engine path). The run is **green only if every requested engine passes
every scenario** (all-must-pass); a scenario green on Chromium and Firefox but red on WebKit is a
machine-detected rendering-engine incompatibility — the kind of "works in Chrome, broken in Safari"
bug a single-engine test can never see. The verdict is purely the existing deterministic per-engine
`run` outcomes aggregated; no AI enters it.

Each engine is a full pass against its own browser pool, so its evidence lands under
`runs/<id>/<engine>/<NN-scenario>/` (no collisions between engines). The run then assembles **one**
`manifest.json`, `junit.xml`, and `report.html` at the run root: the manifest carries a `matrix`
block aggregating the per-engine verdicts, the report renders the engine × scenario grid, and JUnit
keys the engine into each case (`classname="bajutsu.<engine>"`) so CI sees `chromium.login` and
`webkit.login` as distinct cases ([reporting](reporting.md#manifestjson)). An unknown engine in the
list exits 2 before any browser launches, the same as `--browser`. All three engines run headless on
Linux, so the matrix runs inside the ordinary gate with no Mac or device farm; the firefox/webkit
binaries are installed on demand.

### Config from a Git repository (BE-0063)

`--config` also accepts a **Git source**, so a command can run a test repository's suite without a
local checkout — `bajutsu run --config github:acme/mobile-tests@v1.4.0:e2e/bajutsu.config.yaml --target checkout`:

```
github:<owner>/<repo>[@<ref>][:<path>]                          # GitHub shorthand
git+https://<host>/<owner>/<repo>.git[@<ref>][#<path>]          # general form (host reserved)
```

- **GitHub is the only host implemented today.** The general `git+https://<host>/…` form is parsed
  (the door is open for GitHub Enterprise / GitLab later), but a non-`github.com` host currently
  fails with a clear error rather than silently hitting github.com.
- A run from a Git source **records the resolved commit** in its `manifest.json` provenance
  (`configSource: { host, owner, repo, ref, sha }`), so a branch-based run states the exact commit it
  executed and is reproducible after the fact ([reporting](reporting.md#manifestjson)).
- `<ref>` is a branch, tag, or commit SHA (default: the repo's default branch); `<path>` is the
  config within the repo (default: `bajutsu.config.yaml` at the root). A value with no recognized
  scheme is a **local path**, exactly as before.
- Bajutsu resolves the ref to an immutable commit SHA, materializes that subtree into a
  content-addressed cache (`~/.cache/bajutsu/gitsrc/<host>/<owner>/<repo>/<sha>/`), and loads the
  config from it. The config's relative `paths.scenarios` / `paths.baselines` / `paths.schemas` / `subject.path` resolve
  **against the checkout root** — the same "relative to where the config lives" rule a local config
  follows against its own directory, except the anchor is the fetched tree's root — so the whole tree
  comes along, not just the YAML. A fetched config is untrusted, so its paths are also **confined** to
  the checkout: an absolute or `../`-escaping value is refused. A local file, being operator-trusted,
  resolves against the config file's own directory and is *not* confined (it may point at a sibling).
- A fresh checkout holds **no built binary**, and there is no local "first" in which to build one, so a
  Git-sourced `run` **builds the app on demand**: when `subject.path` is set but missing, it runs the
  config's `subject.build` command from the **checkout root** (where the command's relative parts, e.g.
  `make -C demos/showcase swiftui-build`, are rooted), then proceeds. A failed build exits cleanly.
  A local-path `run` builds a missing app the same way, from the config file's own directory, for an
  iOS or an Android target alike. `run --rebuild` runs the build even when the app already exists
  ([CLI](cli.md#run)).
- A **pinned commit SHA** (`@<sha>`) is reproducible and runs offline after the first fetch; a branch
  (or tag) is resolved fresh each load.
- **A private repository needs a credential**
  ([BE-0224](../roadmaps/BE-0224-github-private-repo-config-auth/BE-0224-github-private-repo-config-auth.md)).
  The token is resolved **per fetch** (so a rotated secret needs no restart), in this order: a
  configured **GitHub App installation** (`BAJUTSU_GITHUB_APP_ID` plus a private key), then a
  serve-entered credential (`BAJUTSU_GIT_CONFIG_TOKEN`), then `GITHUB_TOKEN` / `GH_TOKEN`, then
  `gh auth token`, else anonymous. It is never logged. Grant **least privilege**: prefer a
  **fine-grained** personal access token
  (PAT) — or an App installation — scoped to just the target repositories with the **Contents: read**
  permission, over a classic broad-`repo` PAT that grants read/write to *every* private repo. An
  unattended, self-hosted `serve` should authenticate as a **GitHub App** (a short-lived,
  per-installation token tied to the service, not a person) — see
  [self-hosting → private-repository access](self-hosting.md#private-repository-access-for-the-git-config-source-be-0224).
  When access is missing, the fetch fails with a message that names the *real* cause — a rate limit,
  an organization single sign-on (SSO) authorization gap, a rejected token, or "provide a credential
  with Contents: read for `<owner>/<repo>`" — rather than a bare 404.
- `bajutsu run` takes two gate switches: **`--config-offline`** uses the cache and never touches the
  network (it needs a pinned `@<sha>`, since a branch can't be resolved offline), and
  **`--require-pinned-config`** fails unless the Git config pins a commit SHA — a branch or even a tag
  can move under a gate, so only a SHA is accepted.
- The serve UI also binds a Git source — `serve --config github:…` at startup, or the "From a Git
  repository" field in the "Open config" dialog — materializing the checkout and serving from its
  root ([cli → serve](cli.md#serve)). For a **private** repository the dialog has a credential field
  (BE-0224): enter a fine-grained PAT or App token and it is stored **write-once** through serve's
  secret store — masked, never echoed back (held in the process environment on a local serve;
  encrypted per organization on the hosted backend). A missing-access diagnostic is shown inline in
  the dialog.
- Remaining follow-ups: read-only Git input for `record` / `crawl` (an authored artifact goes to a
  local `--out`, never into the SHA-keyed cache).

## Onboarding a new target

To add a new app, add **app-side preparation and one config entry**. The tool itself needs no changes.

1. **Apply the implementation convention** — `accessibilityIdentifier` on key elements (in the
   app's namespace), expose state in label / traits / value, launch hooks, disable animations.
2. **Add `targets.<name>`** — `platform` and `subject.id` (both required; `subject.url` for a web target),
   plus `subject.launch.env`, `subject.idNamespaces`, and the rest as needed.
3. **(Optional) a shared setup** — factor login etc. into a component file and call it from the
   target's `hooks.setup` with `use: { component: <file> }`, so it runs before every scenario's own
   steps; a scenario opts out with `preconditions.inheritSetup: false`.
4. **Verify with `bajutsu doctor --target <name>`** — look at the convention score (below).
5. **Place scenarios** — write identifiers in the app's namespace.

On any backend, a coding agent can draft steps 2 and 5 from the app's source. The
`bajutsu skill install` command copies a Claude Code skill into the app's repository. On Android
that skill reads each `android:id` value. It also reads each Compose test tag, when the app exposes
tags as resource ids. It checks every draft without a device. It reports each missing identifier instead of
guessing a selector. Step 4 still decides whether the target runs. See
[`skill install`](cli.md#skill-install).

## Identifier naming convention

`accessibilityIdentifier` is **dot-separated `<namespace>.<element>`**. All lowercase, each segment
`[a-z0-9-]`. The first segment is the namespace, one of the set declared in `idNamespaces`.

```
settings.reindex            # <namespace=settings>.<element=reindex>
home.search
list.row.<id>               # dynamic rows: the suffix is a "data-derived stable key" (index-based is forbidden)
```

Three invariants:

1. **Unique within a screen** — never put the same id twice on one screen
   ([ambiguity detection in selectors](selectors.md#resolution-semantics)). Repeated elements are
   disambiguated by a data-derived key (`list.row.3`). Set operations use `idMatches` + `count`.
2. **Non-localized, data-derived** — do not use display text in an id (it breaks under translation).
3. **Namespace-prefixed** — every id starts with a declared namespace.

The showcase's id catalog is in [showcase](showcase.md) (and, in full, `demos/showcase/SPEC.md`).

## doctor (the convention score)

Implementation: `bajutsu/common/doctor.py`. **AI-independent and deterministic.** It analyzes one screen's
`query()` (the CLI uses the screen obtained via the actuator) and produces a score.

> `doctor` runs a **runnability gate** first (`preflight.py`), then the score. The gate checks what
> the chosen backend needs: the iOS (XCUITest) backend needs `xcodebuild` / `xcrun`
> plus a booted Simulator; the web (Playwright) backend needs the Playwright package and its Chromium
> browser (`uv sync --extra web` + `playwright install chromium`). It then scores the current screen:
> for a web target it navigates a fresh browser to the target's `subject.url` and scores that page; for
> iOS it scores the screen on the booted Simulator. The score still covers only the currently
> displayed screen (entry / current screen, not all screens).

### Metrics (`Score`)

Measured over actionable elements (trait ∈ `ACTIONABLE_TRAITS` = button / link / textField /
searchField / textView / switch / slider / tab / cell).

On the web backend, `doctor` skips elements read from a cross-origin iframe. The app's developer
cannot give ids to an embedded video player or chat. Those controls neither lower `idCoverage` nor
count as duplicate ids. Same-origin iframes belong to the app, and `doctor` scores them.

| Metric | Definition | Threshold (default) |
|---|---|---|
| `idCoverage` | fraction of actionable elements with an id | ✓ ≥ 0.9 / warn 0.7–0.9 / fail < 0.7 |
| `namespaceConformance` | fraction of ids whose first segment is in `idNamespaces` | off-convention ids listed in `off_namespace` |
| `duplicateIds` | number of duplicate ids on one screen | Blocked if any |

### Grading

- **Blocked**: no actionable elements on the screen (most likely blank, not yet loaded, or the
  wrong screen — `render` says so), any duplicate id, **or** `idCoverage` < `idCoverageFail` (default 0.7).
- **Ready**: `idCoverage` ≥ `idCoverageOk` (default 0.9) **and** `namespaceConformance` == 1.0.
- **Partial**: otherwise (runnable, but a forecast of coordinate fallback / flakiness).

### Configurable thresholds (`doctor`, BE-0024)

The id-coverage thresholds that determine the grade are configurable in the top-level `doctor`
block. Teams
with many decorative elements that legitimately lack test IDs can tune the thresholds for leniency
(typically lowering `idCoverageOk` and/or `idCoverageFail`) without changing the tool:

```yaml
doctor:
  idCoverageOk:   0.85   # default 0.9 — coverage >= this is eligible for "Ready"
  idCoverageFail: 0.6    # default 0.7 — coverage < this drops to "Blocked"
```

Both values must be in [0, 1] and `idCoverageOk` must be >= `idCoverageFail`; an invalid value is
rejected at config load. When omitted, the hardcoded defaults (0.9 / 0.7) apply — existing configs
are unchanged.

### Output

`render(score)` returns a human-readable summary. Missing elements are **listed concretely** so you
can see exactly where to add an id:

```
grade: Partial
idCoverage: 0.83 (5/6)
namespaceConformance: 1.00
duplicateIds: 0
  missing id: label='Close' traits=['button'] frame=(...)
```

The CLI's `doctor` exits with code 1 when the grade is Blocked ([cli](cli.md#doctor)).

A [device condition](#device-conditions-runson) adds a `runs:` section to the CLI's output. The
section reads the `--udid` pool the way `run` does, and forms the same runs. Without `--scenario`
it lists the target's own runs; with a scenario file, each scenario's. It lists the devices that fit
each run. A target with no pool to read lists its declared runs alone. A physical device
and a grid target both lack a pool. The section is informational and never changes the exit code.
The score itself covers the device of the target's first run, the one `record` takes.
