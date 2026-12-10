**English** · [日本語](BE-0547-rendered-screen-settle-signal-ja.md)

# BE-0547 — Rendered-screen change as a settle signal

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0547](BE-0547-rendered-screen-settle-signal.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0547") |
| Implementing PR | [#2691](https://github.com/bajutsu-e2e/bajutsu/pull/2691) (unit 2), [#2704](https://github.com/bajutsu-e2e/bajutsu/pull/2704) (unit 1), [#2705](https://github.com/bajutsu-e2e/bajutsu/pull/2705) (units 3–10) |
| Topic | Driver & backend architecture |
| Related | [BE-0029](../BE-0029-visual-regression-assertions/BE-0029-visual-regression-assertions.md), [BE-0310](../BE-0310-ios-accessibility-screen-change-readiness/BE-0310-ios-accessibility-screen-change-readiness.md), [BE-0329](../BE-0329-scroll-observed-motion-decisions/BE-0329-scroll-observed-motion-decisions.md), [BE-0332](../BE-0332-read-lag-barrier/BE-0332-read-lag-barrier.md), [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md), [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md), [BE-0505](../BE-0505-adb-read-lag-attempt-bound/BE-0505-adb-read-lag-attempt-bound.md) |
<!-- /BE-METADATA -->

## Introduction

Bajutsu decides that a screen has come to rest from the accessibility tree alone. The tree misses
some motion that a user sees. It also reports some change that a user never sees. This item adds a
second signal: how much of the rendered screen changed between two captures.

The backend returns a small luminance grid in place of a full screenshot. Each byte of the grid
holds the mean brightness of one cell. A cell measures four by four points by default. Bajutsu
compares two grids and measures the changed area as a fraction of the screen. A new strict
condition wait, `until: renderSettled`, runs in two phases:

1. **Onset.** Wait, within a short cap, for a first change above a small area. A screen-transition
   event ends this phase too.
2. **Quiet.** Wait until no change above a second, larger area has occurred for a quiet window.

The thresholds come from Bajutsu's own measurements on the showcase app. They live in target
configuration, and the determinism audit lists every wait that uses them. A wait that never reaches
quiet fails the step. A screen that keeps changing a large area thus never passes as settled.

The same grid replaces the exact screenshot checksum in the `scroll` action. With the grid, the
`scroll` action can judge a screen that carries a blinking caret or a spinner.

## Motivation

Two signals decide that the screen has settled today. Both observe the accessibility tree.

- **Tree comparison.** `_wait_settled` in
  [`waits/_functions.py`](../../bajutsu/common/orchestrator/waits/_functions.py) compares
  consecutive reads. So does the adb driver's `_settle` before an actuation. That poll compares
  each element's identifier and frame, and nothing else.
- **Transition events.** On iOS,
  [BE-0310](../BE-0310-ios-accessibility-screen-change-readiness/BE-0310-ios-accessibility-screen-change-readiness.md)
  reports each completed view-controller appearance. On Android,
  [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md)
  proposes to decide `settled` from the accessibility events of the resident server.

Each signal has a gap that the rendered screen does not share.

| Case | What the tree signal does | What the rendered screen shows |
|---|---|---|
| A label that ticks, such as a clock, a counter, or a ticker | An event stream sees an update on every tick, so a quiet window never arrives | A handful of cells change, far below any screen-level area |
| A scroll inside one screen | No view controller appears and no window changes state, so no transition event arrives | Most of the screen changes, then stops |
| Content drawn without accessibility nodes, such as a chart, a map, a video, or a canvas | Nothing changes in the tree | The drawn region changes |
| A fade or a tint change on a static layout | Frames and identifiers stay the same | The faded region changes in brightness |

The first two rows are not hypothetical for Bajutsu. The adb driver's `_settle` ignores each
element's value on purpose. Data changes on a static screen then do not hold the poll up. An
event-driven settle loses that filter. An accessibility event does not say whether anything visible
moved. On iOS, the [BE-0310](../BE-0310-ios-accessibility-screen-change-readiness/BE-0310-ios-accessibility-screen-change-readiness.md) signal arrives once per container transition. For every change inside a
screen, `_wait_settled` falls back to tree comparison.

The `scroll` action already reached for the rendered screen once.
[BE-0329](../BE-0329-scroll-observed-motion-decisions/BE-0329-scroll-observed-motion-decisions.md)
added `_settled_render` to
[`scroll.py`](../../bajutsu/common/orchestrator/actions/handlers/scroll.py). The helper hashes the
full screenshot and waits for two captures to agree. An exact hash cannot tell a scroll from a
caret. On a screen with any motion of its own, the helper gives up once `_RENDER_SETTLE_S` runs
out. The handler then declines to judge the step.

Each of those captures also costs a whole screenshot. [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) measured one screenshot at 90 ms on
the iOS Simulator and at 103 ms on the Android emulator. Its
[`misc/step-performance/`](../BE-0407-step-latency-driver-internal-tuning/misc/step-performance/README.md)
reports hold the record.

A measured area threshold answers both points. A caret, a spinner, and a status-bar clock each
change a small, bounded number of cells. A screen transition or a scroll changes most of the screen.
A grid that the device computes is also far smaller than a full image. The cost of a grid capture
stays an estimate until the step-latency benchmark measures it.

Once this item ships, a reader can check three outcomes on the showcase app:

- Take a `scroll` step that the tree cannot judge, on a screen with a focused text field. The step
  ends its region from the rendered screen. Today the same step spends `maxScrolls` first.
- A `renderSettled` wait after a screen transition returns once the transition ends. On a screen
  that animates in full, the same wait fails with a timeout that names the changed area.
- The determinism audit prints each `renderSettled` wait with its thresholds and its onset cap.

## Detailed design

### Scope

The item adds five pieces:

- the luminance grid
- the `renderSettled` wait
- the target configuration
- the audit finding
- the use of the grid in the `scroll` handler

The item covers the iOS Simulator through the XCUITest backend. It also covers Android through the
adb backend and its resident server.

The item leaves `until: settled` unchanged, and the adb driver's `_settle` too. Both are best-effort
today. On a timeout, each proceeds with the current screen and does not fail the step. A strict
version would make steps that pass today stop passing. A capture on every step would add cost to
steps that never asked for it. A later item can revisit that choice once the measurements below
exist.

Two more pieces stay out of scope. The web backend is one. A settle before visual assertions
([BE-0029](../BE-0029-visual-regression-assertions/BE-0029-visual-regression-assertions.md)) is
the other.

### The luminance grid

A driver that supports the signal advertises a new capability, `Capability.RENDER_GRID`. The driver
then implements one method:

```python
def render_grid(self, cell_points: int) -> RenderGrid: ...
```

`RenderGrid` carries four fields:

| Field | Meaning |
|---|---|
| `cell_points` | The edge of one cell, in density-independent units: points on iOS, dp on Android |
| `columns`, `rows` | The grid size: the screen in those units divided by the cell, rounded up |
| `luma` | One byte per cell in row order, the mean luminance of that cell |
| `captured_at` | The device's monotonic clock at capture, in milliseconds |

Cells use density-independent units, not pixels. iOS uses points, and Android uses dp. The adb
driver converts dp with the `wm density` scale it already holds (`DisplayScaleProvider`).
One configuration then means the same area on every display density. The device computes the grid,
and the grid alone crosses the transport.

- **Android.** The resident server adds a `GET /render-grid?cell=<pixels>` route. The adb driver converts
  the cell size from dp to pixels first. The server then works in pixels. The handler takes a
  bitmap with `UiAutomation.takeScreenshot()` and averages each cell. The server already holds a
  live `UiAutomation`, so the call needs no new permission. No image encoding happens, and no
  `screencap` subprocess runs.
- **iOS.** The XCUITest runner adds the same route. The runner takes the image with
  `XCUIScreen.main.screenshot()` and averages each cell in its own process.

Bajutsu compares two grids with one pure function:

```python
def changed_area(a: RenderGrid, b: RenderGrid, tolerance: int) -> ChangedArea: ...
```

A cell counts as changed when its luminance differs by more than the tolerance. `ChangedArea`
reports the changed fraction of all cells. It also reports the bounding box of the changed cells, in cells.
The wait converts the box with the grid's `cell_points` and the driver's `DisplayScaleProvider`.
The result uses the unit of element frames: points on iOS and pixels on Android. The
function does arithmetic over bytes, so no model enters the `run` path. Two grids of different sizes
count as a full change, which covers a rotation between captures.

### The two-phase wait

`until: renderSettled` joins `screenChanged` and `settled` in the `Wait` schema
([`wait.py`](../../bajutsu/common/scenario/models/assertions/wait.py)). The wait takes the step's
`timeout`, like every other condition.

**Phase 1, onset.** A `wait` step performs no actuation of its own. The onset window thus opens at
the last actuation of an earlier step. The runner passes that moment to the wait as a mark on the device's
clock. With no earlier actuation, the window opens when the wait starts. When the window has already run past
`onsetTimeout` at the start of the wait, phase 1 ends at once.

Both phases measure time on the device's monotonic clock, the clock of `captured_at`. Each grid
then counts by its capture time rather than its arrival time. On Android, the mark comes from the
resident server's `GET /clock`, read after the actuation. The [BE-0332](../BE-0332-read-lag-barrier/BE-0332-read-lag-barrier.md) barrier reads
the same time. The iOS Simulator runs on the same machine as the runner. The runner thus reports
both the mark and `captured_at` on that machine's monotonic clock.

Phase 1 ends at the first of three exits:

| Exit | Condition |
|---|---|
| Change | A grid differs from the first grid of the wait by `onsetArea` or more |
| Transition | A screen-transition event arrives after the window opens |
| Cap | `onsetTimeout` elapses with neither of the above |

The transition exit applies on iOS, where the [BE-0310](../BE-0310-ios-accessibility-screen-change-readiness/BE-0310-ios-accessibility-screen-change-readiness.md) report supplies the event. Android has no
such feed on the Bajutsu side today, so phase 1 there ends by change or by the cap. The event
stream that [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) proposes can add the transition exit on Android later.

The onset phase exists for a reason. A capture taken right after an action can still show the
screen from before the action. A wait for quiet alone would then pass on a frame that has not started to
change. [BE-0332](../BE-0332-read-lag-barrier/BE-0332-read-lag-barrier.md) fixed the same class of
race for tree reads.

The cap exit does not fail the wait. An action with no visible effect is legitimate, and the wait
moves on to the quiet phase. The wait trace records which exit ended phase 1.

**Phase 2, quiet.** Phase 2 passes when two conditions hold together:

| Condition | Rule |
|---|---|
| Size of change | Within the trailing `quietWindow`, no grid differs from the first grid of the window by `quietArea` or more |
| Number of comparisons | Bajutsu compared at least `minSamples` grids since the last change |

Each grid meets the first grid of the window, not merely its neighbor. A slow fade then adds up
across the window and cannot hide under `tolerance`.

Phase 2 may count grids that phase 1 already captured, as long as they follow the last change. When
phase 1 ends by the cap, its grids were all quiet. Phase 2 can then pass at once. An action with no visible
effect then still passes. The pass holds even when the step's `timeout` is below the sum of
`onsetTimeout` and `quietWindow`.

Phase 2 thus ends on the later of two moments. One is the end of `quietWindow`. The other is
the completion of `minSamples` comparisons. The floor on comparisons keeps a slow machine honest.
Without the floor, a slow machine could call a window quiet after a single comparison. The window
stretches until Bajutsu reaches the floor. A slow capture then delays phase 2 and never makes the
condition unreachable. The adb `_settle` likewise stops on the later of a deadline and a
read floor ([BE-0505](../BE-0505-adb-read-lag-attempt-bound/BE-0505-adb-read-lag-attempt-bound.md)).

When the step's timeout elapses first, the wait fails. The reason names the largest changed area
in the last quiet window. The reason also names the bounding box of that area, as in this example:

```text
wait timeout: renderSettled (5s): 41% of the screen still changing in (0,88)–(402,760)
```

`onsetArea` stays small, so that a switch counts as an onset. A fainter control, such as a
button-style toggle, may end phase 1 by the cap instead. The threshold still sits above the largest
motion that an idle screen shows on its own. A caret then cannot end phase 1 by itself. Unit 1
measured that motion. `quietArea` sits higher, so that a caret, a spinner, or a clock does not hold
phase 2 open. Phase 2 thus accepts a screen whose own
small motion goes on. That tolerance is the purpose of the threshold, and the audit shows its size.

### Target configuration

`targets.<name>.renderSettle` holds the parameters. Each default comes from the Unit 1
measurements.

| Key | Default | Meaning |
|---|---|---|
| `cellSize` | 4 | The edge of one cell, in points on iOS and dp on Android |
| `tolerance` | 4 | The luminance difference of one cell that counts as a change |
| `onsetArea` | 0.0025 | The changed fraction that ends phase 1 |
| `quietArea` | 0.01 | The changed fraction that phase 2 must stay below |
| `quietWindow` | 0.5 | The seconds without such a change that end phase 2 |
| `minSamples` | 3 | The grid comparisons that phase 2 requires since the last change |
| `onsetTimeout` | 2 | The seconds that phase 1 may spend, capped by the schema |
| `regionOnsetArea` | 0.01 | The onset threshold of the `scroll` handler, as a fraction of the scrolled region |
| `regionQuietArea` | 0.01 | The quiet threshold of the `scroll` handler, as a fraction of the scrolled region |

The [Unit 1 report](misc/render-settle/README.md) records the data and the limits of each default.

The schema caps `onsetTimeout`, as it caps the `sleep` step. The cap exit spends the whole window
on an action with no visible effect. A step cannot override these values. Thresholds scattered
across steps would escape the single place of record that the target provides. Per-app differences
stay in configuration. The tool, the drivers, and the runner stay the same across targets.

### Determinism

The wait is a condition wait. The wait returns the moment its condition holds and fails when its
timeout elapses. The verdict comes from arithmetic over captured bytes and configured numbers. No
model takes part. Two points need a closer look.

- **The onset cap.** On an action with no visible effect, phase 1 spends `onsetTimeout` in full.
  The cap thus acts as a bounded pause, and it follows two of the rules of the `sleep` step. The schema
  bounds the cap, and the trace records each exit through it. The audit counts the cap toward the
  fixed-pause total of the scenario.
- **Rendering noise.** An emulator's software renderer can shift a cell's luminance. The
  shift appears even between identical frames. A scaled Simulator window can do the same. `tolerance` absorbs that noise. Unit
  1 measures the noise on an idle screen on both backends, so the default rests on data.

The audit in [`analysis/audit/_functions.py`](../../bajutsu/analysis/audit/_functions.py) gains a
`render-wait` finding. The finding names each `renderSettled` wait, its effective thresholds, and
its onset cap.

A backend without `RENDER_GRID` fails the scenario at capability preflight, before any step runs.
The wait never falls back to a weaker signal without notice.

### The `scroll` handler

`_settled_render` keeps its role and its `_RENDER_SETTLE_S` ceiling. When the driver has
`RENDER_GRID`, the handler takes two grids a poll apart. The screen counts as settled once their
changed area stays below `regionQuietArea`. The handler then compares the settled grid with the
previous step's grid. That comparison uses the `regionOnsetArea` threshold. Both comparisons count the cells inside the
scrolled region alone. That region is the `within` container or the screen. The area is a fraction
of that region. A small container that moves is then never read as the end of its content.

The handler takes its own pair of thresholds, because one number cannot serve two denominators. A
caret covers a far larger fraction of a small container than of the whole screen. A `quietArea`
set for the screen would then block every judgment inside that container. A caret or a spinner no
longer blocks a judgment. A driver without the capability keeps the exact checksum of today.

### Work breakdown

1. **Measure the showcase app.** Prototype the grid from full screenshots, with no product change.
   Record the distribution of changed area on both backends. Cover small motion (a caret, a spinner,
   and a toggle). Cover large motion (a screen transition and a scroll) and an idle screen too. Record
   each distribution twice: against the whole screen, and against a small scrolled container. Set
   `onsetArea` above the motion of idle screens. Store the result under this item's
   `misc/render-settle/`, and derive every default in the configuration table from it.
2. **Grid type and comparison.** Add `RenderGrid`, `ChangedArea`, `Capability.RENDER_GRID`, and
   `changed_area`. Test them over synthetic grids.
3. **Android endpoint.** Add `GET /render-grid` to the resident server and `render_grid` to the adb
   driver.
4. **iOS endpoint.** Add the same route to the XCUITest runner and `render_grid` to its driver.
5. **Configuration.** Add the `renderSettle` schema with the Unit 1 defaults and the cap on
   `onsetTimeout`.
6. **The wait.** Add `until: renderSettled` with both phases and the reason for a timeout. Add the fields of the wait trace and the rule for capability preflight. Pass the actuation mark from the runner. Test over a fake driver that
   replays grids.
7. **Audit.** Add the `render-wait` finding, and count the onset cap toward the fixed-pause total. Give `audit_scenario` the resolved target's `renderSettle`, so that both use the effective values. Pass the target from the command-line and server callers. Without a target, use the schema defaults and say so in the finding.
8. **Scroll handler.** Switch `_settled_render` to the grid when the driver has the capability.
9. **On-device check.** Add an on-device test of the three outcomes in *Motivation*, on both
   backends.
10. **Documentation.** Update the scenario reference in `docs/scenarios.md` and the grammar in
    `docs/dsl-grammar.md`. Update the architecture page and the configuration reference too. Each
    page keeps its `docs/ja/` mirror in step.

## Alternatives considered

| Option | Why not |
|---|---|
| Keep the exact checksum of the full screenshot | Any motion of the screen's own, such as a caret, prevents agreement. Each capture also costs a full image |
| A perceptual similarity score over full images | A score between 0 and 1 has no unit that a reader can relate to a caret. The score also needs the full image |
| Frame differences from a screen recording | Encoder artifacts add noise. Starting and parsing a stream adds latency to every wait |
| Switch `until: settled` to the grid, failing on timeout | Existing scenarios rely on its best-effort meaning. Steps that pass today could stop passing with no edit to the scenario |
| Decide settle from accessibility events alone | Events arrive for invisible updates and stay silent for drawn content, as the table in *Motivation* shows |
| A quiet-only wait with no onset phase | A capture right after the action can predate its first frame. The wait could pass on the old screen |
| Thresholds as fields on each step | Thresholds scattered across steps escape the single place of record. Target configuration already holds per-app differences |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — measure the showcase app and derive the defaults
- [x] Unit 2 — grid type, capability, and `changed_area`
- [x] Unit 3 — Android `GET /render-grid`
- [x] Unit 4 — iOS `GET /render-grid`
- [x] Unit 5 — `renderSettle` target configuration
- [x] Unit 6 — `until: renderSettled`
- [x] Unit 7 — `render-wait` audit finding
- [x] Unit 8 — `scroll` handler on the grid
- [x] Unit 9 — on-device check
- [x] Unit 10 — documentation, both languages

Log:

- [#2691](https://github.com/bajutsu-e2e/bajutsu/pull/2691), 2026-12-01: Unit 2. Added
  `RenderGrid`, `ChangedArea`, `changed_area`, `Capability.RENDER_GRID`, and the
  `RenderGridProvider` protocol. Synthetic grids test them. No backend advertises the capability
  yet. Two points the design text left open:
  - `changed_area` treats grids with different cell sizes as a full change. Grids of different
    shapes count the same way.
  - The capability tables in `docs/drivers.md` and `docs/platform-parity.md` carry the new row now.
    A test requires one row for every capability token.
- [#2704](https://github.com/bajutsu-e2e/bajutsu/pull/2704), 2026-12-01: Unit 1. The showcase app
  ran on the iOS Simulator and the Android emulator. Every default now comes from that data. The
  report in `misc/render-settle/` records the limits. The `onsetArea` text now promises a switch.
  The Android button-style toggle changes less than the iOS clock does.

- [#2705](https://github.com/bajutsu-e2e/bajutsu/pull/2705), 2026-12-01: Units 3 to 10.
  - Took the `renderSettle` defaults from the Unit 1 measurements of #2704.
  - Served `/render-grid` from the Android resident server and the XCUITest runner. The iOS
    computation goes through Accelerate, since a Swift loop in the Debug runner took about a second.
  - Added `renderSettle`, `until: renderSettled`, the `render-wait` audit finding, and the grid in
    `scroll`. Code generation leaves a `TODO` for the wait.
  - Added on-device tests for both backends. CI does not run them yet.

  Where the shipped code differs from the design text:
  - `RenderGridProvider` also has `render_clock_ms()`. The XCUITest runner serves `/clock`, so the
    mark and the captures share one clock without assuming the host's.
  - The wait reads no element tree, so the system-alert guard and `interrupts` do not act during it.
  - A physical iPhone does not advertise `renderGrid`. Nothing has measured one.
  - A `scroll` whose grid capture raises falls back to the exact screenshot checksum.
  - The failing on-device wait uses a blinking caret with strict thresholds. The showcase has no
    screen that animates in full. The scroll case checks the render judgment alone, not a whole
    `scroll` step.

## References

- [`bajutsu/common/orchestrator/waits/_functions.py`](../../bajutsu/common/orchestrator/waits/_functions.py):
  `_wait_settled` and `_wait_settled_by_signal`, the best-effort settle paths of today
- [`bajutsu/common/drivers/adb/adb_driver.py`](../../bajutsu/common/drivers/adb/adb_driver.py):
  `_settle`, the stability poll over identifiers and frames
- [`bajutsu/common/orchestrator/actions/handlers/scroll.py`](../../bajutsu/common/orchestrator/actions/handlers/scroll.py):
  `_render_digest` and `_settled_render`, the render settle by exact checksum
- [`bajutsu/analysis/audit/_functions.py`](../../bajutsu/analysis/audit/_functions.py): the
  determinism audit
- [BE-0407 `misc/step-performance/`](../BE-0407-step-latency-driver-internal-tuning/misc/step-performance/README.md):
  the measured cost of one screenshot on both backends
- Android Developers:
  [`UiAutomation.takeScreenshot()`](https://developer.android.com/reference/android/app/UiAutomation#takeScreenshot())
  and [`AccessibilityEvent`](https://developer.android.com/reference/android/view/accessibility/AccessibilityEvent)
- Apple Developer: [`XCUIScreen`](https://developer.apple.com/documentation/xctest/xcuiscreen) and
  [`UIViewController.viewDidAppear(_:)`](https://developer.apple.com/documentation/uikit/uiviewcontroller/viewdidappear(_:))
