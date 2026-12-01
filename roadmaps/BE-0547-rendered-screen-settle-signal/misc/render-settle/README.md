# Render-settle measurements

These measurements give Unit 1 of BE-0547 its data. They show how much of the rendered screen
changes under small motion, large motion, and no motion. Every default in the item's configuration
table comes from them.

No product code changed. The scripts take full screenshots and reduce each to a luminance grid.
The `changed_area` function of the product then compares the grids.

## Setup

| Part | iOS | Android |
|---|---|---|
| Device | iPhone 17 Simulator, iOS 27.0 | Pixel 8 emulator, Application Programming Interface (API) level 35 |
| App | `showcase-swiftui` | `showcase-compose` |
| Screenshot | `simctl io screenshot` | Raw `screencap` output |
| Median capture time | 0.47 s | 0.87 s |
| Pixels per point or dp | 3 | 2.625 |

The showcase app has no spinner and no small scrolled container. The file
`motion-fixture.patch` adds a screen with both, plus a switch and a text field. The screen appears
under the `SHOWCASE_MOTION` launch variable. The patch is for measurement and stays out of the app.

The machine also ran other heavy jobs during the measurements. Some captures stalled for tens of
seconds.

## Changed area

The tables use the value 4 for both the cell size and the tolerance. Each range covers the peaks of the captures in one
group. A peak is the largest change from the frame before the action. A capture with no action has no such frame.
Its peak is the largest change between frames up to two seconds apart.

Fraction of the whole screen:

| Motion | iOS | Android |
|---|---|---|
| Idle screen | 0–0.20% | 0% |
| Caret | 0.05% | 0.03% |
| Spinner | 0.11% | 0.04% |
| Switch | 0.47% | 0.41% |
| Button-style toggle | 0.29–0.46% | 0.18% |
| Screen transition | 24.9–99.6% | 4.5–90.0% |
| Full-screen scroll | 49.8–69.5% | 15.1% |
| Scroll of the small container | 8.8–9.7% | 4.5–5.5% |

Fraction of the small scrolled container:

| Motion | iOS | Android |
|---|---|---|
| Idle screen | 0% | 0% |
| Caret | 0.26% | 0.13–0.15% |
| Spinner | 0.41% | 0.19% |
| Switch | 2.24% | 2.06% |
| Scroll of the container | 41.4–45.9% | 22.5–27.2% |
| Full-screen scroll | 65.3–81.0% | 13.9% |

The idle change on iOS comes from the status-bar clock. The showcase app on Android draws the status-bar
icons in the background shade. The Android numbers thus hold no clock change.

The tables above exclude some motion captures. The rule looks at the whole-screen
peak of each motion capture. A peak under 0.1 percent drops the capture for that cell size and
tolerance. The idle, caret, and spinner
groups keep every capture. The excluded captures number one on iOS and four on Android, as the
*Limits* section records. The iOS one is a full-screen scroll. At a tolerance of 0 it shows a change of 23 percent. The rows for different tolerances thus cover
different captures. We cannot explain that gap without the raw frames, which no longer exist.

## Cell size and tolerance

| Cell | Caret on iOS | Switch on iOS | Bytes per grid on iOS |
|---|---|---|---|
| 2 | 0.03% | 0.44% | 87,837 |
| 4 | 0.05% | 0.47% | 22,119 |
| 8 | 0.11% | 0.50% | 5,610 |

A cell of 4 keeps the caret about nine times below the switch. Its grid has a quarter of the bytes
of the smaller cell size. The larger cell size, 8, narrows the gap between caret and switch to about five times.

A tolerance of 0 leaves up to 0.05 percent of noise on an idle Android screen. A tolerance of 4 removes
the noise. A tolerance of 16 starts to lose faint motion. The smallest iOS transition then falls from
24.9 percent to 3.4 percent.

## Timing

The onset latency runs from the return of the action to the first capture with a change. Each
value counts to the start of that capture. The capture tool reads the pixels at some point inside the capture.
A safe upper bound thus adds one capture duration.

| Android captures by median duration | Longest latency | With one capture duration added |
|---|---|---|
| Under 1 s | 0.76 s | 1.71 s |
| From 1 s to 2 s | 1.39 s | 3.23 s |
| Over 2 s, a stalled machine | 3.59 s | Not meaningful |

On iOS, the longest latency under 1 s was 0.16 s, or 0.99 s with one capture duration added.

The recordings give the pauses inside a motion. A pause is the gap between frames that change by
1 percent or more.

| Recording | Longest pause |
|---|---|
| iOS transitions and container scroll | 0.20 s |
| Android, all recordings with motion | 0.27 s |
| Two of the four iOS full-screen scrolls | 1.19 s |

We infer that the finger rested during the two iOS scrolls, but we did not confirm it. Ten of the
37 Android recordings hold no change at all, so they say nothing about pauses. A transition recording
holds one to four changed frames. The pause data thus rests on a small sample.

## Derived defaults

| Key | Default | Reason |
|---|---|---|
| `cellSize` | 4 | Separates the caret from the switch with a small payload |
| `tolerance` | 4 | Removes the idle noise and keeps faint motion |
| `onsetArea` | 0.0025 | Above the idle maximum of 0.20 percent and below the switch at 0.41 percent. The Android button-style toggle, at 0.18 percent, stays below it. The iOS one, at 0.29 percent and up, does not. |
| `quietArea` | 0.01 | Above small motion at 0.47 percent and below the smallest total change of a large motion, 4.49 percent |
| `quietWindow` | 0.5 s | Above the 0.27 s pause, though two iOS scroll recordings hold 1.19 s |
| `minSamples` | 3 | A judged floor that binds when a capture takes over 0.17 s |
| `onsetTimeout` | 2 s | Above the 1.71 s bound of the Android captures under 1 s |
| `regionOnsetArea` | 0.01 | Above the spinner at 0.41 percent and below a scroll at 13.9 percent |
| `regionQuietArea` | 0.01 | The same bounds as `regionOnsetArea` |

## Limits

- The margin between `onsetArea` and the iOS clock tick is 0.05 percentage points. A minute
  rollover that redraws more digits can end phase 1 too soon. Phase 2 still has to pass after that.
- The Android button-style toggle, at 0.18 percent, stays below `onsetArea`. Phase 1 then ends by the cap.
- The caret has two captures per platform. The spinner has one.
- The device grid of the product does not exist yet. Units 3 and 4 add it, and their capture path
  differs from the screenshot tools here.
- A stalled machine can exceed `onsetTimeout`, as the 3.6 s case shows.
- The `quietArea` bound uses the total change of a motion. Phase 2 compares grids inside one
  `quietWindow`, and we did not measure that smaller change. The slow end of a motion can stay
  below 1 percent while the screen still moves. Unit 9 has to check this on a device.
- The two 1.19 s pauses exceed `quietWindow`. A wait that began inside such a pause could pass too
  soon.

We removed some data before the summary:

| Removed | Reason |
|---|---|
| 13 iOS frames | `simctl` painted a Dynamic Island shape over them, for a reason we did not find |
| One iOS and four Android motion captures, per cell size and tolerance | The peak stayed under 0.1 percent |
| Two first Android idle captures | The capture began before the new tab appeared |
| First Android caret capture | The stalled machine produced two frames |
| Broken Android recordings | The recording stopped before the first frame |

## Reproduce

The results come from partial runs, repeated where the machine stalled. The final scripts
have not run from start to finish in one pass. We later edited the scripts to clear linter findings. A restart of
the machine had removed the raw frames. Synthetic frames alone cover those edits.

1. Apply the fixture from the repository root.

   ```bash
   git apply roadmaps/BE-0547-rendered-screen-settle-signal/misc/render-settle/motion-fixture.patch
   ```

2. Build the apps and the runner.

   ```bash
   make -C demos/showcase swiftui-build runner-build
   make -C demos/showcase/android compose-build
   make -C BajutsuAndroidUIAutomatorServer build
   ```

3. Lease a device through Simlock and export the `environment` of the lease.
4. Run `capture.py`, then `analyze.py`, then `summarize.py`. Each script shows its arguments in its
   header comment.
5. Remove the fixture with `git checkout demos/showcase` and delete the two new source files.

The files under `results/` hold the summaries for every cell size and tolerance. The raw frames
run to gigabytes and stay out of the repository.
