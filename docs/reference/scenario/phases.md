# Scenario phases

This page covers the phases of one scenario run: `preconditions`, `permissions`, `setup`, `steps`,
`expect`, `cleanup`, and the scenario's own `hooks`. It gives the exact order, including the
target's config hooks, and what a failure in each phase does to the verdict and to later phases.
Key tables are in [`../generated/scenario.md`](../generated/scenario.md).

Source: `bajutsu/common/runner/pipeline.py`, `bajutsu/common/orchestrator/loop/_functions.py`,
`bajutsu/common/scenario/models/scenario/preconditions.py`,
`bajutsu/common/scenario/models/scenario/scenario_hooks.py`,
`bajutsu/common/scenario/models/steps/cleanup_rule.py`, `bajutsu/common/runner/hook_commands.py`

## Execution order

For one scenario in a run, in this order:

1. **`beforeScenario` commands.** Each declared target's `hooks.beforeScenario` in declared order,
   then the scenario's own `hooks.beforeScenario`. The first failing target stops the list.
2. **Device lease and launch.** `preconditions` and `permissions` apply, then the app launches and
   the readiness wait runs.
3. **`setup`.** The target config's `hooks.setup` first, then the scenario's `setup`.
4. **`steps`.**
5. **`expect`.** It runs only when `setup` and `steps` both passed.
6. **`cleanup`.** The scenario's rules first, then the config's. The rules run on every path out of
   the earlier phases.
7. **`afterScenario` commands.** The scenario's own `hooks.afterScenario` first, then each target's in
   reverse declared order. Every list runs even after a failure.

Run-wide `beforeRun` and `afterRun` commands wrap all scenarios. A config's `hooks` keys are in
[config-hooks.md](../config-hooks.md).

| Phase | Shares variables | Step numbering | Report |
|---|---|---|---|
| `setup` | Yes | From 0 | Its own block. |
| `steps` | Yes | From 0 | The main block. |
| `cleanup` | Yes | One count across all rules | Its own block, with the rules that ran. |

One variable map spans all phases ([control-flow.md](control-flow.md)). The first failing step ends
its phase.

## Verdict and failure effects

| Phase fails | Verdict | Later phases |
|---|---|---|
| `beforeScenario` command | `failure` with the command's reason. | No launch, no steps. `afterScenario` still runs. |
| Unsupported construct or setting | `failure`: `unsupported on backend ...`. | Nothing runs on the device. |
| `setup` step | `failure: setup: <reason>`. | `steps` and `expect` are skipped. `cleanup` runs. |
| `steps` step | `failure` with the step's reason. | `expect` is skipped. `cleanup` runs. |
| `expect` entry | `failure: expect: <reason>`. | `cleanup` runs. |
| `cleanup` step | On a passing run it becomes the failure `cleanup: <reason>`. | The remaining rules still run. |
| `afterScenario` command | On a passing run it becomes the failure. | The remaining commands still run. |

- A failure from a later phase is appended to an earlier one with `; `. The reason a reader sees
  first stays the original cause.
- A system prompt that interrupts `expect` and that no `interrupts` entry answers fails the scenario,
  even when every assertion held.
- A cancelled run lands as a failed scenario. `cleanup` then gets a bounded time to run.

## `preconditions`

`preconditions` overrides the target's launch settings and device state for one scenario.

| Key | Meaning |
|---|---|
| `subject.reinstall` | `overwrite` installs over the app and keeps its data. `clean` uninstalls first. `erase` wipes the device, which on Android equals `clean`. Unset inherits the target's value, then `clean`. |
| `subject.launch.env` | Merges over the target's `env` key by key. |
| `subject.launch.args` | Appends after the target's `args`. |
| `subject.launch.deeplink` | Replaces the target's `deeplink`. |
| `subject.context` | Web only: `cookies`, `storageState`, `headers`, merged over the target's. A `null` drops the target's block. `storageState` must be a relative path. |
| `device.ios.locale` | The app and Simulator language. A value that differs from the target's forces a cold respawn. |
| `device.android.locale` | The app's per-app language. System dialogs stay on the target's locale. |
| `device.<platform>.seedPhotos` | Image paths seeded into the photo library, relative to the scenario file. iOS needs an effective `reinstall: erase`. |
| `inheritSetup` | Default `true`. `false` skips every declared target's `hooks.setup`, `beforeScenario`, and `afterScenario`. Its `cleanup` still runs. |

- A scenario cannot set `id`, `path`, `build`, `startWhen`, or `idNamespaces`. The target owns them.
- A `device` block for a platform the run does not drive has no effect.
- A scenario never names where it runs. The target's `runsOn` does.
- A setting the route cannot apply fails the scenario as unsupported, unless the target lists it in
  `runsOn.ignoredSettings`. Support per route is in
  [`../generated/capabilities.md`](../generated/capabilities.md).

## `permissions`

`permissions` maps a service to `grant` or `revoke`. It applies before the app process starts, so the
runtime prompt never appears. Use `interrupts` to answer a prompt that does appear
([interrupts.md](interrupts.md)).

- Services: `location`, `camera`, `microphone`, `contacts`, `photos`, `calendar`, `notifications`.
- An unknown service or action fails at load.
- The iOS Simulator, a device-farm managed Simulator, and Android apply it. Android supports every
  service. iOS does not support `notifications`. Web, a physical iOS device, and a live Appium iOS
  endpoint do not apply it.

## `setup`

`setup` is a list of ordinary steps that run before `steps`. A failure there skips `steps` and
`expect` instead of surfacing as a step failure.

- A conditional block, `{ when: { ... }, steps: [...] }`, may stand at the top level of `setup`. It runs
  only where `when` holds. A block takes no modifier except `target`. It does not nest.
- `when` fields are `tags`, `exclude`, `targets`, `platforms`, `routes`, and `env`. Values in one list
  combine with "or", and different fields with "and". It is decided before the first step from
  config facts, never from the screen. Branch on the screen with `if`.
- The report lists the blocks and rules a `when` skipped.

## `steps`

`steps` is the required list of steps. The step forms are in the step pages and
[control-flow.md](control-flow.md). Each step may name a `target` in a multi-target scenario
([multi-target.md](multi-target.md)).

## `expect`

`expect` is a list of [assertions](assertions.md) evaluated once after `steps`. Every entry is
checked, and one failing entry fails the scenario.

- Tokens substitute with the variables as `steps` left them.
- An entry may name a `target`. An omitted one uses the primary in force after the last step.
- On a backend that resolves system alerts, a failing `expect` may clear a blocking prompt and run
  once more.

## `cleanup`

`cleanup` is a list of rules `{ on, steps, when }`.

| `on` | Runs when |
|---|---|
| `always` | On every path. |
| `success` | The verdict before cleanup was a pass. |
| `failure` | The verdict was a failure, including a `setup` failure. |

- The verdict is fixed before the first rule runs. A failing rule never changes which later rules run.
- Rules run in declaration order and share the scenario's variables. A rule can use a value `steps`
  captured, such as a record id.
- `when` on a rule uses the same fields as a setup block. A `null` `when` fails at load.
- A target's config `hooks.cleanup` runs after the scenario's rules. In a multi-target scenario it
  runs in reverse declared order, and each step is stamped with its target.

## Scenario `hooks`

`hooks` runs external commands around this scenario, outside the app session. It nests inside the
target's `beforeScenario` and `afterScenario` lists.

| Key | Meaning |
|---|---|
| `beforeScenario` | Commands that run before launch, after the targets' own. |
| `afterScenario` | Commands that run before the targets' own. |
| `use` | Hook components to apply. The loader expands them into these lists, `setup`, and `cleanup`. |

- Entries use the keys of a config hook entry (`cmd`, `use`, `name`, `cwd`, `env`, `timeout`, `on`,
  `mask`, `when`, `annotate`, `files`). See [config-hooks.md](../config-hooks.md).
- `on` and `annotate` belong to `afterScenario` entries only. A `beforeScenario` entry cannot set them.
- A hook `name` must be unique across the run, so `${hooks.<name>.<key>}` names one command.
- A relative `cwd` resolves against the scenario file's directory.
- `beforeRun`, `afterRun`, `setup`, `cleanup`, `interrupts`, and `sandbox` do not belong here.
- A scenario that declares `hooks` fails when the run has no hook session to run them.
- A target-level `beforeScenario` failure skips the scenario's own `afterScenario` list, since its
  preparation never began.

## Example

```yaml
- name: a favorite set in setup is released by cleanup
  preconditions:
    subject:
      reinstall: clean
      launch:
        env: { SHOWCASE_UITEST: "1" }
  permissions: { location: grant }
  hooks:
    beforeScenario:
      - { name: seed, cmd: ./scripts/seed.sh }
    afterScenario:
      - { cmd: ./scripts/unseed.sh, on: failure }
  setup:
    - tap: { id: horse.favorite }
  steps:
    - assert:
        - value: { sel: { id: horse.favorite.value }, equals: "on" }
  expect:
    - value: { sel: { id: horse.favorite.value }, equals: "on" }
  cleanup:
    - on: success
      steps:
        - tap: { id: horse.favorite }
    - on: always
      steps:
        - back: {}
```
