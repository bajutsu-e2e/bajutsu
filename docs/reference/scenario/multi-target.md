# Multi-target scenarios

A scenario can drive more than one app in one run, such as an iOS app beside a web page, or two
builds of one app on one device. This page covers `targets`, `primaryTarget`, `installs`, the
per-step `target`, `setPrimaryTarget`, `installApp`, and device groups. It also covers what the
targets share. Key tables are in [`../generated/scenario.md`](../generated/scenario.md).

Source: `bajutsu/common/scenario/models/scenario/scenario.py`,
`bajutsu/common/scenario/models/scenario/_targets.py`,
`bajutsu/common/orchestrator/loop/target_roster.py`, `bajutsu/common/runner/pipeline.py`,
`bajutsu/common/scenario/expand.py`

## Keys

| Key | Form | Meaning |
|---|---|---|
| `targets` | List of target names, or of arrays of names. | Each name is a `targets.<name>` unit of the config. An array is a device group. |
| `primaryTarget` | A target name. | The target a step or `expect` entry runs on when it omits `target`. It must be the first name in `targets`. |
| `installs` | List of target names. | Group members besides the primary that install and launch before the first step. |
| `target` (on a step) | A target name. | The target the step runs against. |
| `setPrimaryTarget` | `{ target }` | A step that moves the primary. |
| `installApp` | `{ from, keepData }` | A step that installs a later group member's build. |

A name appears once in `targets`. A group holds at least two names, so one target is a bare name.

## When `target` is required

| `targets` holds | A step's `target` |
|---|---|
| No names | Not allowed. The run uses the CLI's `--target`. |
| One name | Optional. If set, it must be that name. |
| Two or more | Required, unless `primaryTarget` is set. A named target must be declared. |

The same rule covers a top-level `expect` entry, and `target` is allowed on no other assertion. An
`interrupts` entry may always omit it and then watches the primary. A step inside a `web:` or `app:`
block must omit `target`, since the block's own device runs it.

## Setting a target for many steps

- **Per step.** `target: web` beside the action.
- **Target group.** A step holding `target` and `steps`, with no action, names the target once for
  its run of steps. The nested steps must omit `target`. It cannot nest directly in another target group, sit in a `web:` or
  `app:` block, or hold `setPrimaryTarget`.
- **`use` and `group`.** A `target` on either is stamped on every step they yield that omits its own.
  A step that names a different target fails at load.

## Launch and teardown

Every bare-name target leases a device and launches before the first step. A device group's primary,
and its `installs` members, launch before the first step. All targets tear down together after the
last phase. A scenario with no `targets` uses the one target the CLI names.

## `setPrimaryTarget`

`setPrimaryTarget: { target }` changes the default for later steps. From that step on, a step, an
`expect` entry, or an `interrupts` entry that omits `target` runs on the new target.

- It is allowed among a scenario's top-level `steps` only: not in `if`, `forEach`, `while`, a target
  group, `web:`, `app:`, `setup`, `cleanup`, or `interrupts`.
- It takes its target as the argument, never as a `target` modifier.
- It changes routing only. Leasing, evidence, and crash recovery stay with the declared primary.
- A retired member cannot become the primary.

## Device groups

`targets: [[a, b]]` declares two or more targets that share one device, such as two builds of one app.
The backend must declare `deviceGroup` ([`../generated/capabilities.md`](../generated/capabilities.md)).

- The first name in `targets` is the primary. It always installs and launches.
- A group after the first must list at least one member in `installs`. `installs` names only declared
  targets, with no repeats.
- A member that is neither the primary nor in `installs` is a later member. It starts with nothing
  installed.
- `installApp: { from: <member>, keepData: true }` installs a later member's build on the device the
  step runs against. The build path stays in that target's config. `keepData: false` uninstalls the
  same identifier first. The step launches nothing.
- A `foreground` step addressed to the member launches it.
- A later member installs once per scenario. `installApp` is not allowed in a `web:` or `app:` block.
- A member's status moves from not installed, to installed, to running. It becomes retired when another
  member's build with the same identifier replaces its app.

A step that names a member out of order fails with the cause, for example `target 'x' is not installed
yet: an installApp step must install it before any other step addresses it`. A retired target and a
target that has not launched fail the same way.

## State across targets

| Shared | Detail |
|---|---|
| Step numbering | One counter per phase across every target. |
| Variables | One `vars` map, so a value one target's `extract` stored reaches an assertion on another. |
| Verdict | One verdict per scenario. The first failing step ends its phase, whatever its target. |
| Config hooks | Each declared target's `hooks.setup` folds in declared order. Its `hooks.cleanup` folds in reverse. Each hook step is stamped with its own target. |
| Network capture | A group's members share one collector, so its traffic is written once. See [network.md](network.md). |

Each target keeps its own driver, evidence sink, alert guard, collector, and config. A scenario-wide
recording, such as video, starts for every declared target. Redaction uses the union of every
target's `redact`.

## Evidence layout

With two or more targets, every target's evidence nests in a subdirectory named for the target inside
the scenario's directory, the primary included. A scenario with one target keeps its files directly
in the scenario's directory. The files are listed
in [outputs.md](../outputs.md).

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
