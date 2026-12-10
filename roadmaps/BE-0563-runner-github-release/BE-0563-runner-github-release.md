**English** · [日本語](BE-0563-runner-github-release-ja.md)

# BE-0563 — Publish the iOS and Android runners in one GitHub Release

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0563](BE-0563-runner-github-release.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0563") |
| Implementing PR | [#2795](https://github.com/bajutsu-e2e/bajutsu/pull/2795) (units 1, 2), [#2797](https://github.com/bajutsu-e2e/bajutsu/pull/2797) (units 3, 4, 5), [#2801](https://github.com/bajutsu-e2e/bajutsu/pull/2801) (unit 6), [#2811](https://github.com/bajutsu-e2e/bajutsu/pull/2811) (iOS startup ceiling), [#2816](https://github.com/bajutsu-e2e/bajutsu/pull/2816) (units 6, 7), [#2817](https://github.com/bajutsu-e2e/bajutsu/pull/2817) (download run), [#2842](https://github.com/bajutsu-e2e/bajutsu/pull/2842) (tag format) |
| Topic | CI / build infrastructure |
<!-- /BE-METADATA -->

## Introduction

We publish the prebuilt on-device runners for iOS and Android in one GitHub Release. A runner is the
program on the device through which Bajutsu drives an app. When a change to either runner merges into `main`, a workflow creates a new release.
Users download an archive, unpack it, and name it in
their config.

| Platform | Runner | Config key |
|---|---|---|
| iOS Simulator | the XCUITest test bundle | `driver.runner.testRunner` (exists) |
| Android | the resident UI Automator server, two app files | `driver.runner.apkDir` (new) |

## Motivation

Today a user who wants a runner must build it from a checkout of this repository. The iOS build needs
Xcode and XcodeGen, a generator for Xcode project files. The Android build needs the Android Software
Development Kit (SDK) and Gradle. Neither runner depends on the app under test. Every user repeats a
build whose input is the same.

A Bajutsu package can already carry the iOS runner inside it
([BE-0292](../BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner.md)). The repository
has no release workflow and no GitHub Release, so no such package reaches a user. The Android side is
narrower still. Its two app files use the Android Package Kit (APK) format. Bajutsu looks for them in one place
alone — the build output of a checkout.

After this change, a merged runner change shows up as a new entry on the Releases page. A user can
then run a scenario on either platform without building a runner.

## Detailed design

The work has three parts:

- a compatibility check between Bajutsu and a runner
- a new config key for Android
- a release workflow

### Compatibility check between Bajutsu and a runner

A downloaded runner can come from a different commit than the user's Bajutsu. Bajutsu and a runner
talk over local HTTP, and nothing today checks that the two sides agree.

Each platform gets a protocol number. The number is an integer that rises when the two sides stop
being compatible.

| Side | Where the number lives |
|---|---|
| Bajutsu | one constant per platform |
| iOS runner | a new `protocol` field in the answer to `GET /health` |
| Android server | a new `GET /health` that answers with the same field |

Bajutsu reads the number once, when the runner becomes ready, and requires an exact match. A
different or missing number stops the run. The error names both numbers. It tells the user to rebuild
the runner or download a matching one.

The check applies to every runner, whether downloaded or built locally. On Android, a mismatch does
not fall back to `uiautomator dump`. `BAJUTSU_ADB_RESIDENT=0` still turns the resident server off.

The fast gate guards the number in two ways:

- The Python constant for iOS must equal the Swift one. The Python constant for Android must equal
  the Kotlin one.
- A test pins a hash of the iOS contract file, `openapi.yaml`. A contract edit then forces the author
  to decide whether the number rises.

Android has no contract file, so reviewers watch for a missing increase there.

### Config key for the Android runner

`driver.runner.apkDir` names a directory that holds `server-debug.apk` and
`server-debug-androidTest.apk`. A relative path resolves against the config file, as `testRunner`
does ([BE-0242](../BE-0242-config-relative-path-resolution/BE-0242-config-relative-path-resolution.md)).

| Setting | Behavior |
|---|---|
| `apkDir` unset | unchanged: the build output of a checkout, when present |
| `apkDir` set, both files present | Bajutsu installs those two files |
| `apkDir` set, a file missing | the run stops with an error that names the file |
| `BAJUTSU_ADB_RESIDENT=0` | the resident server stays off, whatever `apkDir` says |

A missing file stops the run, since the user asked for this runner by name. Bajutsu could instead
read the screen with `uiautomator dump`, the slower built-in tool. Doing so without a word would hide
the mistake.

### Trigger

We add one workflow, `.github/workflows/runner-release.yml`. It runs on a push to `main` that touches
a runner source:

| Platform | Runner sources |
|---|---|
| iOS | `Package.swift`, `Package.resolved` |
| iOS | `BajutsuKit/Runner/project.yml`, `BajutsuKit/Runner/Host/`, `BajutsuKit/Runner/Sources/` |
| iOS | `BajutsuKit/Sources/`, except `BajutsuKit/Sources/BajutsuKit/` |
| Android | `BajutsuAndroidUIAutomatorServer/`, except its Markdown files |

Two libraries live inside the app under test: `BajutsuKit/Sources/BajutsuKit/` and `BajutsuAndroid/`.
A change to either one does not trigger a release.

The iOS list starts from `HASH_SOURCE_PATHS`, the runner sources that [BE-0292](../BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner.md) hashes. It adds
`Package.resolved` and drops the in-app library. A new runner dependency under `BajutsuKit/Sources/`
needs no edit to the list.

### Building the updated runner alone

The workflow compares each runner with the previous runner release. It builds a runner whose sources
or toolchain changed. It copies the other archive without building it. Every release still holds both
archives.

A new script, `scripts/runner_release.py`, makes the decision:

1. Compute a hash of the runner sources for each platform.
2. Read `bajutsu-runner-manifest.json` from the newest release whose tag starts with `runner-`.
3. Read the toolchain versions of the current job image.
4. Build a platform where the hash or a version differs, and copy one where both match.

We compare with the previous release, not with the files in the push. Suppose an iOS build breaks and
an Android change merges next. The iOS hash still differs, so that run builds iOS again.

The toolchain versions are these:

| Platform | Compared versions |
|---|---|
| iOS | Xcode build version, Simulator SDK version |
| Android | major version of the Java Development Kit (JDK) |

GitHub moves its machine images to a newer Xcode on its own schedule. A copied archive would
otherwise stay on the old one indefinitely. Gradle and its plugins need no entry, since the sources
pin them. Each run now starts the macOS job to read the versions, even for an Android change alone.

| Case | Result |
|---|---|
| No earlier runner release | both are built |
| No hash and no version differs | no release |
| The earlier archive is missing or fails its checksum | that platform is built |

A manual `workflow_dispatch` on `main` takes the platforms to rebuild. A new machine image starts no
run by itself. A maintainer who needs a rebuild at once uses this entry.

The fast gate tests the script. One test checks that the path filter matches the source lists in the
script. Another test derives the iOS list from `HASH_SOURCE_PATHS`. It adds `Package.resolved` and
removes `BajutsuKit/Sources/BajutsuKit/`. The two definitions then cannot drift apart.

### Archives

Both archives follow one naming rule, `bajutsu-runner-<platform>-<commit date>-<short commit>.zip`.
The date and the commit are those of the build. A copied archive keeps its name, so the two names in
one release may differ.

| Asset | Content |
|---|---|
| `bajutsu-runner-ios-simulator-<date>-<commit>.zip` | `.xctestrun`, test bundles, `build-info.json` |
| `bajutsu-runner-android-<date>-<commit>.zip` | the two APK files |

Each archive unpacks into `bajutsu-runner-<platform>/`, without the date or the commit. The path in a
user's config then stays the same across updates.

Each archive comes with a checksum file, named by appending `.sha256`. A `make` target per platform
produces the archive. A developer can reproduce one locally. The iOS one wraps `make runner-bundle` and ships
the `build-info.json` that it writes. The iOS target uses `ditto`, which keeps
symbolic links and executable bits.

The build signs the APK files with a debug key that differs between builds. Bajutsu already removes an
older server before installing. A changed key does not block an upgrade.

The iOS target builds for Apple silicon (`arm64`) alone, since we do not support Intel Macs.

### Verification before publishing

A job that builds a runner unpacks its own archive. It then runs a scenario through that platform's
config key, `testRunner` or `apkDir`. A copied archive passed this check in the run that built it.

| Job | Machine | Scenario |
|---|---|---|
| iOS | macOS with a Simulator | the showcase smoke scenario |
| Android | Linux with an emulator | `demos/showcase/scenarios/text_entry_android.yaml` |

The Android scenario types text that `adb shell input text` cannot carry. Such text needs the
resident server. A broken APK cannot pass by way of `uiautomator dump`.

### Release

A last job creates the release with the `gh` command. It runs when each platform job has passed or has nothing to build. The
`contents: write` permission belongs to this job alone.

| Property | Value |
|---|---|
| Tag | `runner-<commit date>-<short commit>` |
| Latest flag | off, so a later release of Bajutsu itself keeps that place |
| Assets | both archives, their checksums, and `bajutsu-runner-manifest.json` |
| Notes | config keys, protocol numbers, and whether each platform was built or copied |
| Existing tag | the job replaces that release, since it builds only when a platform changed |

The manifest has one entry per platform. It records the file name, source hash, and source commit.
It also records the toolchain versions and the protocol number.
A copied archive keeps the entry from its own build.

The runs share one concurrency group, so each run reads a finished previous release. A newer run
replaces a waiting one. The newer run builds from the later commit, which contains the earlier change.

A platform job that does not pass stops the whole release. A fix for the other platform waits until
both pass.

### Documentation

The download route goes into the iOS getting-started page and the Android server's README. Both
languages gain it. The configuration reference gains `driver.runner.apkDir`. We also try a browser
download on a second Mac. macOS may quarantine the downloaded files. In that case, the text gives the
command that lifts the quarantine.

### Out of scope

- A runner for a real iPhone or iPad, which each user must sign with their own Apple Developer team
- Automatic download by Bajutsu
- Builds for more than one Xcode version
- Support for Intel Macs
- A release of the Bajutsu Python package, and any versioning method for it

## Alternatives considered

| Alternative | Why not now |
|---|---|
| An environment variable for the APK directory | Splits runner settings across two places |
| Users copy APK files into the checkout path | Still requires a checkout |
| One release per platform | Users would match two entries by hand |
| Bajutsu downloads the runners itself | Adds a network path and integrity checks to a run |
| Attach a wheel that carries the runners | Needs a versioning method the repository lacks |
| One rolling `runner-latest` release | A user cannot return to an earlier runner |
| An archive per Xcode version | Multiplies macOS job time and ships unverified builds |
| Build both runners on every run | Spends macOS time on an unchanged runner |
| Release the updated archive alone | A user would search older releases for the other |
| Document which release to pick, with no check | A wrong pick would surface as unclear errors |
| Release the passing platform, copy the other | A release would hold a runner behind `main` |
| Publish right after the build | An archive that breaks on unpacking would reach users |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Compatibility check on both platforms, with tests
- [x] Config key `driver.runner.apkDir`, with tests
- [x] Archive targets for both platforms
- [x] `scripts/runner_release.py` and its fast-gate tests
- [x] Workflow: trigger, two build-and-verify jobs, and the release job
- [x] Documentation in both languages, including the browser download check
- [x] First release confirmed on the Releases page

Log:

- [#2795](https://github.com/bajutsu-e2e/bajutsu/pull/2795) — units 1 and 2: both runners state protocol number 1 in `GET /health`. A run stops on any other
  answer. `driver.runner.apkDir` names a prebuilt Android runner.
- [#2797](https://github.com/bajutsu-e2e/bajutsu/pull/2797) — units 3 to 5: one `make` target per platform builds an archive.
  `scripts/runner_release.py` builds or copies each platform. `runner-release.yml` publishes both.
  No release exists yet.
- [#2801](https://github.com/bajutsu-e2e/bajutsu/pull/2801): unit 6, the download steps in both languages. The browser download check waits for the
  first release, so the unit stays open.
- [#2811](https://github.com/bajutsu-e2e/bajutsu/pull/2811): the first run published nothing, because the iOS check timed out waiting for a cold
  runner. The iOS job now waits up to 300 seconds, as the on-device tests do.
- [#2816](https://github.com/bajutsu-e2e/bajutsu/pull/2816): units 6 and 7. The first release, `runner-20261207-2847d758b-2`, is on the Releases page
  with both archives. We downloaded the iOS archive with a browser on a Mac that had not built it.
  macOS quarantined the archive and the unpacked files. With Xcode 27.0 and an iOS 27.0 Simulator,
  the runner still started and reported protocol number 1. We started it with `xcodebuild
  test-without-building`, not `bajutsu run`: the leased Simulator was in a device set that Bajutsu
  cannot address. No `bajutsu run` has therefore used a browser-downloaded runner. The documents keep
  the command that lifts the quarantine, for a Mac where macOS blocks the runner.
- [#2817](https://github.com/bajutsu-e2e/bajutsu/pull/2817): a `bajutsu run` has now used a browser-downloaded runner. The showcase smoke
  scenario passed through the Safari-downloaded iOS archive with the quarantine attribute left in
  place (Xcode 27.0, iOS 27.0 Simulator). Temporary `xcrun` and `xcodebuild` wrappers, outside the
  repository, pointed Bajutsu at the leased Simulator's device set.
- [#2842](https://github.com/bajutsu-e2e/bajutsu/pull/2842): dropped the run number from the tag, since the commit already makes it
  unique and the newest release is chosen by `publishedAt`. A rebuild of an already-released commit
  now replaces that release instead of publishing a second one.

## References

- [BE-0245](../BE-0245-adb-resident-uiautomator-server/BE-0245-adb-resident-uiautomator-server.md):
  the resident UI Automator server
- [BE-0292](../BE-0292-xcuitest-bundled-runner/BE-0292-xcuitest-bundled-runner.md): the bundled iOS
  runner and `build-info.json`
- [BE-0456](../BE-0456-runner-device-signing-build/BE-0456-runner-device-signing-build.md): the
  signed build for a real iOS device
