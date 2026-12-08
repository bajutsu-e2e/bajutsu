# Cycle-settle measurements

These measurements give Unit 2 of BE-0562 its data. They count the states that each of the
showcase's repeating screens produces, and they run both waits with the new rule off and on.

## Setup

| Part | iOS | Android |
|---|---|---|
| Device | iPhone 17 Simulator, iOS 27.0 | Pixel 9 emulator, Application Programming Interface (API) level 35 |
| App | `showcase-swiftui` | `showcase-compose` |
| Grid | The runner's `/render-grid` | The resident server's `/render-grid` |
| Median grid read, fastest | 0.14 s | 0.04 s, 0.16 s on the fade |
| Median grid read, slowed | 0.66 s | 0.57 s |

The screens are `SHOWCASE_CYCLE=blink`, `pulse`, `progress`, and `fade`. Each series runs for 30
seconds. A slowed series pauses 0.5 seconds between reads. States are counted with the product's
matching rules: a grid is new when it differs from every earlier state by `onsetArea` or more, and a
tree is new when it equals none.

## States seen in 30 seconds

| Screen | iOS fastest | iOS slowed | Android fastest | Android slowed |
|---|---|---|---|---|
| Blink | 2 | 2 | 2 | 2 |
| Pulse | 4 | 4 | 4 | 4 |
| Fade | 17 | 10 | 18 | 16 |
| Progress bar | 50 | 13 | 23 | 13 |

The time until the last state of a set first appeared:

| Screen | iOS fastest | iOS slowed | Android fastest | Android slowed |
|---|---|---|---|---|
| Blink | 0.4 s | 0.8 s | 0.2 s | 0.6 s |
| Pulse | 1.0 s | 4.8 s | 0.7 s | 6.1 s |
| Fade | 6.6 s | 30 s | 24.7 s | 27.4 s |

The longest gap between two new states of the progress bar, while it filled, was 0.73 seconds.

## The waits

Seconds to return, with a 15-second timeout. "Paced" spaces the tree reads 0.6 seconds apart, just
over the blink's half second.

| Screen and wait | iOS off | iOS on | Android off | Android on |
|---|---|---|---|---|
| Blink, `renderSettled` | timeout | 2.9 | timeout | 2.7 |
| Pulse, `renderSettled` | timeout | 3.2 | timeout | 3.1 |
| Fade, `renderSettled` | timeout | 7.7 | timeout | 5.0 |
| Progress bar, `renderSettled` | 8.6 | 8.5 | 8.0 | 8.1 |
| Blink, `settled` | 0.1 | 0.1 | 0.1 | 0.1 |
| Blink, `settled`, paced | 15 | 3.6 | 15 | 3.1 |
| Progress bar, `settled` | 8.0 | 8.0 | 13.8 | 13.7 |

## Derived defaults

| Key | Default | Reason |
|---|---|---|
| `window` | 2.0 s | Above the 0.73 s gap between new states of a progressing bar, and two cycles of a one-second blink |
| `minRecurrences` | 2 | One full return of a two-state cycle. No measured screen needed more |
| `maxStates` | 16 | Above the largest count of the blink and pulse screens, which is 4 |

## Findings

- **A fast tree reader settles on a slow blink without the tracker.** The element tree read took
  about 0.01 seconds on both devices. Three equal reads then fit inside one half-second phase, so the
  two-unchanged-polls rule returns first. The tracker matters for `settled` where reads are no faster
  than the blink, which the paced rows show.
- **A continuous fade closes late, and not always the same way.** It produced up to 18 states, above
  `maxStates` on the fastest series. Both devices still passed `renderSettled`, after 5 to 8 seconds.
- **A screen that blinks before the action passes after about 3 seconds.** The wait on the blinking
  screen returned 2.7 to 2.9 seconds after it began. An effect that lands later than that is not
  waited for, which is the limit the item's design states.
- **A slowed pulse showed its fourth state late.** The gap between new states reached 3.3 seconds,
  above `window`, so the set can close on three states and gain a fourth later. The screen is
  repeating either way.
- **Android holds the first tree read after a tap.** The adb driver's own settle returned the first
  read only once the progress bar had stopped, so the tree series of that screen shows one state.

## Limits

- One device per platform, and one run of each series.
- The measured app draws one moving region. A screen with two regions of different periods produces
  the product of their states, which can outgrow `maxStates`.

## Reproduce

1. Build the apps and the runner.

   ```bash
   make -C demos/showcase swiftui-build runner-build
   make -C demos/showcase/android compose-build
   make -C BajutsuAndroidUIAutomatorServer build
   ```

2. Lease a device through Simlock and export the `environment` of the lease.
3. Run the script from the repository root. On Android, set `BAJUTSU_ADB_RESIDENT=1`.

   ```bash
   uv run python roadmaps/BE-0562-cycle-aware-settle/misc/cycle-settle/measure.py \
     --platform ios --udid <udid> \
     --out roadmaps/BE-0562-cycle-aware-settle/misc/cycle-settle/results
   ```

An iOS lease in a device set of Simlock's own needs `xcrun simctl` and `xcodebuild` routed to that
set. The measurements used two wrapper scripts on `PATH` for it.

The files under `results/` hold every number above.
