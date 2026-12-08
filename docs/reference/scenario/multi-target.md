# Multi-target scenarios

A scenario can drive more than one app in one run. For example, an iOS app beside a web page, or two
builds of one app on one device. This page covers the keys `targets`, `primaryTarget`, and `installs`.
It also covers `target` per step, `setPrimaryTarget`, `installApp`, and device groups.
Last, it covers what the targets share. Key tables are in [`../generated/scenario.md`](../generated/scenario.md).

Source: [`bajutsu/common/scenario/models/scenario/scenario.py`](../../../bajutsu/common/scenario/models/scenario/scenario.py).
Also [`bajutsu/common/scenario/models/scenario/_targets.py`](../../../bajutsu/common/scenario/models/scenario/_targets.py).
Also [`bajutsu/common/orchestrator/loop/target_roster.py`](../../../bajutsu/common/orchestrator/loop/target_roster.py). Also [`bajutsu/common/runner/pipeline.py`](../../../bajutsu/common/runner/pipeline.py).
Also [`bajutsu/common/scenario/expand.py`](../../../bajutsu/common/scenario/expand.py). Also [`bajutsu/common/scenario/models/steps/step.py`](../../../bajutsu/common/scenario/models/steps/step.py). Also [`bajutsu/common/scenario/models/actions/install_app.py`](../../../bajutsu/common/scenario/models/actions/install_app.py). Also [`bajutsu/common/orchestrator/loop/_step_runner.py`](../../../bajutsu/common/orchestrator/loop/_step_runner.py). Also [`bajutsu/common/runner/pool.py`](../../../bajutsu/common/runner/pool.py). Also [`bajutsu/common/runner/hook_commands.py`](../../../bajutsu/common/runner/hook_commands.py)

## Keys

| Key | Form | Meaning |
|---|---|---|
| `targets` | List of target names, or of arrays of names. | Each name is a `targets.<name>` unit of the config. An array is a device group. |
| `primaryTarget` | A target name. | The target a step or `expect` entry runs on when it omits `target`. It must be the first name in `targets` ([`_check_primary_target`](../../../bajutsu/common/scenario/models/scenario/_targets.py)). |
| `installs` | List of target names. | Group members besides the primary that install and launch before the first step. |
| `target` (on a step) | A target name. | The target the step runs against. |
| `setPrimaryTarget` | `{ target }` | A step that moves the primary. |
| `installApp` | `{ from, keepData }` | A step that installs a later group member's build. |

A name appears once in `targets`. A group holds at least two names, so one target is a bare name ([`_check_device_groups`](../../../bajutsu/common/scenario/models/scenario/_targets.py)).

## When `target` is required

The rule is [`_check_target`](../../../bajutsu/common/scenario/models/scenario/_targets.py).

| `targets` holds | A step's `target` |
|---|---|
| No names | Not allowed. The run uses `--target` from the command line. |
| One name | Optional. If set, it must be that name. |
| Two or more | Required, unless `primaryTarget` is set. A named target must be declared. |

The same rule covers a top-level `expect` entry. No other assertion takes `target`. An
`interrupts` entry may always omit it and then watches the primary. A step inside a `web:` or `app:`
block must omit `target`, since the block's device runs it ([source](../../../bajutsu/common/scenario/models/scenario/_targets.py)).

## Setting a target for many steps

- **Per step.** `target: web` beside the action.
- **Target group.** A step with `target` and `steps` but no action names the target once.
  The name covers its run of steps. The nested steps must omit `target`. It cannot nest directly in another target group ([`step.py`](../../../bajutsu/common/scenario/models/steps/step.py)).
  It cannot sit in a `web:` or `app:` block or hold `setPrimaryTarget` ([`_expand_steps`](../../../bajutsu/common/scenario/models/scenario/_targets.py)).
- **`use` and `group`.** A `target` on either stamps every step they yield that omits its own.
  A step that names a different target fails at load ([`expand.py`](../../../bajutsu/common/scenario/expand.py)).

## Launch and teardown

Every bare-name target leases a device and launches before the first step ([`pipeline.py`](../../../bajutsu/common/runner/pipeline.py)). A device group's primary,
and its `installs` members, launch before the first step. All targets tear down together after the
last phase. A scenario with no `targets` uses the one target that the CLI names.

## `setPrimaryTarget`

`setPrimaryTarget: { target }` changes the default for later steps. Afterward, any step, `expect` entry, or `interrupts` entry
that omits `target` runs on the new one.

- A scenario's top-level `steps` may hold it ([`check_set_primary_target`](../../../bajutsu/common/scenario/models/scenario/_targets.py)). These places may not hold it:
  - `if`, `forEach` and `while`.
  - A target group, `web:` and `app:`.
  - `setup`, `cleanup` and `interrupts`.
- It takes its target as the argument, never as a `target` modifier.
- It changes routing alone. Leasing, evidence, and recovery from an abnormal exit stay with the declared primary.
- A retired member cannot become the primary ([`TargetRoster`](../../../bajutsu/common/orchestrator/loop/target_roster.py)).

## Device groups

`targets: [[a, b]]` declares two or more targets that share one device, such as two builds of one app.
The backend must declare `deviceGroup` ([`../generated/capabilities.md`](../generated/capabilities.md), [`pipeline.py`](../../../bajutsu/common/runner/pipeline.py)).

- The first name in `targets` is the primary. It always installs and launches.
- A group after the first must list at least one member in `installs`. `installs` names declared
  targets alone, with no repeats.
- A member that is neither the primary nor in `installs` is a later member. It starts with nothing
  installed.
- `installApp: { from: <member>, keepData: true }` installs a later member's build.
  It installs on the step's device ([`install_member`](../../../bajutsu/common/platform_lifecycle/protocols/run_environment.py)). The build path stays in that target's config. `keepData: false` uninstalls the
  same identifier first. The step launches nothing.
- A `foreground` step addressed to the member launches it.
- A later member installs once per scenario ([`install_member`](../../../bajutsu/common/orchestrator/loop/target_roster.py)). `installApp` is not allowed in a `web:` or `app:` block.
- A member's status ([`MemberStatus`](../../../bajutsu/common/orchestrator/loop/target_roster.py)) moves from not installed, to installed, to running. It becomes retired when another
  member's build with the same identifier replaces its app.

A step that names a member out of order fails with the cause, for example:

```text
target 'x' is not installed yet: an installApp step must install it before any other step addresses it
```

A retired target and a target that has not launched fail the same way.

## State across targets

| Shared | Detail |
|---|---|
| Step numbering | One counter per phase across every target ([`_StepCounter`](../../../bajutsu/common/orchestrator/loop/_step_counter.py)). |
| Variables | One `vars` map, so a value one target's `extract` stored reaches an assertion on another ([`_step_runner.py`](../../../bajutsu/common/orchestrator/loop/_step_runner.py)). |
| Verdict | One verdict per scenario. The first failing step ends its phase, whatever its target. |
| Config `hooks` | Each declared target's `hooks.setup` folds in declared order. Its `hooks.cleanup` folds in reverse ([`pipeline.py`](../../../bajutsu/common/runner/pipeline.py)). Each `hooks` step carries its own target. |
| Network capture | A group's members share one collector, so its traffic is written once ([`pool.py`](../../../bajutsu/common/runner/pool.py)). See [network.md](network.md). |

Each target keeps its own driver, evidence sink, alert guard and collector, plus its config. A scenario-wide
recording, such as video, starts for every declared target. Masking uses the union of every
target's `redact` ([`union_redact_patterns`](../../../bajutsu/common/runner/pipeline.py)).

## Evidence layout

With two or more targets, every target's evidence nests in a subdirectory named for the target.
The subdirectory sits in the scenario's directory, and the primary gets one too. A scenario with one target keeps its files directly
in the scenario's directory ([`pipeline.py`](../../../bajutsu/common/runner/pipeline.py)). [outputs.md](../outputs.md) lists the files.

## Example

```yaml
- name: search narrows iOS while the web counter increments
  targets: [showcase-swiftui, web]
  primaryTarget: showcase-swiftui
  steps:
    - type: { text: "Horse 3", into: { id: search.field } }
    - target: web
      tap: { id: counter.increment }
    - setPrimaryTarget: { target: web }
    - tap: { id: counter.increment }
  expect:
    - count: { sel: { idMatches: "search.row.*" }, equals: 1 }
      target: showcase-swiftui
    - value: { sel: { id: counter.value }, equals: "2" }

- name: a saved note survives the update
  targets: [[prev, current]]
  primaryTarget: prev
  steps:
    - tap: { id: saved.save }
    - installApp: { from: current }
    - setPrimaryTarget: { target: current }
    - foreground: {}
```
