# Rendered-screen change on the showcase app

This report records how much of the rendered screen changes on the showcase app. The defaults of
`targets.<name>.renderSettle` come from these numbers
([BE-0547](../../BE-0547-rendered-screen-settle-signal.md) unit 1).

## How the numbers were taken

[`measure.py`](measure.py) drives the showcase app and records the grids that each backend's own
`render_grid` returns. A wait sees the same numbers. The script needs a booted device with
the app and the device-side server built.

| Platform | Device | App | Capture interval (median) |
|---|---|---|---|
| iOS | iPhone 17 Simulator, iOS 26.5 | SwiftUI showcase | 150–260 ms |
| Android | Pixel 7 emulator, Android 14 | Compose showcase | 25–50 ms |

Each grid cell is 4 points on iOS and 4 dp on Android. The script samples every condition twice. The
first pass runs with the app's test configuration, which turns animations off on iOS. The second
pass runs without that configuration. The two passes agreed, so the table below shows the larger
value of the two. The raw results are in [`ios.json`](ios.json) and [`android.json`](android.json).

The numbers are the largest changed fraction between any two grids of a condition. A cell counts as
changed when its luminance differs by more than 4 out of 255.

## Results against the whole screen

| Condition | iOS | Android |
|---|---|---|
| Idle screen | 0.00% | 0.00% |
| Blinking caret in a focused field | 0.05% | 0.03% |
| A toggle | 0.29% | 0.21% |
| Push of a sparse detail screen | 26.68% | 4.50% |
| Tab switch | 40.34% | 14.40% |
| Swipe on a list | 25.00% | 16.22% |

## Results against a small region

The region is the element's own frame for the caret and the toggle. For the swipe, the region is a
strip three rows tall at the top of the list.

| Condition | iOS | Android |
|---|---|---|
| Caret, as a fraction of the text field | 1.65% | 0.54% |
| Toggle, as a fraction of the control | 1.84% | 1.40% |
| Swipe, as a fraction of the strip | 22.20% | 22.54% |

## What was not measured

The showcase app has no spinner, so no number here describes one. A spinner that covers more than
the quiet area would hold a wait open. A target can raise `quietArea` for such a screen.

## Choice of the luminance tolerance

An idle screen showed no change at any tolerance, so rendering noise does not set the value. The
Android toggle changed 60 percent of its own frame at tolerance zero. At tolerance four the same
toggle changed 1.4 percent, which points to a faint press ripple. A tolerance of 16 shrinks the
sparse push on Android from 4.50 percent to 2.04 percent. We chose four as the default.

## Derived defaults

The caret changed 0.05 percent of the screen at most. The smallest toggle changed 0.21 percent, and
the smallest transition 4.50 percent. Inside a region, the caret reached 1.65 percent and the swipe
22 percent.

| Key | Default | Reason |
|---|---|---|
| `cellSize` | 4 | The cell size of every number above. |
| `tolerance` | 4 | Drops the faint ripple. |
| `onsetArea` | 0.001 | Between the caret and the toggle. |
| `quietArea` | 0.01 | Between the toggle and a transition. |
| `regionOnsetArea` | 0.03 | Between the caret and the swipe. |
| `regionQuietArea` | 0.03 | Between the caret and the swipe. |
| `quietWindow` | 0.5 | In seconds, two or more iOS captures. |
| `minSamples` | 3 | Stretches the window on a slow machine. |
| `onsetTimeout` | 1.0 | In seconds, for a late first frame. |

`quietWindow`, `minSamples`, and `onsetTimeout` are judgment calls. The measured transitions each
completed between two captures, so the data does not bound them.
