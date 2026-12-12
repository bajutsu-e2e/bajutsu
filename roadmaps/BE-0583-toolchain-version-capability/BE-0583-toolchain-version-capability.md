**English** · [日本語](BE-0583-toolchain-version-capability-ja.md)

# BE-0583 — Gate capabilities on the toolchain and OS version a feature needs

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0583](BE-0583-toolchain-version-capability.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0583%22) |
| Implementing PR | [#2947](https://github.com/bajutsu-e2e/bajutsu/pull/2947) |
| Topic | Driver & backend architecture |
<!-- /BE-METADATA -->

## Introduction

A capability says what a backend can do. It does not say which toolchain or OS version the feature needs. `setLocation` needs iOS 16.4 and a runner built with Xcode 16.3 or later. `openUrl` needs iOS 16.4. Bajutsu learns this when the step runs and fails. Android has the same gap: `selectPhotos` and per-app locales need API level 33.

This item adds the version a feature needs to the capability model. It checks the Mac and runner versions before any device work. It checks the device's version against the declared range there too. It checks the device itself once the pool hands one out. Bajutsu reads the Xcode and Simulator SDK on the Mac. It takes the Xcode that built the runner from the runner's own record. It reads the device's iOS version or API level.

One table holds one floor per capability. It replaces the floors now scattered across constants and literals. A scenario that needs a missing feature fails in preflight. The reason names the floor and the version found.

The scope is the iOS toolchain table and the Android API-level table, merged into one floor table. Routing a job to a worker by Xcode version is a follow-up item.

## Motivation

The checks in place answer other questions. The preflight capability check ([BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md)) asks whether the driver offers a capability. The worker capability ([BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md)) asks whether the operating system can run the driver. No check asks whether the installed tools are new enough for the feature.

The gap shows in three places on iOS:

- `setLocation` and `openUrl` fail at run time below iOS 16.4. A comment in `backends.py` says the real-device set still advertises `setLocation` below that floor. Nothing there knows the device's iOS version.
- A runner whose toolchain is older than Swift 6.1 compiles `setLocation` out. The cause is `#if compiler(>=6.1)` in `XcuitestElementProvider.swift`. The runner then answers `unsupported`. The driver reports "Xcode 16.3" as the floor. The installed Xcode can be newer than the one that built the runner. Its version alone cannot answer.
- `bajutsu doctor` reads the Xcode and Simulator SDK on the Mac. It uses them to warn about a mismatch with the bundled runner ([BE-0292](../BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner.md)). Preflight never sees those values.

Android has the same gap on the device axis. Two floors live in separate constants. They cover the photo picker (API 33) and per-app locales (API 33). A declared `apiLevel` range gates the locale floor in `preconditions.py` ([BE-0478](../BE-0478-android-device-control-parity/BE-0478-android-device-control-parity.md)). The step checks the photo picker floor when it runs. Each floor arrived on its own. Each one sits in a different place and applies at a different time.

A survey of the Android tools found little to add on the computer side. The platform-tools documentation calls `adb` backward compatible. Two features need a newer `adb`: `install --incremental` and `pair` (both from adb 30). Bajutsu uses neither. The emulator is the exception. An API 34 system image needs emulator 32 or later. An old emulator cannot start a new image.

One outcome shows whether the item worked. Take a Mac whose runner came from an Xcode older than the `setLocation` floor. `bajutsu run` of a scenario with a `setLocation` step then fails in preflight. It fails before Bajutsu takes any device. The reason names the capability, the floor, and the version found. An Android target whose `apiLevel` admits a level below 33 fails the same way on a `selectPhotos` step. Scenarios that need no such feature run as before.

## Detailed design

### Three version axes

A feature can depend on three versions. They differ in source and in when Bajutsu can know them.

| Axis | Examples | Known when |
|---|---|---|
| Toolchain on the Mac | Xcode, Simulator SDK | Before a device is chosen |
| Runner build | The Xcode that built the runner | Before a device is chosen |
| Device OS | iOS runtime, Android API level | After a device is chosen, or from the declared range |

The first two answer before a device exists. `capabilities_for_run` can narrow the capability set by them. The device axis cannot work that way. No config field carries the device's version at that point. [BE-0475](../BE-0475-ios-runner-set-location/BE-0475-ios-runner-set-location.md) records the same limit. The design checks the device axis twice. The first check uses the declared range, when the config names one. The second uses the facts read after the pool hands out a device.

### Unit 1: Read the toolchain facts

A pure reader produces `ToolchainFacts`. It holds the Xcode version, its build number, and the Simulator SDK version. It parses `xcodebuild -version` and `xcrun --sdk iphonesimulator --show-sdk-version`. The caller injects the function that runs them. It reuses `Version` from `devices/version.py`. Without Xcode, it returns no facts and never a guess. Each probe spawns a process. One run reads the facts once. It hands them to every caller of `capabilities_for_run`. Lint (`target_lint.py`) and record (`record/cli.py`) call that function too. Lint must stay pure, so both pass no facts and read the set that nothing narrowed. A passing lint then stops predicting a passing preflight for a capability the toolchain gates. Unit 6 records that limit on the page that states lint's agreement with the run.

`doctor` already runs the same two commands (`_host_toolchain`). This unit moves that probe into the capability layer, and `doctor` calls it from there.

Two details are not verified yet. One is the output format of `xcodebuild -version`. The other is how beta and release-candidate builds spell their versions. A measurement on a Mac settles both before the parser takes its final form. The parser's tests use the measured strings.

### Unit 2: One table of floors

The table maps a capability token to the versions it needs. A row maps an axis name to the lowest version on that axis. An axis the row omits puts no constraint on it. Three axes exist today: Xcode, iOS runtime, and Android API level. A later backend adds its own axis as a row value, not as a column on every row. The table is pure data. Preflight, the run, and `doctor` all read it, as they read the settings table ([BE-0467](../BE-0467-environment-specific-settings/BE-0467-environment-specific-settings.md)).

The table takes over these floors from the code:

- the iOS 16.4 floor for `openUrl` and `setLocation`;
- the Xcode 16.3 floor for `setLocation`;
- the Android photo picker and per-app locale floors, including the second locale copy.

Today the iOS floors appear in comments and messages. The runner's `#available` and `#if compiler` guards stay as the run-time backstop.

A row enters the table with evidence. The evidence is a vendor document, or a measurement on a real machine whose source a comment cites. The survey behind this item confirmed these floors:

- Apple: `simctl push`, `privacy`, and `keychain` (Xcode 11.4), and `simctl location` (Xcode 14);
- Android emulator: the API 33 and API 34 system images.

The survey could not confirm the `XCUIDevice.location` floor. Apple's documentation gives iOS 16.4. The code's "Xcode 16.3" may come from XCUIAutomation becoming its own framework. It may not come from the API itself. Unit 2 starts with a measurement pass on a Mac. Until it finishes, the first `setLocation` row keeps the floor the code uses today.

### Unit 3: Narrow by the toolchain and the runner build

`capabilities_for_run` removes a capability when the environment misses its Xcode floor. Removal alone drops the reason. The set is a `frozenset[str]`, and `unsupported()` words every reason from its own table. Preflight could then name the missing token and nothing else. The narrowing needs a second output that reports each dropped capability beside the set. The report carries the floor and the version found. Preflight words the Unit 6 reason from it. Two facts feed the check:

- the Xcode on the Mac, for capabilities that its own tools provide (the `simctl` operations);
- the Xcode that built the runner, for capabilities the runner compiles in (`setLocation`).

The runner's toolchain depends on which runner will run:

- A current bundled runner has `build-info.json`. A wheel install has one, and so does a checkout whose bundle matches its sources. `make runner-bundle` writes the Xcode and SDK into it.
- A stale bundle in a checkout is rebuilt before the run, by the Xcode on the Mac. Its toolchain is that Xcode, not the one `build-info.json` records. The staleness check `doctor` already runs tells the two cases apart.
- The Xcode on the Mac builds a device runner from source. The cache key hashes `xcode_version`. A cached build matches that Xcode, and a mismatch rebuilds it.
- A runner named by `xcuitest.testRunner` has no record, so its toolchain is unknown.

An unknown version never narrows the set. The set stays unchanged, and the step's own run-time check stays as the backstop. A refusal always rests on a measured fact, never on a guess. This keeps prime directive 2.

### Unit 4: Check the device axis

Two checks cover the device's iOS version and API level.

- **Declared range**: `runsOn.ios.os` or `runsOn.android.apiLevel` may admit a version below a floor. Preflight then fails and tells the user to narrow the range. This generalizes `_app_locale_api_problem`, which covers the Android locale alone.
- **Acquired device**: a run with `runsOn` conditions already reads the pool device's version (`DeviceFacts`). Without conditions the version stays unknown, and the run skips this check. Before the first step, the run checks every needed capability against that version. The message matches the preflight message.

The second check closes the gap that [BE-0475](../BE-0475-ios-runner-set-location/BE-0475-ios-runner-set-location.md) accepted as an exception. That exception broke the rule that an advertised capability never raises `UnsupportedAction`. The step-level `UnsupportedAction` stays as the last backstop.

### Unit 5: The emulator floor

`doctor` gets a second, separate table. It maps a system-image API level to the emulator version that can start it. Its rows come from the Android documentation (API 33 and 34 so far). The check reads `emulator -version` and the API level of each installed Android Virtual Device. It reports an image the installed emulator cannot start, and names the emulator version to install.

The floor is not a capability. It depends on the image, not on a step, so it stays out of the floor table. Bajutsu never starts an emulator, and `adb` drives one that already runs. A run-time check would add nothing.

An image with no confirmed floor adds no row. A gap in the table never blocks a run.

`adb` gets no floor. The documentation calls it backward compatible, and Bajutsu uses no feature that needs a newer one.

### Unit 6: Reasons, `doctor`, and documentation

The preflight reason keeps the form of [BE-0082](../BE-0082-capability-preflight-check/BE-0082-capability-preflight-check.md). It adds the floor and the version found. Example: `setLocation needs Xcode 16.3 or later; the runner was built with Xcode 16.2`. The reason names the axis. The reader can then tell whether to update Xcode, rebuild the runner, or pick a newer device.

`doctor` prints the toolchain facts. It folds the bundled-runner mismatch note into the same table. The docs pages that state the behavior change in the same commit. The page that states lint's agreement with the run names the limit for toolchain-gated capabilities. `make docs-reference` regenerates the reference.

### Out of scope

Routing a job to a worker by Xcode version is out of scope. Routing tokens match by equality. A floor needs a token for every major version up to the worker's own. [BE-0166](../BE-0166-capability-routed-queues/BE-0166-capability-routed-queues.md) and [BE-0467](../BE-0467-environment-specific-settings/BE-0467-environment-specific-settings.md) can take that on later. The floor table becomes the one source the tokens derive from.

## Alternatives considered

**Probe the feature.** `xcrun simctl help <subcommand>` shows whether a subcommand exists. A probe costs one process per check. It cannot see a compile-time floor such as the runner's `#if compiler(>=6.1)`. It says nothing about a device's iOS version. The Unit 2 measurement pass can still use a probe to confirm a table row.

**Declare the Xcode version in `worker.yaml`.** [BE-0450](../BE-0450-worker-capability/BE-0450-worker-capability.md) limits that file to facts no probe can answer. A probe answers the Xcode version. A declaration could drift from the machine.

**Advertise a token such as `xcode16` now.** A floor needs every major version up to the worker's own. The per-step narrowing in this item already covers one machine. The token is a later step that builds on the table.

**Leave the error at run time.** This is today's behavior. The user pays for a device lease and a runner spawn. Then the user learns that the scenario could never run.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1: Read the toolchain facts
- [x] Unit 2: One table of floors, with a measurement pass on a Mac
- [x] Unit 3: Narrow by the toolchain and the runner build
- [x] Unit 4: Check the device axis (declared range and acquired device)
- [x] Unit 5: The emulator floor
- [x] Unit 6: Reasons, `doctor`, and documentation

Log:

- [#2947](https://github.com/bajutsu-e2e/bajutsu/pull/2947) — Units 1–6. `bajutsu/common/devices/toolchain.py` reads the Xcode and Simulator SDK through an
  injected probe, and `doctor` now reads them through it. `version_floors.py` holds one floor table for
  `openUrl`, `setLocation`, `push`, `clearKeychain`, `selectPhotos`, and the per-app locale, and the adb
  driver, the adb layer, and the locale precondition read it instead of their own constants. A run
  narrows the capability set by the Mac's Xcode and the runner's build, checks the declared `runsOn`
  range, and checks the leased device before its first step; each reason names the floor and the version
  found. `doctor` prints the toolchain facts and reports an installed AVD the emulator cannot start.
  Deviations from the design: the table has two Xcode axes (`hostXcode`, `runnerXcode`) because the
  source differs by feature, the emulator table holds only the confirmed API 34 row, and `doctor`
  prints the toolchain facts beside the bundled-runner mismatch note instead of folding the two into
  one table. The `setLocation` iOS and runner floors bind a real device only, because a Simulator
  falls back to `simctl location`, which carries its own Xcode 14 floor. The
  measurement pass read the `ios(16.4)` annotations on `XCUIDevice.location` and
  `XCUIApplication.openURL` in the Xcode 27.2 SDK headers. The Xcode 16.3 floor stays tied to the
  runner's `#if compiler(>=6.1)` guard, which the headers do not show.

## References

- Apple, [Xcode release notes](https://developer.apple.com/documentation/xcode-release-notes): the pages from Xcode 11.4 through 26.
- Android, [Platform-tools release notes](https://developer.android.com/tools/releases/platform-tools) and [Emulator release notes](https://developer.android.com/studio/releases/emulator).
- Android, [Android Gradle plugin release notes](https://developer.android.com/build/releases/gradle-plugin): the compileSdk and JDK pairing.