# Cheatsheet

A one-page summary for readers who know Bajutsu. It holds a scenario skeleton and the common steps, waits, assertions, and selector fields. It also holds the main commands, a config skeleton, and the exit codes. Each table links to the page that owns the full list.

Source: `bajutsu/common/scenario/models`, `bajutsu/cli/commands`, `bajutsu/run/cli.py`

## Scenario skeleton

A scenario file is a list of scenarios. See the [scenario file](scenario/index.md).

```yaml
- name: sign in and reach home
  tags: [smoke]
  steps:
    - tap: { id: onboarding.start }
    - type: { text: "a@b.com", into: { id: auth.email }, submit: true }
    - wait: { for: { id: home.title }, timeout: 5 }
    - assert:
        - exists: { id: home.title }
  expect:
    - value: { sel: { id: counter.value }, equals: "0" }
```

## Selector fields

A selector that matches several elements fails. Narrow it with `within` or `index`. See [selectors](scenario/selectors.md).

| Field | Matches |
|---|---|
| `id` | Exact id. A list tries each form. |
| `idMatches` | Id by regular expression |
| `label`, `labelMatches` | Accessible name, exact or by regular expression |
| `traits` | Element traits |
| `value` | Element value |
| `within` | A selector that scopes the search to one container |
| `index` | Position among the matches |
| `css` | A CSS selector (web only) |

## Steps

| Step | Form | Reference |
|---|---|---|
| `tap`, `doubleTap` | `tap: { id: x }` | [input](scenario/steps-input.md) |
| `longPress` | `longPress: { sel: { id: x }, duration: 1 }` | [input](scenario/steps-input.md) |
| `type` | `type: { text: "...", into: { id: x }, submit: true }` | [input](scenario/steps-input.md) |
| `clear`, `select`, `copy`, `paste` | `clear: { into: { id: x } }` | [input](scenario/steps-input.md) |
| `press` | `press: { key: Enter, count: 1 }` | [input](scenario/steps-input.md) |
| `swipe` | `swipe: { on: { id: x }, direction: up }` | [input](scenario/steps-input.md) |
| `scroll` | `scroll: { to: { id: x }, direction: down }` | [input](scenario/steps-input.md) |
| `back` | `back: {}` | [app and device](scenario/steps-app-device.md) |
| `navigate` | `navigate: /path` (web) | [app and device](scenario/steps-app-device.md) |
| `openUrl` | `openUrl: "myapp://x"` (iOS and Android) | [app and device](scenario/steps-app-device.md) |
| `relaunch` | `relaunch: { env: { K: V } }` | [app and device](scenario/steps-app-device.md) |
| `wait` | `wait: { for: { id: x }, timeout: 5 }` | [waits](scenario/waits.md) |
| `sleep` | `sleep: { seconds: 2, reason: "..." }`, at most 30 | [waits](scenario/waits.md) |
| `assert` | `assert: [ { exists: { id: x } } ]` | [assertions](scenario/assertions.md) |
| `http` | `http: { method: POST, url: "...", status: 200 }` | [data steps](scenario/steps-data.md) |
| `use` | `use: { component: name, with: { k: v } }` | [control flow](scenario/control-flow.md) |
| `if`, `forEach`, `while`, `group` | `if: { condition: ..., then: [...], else: [...] }` | [control flow](scenario/control-flow.md) |

Any step also takes `capture: [...]` and `name`. `extract: { var: { sel: ..., prop: value } }` stores a property in `vars.var`. The full lists are in [steps](generated/scenario-steps.md).

## Waits

| Form | Waits until |
|---|---|
| `for: <selector>` | The element appears |
| `until: screenChanged` | The element tree differs from the one at the start of the wait |
| `until: settled` | The screen stops changing |
| `until: renderSettled` | The rendered screen stops changing, checked strictly |
| `until: { gone: <selector> }` | No element matches |
| `until: { request: <match> }` | A matching network exchange was observed |

`timeout` is required, in seconds. See [waits](scenario/waits.md).

## Assertions

| Kind | Checks |
|---|---|
| `exists` | An element matches. `negate: true` inverts it. |
| `value`, `label` | `sel` plus one of `equals`, `contains`, `matches` |
| `count` | `sel` plus one of `equals`, `atLeast`, `atMost` |
| `enabled`, `disabled`, `selected` | The element's state |
| `request`, `event`, `requestSequence` | Observed network exchanges and app events |
| `responseSchema`, `golden` | A response body against a JSON Schema or a golden file |
| `visual` | A screenshot against a baseline image |
| `attribute` | An HTML attribute (web) |
| `var`, `clipboard`, `streamEvents` | A runtime variable, the clipboard, a stream |

See [assertions](scenario/assertions.md) and the generated [assertion schema](generated/scenario-assertions.md).

## Commands

| Command | Does |
|---|---|
| `bajutsu run --target T --config C` | Runs the target's scenarios. Adds `--scenario F`, `--tag`, `--workers N`, `--backend B`, `--runs-dir D`. |
| `bajutsu lint F --config C --target T` | Validates a scenario, and checks it against the target |
| `bajutsu doctor --target T --config C` | Checks the environment and grades the current screen |
| `bajutsu record --target T --goal "..."` | Authors a scenario with AI |
| `bajutsu crawl --target T` | Explores the app with AI and writes `screenmap.json` |
| `bajutsu triage RUN_DIR [--ai]` | Diagnoses a failed run |
| `bajutsu report RUN` | Re-renders `report.html`, `junit.xml`, and `ctrf.json` |
| `bajutsu codegen F --emit xcuitest` | Generates a native test; `playwright` and `uiautomator` also work |

Every option is in the [CLI reference](cli.md).

## Config skeleton

See [config](config.md) for every key.

```yaml
defaults:
  ai: { provider: api-key }
targets:
  shop:
    platform: ios
    subject:
      id: com.example.shop
      path: build/Shop.app
      idNamespaces: [onboarding, auth, home, counter]
    runsOn: { ios: { kind: simulator } }
    paths: { scenarios: scenarios }
    evidence: { capture: [screenshot.after, elements, actionLog, video] }
```

## Exit codes

| Code | Meaning |
|---|---|
| 0 | Every scenario passed |
| 1 | A scenario failed, `lint` found a problem, or `doctor` graded Blocked |
| 2 | Usage, config, or scenario-load error before any device work |

See [outputs](outputs.md#exit-codes) and [concepts](../concepts.md).
