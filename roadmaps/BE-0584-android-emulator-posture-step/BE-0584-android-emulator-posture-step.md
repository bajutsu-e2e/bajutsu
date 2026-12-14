**English** · [日本語](BE-0584-android-emulator-posture-step-ja.md)

# BE-0584 — Pose a foldable Android emulator with the setPosture step

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0584](BE-0584-android-emulator-posture-step.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0584%22) |
| Implementing PR | [#2962](https://github.com/bajutsu-e2e/bajutsu/pull/2962) |
| Topic | Platform support |
| Related | [BE-0582](../BE-0582-iphone-duo-posture-step/BE-0582-iphone-duo-posture-step.md), [BE-0212](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities.md), [BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md), [BE-0583](../BE-0583-toolchain-version-capability/BE-0583-toolchain-version-capability.md) |
<!-- /BE-METADATA -->

## Introduction

We extend the `setPosture` step of
[BE-0582](../BE-0582-iphone-duo-posture-step/BE-0582-iphone-duo-posture-step.md) to Android. A
scenario folds and unfolds a book-style foldable emulator. It names a pose or a hinge angle. The YAML
is the same as for an iPhone Duo simulator.

The scope is a local emulator with one hinge that travels from 0 to 180 degrees. The Pixel Fold and
7.6in Foldable profiles are examples. Physical devices are a non-goal. So are flip-style and
outward-folding profiles. Tent and flipped postures, rear display mode, and video across a fold are
also out.

## Motivation

An Android app changes its layout between the folded, half-opened, and opened states. Each state
needs a check. Today `setPosture` fails on Android. The adb control raises `UnsupportedAction`, and
preflight refuses the step first. A person has to move the hinge in the emulator window. No scenario
can assert on an unfolded layout.

The emulator already has the control. Its console sets the hinge sensor with
`sensor set hinge-angle0 <degrees>`. `sensor get hinge-angle0` reads it back
([emulator source](https://android.googlesource.com/platform/external/qemu/+/refs/heads/emu-master-dev/android/android-emu/android/console.cpp)).
The angle means the same as on iOS. One scenario can serve both platforms.

Posing alone is not enough. The adb backend assumes that the screen never changes:

- `AdbDriver` reads `wm size` and `wm density` once. It keeps them for the whole run.
- `screencap` runs without a display id. A two-display device may return the unlit screen
  ([screencap source](https://android.googlesource.com/platform/frameworks/base/+/refs/heads/main/cmds/screencap/screencap.cpp)).
- The default "Swipe up to continue" setting can lock a closing device
  ([fold lock behavior](https://source.android.com/docs/core/display/foldables/fold-lock-behavior-setting)).

After delivery, a scenario runs `setPosture: { pose: open }` on a Pixel Fold emulator. It then expects
an element of the unfolded layout and passes. The screenshot evidence shows the lit screen in each
pose.

## Detailed design

Unit 1 comes first. The facts below come from documentation and emulator source, not from a run.

**Unit 1: measure on a Mac.** Use one Pixel Fold virtual device and one 7.6in Foldable virtual
device. Run each both headless and with a window. Record these points in *Progress*:

- Whether the hinge sensor alone changes the guest's `cmd device_state print-state`.
- The state names and transition angles, including any gap between opening and closing.
- The read-back at both ends and at 30, 90, 128, and 150 degrees.
- The physical displays, the lit one, and a way to find it without a fixed index.
- Whether `wm size` and `wm density` follow the lit screen.
- Whether `uiautomator dump` and the resident server follow it too.
- The settings that keep the app running on the outer screen after closing.
- Whether the activity restarts, and what `screenrecord` does across a fold.

The sensor may not drive the guest on the 7.6in profile. In that case, unit 2 also sends the console
`posture` command there.

**Unit 2: pose and read back.** The Android `DeviceControl` replaces `_NoPosture`. Its `set_posture`
sends `adb emu sensor set hinge-angle0`. Its `get_posture` parses the reply to `sensor get`.

The step raises `UnsupportedAction` with a reason in three cases:

- The target has no emulator console.
- The virtual device has no hinge.
- The console answers `KO`.

The adb backend advertises `deviceControl.posture`. The `android-device` route subtracts it. The
capability gets a row in the version floor table of
[BE-0583](../BE-0583-toolchain-version-capability/BE-0583-toolchain-version-capability.md). The
row sets an `androidApi` floor of 31, where `cmd device_state` exists. A non-foldable emulator fails at run
time, as a non-Duo simulator does.

`targets.<name>.posture.strategy` stays an iOS setting. Android has one route and reads no strategy.
The step model and its range of 0 to 180 degrees do not change.

**Unit 3: settle on the guest, not on the sensor.** `wait_posture_settled` stays the single settle.
The console echoes the requested angle at once. The angle check alone would pass on the old layout.

So `DeviceControl` gains a condition that says whether the guest applied the pose. iOS always says
yes.
Android compares the `device_state` name with the pose:

| Angle | Required state name |
|---|---|
| 0 | `CLOSED` |
| 128 | `HALF_OPENED` |
| 180 | `OPENED` |
| any other | the name unit 1 measured at that angle, in the direction of the change |

`set_posture` reads the current angle first to learn the direction. An unchanged angle still
requires the name in the rows above. Its direction is that of the last move in the lease. With no
earlier move, the name of either direction counts. Unit 1 fixes the names and boundaries. The step passes when three conditions hold. The angle is
within tolerance, and the guest condition is true. The element tree also matches across two reads.
The step uses no fixed pause.

**Unit 4: keep the app in front after closing.** A lease starts with
nothing saved. Before its first pose, the Android control saves and changes the fold lock setting. After each
pose it wakes the device and dismisses the keyguard. At the end of the lease it restores the setting
and the starting hinge angle. The next scenario finds the device as before. A restore error logs a
warning and leaves the verdict alone, as a mock location restore does.

**Unit 5: drop the cached geometry.** After a pose, `AdbDriver` forgets the screen size and display
scale. It also forgets its settled cache. It reads each again at the next use.

**Unit 6: capture the lit screen.** Some devices have two or more physical displays. There the
screenshot path passes `screencap -d` with the id of the lit one. Unit 1 finds the method. The code
never maps a pose to a fixed index. A single-display device keeps the current command.

Video does not follow a fold. A pose change during an interval recording logs a warning.

**Unit 7: tests and docs.** Tests run with injected adb runners and no emulator. They cover these:

- Reply parsing and capability routing.
- The settle conditions and the restore at lease end.
- Cache invalidation and display selection.

Update the `setPosture` reference and the adb internals page. Update their mirrors under
`bajutsu/scenario_author_skill/references/`, then run `make docs-reference`. Check one showcase
scenario by hand on both virtual devices.

## Alternatives considered

- **Override the state with `cmd device_state state`.** It may also reach physical foldables. It
  takes a state id, not an angle. The ids differ between virtual device types. The override stays
  until a reset, and the hinge sensor does not move.
- **Use the console `fold`, `unfold`, and `posture` commands.** Each jumps to a default angle of the
  profile. So they cannot honor an `angle` request. They remain the fallback of unit 1.
- **Offer both routes as strategies.** It doubles the work and the measurement. No one here can test
  the extra device class.
- **Add `tent`, `flipped`, or rear display poses.** iOS has no such pose. A scenario would depend on
  its platform. A later item can add them.
- **Leave locking and waking to the scenario.** Each closing scenario would need the same unlock
  steps. The screen may also be off before they run.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work). The log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1: measure on a Mac
- [x] Unit 2: pose and read back
- [x] Unit 3: settle on the guest state
- [x] Unit 4: keep the app in front after closing
- [x] Unit 5: drop the cached geometry
- [x] Unit 6: capture the lit screen
- [x] Unit 7: tests and docs

Measured for unit 1, headless, on a Pixel Fold (API 34 and 35) and a 7.6in Foldable (API 35):

| Point | Result |
|---|---|
| Hinge sensor alone | It moves `cmd device_state print-state` within 0.3 s on both profiles. The console `posture` command is not needed. |
| States and boundaries | `CLOSED` up to 30 degrees, `OPENED` above 150, `HALF_OPENED` between, the same opening and closing. Exactly 150 is `OPENED` on the Pixel Fold and `HALF_OPENED` on the 7.6in Foldable. State ids differ between the profiles; names do not. |
| Read-back | The console returns the requested value, including 128.7 and 200. A virtual device with no hinge answers `KO` with exit status 0. |
| Displays | The Pixel Fold has two physical displays, and `dumpsys display` marks the lit one `state ON`. The headless 7.6in Foldable has one, whose size does not change. |
| `wm size`, `uiautomator dump` | Both follow the lit screen. |
| `screencap` | Without `-d`, API 34 prints a warning ahead of the PNG, which corrupts the file. |
| Keeping the app in front | Neither image has the fold lock setting. The app stays resumed after closing, with no keyguard. |
| Rotation | A portrait lock on the inner screen turns into landscape on the outer one. |

A windowed emulator, the Android 16 fold lock, `screenrecord` across a fold, and a Pixel Fold on API 33 were not measured. The API 33 system image does not support the foldable profile.

Where the implementation differs from *Detailed design*:

- The boundaries have no hysteresis, so no direction of the last move is tracked.
- The fold lock setting is written even when the key is absent, and deleted at the lease's end. A device that never changed it has no key, and that is when the locking default applies.
- After a fold the step pins the previous orientation again, against the new screen's natural orientation.
- The hand check ran the system Settings app through every pose on both virtual devices, not a showcase scenario.

Log:

- [#2962](https://github.com/bajutsu-e2e/bajutsu/pull/2962) implemented units 1 to 7.

## References

- [Emulator console](https://developer.android.com/studio/run/emulator-console), Android: the
  console commands.
- [Screenshots with the Android CLI](https://developer.android.com/google/play/requirements/screenshots-android-cli),
  Android: display ids and the keyguard on foldables.
- [Make your app fold aware](https://developer.android.com/develop/ui/compose/layouts/adaptive/foldables/make-your-app-fold-aware),
  Android: what an app sees in each state.
