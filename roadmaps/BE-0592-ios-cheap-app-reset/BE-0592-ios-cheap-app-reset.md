**English** · [日本語](BE-0592-ios-cheap-app-reset-ja.md)

# BE-0592 — Reset the iOS app's data without reinstalling it

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0592](BE-0592-ios-cheap-app-reset.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **In progress** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0592%22) |
| Implementing PR | [#3259](https://github.com/bajutsu-e2e/bajutsu/pull/3259), [#3351](https://github.com/bajutsu-e2e/bajutsu/pull/3351), [#3357](https://github.com/bajutsu-e2e/bajutsu/pull/3357) |
| Topic | Platform support |
| Related | [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md), [BE-0291](../BE-0291-xcuitest-runner-reuse-across-scenarios/BE-0291-xcuitest-runner-reuse-across-scenarios.md), [BE-0276](../BE-0276-scenario-permission-state/BE-0276-scenario-permission-state.md), [BE-0447](../BE-0447-install-app-step/BE-0447-install-app-step.md), [BE-0475](../BE-0475-ios-runner-set-location/BE-0475-ios-runner-set-location.md), [BE-0424](../BE-0424-app-crash-diagnostics/BE-0424-app-crash-diagnostics.md), [BE-0473](../BE-0473-config-run-group-and-interrupts/BE-0473-config-run-group-and-interrupts.md), [BE-0557](../BE-0557-devicefarm-ios-simulator/BE-0557-devicefarm-ios-simulator.md) |
<!-- /BE-METADATA -->

## Introduction

Before every scenario, the iOS environment gives the app a pristine start. The default
`subject.reinstall: clean` uninstalls the app and installs it again. It then resets every
permission and clears the simulated location. That is four `simctl` processes. On a warm runner they cost about 0.83 seconds per boundary. Across the 11 showcase scenarios that is about 8 seconds.

This item asks whether the same guarantee needs the uninstall and the install. It makes
three proposals. The first is a new `reinstall: data` level. It wipes the app's data in
place and keeps the binary installed. The second is a tracking rule. It skips the permission and location reset when the last scenario changed neither. The third is a conformance fixture. Its measurements decide whether `data` may become the default.
`clean` keeps its exact meaning throughout. A faster reset that leaks state makes runs
non-deterministic. Isolation is the gate and speed is the reward.

## Motivation

A showcase run spends 56 of its 94 seconds between scenarios. A warm boundary costs about
4.9 seconds. The reset is a small part of that, and this item claims no more. The numbers
below come from a leased iPhone 17 Pro Simulator on iOS 27.3. Each is the median of six runs
of `simctl` timed as a subprocess.

| Call | Median |
|---|---|
| `simctl uninstall` | 0.20 s |
| `simctl install` of the showcase app | 0.29 s |
| `simctl privacy reset all` | 0.18 s |
| `simctl location clear` | 0.16 s |
| `simctl privacy grant`, one permission | 0.16 s |
| `simctl get_app_container` | 0.16 s |
| `simctl keychain reset` | 0.16 s |
| Emptying the resolved data container from the Mac | 0.01 s |

Every `simctl` process pays a fixed cost of about 0.16 seconds. The number of processes
matters more than the work each one does. A loop of eight full resets gave three medians.
The uninstall, install, permission reset, and location clear took 1.95 seconds. The best case was 1.03 seconds. The loop also ran one `terminate` call, about 0.16 seconds. The sum of the per-call medians plus that call is about 1.0 second, which matches the best case. The median sits higher because of noise on the Mac. This item uses the per-call sum of 0.83 seconds as its baseline. That choice understates the saving, and unit 1 re-measures one baseline before any decision. An in-place
wipe plus the same permission reset and location clear took 0.78 seconds. The permission
reset and location clear alone took 0.35 seconds.

The first element-tree read of each scenario takes about 1.9 seconds. That read was another suspect, but the reinstall does not cause it. With `--trace-driver`, six scenario starts under
`clean` read the tree in a median of 1.91 seconds. Six under `overwrite` took 2.06 seconds. That level never uninstalls and keeps the data container. A fresh container does not
make that read slow. This item makes no claim about it, because it belongs to the launch
path.

The gain available here is small and concrete. Skipping the uninstall and the install saves
about 0.5 seconds per boundary. Skipping the permission and location reset when nothing
changed them saves 0.34 seconds more. Running the two calls together is a separate gain. [#3094](https://github.com/bajutsu-e2e/bajutsu/issues/3094) covers it. This item
does not absorb that issue. The total is about 8 seconds per showcase run.

## Detailed design

### What clean guarantees today

`clean` runs `_prepare_simulator(cold=False)` in `xcuitest_environment.py`. In order, it
does five steps:

1. Uninstalls the bundle. That deletes the app's data container and its extension
   containers. It deletes an app-group container with its last member app.
2. Installs the bundle again. A provisioned app has no build of its own. The environment copies the installed bundle and installs the copy
   ([BE-0557](../BE-0557-devicefarm-ios-simulator/BE-0557-devicefarm-ios-simulator.md)).
3. Runs `simctl privacy reset all`. Neither uninstall nor install touches the permission database.
4. Applies the scenario's `permissions`
   ([BE-0276](../BE-0276-scenario-permission-state/BE-0276-scenario-permission-state.md)).
5. Runs `simctl location clear`. A simulated location outlives the runner
   ([BE-0475](../BE-0475-ios-runner-set-location/BE-0475-ios-runner-set-location.md)).

`clean` does not clear the keychain, the pasteboard, or any other state shared by the
device. `erase` alone does that. The next section separates what `clean` clears from what
merely looks cleared.

### The isolation table

For each row, the probe seeded the item on the leased Simulator, ran the reset, and read it
back.

| State | After `clean` today | After an in-place wipe | Source |
|---|---|---|---|
| Files under `Documents`, `Library`, and `tmp` | Gone | Gone | Measured |
| App launch after a wipe that keeps the container metadata file | Not applicable | Launches | Measured |
| Permission grants | Reset | Reset by the same call | Same call in both |
| Simulated location | Cleared | Cleared by the same call | Same call in both |
| Pasteboard text | **Survives** | Survives | Measured |
| Keychain items of the app | Survive an uninstall on iOS | Survive | Measured |
| App-group files | Gone with the last member | Gone when wiped by path | Measured |
| App-group defaults | Gone with the last member | Gone with the cache flush, otherwise survive | Measured |
| Extension containers | Gone with the app | Gone with the `clean` fallback | Not measured |
| Notification authorization and pending notifications | Gone | **Survives** | Measured |
| The preference daemon's cache of the app's defaults | Gone | Gone with the cache flush, otherwise survives on most rounds | Measured |

The seeded pasteboard text and keychain item were still there after `clean`. Both rows are
leaks that exist today. A scenario that depends on either state
needs `erase` or a step that clears it. This item keeps that contract and does not widen
`data` beyond it. A faster level must leak less than or as much as `clean` does, with one accepted exception:
notification state. The wipe has no supported way to clear it, so `data` stays opt-in and the
reference pages state the exception. The extension containers are still not measured.

The usual way to flush the preference daemon's cache fails. Spawning `killall` inside the
Simulator fails with `ENOENT` on iOS 27.3. `launchctl kill SIGKILL` on
`user/foreground/com.apple.cfprefsd.xpc.daemon` flushes it, and reports exit code 3 when the
daemon is not running, which leaves nothing cached. `launchctl kickstart -k` also flushes it,
but launchd throttles it for seconds.

### Unit 1: the isolation conformance fixture and spike

Write a scenario family and a small probe once. The probe seeds every row of the table and runs the reset under test. It then asserts each row is pristine. Run it under `clean` first to
set the baseline. The leaking rows count as known, and the cleared rows are the bar for
`data`. The spike answers three of the four rows not measured and finds the route to flush
the preference cache. Extension containers stay unmeasured, because an app with extensions
takes the `clean` fallback of unit 3, so no decision rests on that row. No product code
changes before it finishes.

### Unit 2: the data level

Add `data` to the `reinstall` ladder between `overwrite` and `clean`, weakest first.
`overwrite` keeps the data. `data` wipes the data and keeps the binary. `clean` uninstalls.
`erase` wipes the device. The change touches the `Literal` and the ladder in `preconditions.py`. It also touches the JSON Schema and the reference pages.

`with_erase` stays unchanged. `--no-erase` lowers `erase` to `clean`, never to `data`.
`--erase` still raises the level to the top. The scenario's own `subject.reinstall` still
wins over the target's. A scenario that declares `clean` gets a full reinstall even where
the target says `data`. A scenario that tests a first install keeps its full reinstall that way. Android needs no change. Its `start` already runs `pm clear` for every level except `overwrite`. It also uninstalls before every install outside `overwrite`, so `install -r` sees the new APK alone. Android keeps no record of the installed build, so it has no install to skip. On Android, `data` does what `clean` does today.

The new value is configuration under `targets.<name>.subject.reinstall`. Every app reads it the same way. The tool, the drivers, and the runner name no app.

### Unit 3: the in-place wipe

When the level is `data`, the iOS environment takes seven steps:

1. Terminates the app. The resume path does this later today, so the order moves earlier.
2. Installs when the bundle is absent or its digest differs from the last install. The digest skip comes from
   [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md)
   unit 14. A new lease on a device that holds an older build installs over it before the
   wipe.
3. Resolves the data container once per runner with `simctl get_app_container <bundle>
   data`. It keeps the path until the next install, so the steady state pays for no extra
   process.
4. Empties the container's children and keeps the container manager's metadata file. The
   probe kept that file, and the app launched afterwards on every run.
5. Does the same for the app-group containers (`get_app_container <bundle> groups`).
6. Flushes the preference daemon's cache with `launchctl kill SIGKILL` on
   `user/foreground/com.apple.cfprefsd.xpc.daemon`. Exit code 3 counts as success.
7. Runs the permission reset and the location clear as today.

A provisioned app wipes in place. It skips the bundle copy that `_reinstall_provisioned` makes for `clean`. Sometimes the wipe cannot run: a container is missing, a group is unreadable, or the flush
fails. An app that embeds an extension counts too, because extension containers are unmeasured. The environment then falls back to the full `clean` and logs why. The
level never reports success for a reset it did not perform.

### Unit 4: tracking for permissions and location

The environment records one fact per runner. The fact says whether the last scenario could have changed the permissions or the location. Three events set it. They are an `apply_permissions` call, a `setLocation` step, and a system alert. A runner that has run no scenario yet carries it too. The environment skips `privacy reset` and `location clear` when nothing could have changed them. That saves 0.34 seconds.

The rule errs toward resetting. It skips a call when every route that writes the state
passes through something the runner saw. It applies to `clean` and `data` alike, because the
reinstall never touched that state.

### Unit 5: the default

Suppose unit 1 shows that `data` clears every row `clean` clears. A later change in this item then makes `data` the default for a scenario and target that set no value. If any
row fails, `data` stays an opt-in level and the default stays `clean`. The table records the
reason. In both cases `clean` is not redefined.

### Unit 6: documentation

Update the `reinstall` rows in `docs/reference/config.md` and
`docs/reference/platform-support.md`. Update the determinism rule in `docs/concepts.md`. Update the glossary entry **Erase, clean, overwrite** too. Run `make docs-reference`.

### Glossary

- **`data`**, a `subject.reinstall` level. It wipes the app's data containers in place and
  keeps the installed binary. It belongs in `glossary.md`, in the entry **Erase, clean, overwrite**. That entry's name changes to cover four levels.

## Alternatives considered

- **Run the four calls concurrently.** This cuts the wall time but not the work. Issue [#3094](https://github.com/bajutsu-e2e/bajutsu/issues/3094) tracks it. It composes with this item.
- **Make `clean` itself wipe in place.** This changes a documented level for every user at
  once. A scenario that needs a real reinstall would have no way back. A new level lets the
  evidence decide first.
- **Rely on `overwrite` and the digest skip.** `overwrite` keeps the data, so it does not
  isolate.
- **Use `simctl erase`.** It tops the ladder. It shuts the device down, so a warm resume cannot use it.
- **Clone a pristine device per scenario.** A clone clears the device-wide state too. It costs seconds, not tenths of a second.
- **Reset from inside the app.** The runner has its own sandbox. A reset in the app would
  put per-app code into an app-agnostic tool.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1: the isolation conformance fixture and the spike on the rows not measured.
- [x] Unit 2: the `data` level in the config model, schema, and reference.
- [x] Unit 3: the in-place wipe in the iOS environment.
- [ ] Unit 4: tracking for permissions and location.
- [x] Unit 5: the default decision.
- [x] Unit 6: documentation and glossary.

Log:

- 2026-12-15: Proposed, with the measurements above.
- 2026-12-21: Unit 1, part one ([#3259](https://github.com/bajutsu-e2e/bajutsu/pull/3259)): the host-side probe (`make ios-reset-probe`) and the seed-then-check
  scenario family (`demos/showcase/ios/scenarios-reset/`). The spike has not run on a Simulator, so
  unit 1 stays open and no product code has changed. The showcase app declares no app group or
  extension, and the probe cannot seed keychain or notification state, so those rows need a fixture
  app or a manual check.
- 2026-12-28: Unit 1, part two ([#3351](https://github.com/bajutsu-e2e/bajutsu/pull/3351)): `demos/reset-fixture/` seeds and reads the state only an app
  can reach, and the probe now uses it. Six rounds on an iPhone 17 Pro Simulator on iOS 27.3
  gave the table above. Without the cache flush, the app's defaults survived the wipe on 5
  rounds and its group defaults on 6. `data` will ship as an opt-in level with the notification
  exception. Extension containers and the simulated location stay unmeasured, so the `data`
  level will fall back to `clean` for an app with extensions. The scenario family passed under
  `clean`, which sets the baseline.
- 2026-12-28: Units 2, 3, 5, and 6 ([#3357](https://github.com/bajutsu-e2e/bajutsu/pull/3357)): `reinstall: data` ships as an opt-in level, and the default
  stays `clean` because notification state survives the wipe. A member of a device group treats
  `data` as `clean`, so its wipe cannot empty an app group an earlier member shares. The wipe also
  restores `Library/Caches`, `Library/Preferences`, and `SystemData`, which a fresh container has.
  The level saves nothing measurable on the showcase app. With the app padded to 330 MB, its
  install took about 1.2 seconds longer, and that is the part `data` skips. On
  the showcase `modals` scenarios, the runner sometimes lost the relaunched app's accessibility server
  under `data` (`kAXErrorAPIDisabled`), and a screenshot failed the run. About 30 earlier runs
  failed four times, and 20 later runs on an idle host failed none. The cause is not established. Suspecting the preference flush, 20 runs
  skipped it and none failed. The 20 runs with the flush, interleaved with them, did not fail either,
  so the flush is neither confirmed nor ruled out. Respawning the runner after the flush was not tried.

## References

- [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md),
  unit 14: the bundle digest skip, scoped to `overwrite`.
- [BE-0291](../BE-0291-xcuitest-runner-reuse-across-scenarios/BE-0291-xcuitest-runner-reuse-across-scenarios.md):
  runner reuse across scenarios. This item changes its warm resume.
- [BE-0276](../BE-0276-scenario-permission-state/BE-0276-scenario-permission-state.md),
  [BE-0475](../BE-0475-ios-runner-set-location/BE-0475-ios-runner-set-location.md): the
  permission and location state the reset covers.
- [BE-0447](../BE-0447-install-app-step/BE-0447-install-app-step.md): the install step,
  which keeps real installs available.
- [BE-0424](../BE-0424-app-crash-diagnostics/BE-0424-app-crash-diagnostics.md): the launch
  marker a warm resume stamps.
- [BE-0473](../BE-0473-config-run-group-and-interrupts/BE-0473-config-run-group-and-interrupts.md):
  the `reinstall` ladder.
- [BE-0557](../BE-0557-devicefarm-ios-simulator/BE-0557-devicefarm-ios-simulator.md): the
  provisioned-app reinstall.
- [#3094](https://github.com/bajutsu-e2e/bajutsu/issues/3094),
  [#3091](https://github.com/bajutsu-e2e/bajutsu/issues/3091) to
  [#3093](https://github.com/bajutsu-e2e/bajutsu/issues/3093): the issues from the same
  scenario-speed investigation.
