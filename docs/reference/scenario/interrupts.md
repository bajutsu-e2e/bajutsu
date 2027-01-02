# Interrupts

The `interrupts` key declares what a run clears when something unplanned appears mid-scenario. A
list holds three forms. One is a screen in the app's tree with recovery steps. One is an
operating-system prompt the run answers by name. One is Apple's TipKit popover. A scenario's list layers over the target's
`hooks.interrupts`. Key tables are in [`../generated/scenario.md`](../generated/scenario.md).

## Forms

An entry's keys decide its form. Mixing the keys of two forms, or writing none of the three
deciding keys, fails at load ([source](../../../bajutsu/common/scenario/models/steps/interrupt.py)).

| Form | Deciding key | Other keys | Reacts to |
|---|---|---|---|
| Screen | `condition` | `steps`, `target` | An assertion that holds on a tree the run already read. |
| System alert | `systemAlert` | `choice`, `pollInterval`, `frozenScreenTimeout` | An OS prompt, answered by name. |
| TipKit | `tipKit` | none | A TipKit popover blocking the screen. |

## Screen entries

`condition` is any [assertion](assertions.md), the one an `if` step takes. `steps` clear the screen.
The entry is deterministic: it runs no model.

| Field | Meaning |
|---|---|
| `condition` | The assertion that marks the screen. |
| `steps` | Recovery steps. They share the scenario's variables. |
| `target` | The declared target the entry watches. It defaults to the primary. |

### When an entry triggers

The runner builds a guard for each step ([`_InterruptGuard`](../../../bajutsu/common/orchestrator/loop/_interrupt_guard.py)).
The guard checks every entry against a tree the run already holds.

- **During a `wait`.** Each poll tick checks the entries. A recovery that fails ends the wait at once.
- **Before an action.** An act step reads the screen first and clears matching entries. It
  re-reads and re-checks until none matches. `wait` and `sleep` steps do not do this.
- **In every phase.** `setup`, `steps`, and `cleanup` steps are all guarded.
- **Not inside a recovery.** The steps of a recovery run with no guard of their own.

An entry that triggers three times in a row within one step goes inert for that step ([limit](../../../bajutsu/common/orchestrator/loop/_interrupt_guard.py)). The step then
fails or times out on its own terms. An entry that stops matching resets its count. A failing
recovery step fails the step it interrupted. A malformed CSS selector in a condition fails the step.

```yaml
interrupts:
  - condition: { exists: { id: notice.promo.dismiss } }
    steps:
      - tap: { id: notice.promo.dismiss }
```

## System alert entries

`systemAlert` names a prompt and `choice` answers it. The same entry works under any language the
label table covers. A scenario never transcribes button text.

| Key | Values |
|---|---|
| `systemAlert` | `notifications`, `tracking`, `paste`, `savePassword`, `localNetwork` |
| `choice` | `grant`, `deny`, or `leave`. |
| `pollInterval` | Seconds between checks while a wait is pending. It must be positive. |
| `frozenScreenTimeout` | Seconds a guarded wait tolerates a frozen screen. It applies only to `savePassword`. `0` turns the stop off. It must not be negative. |

- `leave` answers nothing. A scenario writes it to turn off the target's answer for that prompt.
  An example is its own `handleSystemAlert` step doing the work.
- The run leaves alone a prompt that no entry names. It never guesses a button.
- A list takes one entry per prompt. A second entry for the same prompt fails at load ([`check_interrupt_entries`](../../../bajutsu/common/scenario/models/steps/interrupt.py)).
- A scenario entry with `choice: leave` cannot carry `frozenScreenTimeout` ([`scenario.py`](../../../bajutsu/common/scenario/models/scenario/scenario.py)).
- The labels come from the scenario's locale ([phases.md](phases.md)). A language the table does not
  cover fails the scenario before any device work.
- Which backends answer a prompt is in [`../generated/capabilities.md`](../generated/capabilities.md)
  under `handleSystemAlert` and `resolveAlerts`.

`permissions` grants or revokes a service before launch, so the prompt never appears. A `systemAlert`
entry answers a prompt after the prompt shows up. The `handleSystemAlert` step answers one at a chosen point.

## TipKit entries

`tipKit: dismiss` clears a TipKit tip that blocks a wait or an erroring step. `tipKit: leave` keeps
tips and is the default. A tip is sometimes what a scenario asserts on. It acts on an iOS
backend that declares `handleTipkitTip`. A target config with an entry on a non-iOS platform fails at
load. A list takes at most one `tipKit` entry ([`target_config.py`](../../../bajutsu/common/config/schema/target_config.py), [`interrupt.py`](../../../bajutsu/common/scenario/models/steps/interrupt.py)).

## Layers

The target's `hooks.interrupts` and the scenario's `interrupts` take the same forms. At run time they
combine form by form ([`_merge_interrupts`](../../../bajutsu/common/config/schema/_merge.py), [`pipeline.py`](../../../bajutsu/common/runner/pipeline.py)):

| Form | Rule |
|---|---|
| Screen | Concatenated, target entries first. |
| System alert | A scenario entry replaces the target's for the same prompt. A target entry for another prompt still answers. |
| TipKit | A scenario entry replaces the target's. |

- A scenario entry inherits an omitted `frozenScreenTimeout` from the target's entry for its prompt.
  The value describes the app.
- A scenario that declares system-alert entries still gets the target's answer for a prompt it omits. The run prints a notice for each such prompt. Write `choice: leave` to override it.
- `pollInterval` resolves in this order: the scenario, then `--alert-poll-interval`, then the target.
  Within one layer the smallest value wins. The default is 1 second ([`alert_guard_config.py`](../../../bajutsu/common/orchestrator/types/alert_guard_config.py), [`alert_guard.py`](../../../bajutsu/run/alert_guard.py)).
- `frozenScreenTimeout` is one value for the guard. The largest value among answering entries wins,
  and `0` wins over any value. The default is 10 seconds ([`alert_guard_config.py`](../../../bajutsu/common/orchestrator/types/alert_guard_config.py)).
- Inside the config, a layer's `interrupts` replaces the layer below it by form. An empty list clears
  the whole list ([config-hooks.md](../config-hooks.md)).

## Run flags

The flags belong to [`bajutsu run`](../generated/cli.md#bajutsu-run).

| Flag | Effect |
|---|---|
| `--system-alert-handling`, `--no-system-alert-handling` | Turn the system-alert guard on (default) or off for every scenario. |
| `--ios-tipkit-handling`, `--no-ios-tipkit-handling` | Set every scenario's `tipKit` entry, over the scenario's and the target's. |
| `--alert-poll-interval` | Seconds between checks, below the scenario's own and above the target's. |

Screen entries have no flag. The guard makes no model call.

## Multi-target scenarios

An entry watches the target named by `target`, else the primary. A step in its `steps` that omits
`target` runs on the watched target. After a `setPrimaryTarget`, an entry that omits `target` follows
the new primary ([`target_roster.py`](../../../bajutsu/common/orchestrator/loop/target_roster.py)). See [multi-target.md](multi-target.md).

## Example

```yaml
- name: overlay and prompts are cleared wherever they appear
  interrupts:
    - condition: { exists: { id: notice.promo.dismiss } }
      steps:
        - tap: { id: notice.promo.dismiss }
    - { systemAlert: notifications, choice: deny, pollInterval: 5 }
    - { systemAlert: savePassword, choice: deny }
    - { tipKit: dismiss }
  steps:
    - tap: { id: stable.row.1 }
```

## References

- [`bajutsu/common/scenario/models/steps/interrupt.py`](../../../bajutsu/common/scenario/models/steps/interrupt.py)
- [`bajutsu/common/orchestrator/loop/_interrupt_guard.py`](../../../bajutsu/common/orchestrator/loop/_interrupt_guard.py)
- [`bajutsu/common/config/schema/_merge.py`](../../../bajutsu/common/config/schema/_merge.py)
- [`bajutsu/common/orchestrator/types/alert_guard_config.py`](../../../bajutsu/common/orchestrator/types/alert_guard_config.py)
- [`bajutsu/run/cli.py`](../../../bajutsu/run/cli.py)
- [`bajutsu/run/alert_guard.py`](../../../bajutsu/run/alert_guard.py)
