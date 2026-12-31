# Scenario file reference

A scenario file is YAML that holds one or more scenarios. This page covers the file forms, the version gate, the top-level keys, and the load rules. Linked pages cover the rest.

The generator writes the exhaustive key and type tables: [scenario keys](../generated/scenario.md), [steps](../generated/scenario-steps.md), and [assertions](../generated/scenario-assertions.md).

## File forms

| Form | Shape | Notes |
|---|---|---|
| Bare list | A YAML list of scenarios | No file description, no `components`, no version gate. |
| Mapping | `{schema, description, components, scenarios}` | Only this form carries the keys below. |

| Mapping key | Type | Default | Meaning |
|---|---|---|---|
| `schema` | integer | `1` | Scenario schema version, checked before validation. |
| `description` | string | none | One-line description of the whole file. |
| `components` | map of name to component | `{}` | Components that only this file's `use` steps can name. |
| `scenarios` | list | required | The scenarios of the file. |

A `components` key must be a bare name. The loader refuses a key with a `/` or a `.yaml` / `.yml` suffix, because `use` reads that as a file path. See [control flow](control-flow.md).

## Schema version gate

The current version is `1`. A file with no `schema` key is version 1.

- A version above `1` fails and names the newest version this bajutsu reads.
- A version below `1` fails with `the earliest schema is 1`.
- An integral float or a numeric string such as `"1"` counts as the integer.

## Scenario keys

A default is the value when the key is absent. "none" means the key is unset.

| Key | Default | Meaning | Page |
|---|---|---|---|
| `name` | required | The scenario name. | here |
| `description` | none | Free-text description. | here |
| `from` | none | The natural-language goal the scenario was authored from. `run` never reads it. | here |
| `tags` | `[]` | Labels that `--tag` and `--exclude` select on. | [control flow](control-flow.md) |
| `targets` | `[]` | Declared `targets.<name>` config units. An entry may be a list of 2 or more names, a device group. | [multi-target](multi-target.md) |
| `primaryTarget` | none | The target a step or `expect` entry uses when it omits `target`. It must be the first declared name. | [multi-target](multi-target.md) |
| `installs` | `[]` | Device-group members that install and launch before the first step, besides the primary. | [multi-target](multi-target.md) |
| `permissions` | `{}` | Map of permission service to `grant` or `revoke`, applied before the app starts. | [phases](phases.md) |
| `interrupts` | `[]` | Handlers for screens and OS prompts that can appear at any point. | [interrupts](interrupts.md) |
| `data` | none | Inline data rows. The scenario runs once per row. | [control flow](control-flow.md) |
| `dataFile` | none | Comma-separated file of data rows. Mutually exclusive with `data`. | [control flow](control-flow.md) |
| `preconditions` | `{}` | Per-scenario `subject` launch overrides, `device` state, and `inheritSetup` (default `true`). | [phases](phases.md) |
| `setup` | `[]` | Steps that run before `steps`. A setup step that errors aborts the scenario before `steps` starts. | [phases](phases.md) |
| `steps` | required | The step list. | step pages below |
| `expect` | `[]` | Assertions evaluated after `steps`. | [assertions](assertions.md) |
| `cleanup` | `[]` | Teardown rules keyed to the scenario outcome. | [phases](phases.md) |
| `hooks` | none | External commands that run around this scenario. | [phases](phases.md) |
| `capturePolicy` | `[]` | Rules that capture extra evidence when a trigger runs. | [evidence](evidence.md#capturepolicy) |
| `network` | none | Per-scenario network settings, namely `filter.domains`. | [network](network.md) |
| `mocks` | `[]` | Network stubs for the whole scenario. | [network](network.md) |
| `redact` | none | Adds `labels`, `headers`, and `fields` on top of the config's masking, and removes none. | [evidence](evidence.md#redact) |

Declare `patterns` and every `unmask*` release in the config under `evidence.redact`. The loader refuses both in a scenario.

## Load rules

- Unknown keys fail at every level, with a path such as `scenarios.0.steps.0.tap.bogus`.
- A step holds one action, and an assertion holds one kind. Modifiers such as `name`, `capture`, and `target` do not count as actions.
- A scenario with no `steps` and no `expect` fails to load, since it would pass without checking anything. The same holds after components expand.
- A file whose top level is neither a list nor a mapping fails to load.
- A mapping that writes the same key twice fails to load, and the error names the key and both lines. A second `expect:` block is the usual case: put every assertion under one `expect:`. A key that overrides one merged in with `<<` is not a repeat.
- A `permissions` entry with an unknown service or an action other than `grant` or `revoke` fails to load.
- A `data` and a `dataFile` in one scenario fail to load.
- A `data` list with no rows fails to load. A `dataFile` with a header row and no data rows fails when the run expands it. A `bajutsu lint` without `--config` never reads the file and reports `ok`.
- YAML anchors and aliases load. A file fails to load when following every alias adds more than 100,000 nodes. An anchor reused across scenarios stays far below that. Nesting aliases inside aliases is what reaches it.
- An alias that refers to a node containing it fails to load.

### YAML booleans and strings

`true` and `false` alone load as booleans, in lower, title, or upper case. The words `yes`, `no`, `on`, and `off` stay strings. So `on:` in a `capturePolicy` rule is a key, and `equals: on` compares the text `on`.

Text fields never accept a bare number. `equals: 5` fails with `Input should be a valid string`. Quote it as `equals: "5"`.

## Example

```yaml
schema: 1
description: Counter smoke test.
scenarios:
  - name: Counter increments
    tags: [smoke]
    steps:
      - wait: { for: { id: counter.value }, timeout: 5 }
      - tap: { id: counter.increment }
    expect:
      - value: { sel: { id: counter.value }, equals: "1" }
```

Check a file without running it with `bajutsu lint <file>`. See [the command reference](../cli.md).

## Related pages

| Page | Covers |
|---|---|
| [selectors](selectors.md) | Addressing an element and how a selector resolves. |
| [waits](waits.md) | The `wait` step forms and the capped `sleep` step. |
| [assertions](assertions.md) | Every assertion kind. |
| [input steps](steps-input.md) | Tap, type, press, pickers, and gestures. |
| [app and device steps](steps-app-device.md) | Navigation, app control, device state, and system alerts. |
| [data steps](steps-data.md) | `http`, `websocket`, `parseJson`, mocks, `totp`, `otp`, `email`, `generate`, `eval`, and `manual`. |
| [control flow](control-flow.md) | `use`, `group`, `if`, `forEach`, `while`, components, data rows, tags, and templating. |
| [phases](phases.md) | Preconditions, permissions, setup, cleanup, and `hooks`. |
| [interrupts](interrupts.md) | Screen and OS-prompt handlers. |
| [multi-target](multi-target.md) | Several targets and device groups in one scenario. |
| [network](network.md) | Network observation and mocks. |
| [evidence](evidence.md) | Capture tokens, `capturePolicy` rules, `redact`, and the files each writes. |

## References

- [`bajutsu/common/scenario/load.py`](../../../bajutsu/common/scenario/load.py)
- [`bajutsu/common/_yaml.py`](../../../bajutsu/common/_yaml.py)
- [`bajutsu/common/scenario/models/scenario/`](../../../bajutsu/common/scenario/models/scenario)
