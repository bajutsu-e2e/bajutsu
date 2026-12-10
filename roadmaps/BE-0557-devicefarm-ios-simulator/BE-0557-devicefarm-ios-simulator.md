**English** · [日本語](BE-0557-devicefarm-ios-simulator-ja.md)

# BE-0557 — Run iOS scenarios on AWS Device Farm's iOS Simulators

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0557](BE-0557-devicefarm-ios-simulator.md) |
| Author | [@paihu](https://github.com/paihu) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0557") |
| Implementing PR | [#2755](https://github.com/bajutsu-e2e/bajutsu/pull/2755) (units 4, 5), [#2758](https://github.com/bajutsu-e2e/bajutsu/pull/2758) (units 1, 2, 3), [#2763](https://github.com/bajutsu-e2e/bajutsu/pull/2763) (units 6, 7, 8) |
| Topic | Device-cloud execution |
<!-- /BE-METADATA -->

## Introduction

On 2026-11-25, Amazon Web Services (AWS) Device Farm began to offer iOS Simulators. A run reserves
a Simulator through the same APIs, test types, and test spec as a physical device. Bajutsu's
Device Farm route for iOS reserves physical iPhones alone. That route needs a signed XCUITest
runner. It also needs an `.ipa` that Device Farm re-signs for the reserved device.

This item lets an iOS [target](../../docs/reference/glossary.md) run on a Device Farm
Simulator when its `runsOn.ios.kind` is `simulator`. Both entry points gain the route:

- the submitter script, `scripts/devicefarm_submit.py`
- the serve fan-out through a Device Farm worker

The run uploads an unsigned Simulator build of the app and of the runner. No Apple signing
identity takes part anywhere on the path.

## Motivation

Today an iOS run on Device Farm first needs two signed artifacts. The app `.ipa` must install on
a physical iPhone. The runner needs a development signature
([BE-0288](../BE-0288-ios-device-signing-batch-build/BE-0288-ios-device-signing-batch-build.md),
[BE-0456](../BE-0456-runner-device-signing-build/BE-0456-runner-device-signing-build.md)).
Signing needs an Apple developer certificate and a provisioning profile in the build environment.
Teams often keep those secrets off their pull-request CI.

The physical route also carries the effects of real hardware:

- The re-sign drops entitlements such as Push and App Groups.
- The preflight skips any scenario that uses a `simctl`-backed step.
- The runner and the app reach the test machine through a usbmuxd bridge.

A Simulator run sidesteps all three effects. Device Farm does not re-sign a Simulator build, so the
build needs no signature. A Simulator shares the network stack of the machine it runs on, as a
local Simulator does. Device Farm also reports that a Simulator on the latest iOS starts in under
30 seconds. A Simulator thus suits a quick check on every pull request. The physical route stays
the one for regression and release runs.

The change shows its effect in two observable ways:

- An operator with no Apple signing identity runs a showcase scenario on a Device Farm Simulator.
  The package carries no signing file. The verdict comes from Bajutsu's own manifest.
- An operator dispatches the manual Device Farm workflow for a pull-request branch. With a
  Simulator device pool, the workflow returns a verdict and needs no signing secret.

## Detailed design

The design keeps one rule from the existing route: the target's config decides where a run lands.
The tool stays app-agnostic. The deciding key is `runsOn.ios.kind`. That key already picks the
XCUITest destination, a Simulator or a physical device. The units below are mutually exclusive and
together cover the change.

### 1. Device selection follows the target's kind

Device Farm marks each device with a `DEVICE_TYPE` attribute, `VIRTUAL` or `PHYSICAL`. A device
pool or a run cannot mix the two. The serve path reserves its device through a
`deviceSelectionConfiguration`. Today that selection filters on `PLATFORM` alone. The filter
gains a `DEVICE_TYPE` clause derived from the target's kind:

| `runsOn.ios.kind` | `DEVICE_TYPE` filter |
|---|---|
| `simulator`, or omitted | `VIRTUAL` |
| `device` | `PHYSICAL` |
| a list, or `any` | refused before submit |

An omitted kind means `simulator` everywhere else in Bajutsu, and the table keeps that meaning. A
job reserves one device of one type. The worker thus refuses a list or `any` before it uploads
anything. The refusal names the field, as the worker's check for `runsOn` conditions does.
The selection still leaves the model and the OS version to Device Farm, as it does today.

The submitter takes a device pool Amazon Resource Name (ARN) rather than a selection. It reads the
pool's rules before upload. When the pool's device type disagrees with the target's kind, the
submitter refuses the run. A mismatch would otherwise surface late, as an `xcodebuild` destination
error.

A pool's rules often name no `DEVICE_TYPE`. A static list of device ARNs, or a `PLATFORM` rule alone,
is common. The submitter then resolves the pool's devices and reads their `DEVICE_TYPE`. If the type
stays undecidable, the submitter does not refuse the run. It proceeds as it does today, so the
physical showcase route keeps working, and a mismatch there still surfaces late. The check refuses
only on a type it has read.

Android selection keeps its `PLATFORM` filter alone for now. Whether that filter can match an
Android emulator is an open question in unit 6. A match would add a fixed `PHYSICAL` clause, since a
Device Farm Android target sets `kind: device`. Android emulators belong to a follow-up item.

### 2. The test spec pins the Simulator test host

A spec picks the test host, the macOS machine that runs the tests, through its top-level
`ios_test_host` key. As of 2026-12, Device Farm runs iOS Simulators on the `macos_tahoe` host alone,
and its [iOS custom host guide](https://docs.aws.amazon.com/devicefarm/latest/developerguide/custom-test-environments-hosts-ios.html) tells a Simulator run to name that host explicitly. The
guide's `default` mapping has no Simulator row, so the rendered spec for a Simulator run pins
`ios_test_host: macos_tahoe`. That spec changes in two places:

| Spec part | Physical route | Simulator route |
|---|---|---|
| Test host | omitted, so Device Farm falls back to a legacy host | `ios_test_host: macos_tahoe` |
| `pre_test` probe | `xcrun xctrace list devices` | a `simctl` listing of booted devices |

Whether `default` could replace the pin is an open question in unit 6. A positive answer lets the
renderer drop the pin and leave the host to Device Farm, as the physical route will.

The run command keeps `--backend xcuitest` and `--udid "$DEVICEFARM_DEVICE_UDID"`. The physical
route's spec keeps its current shape here. Its own move to `default` is tracked in
[#2740](https://github.com/bajutsu-e2e/bajutsu/issues/2740).

### 3. The package carries a Simulator runner

The worker keeps the `XCTEST_UI` test type and the package layout of
[BE-0465](../BE-0465-serve-ui-device-farm-fan-out/BE-0465-serve-ui-device-farm-fan-out.md). The
runner app sits at the package root. Bajutsu and the job's bundle sit in the `bajutsu-package/`
directory. Before the run, the spec copies the runner Device Farm extracted at the package root
to the target's runner path. Device Farm accepts a Simulator runner in an `XCTEST_UI` package. It
skips the re-sign for a Simulator, so the copy step works unchanged.

Two artifacts change for a Simulator target:

| Artifact | Physical route | Simulator route |
|---|---|---|
| Runner | `runner-build-device`, signed | `runner-build`, unsigned, arm64 |
| App upload | device `.ipa`, re-signed | Simulator `.app` inside an `.ipa` |

The Simulator `.ipa` holds the app at `Payload/<name>.app`. Both builds must include arm64,
the architecture of `macos_tahoe`. The pinned host makes x86_64 unnecessary. The showcase demo gains two pieces:

- a make target that builds the Simulator `.ipa`
- a Device Farm config whose target sets `kind: simulator`

A worker reuses an app upload across jobs that share a compatibility key
([BE-0484](../BE-0484-job-group-lease/BE-0484-job-group-lease.md)). The key already separates
the kinds: `_compat_key` hashes the config text and the target, and `runsOn.ios.kind` lives in that
config. A worker therefore never hands a Simulator build to a physical job, nor the reverse.

### 4. The Simulator route honors the provider's readiness report

The `devicefarm-host` device provider reports the reserved device as booted with the app in place.
Today the Android environment alone reads that report. The XCUITest environment skips its bring-up
for a physical device, whatever the provider reports. On a Simulator, the bring-up does the
following:

- boots the Simulator and pins its locale
- installs `subject.path`, and resets or applies permissions
- may erase, shut down, or replace a degraded Simulator during recovery

On Device Farm, the package leaves the app out, so the install alone would stop the run. The
XCUITest environment thus gains the readiness report, as the Android environment has it:

| Report field | Effect on a Simulator |
|---|---|
| `boot_ready` | no boot and no locale pin |
| `app_preinstalled` | no install of `subject.path` |

Under that report, the run never erases, shuts down, or replaces the Simulator that Device Farm
manages. A recovery step that would need one of those actions ends the run as an infrastructure
fault instead.

A Simulator shares the network stack of its machine. The runner channel and the in-app responders
reach Bajutsu over loopback, as on a local Simulator. Neither the usbmuxd bridge nor the exchanged
address applies. `bajutsu doctor --environment-only` runs its Simulator checks, not the device ones.

### 5. Only verified capabilities are advertised

On a local Simulator, the XCUITest backend advertises `simctl`-backed device control and permission
grants. A `simctl` refusal mid-run would break a step late, against determinism first. So on a
Device Farm Simulator, the `devicefarm-host` environment advertises only what the proof of
concept verified on the host, and narrows the rest. The preflight skips a scenario that uses a narrowed capability,
with a clear reason, before any device work.

The proof of concept ran the showcase suite that `make run-swiftui` runs, plus its four
system-alert scenarios, and settled every capability those scenarios reach:

| Capability | On a Device Farm Simulator | Evidence |
|---|---|---|
| `deviceControl.setLocation` | advertised | the step passed |
| permission grants | advertised | the permission scenarios passed |
| `deviceControl.push` | advertised | the push and banner scenarios passed |
| `deviceControl.statusBar` | advertised | `simctl status_bar` worked when called directly, and no showcase scenario uses it |
| `video`, `appTrace`, `deviceLog` | advertised | the evidence scenario and about 25 passing scenarios |
| `deviceControl.clipboard` | narrowed | `simctl pbcopy` crashed with `SIGSEGV` on the host |
| `deviceControl.background`, `deviceControl.foreground`, `deviceControl.clearKeychain` | narrowed | not yet tried, since no scenario in this lane uses them |

A crash report is detected, but the host yields no `.ips` file. The run falls back to the
unified log for the crash evidence. A later item lifts the narrowing for one capability once a
manual run shows it works.

### 6. The proof of concept's findings, and two open questions

A manual proof of concept ran on 2026-12-01. An unsigned showcase build passed `firstlook.yaml` on a
Device Farm iPhone 16 Simulator, and the manifest Bajutsu wrote on the test machine gave the
verdict. That run, together with the capability sweep in unit 5, settled the facts the documentation left
open for iOS:

| Question | Finding | What it settles |
|---|---|---|
| Whether Device Farm boots the Simulator and installs the app before `pre_test` | yes | the lifecycle in unit 4 |
| Whether `$DEVICEFARM_DEVICE_UDID` names the Simulator | yes | the run command in unit 2 |
| Whether the spec can call `xcrun simctl` | yes, except `pbcopy` | the probe in unit 2, the device facts in unit 4, and the capabilities in unit 5 |
| Whether the `IOS_APP` upload type accepts a Simulator `.ipa` | yes | the app upload in unit 3 |
| Whether an `XCTEST_UI` run on a Simulator honors a custom spec | yes | the test type in unit 3 |

Two questions stay open:

| Question | What depends on the answer |
|---|---|
| Whether `ios_test_host: default` can replace the `macos_tahoe` pin for a Simulator | the pinned test host in unit 2 |
| Whether a `PLATFORM`-only selection can reserve an Android emulator | the Android selection in unit 1 |

The proof of concept pinned the host, so it left the first question open. An iOS run cannot answer
the second.

This unit records the findings in [`docs/devicefarm.md`](../../docs/guides/device-cloud.md), beside its two
existing manual proofs of concept.

### 7. A worker opts into Simulator jobs

A Device Farm worker advertises the routing token `kind:device` today, since every device it
reserves is physical. A fan-out job for a Simulator target requires `kind:simulator`. No Device
Farm worker leases such a job yet.

Advertising `kind:simulator` on every Device Farm worker would change where existing runs land.
The worker would lease Simulator fan-outs that local workers serve today. Device Farm would then
bill for runs that nobody asked to send there.

The worker's `worker.yaml` thus gains a `kinds` list, valid with `environment: devicefarm`
alone, as the `appium` block is valid with its own environment alone:

```yaml
environment: devicefarm
kinds: [device, simulator]
```

The default is `[device]`, so an existing worker keeps its tokens. A worker that lists
`simulator` advertises `kind:simulator` as well. The opt-in lives in `worker.yaml` because
`--capabilities` refuses the `kind:` prefix, and registration alone adds routing tokens.

The opt-in leaves one trade-off. A Simulator fan-out may then go to a local worker or to the
Device Farm worker, and the first worker to lease the job decides. The run's provenance already
records `workerEnvironment`, and the report names it. An operator who wants every Simulator
fan-out on Device Farm runs no local Simulator worker for that platform.

### 8. Documentation and the workflow

[`docs/devicefarm.md`](../../docs/guides/device-cloud.md) gains an iOS Simulator section beside its iOS
target section. Its mirror under `docs/ja/` gains the same section. Device Farm bills an
iOS Simulator by the metered device minute alone. The section notes that billing beside the job
budget. The routing paragraph that says a Device Farm worker advertises `kind:device` gains the
`kinds` opt-in.

The manual [`devicefarm.yml`](../../.github/workflows/devicefarm.yml) workflow gains an input
that picks the Simulator route. The workflow keeps its `workflow_dispatch` trigger alone, off the
merge path.

### Prime-directive compliance

- **AI is never the judge.** The route adds no model call. The verdict comes from the manifest
  that `bajutsu run` writes on the test machine.
- **Determinism first.** The pool check and the kind refusal run before upload. A narrowed
  capability skips a scenario up front instead of breaking it mid-run.
- **App-agnostic.** The target's `runsOn.ios.kind` decides the route. No driver or runner code
  learns about Device Farm.

The gate covers units 1–5 and 7 with the in-memory Device Farm fake. It needs no Simulator and no
AWS account.

## Alternatives considered

### Carry the Simulator runner in an Appium package

The package would hold the runner's products under the bundle, as the iOS route did before
[BE-0465](../BE-0465-serve-ui-device-farm-fan-out/BE-0465-serve-ui-device-farm-fan-out.md). Its test type would be `APPIUM_PYTHON`. The approach drops the copy step. It splits the
iOS package code into two layouts, though. The proof of concept showed an `XCTEST_UI` run on a
Simulator honoring a custom spec, so the route keeps `XCTEST_UI`.

### Add a Device Farm key to config

A key such as `deviceType: virtual` could disagree with `runsOn.ios.kind`. The kind already
drives the XCUITest destination. A disagreement would reserve a Simulator and aim `xcodebuild` at a
physical device. One key leaves nothing to disagree.

### Advertise every simctl capability

The approach would keep the Simulator's capability list identical to a local one. The proof of
concept shows `simctl pbcopy` crashing on the host, so a clipboard step would break mid-run, against
determinism first. A later item lifts each narrowed capability once a manual run verifies it.

### Cover Android emulators in the same item

Both platforms share the selection change. The Android route needs none of the signing, runner, or
capability work above, though. A separate item keeps this item's review focused on iOS.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1: derive the `DEVICE_TYPE` filter from the kind, and check the submitter's pool
- [x] Unit 2: render `ios_test_host` and the Simulator probe for a Simulator run
- [x] Unit 3: package a Simulator runner and app, and add the kind to the upload key
- [x] Unit 4: make the XCUITest Simulator route honor the provider's readiness report
- [x] Unit 5: advertise the verified `simctl`-backed capabilities and narrow the rest on a Device Farm Simulator
- [x] Unit 6: record the proof of concept's findings in `docs/devicefarm.md`
- [x] Unit 7: add the `kinds` opt-in to a Device Farm worker's `worker.yaml`
- [x] Unit 8: document the route in both languages and add the workflow input

Log:

- [#2755](https://github.com/bajutsu-e2e/bajutsu/pull/2755) — units 4 and 5. The XCUITest environment now takes the `devicefarm-host` readiness
  report. A provisioned Simulator is not booted, locale-pinned, or installed onto, and it is never
  erased, rebooted, or replaced. `reinstall: clean` reinstalls a copy of the installed bundle. A new
  `ios-managed-simulator` settings route narrows `clipboard`, `background`, `foreground`,
  `clearKeychain`, and `deviceGroup`, and refuses `erase`, `install`, and `seedPhotos`. No hook
  for a per-provider narrowing existed, so the route is that hook.
- [#2758](https://github.com/bajutsu-e2e/bajutsu/pull/2758) — units 1, 2, and 3. A Simulator target reserves a `VIRTUAL` device, and its
  spec pins `ios_test_host: macos_tahoe`, because the AWS guide asks a Simulator run to name that
  host and its `default` mapping has no Simulator row. The submitter refuses a pool that reserves
  the other device type before uploading. The compatibility key needed no change, since it already
  hashes the config that holds the kind. The physical serve route now selects `PHYSICAL` too.
- [#2763](https://github.com/bajutsu-e2e/bajutsu/pull/2763) — units 6, 7, and 8. A Device Farm worker's `worker.yaml` gains `kinds`, which
  defaults to `[device]`, and a worker that lists `simulator` advertises `kind:simulator`. The
  manual workflow gains an `ios-simulator` route that builds on macOS and reads its own
  `DEVICEFARM_SIMULATOR_POOL_ARN`, since a pool holds one device type. `docs/devicefarm.md` records
  the Simulator target, its metered-only billing, and the proof of concept. The worker still
  advertises no route tokens, so a scenario the managed route refuses stops on the Device Farm host
  rather than at dispatch.

## References

- [AWS Device Farm now supports Android emulators and iOS simulators](https://aws.amazon.com/about-aws/whats-new/2026/11/device-farm-virtual-devices/), 2026-11-25
- [Virtual devices](https://docs.aws.amazon.com/devicefarm/latest/developerguide/virtual-devices.html), AWS Device Farm Developer Guide
- [iOS custom test environments](https://docs.aws.amazon.com/devicefarm/latest/developerguide/custom-test-environments-hosts-ios.html), AWS Device Farm Developer Guide
- [Hosts for custom test environments](https://docs.aws.amazon.com/devicefarm/latest/developerguide/custom-test-environments-hosts.html), AWS Device Farm Developer Guide
- [Test spec reference and syntax](https://docs.aws.amazon.com/devicefarm/latest/developerguide/custom-test-environment-test-spec.html), AWS Device Farm Developer Guide
- [Apps in AWS Device Farm](https://docs.aws.amazon.com/devicefarm/latest/developerguide/apps.html), AWS Device Farm Developer Guide
- [BE-0235](../BE-0235-aws-device-farm-submitter/BE-0235-aws-device-farm-submitter.md): the Device Farm batch submitter
- [BE-0238](../BE-0238-ios-device-cloud-execution/BE-0238-ios-device-cloud-execution.md): iOS runs on a device cloud
- [BE-0288](../BE-0288-ios-device-signing-batch-build/BE-0288-ios-device-signing-batch-build.md): the device-signing build for the batch route
- [BE-0336](../BE-0336-serve-device-farm-bounded-fan-out/BE-0336-serve-device-farm-bounded-fan-out.md): the serve fan-out to Device Farm
- [BE-0465](../BE-0465-serve-ui-device-farm-fan-out/BE-0465-serve-ui-device-farm-fan-out.md): the `XCTEST_UI` package layout
- [BE-0484](../BE-0484-job-group-lease/BE-0484-job-group-lease.md): shared uploads across a worker's jobs
