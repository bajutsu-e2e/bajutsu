# Config reference

How Bajutsu finds, layers, and validates `bajutsu.config.yaml`, and what each group of a target means.
The key, type, and default tables are in the [generated config schema](generated/config.md).
This page covers the behavior those tables cannot state.
Every per-app difference lives under `targets.<name>`, as [concepts.md](../concepts.md) says.

Source: [`bajutsu/common/config/`](../../bajutsu/common/config), [`bajutsu/common/config/schema/`](../../bajutsu/common/config/schema) for loading. Also [`bajutsu/common/config_source/`](../../bajutsu/common/config_source) for sources. Also [`bajutsu/common/devices/version.py`](../../bajutsu/common/devices/version.py), [`bajutsu/common/devices/runs.py`](../../bajutsu/common/devices/runs.py) for devices. Also [`bajutsu/common/doctor/`](../../bajutsu/common/doctor), [`bajutsu/run/notify/`](../../bajutsu/run/notify) for checks. Also [`bajutsu.config.yaml`](../../bajutsu.config.yaml) and [`demos/showcase/showcase.config.yaml`](../../demos/showcase/showcase.config.yaml) for examples.

## File discovery and sources

- `--config` defaults to `bajutsu.config.yaml` in the working directory.
- It does not search up the tree. A missing file exits 2 with `config not found`.
- Relative paths in the file resolve against the config file's directory, not the working directory.
- A Git source replaces the path: `github:<owner>/<repo>[@<ref>][:<path>]`. The path defaults to `bajutsu.config.yaml`.
- The form `git+https://<host>/<owner>/<repo>.git[@<ref>][#<path>]` parses, but `github.com` alone works.
- Bajutsu fetches a Git source once per commit into `$XDG_CACHE_HOME/bajutsu/gitsrc` (else `~/.cache/`).
- Relative paths then resolve inside that checkout. Nothing writes to the checkout: `record` refuses an `--out` inside it.
- A branch or tag resolves to a commit at each run.
- `run --require-pinned-config` fails unless the ref is a full 40-hex SHA value.
- `run --config-offline` uses the cache alone and needs a pinned SHA in the cache.
- A private repository takes the first credential found. The order is:
  1. a GitHub App (`BAJUTSU_GITHUB_APP_ID` with an installation id and a private key);
  2. `BAJUTSU_GIT_CONFIG_TOKEN`, `GITHUB_TOKEN`, or `GH_TOKEN`;
  3. `gh auth token`. An access error exits 2.
- `serve` started without `--config` binds one from its file browser.
- Unknown keys fail the load, except top-level `orgs`, `ui`, and `x-` keys.
- An `x-` key holds a YAML anchor that targets merge with `<<`.

## Layering

Bajutsu builds a target's effective config from layers, weakest first:

1. `defaults`: the shared groups, then `defaults.platforms.<platform>` for the target's platform.
2. `templates` named in `extends`, bases first, in the order listed.
3. The target's own block.
4. The scenario's `preconditions`, applied when the run starts. They change `subject` and `device` state, never `runsOn` conditions.

Layers 1 to 3 merge before validation. A required field such as `subject.id` may come from any layer.

| Value | Merge rule |
|---|---|
| Mapping | Merged key by key; the stronger layer wins. |
| `null` | Clears the key from the weaker layers. |
| List | Replaced whole. |
| `evidence.secrets`, `evidence.redact.labels`, `headers`, `fields`, `unmaskHeaders` | Union. A `null` here is an error: a layer adds to team-wide masking and never removes it. |
| `evidence.redact.patterns` | Joined by `name`. Reusing a name with a different definition is an error. |
| `hooks.interrupts` | Merged by form: screen entries replace as a list, `systemAlert` entries by prompt, and `tipKit` as one. An empty list clears all. |
| `hooks.use` | Joined. The same component and alias in a stronger layer replaces the earlier entry. |
| `ai` | Merged field by field, the target winning over `defaults.ai`. |

A template takes any target key plus `extends`. It needs none of them.
`extends` is a template name, a file path, or a list of them.
A path contains `/` or ends in `.yaml` or `.yml`. It stays inside the config's directory or the checkout.
Every layer that sets `platform` must agree. A cycle or an unknown name fails the load.

```yaml
templates:
  app-launch:
    subject:
      launch: { env: { UITEST: "1" } }
targets:
  shop-ios:
    platform: ios
    extends: app-launch
```

## Top-level keys

| Key | Meaning |
|---|---|
| `defaults` | Team-wide groups merged into every target. See [Layering](#layering). |
| `targets` | The apps, keyed by name. The name `_scenario` is reserved. |
| `templates` | Partial target blocks that targets pull in with `extends`. |
| `notify` | Webhook sinks for run results. See [notify](#notify). |
| `doctor` | Grading thresholds. See [doctor](#doctor). |

`defaults` takes the target groups that are not platform-shaped.
Its `platforms.<platform>` entry holds `subject`, `runsOn`, and `driver` for that platform.
It refuses `runsOn.ignoredSettings`, which belongs to one target.

## Target keys

A target accepts these eleven keys alone. Any other key fails the load.

### platform

`ios`, `android`, `web`, or `fake`. It picks the actuator and the models for `subject`, `runsOn`, and `driver`.
A key from another platform fails as unknown. The `fake` platform has no device and takes no `runsOn` or `driver` fields.

### subject

The thing under test. Fields differ by platform: [iOS](generated/config.md#iosapp),
[Android](generated/config.md#androidapp), [web](generated/config.md#webapp).

| Key | Behavior |
|---|---|
| `id` | iOS bundle id or Android package. Required on those platforms. |
| `url` | The page under test. Required on web. |
| `path`, `build` | `path` is the built app to install. `build` is the command that makes it; it runs in the config's directory when `path` is missing, or on every run with `run --rebuild`. The worker's command policy decides whether it may run. |
| `reinstall` | State wiped before launch: `overwrite` keeps data, `clean` uninstalls first, `erase` wipes the device (the same as `clean` on Android). Unset, the scenario decides, then `clean`. |
| `startWhen` | `exists` condition the run waits for before the first step. `negate` is not allowed. |
| `idNamespaces` | The first segments of the ids the app declares. `doctor` and `coverage` read them. |
| `launch` | `env` and `args` (iOS only), `deeplink`. Android reads `env` as intent extras. |
| `grantPermissions` | Android runtime permissions granted before launch. |
| `sourceRoot` | The app's source repository, whose commit the run records. |
| `version` | Web: where the deployed build is read from, `from: url` or `from: hook`. |
| `context` | Web: `cookies`, a `storageState` file, and request `headers` for the browser context. |

### runsOn

Where the target runs. Each platform has one destination block: `ios`, `android`, or `browser`.
`runsOn.ignoredSettings` maps a launch setting to the reason this environment skips it.
The names are the rows of the launch-settings table in [capabilities](generated/capabilities.md).

| Platform | Condition fields | State fields |
|---|---|---|
| iOS | `kind`, `model`, `os`, `family` | `locale` (default `en_US`), `seedPhotos` |
| Android | `kind`, `avd`, `apiLevel` | `locale` (`apiLevel` 33 and later), `seedPhotos` |
| Web | `browser.kind`, `browser.version` | `browser.emulate`, `browser.viewport`, `browser.deviceScaleFactor` |

`kind` is `simulator` or `device` on iOS and `emulator` or `device` on Android.
On the web, `browser.kind` names a browser engine, such as `chromium` or `webkit`.

- A list on `kind`, `model`, or `avd` makes one run per value. `any` makes one run on whichever kind can run the scenario, and stands alone.
- A range bounded on both sides, such as `>=17 <19`, makes one run per major version. A run with no device fails.
- A range open on a side, such as `>=18`, says where the scenario applies. A pool with no device in it records the run as not applicable.
- `family` (`iphone`, `ipad`) is a priority list: one run on the first family a device has. It conflicts with `model`.
- A target that may run on a physical device cannot declare `ios.model`, `ios.os`, or `android.avd`.
- `browser.version` conflicts with a list of kinds. A device preset in `browser.emulate` conflicts with `viewport` and `deviceScaleFactor`.

Version ranges use npm's node-semver grammar.
Examples: `>=17 <19`, `^17`, `33 - 35`, `18.x`. A `||` joins alternatives.
Prerelease tags are an error. A bare integer reads as that major version.
Quote a decimal such as `"18.10"`, because YAML reads it as a number.
Versions compare on three components, padded with zeros or cut.

### driver

| Platform | Keys |
|---|---|
| iOS | `runner.testRunner` (a prebuilt `.xctestrun`), `runner.build` (the command that builds the runner), `runner.hostAddress` (the address a physical device reaches the network collector on). `testRunner` is refused when `kind` is `any`. |
| Android | `nativeZ`, `residentRecovery.readRetries` (0 to 5) and `restart`, `runner.apkDir`. |
| Web | `headless` (default `true`), `idAttributes`: HTML attributes naming an element, first match wins, default `[data-testid]`. |

`run --headed` overrides `headless`. The worker's command policy governs build commands.

### services

`services.mailbox` is the sole entry: the inbox an `email` step reads. See [steps-data](scenario/steps-data.md).
`kind` is `imap` or `pop3`. `security` is `tls` (default) or `starttls`. `folder` applies to Internet Message Access Protocol (IMAP) alone.
The connection always verifies the server's TLS certificate.
`host`, `username`, `password`, and `folder` may be `${secrets.*}` tokens.

### `hooks`

The block holds the step lists `setup`, `cleanup`, and `interrupts`, and four command lists.
`setup` runs ahead of each scenario's own setup, and `cleanup` runs behind its own.
[config-hooks.md](config-hooks.md) covers the command lists and their error rules.
[interrupts](scenario/interrupts.md) covers the handlers.

### evidence

| Key | Behavior |
|---|---|
| `capture` | The artifacts kept. Default `[screenshot.after, elements, actionLog]`. |
| `collectNetwork` | Default `true`. `run --network` or `--no-network` wins. |
| `visualCompare` | `exact` (default) or `pixelmatch`, for `visual` assertions. |
| `secrets` | Environment variable names bound as `${secrets.<NAME>}`. See [Secrets](#secrets). |
| `redact` | Labels, headers, fields, and patterns scrubbed from evidence. See [evidence](../guides/evidence.md). |

### paths

Each path resolves from the config file.
`scenarios` is the directory `run` reads and `record` writes.
`baselines`, `schemas`, and `goldens` replace the directory beside each scenario file.
They serve `visual`, `responseSchema`, and `golden` assertions.
The `run` flags of the same names override them.

### ai

Chooses the provider for `record`, `crawl`, and `triage --ai`. The loader reads config first and the environment second. See [ai-authoring](../guides/ai-authoring.md).

| Key | Behavior |
|---|---|
| `provider` | `api-key`, `bedrock`, `ant`, `claude-code`, or `none`. `none` disables every AI path. Unset, `BAJUTSU_AI_PROVIDER`, then `api-key`. |
| `model` | Wins over `BAJUTSU_AI_MODEL`. Bedrock needs a provider-prefixed id, from here or `BAJUTSU_BEDROCK_MODEL`. |
| `baseUrl` | A self-hosted gateway or proxy. |
| `keyEnv` | The name of the environment variable holding the key. Never the key itself: an `apiKey` field is rejected. |
| `effort` | `low`, `medium`, `high`, `xhigh`, or `max`. Other values are ignored. |
| `language` | `ja`, `en`, or `auto`. It sets the language of generated prose alone. |
| `usageLedger` | Path for token and cost records, one JSON object per line. Unset uses a default under `runs/`; an empty string disables it. |
| `pricing` | Per `provider/model` rates in USD per million tokens: `input`, `output`, `cacheWrite`, `cacheRead`. |

A missing credential exits 2; an AI path never falls back to a hosted default.

### renderSettle and cycleSettle

Both decide when the screen counts as settled. See [settle config](config-settle.md).

## notify

A top-level list of webhook sinks. Each runs after the verdict is final. A delivery error logs a warning and never changes the verdict or exit code.

| Key | Behavior |
|---|---|
| `format` | `slack` (the only value, and the default). |
| `url` | The endpoint. `${secrets.<NAME>}` tokens resolve from declared secrets; an unresolved token skips the sink with a warning. |
| `on` | A list of `failure` (default), `change`, `recovery`, `always`, and `start`. `change` and `recovery` compare with the previous run of the same source. `start` triggers when the run begins. A sink that lists `start` alone stays quiet at the end. |
| `targets` | Scenario names. The sink counts those scenarios alone. |

## doctor

Both thresholds range from 0 to 1: `idCoverageOk` (default 0.9) and `idCoverageFail` (default 0.7).
The first must be at least the second. `bajutsu doctor` grades the current screen:

- `Blocked` when nothing is actionable, an id appears twice, or coverage is below `idCoverageFail`.
- `Ready` when coverage reaches `idCoverageOk` and every id starts with a declared namespace.
- `Partial` otherwise.

## Secrets

- `evidence.secrets` lists names, never values. A name absent from the environment stays unbound.
- At run time each name set in the environment binds `${secrets.<NAME>}`. The token works in scenarios, `notify.url`, and mailbox fields.
- The runner masks bound values in text evidence: network exchanges, element trees, and logs.
  Images are not masked, so a secret shown on screen stays in the screenshot.
- `record` and `triage --ai` warn about this, because they send screenshots to the model.
- `.env` is a gitignored fallback for local values. See [cli.md](cli.md#environment-variables-and-env).
- Keys for AI paths come from the environment through `ai.keyEnv`. No config field takes a literal key.

## Example

```yaml
targets:
  shop-web:
    platform: web
    subject: { url: "http://127.0.0.1:8787/index.html" }
    runsOn:
      browser: { kind: [chromium, firefox], viewport: { width: 1280, height: 800 } }
    driver: { headless: true, idAttributes: [data-testid, id] }
    paths: { scenarios: scenarios-web }
    evidence: { secrets: [SLACK_URL] }
notify:
  - format: slack
    url: ${secrets.SLACK_URL}
    on: [failure, recovery]
doctor: { idCoverageOk: 0.95, idCoverageFail: 0.6 }
```
