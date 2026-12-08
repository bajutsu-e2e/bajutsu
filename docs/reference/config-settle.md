# Settle config

The target keys `renderSettle` and `cycleSettle` decide when the screen counts as settled. They apply to `until: renderSettled` and `until: settled`. A step cannot override either key. The waits are in [waits](scenario/waits.md).

Source: [`bajutsu/common/scenario/models/cycle_settle.py`](../../bajutsu/common/scenario/models/cycle_settle.py).
Also [`bajutsu/common/scenario/models/render_settle.py`](../../bajutsu/common/scenario/models/render_settle.py).
Also [`bajutsu/common/orchestrator/waits/recurrence.py`](../../bajutsu/common/orchestrator/waits/recurrence.py).
Also [`bajutsu/common/orchestrator/waits/render_settle.py`](../../bajutsu/common/orchestrator/waits/render_settle.py).
Also [`bajutsu/common/config/schema/target_config.py`](../../bajutsu/common/config/schema/target_config.py).
Also [`bajutsu/analysis/audit/`](../../bajutsu/analysis/audit/).

## `renderSettle`

Thresholds for judging that the rendered screen stopped changing. It needs an iOS or Android target. On other platforms, a config interrupt that waits on it fails the load ([`target_config.py`](../../bajutsu/common/config/schema/target_config.py)). Keys and defaults are in [RenderSettle](generated/config.md#rendersettle).

## `cycleSettle`

`targets.<name>.cycleSettle` decides when a screen that repeats the same states counts as settled. It applies to `settled` and `renderSettled` ([waits](scenario/waits.md#a-repeating-screen)). Every key is optional.

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `true` | Whether a repeating screen can settle `settled` and `renderSettled`. |
| `window` | `2` | Seconds without a new state. Greater than 0, at most `10` ([`cycle_settle.py`](../../bajutsu/common/scenario/models/cycle_settle.py)). |
| `minRecurrences` | `2` | Returns to another seen state needed after the last new one. |
| `maxStates` | `16` | The largest set of states kept, at least 2. Outgrowing it restarts the count ([`recurrence.py`](../../bajutsu/common/orchestrator/waits/recurrence.py)). |

Under `renderSettled`, the window ([`render_settle.py`](../../bajutsu/common/orchestrator/waits/render_settle.py)) is never shorter than `renderSettle.quietWindow`. The wait also needs `renderSettle.minSamples` observations after the last new state. Two grids are one state when they differ by less than `renderSettle.onsetArea`.

A `settled` wait on a repeating screen returns after about `window`, not after its whole timeout. A step that relied on the long wait must wait for an element instead. The determinism audit lists each such wait as a `cycle-settle` finding ([`audit`](../../bajutsu/analysis/audit/_functions.py)).

```yaml
targets:
  showcase-swiftui:
    cycleSettle:
      enabled: false         # a blink counts as unsettled for this app
```
