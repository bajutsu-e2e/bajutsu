**English** · [日本語](BE-0562-cycle-aware-settle-ja.md)

# BE-0562 — Treat a repeating screen as settled

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0562](BE-0562-cycle-aware-settle.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0562") |
| Implementing PR | [#2838](https://github.com/bajutsu-e2e/bajutsu/pull/2838) |
| Topic | Driver & backend architecture |
| Related | [BE-0547](../BE-0547-rendered-screen-settle-signal/BE-0547-rendered-screen-settle-signal.md), [BE-0550](../BE-0550-adb-target-scoped-settle/BE-0550-adb-target-scoped-settle.md) |
<!-- /BE-METADATA -->

## Introduction

Bajutsu decides that a screen has settled by waiting for the screen to stop changing. A screen that
repeats the same states forever never stops changing. A blinking banner, a pulsing button, and a
flashing indicator fit that description. A person would still call each of those screens at rest.

This item adds a second way to settle. The screen has settled once it has visited a small set of
states. The screen must also produce no new state for a bounded window. The test does not estimate a cycle
length. It asks whether the set of states has closed.

A transition or a progress bar keeps producing new states, so neither passes. A blink returns to
states it already showed, so it passes. The test is a pure function over observed states. The strict
`until: renderSettled` wait and the best-effort `until: settled` wait share one tracker. A blinking
screen thus cannot settle under one wait and stall under the other.

## Motivation

Both waits compare each observation with the first observation of the current window. A difference
above a threshold restarts the window. A blinking screen leaves its first state on every cycle.
The window restarts on every cycle, even for a regular blink.

| Wait | What decides "no change" today | What a blinking element does |
|---|---|---|
| `until: renderSettled` | The changed area against the window's first grid stays below `quietArea` | A blink above `quietArea` restarts the window, and the step times out |
| `until: settled` | Three consecutive element trees are equal (two unchanged polls) | An alternating label, value, or frame keeps the trees unequal |

For `renderSettled`, `quietArea` is 1 percent of the screen. For `settled`, the comparison lives in
[`_wait_settled`](../../bajutsu/common/orchestrator/waits/_functions.py). That wait never fails
the step. It spends its whole timeout on a blinking screen and then proceeds.

A small blink already passes `renderSettled`. A caret changes 0.05 percent of the screen. A spinner
changes 0.11 percent. [BE-0547](../BE-0547-rendered-screen-settle-signal/BE-0547-rendered-screen-settle-signal.md)
measured both.

Raising `quietArea` until a large blink passes would also pass a real transition. The smallest screen transition in the
same measurements changed 4.5 percent of the screen. The area alone cannot separate a repeating
change from a progressing one.

A repetition can. A blink shows state A, then state B, then state A again. A transition shows A,
then B, then C, and never returns. The difference is whether new states keep arriving. The size of
each change does not decide it.

Once this item ships, a reader can check four outcomes on showcase screens. One screen carries a
banner that blinks once a second over about a tenth of the screen. A second carries a button that
covers more than `quietArea`. It pulses through four fixed opacity levels. A third carries a progress bar.

- `until: renderSettled` passes after the blink has repeated. Today the same wait times out with a
  message that names the changed area.
- `until: settled` returns about `window` after the second state of the blink first appears. Today it
  spends the whole step timeout.
- `until: renderSettled` passes on the pulse once its set of states closes, with no overflow.
- A progress bar fills for longer than `window`. Neither wait returns before the bar stops filling.

## Detailed design

### Scope

The item adds six pieces:

- the recurrence tracker, a pure function over observed states
- the `cycleSettle` target configuration
- the tracker inside `until: renderSettled`
- the tracker inside `until: settled`
- the audit finding
- iOS and Android screens: a blink, a stepped pulse, a fade, and a progress bar

The item leaves five areas alone.

- The Android Debug Bridge (adb) driver's `_settle` poll stays unchanged. [BE-0550](../BE-0550-adb-target-scoped-settle/BE-0550-adb-target-scoped-settle.md)
  is changing that poll now. A later item can give the poll the tracker.
- The settle that follows a screen-transition report stays unchanged. That path, named
  `_wait_settled_by_signal`, decides from a positive signal and not from repeated comparisons.
- The rendered-screen settle of the `scroll` handler stays unchanged.
- The settle that follows a system alert's dismissal keeps the tree rule alone. Its budget is one second,
  which is shorter than `window`, and it reads no target configuration.
- Steps cannot override the configuration, and the tracker never estimates a cycle length. The
  *Alternatives considered* section gives the reason for each.

### The recurrence tracker

The tracker lives in a new module, `bajutsu/common/orchestrator/waits/recurrence.py`. The module
knows nothing about grids or elements. The caller supplies a state and a matching rule.

```python
class RecurrenceTracker(Generic[S]):
    def __init__(self, params: CycleSettle, match: Callable[[S, S], bool]) -> None: ...
    def observe(self, state: S, at_ms: int) -> None: ...
    def holds(self, at_ms: int) -> bool: ...
    def summary(self) -> CycleSummary: ...
```

The tracker keeps a list of representative states. For each observation, it looks for a stored
representative that matches. Without a match, the observation is a new state. The tracker stores
the state and records the time.

With a match, the observation is a revisit. A revisit is a recurrence when its representative differs from the previous observation's.

The method `holds` returns true when all three conditions hold.

| Condition | Rule |
|---|---|
| A real cycle | The tracker holds at least two representatives |
| No new state | `window` has elapsed since the last new state |
| Recurrence seen | At least `minRecurrences` recurrences followed the last new state |

A screen with one state needs no tracker. The existing quiet window already passes that screen. The tracker adds a pass for the repeating case and removes no pass.

When the set outgrows `maxStates`, the tracker keeps the latest representative. It also resets the
recurrence count and the time of the last new state. The tracker then cannot hold until the set
closes again. A pulse that fades through intermediate states can overflow that way. The quiet window
still decides as it does today, and the trace records the overflow count.

The tracker takes its time from the caller. `renderSettled` passes the device's capture time
(`RenderGrid.captured_at`), as its quiet phase does. `settled` passes the runner's clock.

### What counts as a match

| Wait | State | Two states match when |
|---|---|---|
| `renderSettled` | One luminance grid | `changed_area` between them stays below `onsetArea` |
| `settled` | The element list as read | The lists are equal, as `_wait_settled` compares them today |

The grid rule reuses `renderSettle.onsetArea`, which is 0.25 percent of the screen. [BE-0547](../BE-0547-rendered-screen-settle-signal/BE-0547-rendered-screen-settle-signal.md) set it
above the largest motion that an idle screen showed, 0.20 percent. Two frames that differ by
less are the same state.

The tree rule keeps the equality that `_wait_settled` applies today. That equality is
order-sensitive and reads every element field. A tree that was stable before stays stable.

### Where the tracker joins each wait

**`renderSettled`.** Phase 1, the onset phase, stays unchanged. In phase 2, the wait feeds every
grid to the tracker and to the quiet window. Phase 2 passes when the quiet window holds or
the tracker holds. The tracker's pass takes two floors from `renderSettle`. Its window is the longer
of `window` and `quietWindow`. It also needs `minSamples` observations since the last new state.
When neither holds at the timeout, the reason gains the tracker's summary:

```text
wait timeout: renderSettled (5s): 41% of the screen still changing in (0,88)–(402,760); 9 states seen, last new state 0.8s ago, 1 of 2 recurrences
```

**`settled`.** The tree loop feeds each tree with an identified element to the tracker. The loop
returns as soon as the tracker holds. The existing rules stay. A screen without an identified
element never counts. A timeout still proceeds with the current screen.

### Target configuration

`targets.<name>.cycleSettle` holds the parameters.

| Key | Default | Meaning |
|---|---|---|
| `enabled` | `true` | Whether the tracker takes part in `renderSettled` and `settled` |
| `window` | 2.0 | Seconds without a new state that close the set |
| `minRecurrences` | 2 | Recurrences needed after the last new state |
| `maxStates` | 16 | The largest set of representatives that the tracker keeps |

The defaults are estimates. A caret blinks about once a second, and the default window spans two
cycles of that blink. Unit 2 measures the showcase screens and sets the final values, as [BE-0547](../BE-0547-rendered-screen-settle-signal/BE-0547-rendered-screen-settle-signal.md)
did for its thresholds.

The schema caps `window` at 10 seconds, as it caps `onsetTimeout`. A longer window lets a slow
screen look closed. Per-app differences stay in target configuration. The tool, the drivers, and the runner
stay the same across targets.

The change applies by default. No `renderSettled` wait that passes today fails after it. A `settled`
wait can return earlier than a following step expects. For `renderSettled`, the two floors keep one
more promise. While every change stays below `quietArea`, the tracker never returns before
the quiet window does. A target with a long `quietWindow` keeps it. Every existing configuration
still loads. A larger change back to a seen state restarts the quiet window but not the tracker.
The tracker can return first there, which is the purpose of this item.

For `settled`, the wait returns after about `window` on a repeating screen, not after the whole
timeout. A step that relied on that long wait must wait for a selector. A target whose authors want a
blink to count as unsettled sets `enabled: false`.

### Determinism

The verdict is arithmetic over captured bytes or element tuples, configured numbers, and a clock.
No model takes part. Each wait stays a condition wait. It returns when its condition holds, and it
times out as before. The tracker adds no fixed pause, since it shortens the wait that it joins.

The same observations always give the same verdict. The capture speed of the machine still decides
which states a wait observes. The quiet window depends on that speed too. A fast machine sees more
phases of a fade. A `maxStates` that fits a slow machine can then overflow on a fast one. Unit 2 thus
counts states at more than one capture rate, each over a full step timeout. It sets `maxStates` above
the largest count of the blink and pulse screens.

The determinism audit in [`analysis/audit/_functions.py`](../../bajutsu/analysis/audit/_functions.py)
gains a `cycle-settle` finding. The finding names each `settled` and `renderSettled` wait with the
effective `cycleSettle` values. A reviewer then sees which waits accept a repeating screen.

The wait trace records the states seen, the recurrences, and the overflow count. It also records
which condition closed the wait.

### What settled does not mean

A repeating screen is at rest, not loaded. A spinner is a repeating state. Both waits report a
spinning screen as settled, as `renderSettled` already does for a small spinner. A scenario that
needs the content behind a spinner waits for that content with a selector.

### A continuous fade may not close

A stepped blink or pulse has a fixed set of states. A continuous fade does not. A capture in a later
cycle lands on a new phase, and each new state restarts the window. The set can take a long run of cycles to close,
or it can overflow. The quiet window then decides as it does today. Unit 2 measures one continuous
fade and records whether its set closes.

### A screen that already blinks before the action

Phase 1 ends when a grid differs from the first grid by `onsetArea`. A banner that already blinks
ends phase 1 at once. The action's effect has not started by then. Phase 2 then sees
the recurrences, and the tracker can hold about `window` later. An effect that lands after that
moment passes where today the wait times out.

This item accepts that limit. [BE-0547](../BE-0547-rendered-screen-settle-signal/BE-0547-rendered-screen-settle-signal.md) measured onset latency up to 1.71 seconds on a normal
machine, so the exposure exists. Unit 2 measures it on the blink screens. A later item can feed
phase 1 to the tracker. A change to an already seen state would then not end onset.

### Work breakdown

1. **Showcase blink screens.** Add four screens to the iOS and Android showcase apps, one region each. One screen holds a banner that switches on and off once a second without a fade. A second
   holds a button that pulses through four fixed opacity levels. A third holds a progress bar that fills for longer
   than `window`. A fourth holds a button that fades without steps, for measurement alone. The web showcase gets no screen. The web backend has no
   `renderSettled`, and the `settled` path is the same on every backend.
2. **Measure and set defaults.** Run the screens on both backends. Use the fastest capture rate and
   also a slowed one, each for a full step timeout. Include the continuous fade screen. Record the states
   that each region produces and the length of each cycle. Derive `window` and `minRecurrences` from
   the data. Set `maxStates` above the largest count of the blink and pulse screens. Store the report under this item's `misc/cycle-settle/`.
3. **The tracker.** Add `recurrence.py`. Test it over synthetic sequences. Cover a two-state blink and a
   three-state cycle. Cover a progression with no return. Cover an overflow and a late new state.
4. **Configuration.** Add the `cycleSettle` schema and its bounds to the target configuration.
5. **`renderSettled`.** Feed the tracker from phase 2. Extend the timeout reason and the wait
   trace. Test over a fake driver that replays grids.
6. **`settled`.** Feed the tracker from the tree loop. Extend the trace. Test over a fake driver
   that replays trees.
7. **Audit.** Add the `cycle-settle` finding and test it.
8. **On-device check.** Add tests of the four outcomes in *Motivation* on both backends.
9. **Documentation.** Update the scenario reference and the scenario grammar.
   Update the architecture page and the configuration reference. Keep each `docs/ja/` mirror in
   step. State on each page that settled does not mean loaded.

## Alternatives considered

| Option | Why not |
|---|---|
| Raise `quietArea`, or exclude a region | A larger area also admits a real transition. A region exclusion moves the blink's position into every scenario |
| Estimate the cycle length by autocorrelation | Few samples give an unstable estimate. An irregular blink has no cycle length. Closure of the set needs none |
| Mask the cells that changed twice, then wait for quiet | A real change under a blinking region stays masked. The tracker compares whole states and still sees a new one |
| A new wait condition such as `until: steady` | Each author must notice a blink and choose the new condition. Waits that stall today keep stalling for authors who do not |
| Let a step override `cycleSettle` | Thresholds spread across steps escape the target's single place of record |
| Apply the tracker to `renderSettled` alone | A blinking label still makes `settled` spend its whole timeout. The same screen settles under one wait and not the other |
| Leave the tracker off by default | No existing result changes, but authors who hit a blink get no gain until they find the setting |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — showcase blink screens
- [x] Unit 2 — measure and set the defaults
- [x] Unit 3 — the recurrence tracker
- [x] Unit 4 — `cycleSettle` target configuration
- [x] Unit 5 — the tracker in `until: renderSettled`
- [x] Unit 6 — the tracker in `until: settled`
- [x] Unit 7 — `cycle-settle` audit finding
- [x] Unit 8 — on-device check
- [x] Unit 9 — documentation, both languages

Log:

- 2026-12-08 — [#2838](https://github.com/bajutsu-e2e/bajutsu/pull/2838): all nine units shipped in one change. Unit 2 kept the proposed defaults
  ([report](misc/cycle-settle/README.md)). One expectation in *Motivation* did not hold on a device.
  An element tree read takes about 0.01 seconds on both showcase backends, so `until: settled` already
  returns on a one-second blink by its two-unchanged-polls rule. The on-device check of that outcome
  therefore spaces the reads 0.6 seconds apart, where the old rule does spend the whole timeout.

## References

- [`bajutsu/common/orchestrator/waits/render_settle.py`](../../bajutsu/common/orchestrator/waits/render_settle.py):
  `_QuietWindow`, the window anchored at the first grid, which this item extends
- [`bajutsu/common/orchestrator/waits/_functions.py`](../../bajutsu/common/orchestrator/waits/_functions.py):
  `_wait_settled`, the tree-comparison loop
- [BE-0547](../BE-0547-rendered-screen-settle-signal/BE-0547-rendered-screen-settle-signal.md): the
  rendered-screen settle signal and its measured thresholds
- [BE-0550](../BE-0550-adb-target-scoped-settle/BE-0550-adb-target-scoped-settle.md): the adb settle
  that this item leaves for a later change
