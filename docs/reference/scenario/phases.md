# Scenario phases

This page covers the phases of one scenario run. They are `preconditions` and `permissions`. Then
come `setup`, `steps`, `expect`, and `cleanup`. The scenario's own `hooks` wrap them. It gives the exact order, including the
target's config `hooks`. It also says what an error in each phase does to the verdict and to later
phases. Key tables are in [`../generated/scenario.md`](../generated/scenario.md).

## Run order

For one scenario in a run, the phases go in this order ([`pipeline.py`](../../../bajutsu/common/runner/pipeline.py), [`run_scenario`](../../../bajutsu/common/orchestrator/loop/_functions.py)).

1. **`beforeScenario` commands.** Each declared target's `hooks.beforeScenario` runs in declared
   order. The scenario's own `hooks.beforeScenario` follows. The first target with an error stops
   the list.
2. **Device lease and launch.** `preconditions` and `permissions` apply. Then the app launches.
   Then the readiness wait runs.
3. **`setup`.** The target config's `hooks.setup` runs first, then the scenario's `setup`.
4. **`steps`.**
5. **`expect`.** It runs once `setup` and `steps` both passed.
6. **`cleanup`.** The scenario's rules run first, then the config's. The rules run on every path out
   of the earlier phases.
7. **`afterScenario` commands.** The scenario's own `hooks.afterScenario` runs first. Each target's
   list follows in reverse declared order. Every list runs even after an error.

Run-wide `beforeRun` and `afterRun` commands wrap all scenarios ([`run/dispatch.py`](../../../bajutsu/run/dispatch.py)). The keys of a config's `hooks` are in
[config-hooks.md](../config-hooks.md).

✅ shares variables, ❌ does not.

| Phase | Shares variables | Step numbering | Report |
|---|---|---|---|
| `setup` | ✅ | From 0 | Its own block. |
| `steps` | ✅ | From 0 | The main block. |
| `cleanup` | ✅ | One count across all rules | Its own block, with the rules that ran. |

One variable map spans all phases ([control-flow.md](control-flow.md)). The step runner is [`_step_runner.py`](../../../bajutsu/common/orchestrator/loop/_step_runner.py). The first step that does not
pass ends its phase.

## Verdict and error effects

The phase code is in [`run_scenario`](../../../bajutsu/common/orchestrator/loop/_functions.py). The preflight text comes from [`pipeline.py`](../../../bajutsu/common/runner/pipeline.py).

| Phase with an error | Verdict | Later phases |
|---|---|---|
| `beforeScenario` command | `failure` with the command's reason. | No launch, no steps. `afterScenario` still runs. |
| A `subject.context.cookies` entry that the browser refuses | `failure` names the entry. It quotes no value. | No steps. Other scenarios still run. |
| A `subject.context.cookies` entry with an unresolved `${...}` token | `failure` names the entry. It quotes no value. | No steps. Other scenarios still run. |
| Unsupported construct or setting | `failure`: `unsupported on backend ...`. | Nothing runs on the device. |
| `setup` step | `failure: setup: <reason>`. | `steps` and `expect` are skipped. `cleanup` runs. |
| `steps` step | `failure` with the step's reason. | `expect` is skipped. `cleanup` runs. |
| `expect` entry | `failure: expect: <reason>`. | `cleanup` runs. |
| `cleanup` step | On a passing run it becomes the `failure` `cleanup: <reason>`. | The remaining rules still run. |
| `afterScenario` command | On a passing run it becomes the `failure`. | The remaining commands still run. |

- An error from a later phase joins an earlier one with `; `. The reason a reader sees first stays
  the original cause.
- `afterScenario` still runs after a fault that stops the scenario before a verdict. The
  scenario's `result.json` keeps the masked fault, then whatever `afterScenario` reported, and the
  [aborted run](../outputs.md#aborted-runs)'s report reads it from there.
- An `afterScenario` that raises after a verdict keeps that verdict's reason and adds its own. The
  scenario does not pass, and the run goes on to the next one.
- A system prompt can interrupt `expect`. If no `interrupts` entry answers it, the scenario does not
  pass, even when every assertion held.
- A cancelled run lands as a scenario that did not pass. `cleanup` then gets a bounded time to run ([`cancellation.py`](../../../bajutsu/common/cancellation.py)).

## `preconditions`

`preconditions` overrides the target's launch settings and device state for one scenario.
The models are in [`preconditions.py`](../../../bajutsu/common/scenario/models/scenario/preconditions.py).

| Key | Meaning |
|---|---|
| `subject.reinstall` | `overwrite` installs over the app and keeps its data. `data` empties that data and keeps the app installed ([what survives](../platform-support.md#what-reinstall-data-leaves-on-ios)). `clean` uninstalls first. `erase` wipes the device. Unset inherits the target's value, then `clean`. |
| `subject.launch.env` | Merges over the target's `env` key by key. |
| `subject.launch.args` | Appends after the target's `args`. |
| `subject.launch.deeplink` | Replaces the target's `deeplink`. |
| `subject.context` | Web only: `cookies`, `storageState`, `headers`, merged over the target's. A `null` drops the target's block. |
| `device.ios.locale` | The app and Simulator language. A value that differs from the target's forces a cold respawn. |
| `device.android.locale` | The app's per-app language. System dialogs stay on the target's locale. |
| `device.<platform>.seedPhotos` | Image paths seeded into the photo library. iOS needs an effective `reinstall: erase`. |
| `inheritSetup` | Default `true`. `false` skips every declared target's `hooks.setup`, `beforeScenario`, and `afterScenario`. Its `cleanup` still runs, except rules a `hooks` component added beside its own preparation ([`conditions.py`](../../../bajutsu/common/runner/conditions.py)). |

- On Android, `erase` equals `clean`.
- `storageState` must be a relative path.
- A `seedPhotos` path resolves against the scenario file.
- A scenario cannot set `id`, `path`, `build`.
- A scenario cannot set `startWhen` or `idNamespaces`. The target owns all five.
- A `device` block for a platform the run does not drive has no effect.
- A scenario never names where it runs. The target's `runsOn` does.
- If the route cannot apply a setting, the scenario errors as unsupported. The exception is a setting
  the target lists in `runsOn.ignoredSettings`. Support per route is in
  [`../generated/capabilities.md`](../generated/capabilities.md).

## `permissions`

`permissions` maps a service to `grant` or `revoke` ([`scenario.py`](../../../bajutsu/common/scenario/models/scenario/scenario.py)). It applies before the app process starts, so the
runtime prompt never appears. Use `interrupts` to answer a prompt that does appear
([interrupts.md](interrupts.md)).

- Services: `location`, `camera`, `microphone`, `contacts` ([`PERMISSION_SERVICES`](../../../bajutsu/common/drivers/base/_shared.py)).
- More services: `photos`, `calendar`, `notifications`.
- An unknown service or action is an error at load.
- The iOS Simulator, a device-farm managed Simulator, and Android apply it.
- Android supports every service. iOS does not support `notifications`.
- Web, a physical iOS device, and a live Appium iOS endpoint do not apply it. Support per route is in [`../generated/capabilities.md`](../generated/capabilities.md).

## `setup`

`setup` is a list of ordinary steps that run before `steps` ([`run_scenario`](../../../bajutsu/common/orchestrator/loop/_functions.py)). An error there skips `steps` and
`expect` instead of surfacing as a step error.

- A conditional block, `{ when: { ... }, steps: [...] }`, may stand at the top level of `setup`.
  It runs where `when` holds. A block takes no modifier except `target`. It does not nest.
- `when` fields are `tags`, `exclude`, `targets`.
- More `when` fields are `platforms`, `routes`, and `env`.
- Values in one list combine with "or". Different fields combine with "and".
- The loader decides `when` before the first step ([`conditions.py`](../../../bajutsu/common/runner/conditions.py)).
  It reads config facts, never the screen. Branch on the screen with `if`.
- The report lists the blocks and rules a `when` skipped.

## `steps`

`steps` is the required list of steps. The step forms are in the step pages and
[control-flow.md](control-flow.md). Each step may name a `target` in a multi-target scenario
([multi-target.md](multi-target.md)).

## `expect`

`expect` is a list of [assertions](assertions.md) evaluated once after `steps`. The runner checks
every entry, and one entry that does not pass fails the scenario.

- Tokens substitute with the variables as `steps` left them.
- An entry may name a `target`. An omitted one uses the primary in force after the last step.
- On a backend that resolves system alerts, an `expect` that does not pass may clear a blocking prompt.
  It then runs once more.

## `cleanup`

`cleanup` is a list of rules `{ on, steps, when }` ([`CleanupRule`](../../../bajutsu/common/scenario/models/steps/cleanup_rule.py)).

| `on` | Runs when |
|---|---|
| `always` | On every path. |
| `success` | The verdict before cleanup was a pass. |
| `failure` | The verdict was `failure`, including a `setup` error. |

- The runner fixes the verdict before the first rule runs. A rule that does not pass never changes
  which later rules run.
- A `BackendCrashError` in `cleanup` after an error keeps the reason.
  The runner adds `cleanup: backend crashed: <message>` to it.
  The runner then skips the remaining rules.
- With no error yet, the same error re-runs the scenario ([recovery](../../internals/run-pipeline.md#crash-recovery)).
  That means the verdict and every earlier rule passed.
- Rules run in declaration order and share the scenario's variables. A rule can use a value `steps`
  captured, such as a record id.
- `when` on a rule uses the same fields as a setup block. A `null` `when` is an error at load.
- A target's config `hooks.cleanup` runs after the scenario's rules. In a multi-target scenario it
  runs in reverse declared order, and each step carries its target.

## Scenario `hooks`

`hooks` runs external commands around this scenario, outside the app ([`scenario_hooks.py`](../../../bajutsu/common/scenario/models/scenario/scenario_hooks.py)). It nests inside the
target's `beforeScenario` and `afterScenario` lists.

| Key | Meaning |
|---|---|
| `beforeScenario` | Commands that run before launch, after the targets' own. |
| `afterScenario` | Commands that run before the targets' own. |
| `use` | Components to apply. The loader expands them into these lists, `setup`, and `cleanup`. |

- Entries use the keys of a config `hooks` entry ([`hook_command.py`](../../../bajutsu/common/scenario/models/hook_command.py)). See [config-hooks.md](../config-hooks.md).
- Keys: `cmd`, `use`, `name`.
- Keys: `cwd`, `env`, `timeout`.
- Keys: `on`, `mask`.
- Keys: `when`, `annotate`, `files`.
- `on` and `annotate` belong to `afterScenario` entries alone. A `beforeScenario` entry cannot set them.
- A `name` must be unique across the run, so `${hooks.<name>.<key>}` names one command ([`hook_session.py`](../../../bajutsu/common/runner/hook_session.py)).
- A relative `cwd` resolves against the scenario file's directory.
- `beforeRun` and `afterRun` do not belong here.
- `setup`, `cleanup`, `interrupts`, and `sandbox` do not belong here either.
- A scenario that declares `hooks` errors when the run has no `hook session` ([`pipeline.py`](../../../bajutsu/common/runner/pipeline.py)).
- An error in a target-level `beforeScenario` skips the scenario's own `afterScenario` list.
  Its preparation never began.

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

## References

- [`bajutsu/common/runner/pipeline.py`](../../../bajutsu/common/runner/pipeline.py)
- [`bajutsu/common/orchestrator/loop/_functions.py`](../../../bajutsu/common/orchestrator/loop/_functions.py)
- [`bajutsu/common/scenario/models/scenario/preconditions.py`](../../../bajutsu/common/scenario/models/scenario/preconditions.py)
- [`bajutsu/common/scenario/models/scenario/scenario_hooks.py`](../../../bajutsu/common/scenario/models/scenario/scenario_hooks.py)
- [`bajutsu/common/scenario/models/steps/cleanup_rule.py`](../../../bajutsu/common/scenario/models/steps/cleanup_rule.py)
- [`bajutsu/common/runner/hook_commands.py`](../../../bajutsu/common/runner/hook_commands.py)
- [`bajutsu/common/scenario/models/scenario/scenario.py`](../../../bajutsu/common/scenario/models/scenario/scenario.py)
- [`bajutsu/common/runner/conditions.py`](../../../bajutsu/common/runner/conditions.py)
- [`bajutsu/common/runner/scenario_hooks.py`](../../../bajutsu/common/runner/scenario_hooks.py)
- [`bajutsu/common/drivers/base/_shared.py`](../../../bajutsu/common/drivers/base/_shared.py)
