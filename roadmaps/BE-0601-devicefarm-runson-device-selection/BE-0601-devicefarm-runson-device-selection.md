**English** · [日本語](BE-0601-devicefarm-runson-device-selection-ja.md)

# BE-0601 — Select Device Farm devices by runsOn conditions

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0601](BE-0601-devicefarm-runson-device-selection.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0601%22) |
| Topic | Device-cloud execution |
| Related | [BE-0336](../BE-0336-serve-device-farm-bounded-fan-out/BE-0336-serve-device-farm-bounded-fan-out.md), [BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch.md), [BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure.md), [BE-0468](../BE-0468-runson-family-and-any-of/BE-0468-runson-family-and-any-of.md), [BE-0469](../BE-0469-runson-destination-blocks/BE-0469-runson-destination-blocks.md), [BE-0484](../BE-0484-job-group-lease/BE-0484-job-group-lease.md), [BE-0518](../BE-0518-android-routes-and-kind-any/BE-0518-android-routes-and-kind-any.md), [BE-0557](../BE-0557-devicefarm-ios-simulator/BE-0557-devicefarm-ios-simulator.md) |
<!-- /BE-METADATA -->

## Introduction

This item lets a Device Farm job honor the `runsOn` conditions of its target. A target's `runsOn` block says which device a run needs, such as an OS version or a model. Today the Device Farm provider refuses every such condition when it submits the job. With this item, the worker reads AWS Device Farm's device list. It keeps the devices that meet the conditions and reserves one of them. The run on that device checks the conditions again. A condition that one reserved device cannot meet is still refused.

The proposal answers [issue #2405](https://github.com/bajutsu-e2e/bajutsu/issues/2405).

## Motivation

A target that pins an OS version, a model, or a device family cannot run on Device Farm at all.
The provider reserves a device by platform and kind alone.
It cannot promise that the device matches. [BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure.md) thus chose to refuse a condition rather than ignore it. That choice was right while no selection existed. Device Farm can select devices by these attributes. The refusal now blocks work that the cloud can do.

The gap also wastes attempts. [BE-0484](../BE-0484-job-group-lease/BE-0484-job-group-lease.md) routes a `run-set` job by platform. A conditioned job can thus reach a Device Farm worker. It then fails at submit and spends an attempt.

The observable difference after this item ships has these parts:

- A target with `runsOn.ios.os: "18"` gets an iOS 18 device on Device Farm.
- The manifest records the version that the run used.
- A condition that no listed device meets stops the job before any upload. The message names the condition. It also lists what Device Farm offers.
- A `run-set` job that Device Farm cannot honor is never leased by a Device Farm worker.

## Detailed design

### What one reserved device can satisfy

A Device Farm job reserves one device ([BE-0336](../BE-0336-serve-device-farm-bounded-fan-out/BE-0336-serve-device-farm-bounded-fan-out.md)). Some conditions form two or more runs. Each run may need its own device ([`runs.py`](../../bajutsu/common/devices/runs.py)). This item accepts a condition when it forms one run and no more. A single pure function in the core decides that. The server and the worker thus cannot disagree.

| `runsOn` condition | On Device Farm |
|---|---|
| `ios.os`, `android.apiLevel` | Accepted as one bounded major (`"18"`, `">=18.2 <19"`), or as ranges open on one side |
| `ios.os`, `android.apiLevel` | Refused when bounded sides cover two or more majors, or mix with an open side |
| `ios.model` | Accepted as one model; a list of two or more is refused |
| `ios.family` | Accepted, including a priority list |
| `ios.kind` | A single kind is how the target is driven, as today; a list of two or more, or `any`, is refused |
| `android.kind` | `device` is accepted; `emulator`, a list of two or more, or `any` is refused |
| `android.avd` | Refused: Device Farm's Android devices are physical |

A range open on one side forms one run on the reserved device. A local pool would instead form one run per major version that it holds.

### Selecting the device

The worker matches conditions to devices itself. It does not translate them into filter operators:

1. Call `ListDevices` for the project and the platform.
2. Keep the devices of the target's kind that meet every condition. Reuse the comparison rules of a local run, including the version grammar of [`version.py`](../../bajutsu/common/devices/version.py).
   Cut an iOS version to `major.minor` first, as a local run does.
3. For a `family` priority list, keep the first family that has a device. `PHONE` reads as `iphone` and `TABLET` as `ipad`.
4. Call `ScheduleRun` with `maxDevices: 1` and the existing `PLATFORM` and `DEVICE_TYPE` filters. Add `ARN IN [...]` over the devices kept.

Device Farm then picks whichever kept device is free. A job with no condition skips `ListDevices` and sends the same selection as today. The worker's AWS role gains `devicefarm:ListDevices`.

`_check_no_conditions` becomes a check against the table above. `locale` and `seedPhotos` stay allowed, because they are device state.

### When no device matches, or none is free

| Case | Behavior |
|---|---|
| No listed device meets the conditions | The job fails before any upload, naming the condition and the values that Device Farm lists |
| Devices match, all busy | The worker schedules the run and waits in Device Farm's queue |
| Either cap elapses | The worker stops the run on Device Farm, then fails the job |

The first row applies to an open range too. A local pool records such a run as not applicable. A Device Farm job holds one scenario and no local pool. A silent skip would hide a condition that never runs.

Today one 150-minute cap covers the queue and the run together. A long queue would thus cut a run short.
This item gives the queue its own cap, also 150 minutes. The run cap starts when the run leaves the pending states that `GetRun` reports.

The worker adds no `AVAILABILITY` filter. A device that is busy at submit may be free minutes later.

### API levels

`ListDevices` reports an Android version such as `14`, not an API level. The core holds a static table from version to level. It maps `13` to 33, for example. Three rules keep a stale table from passing a wrong device:

- A version that the table lacks makes its devices ineligible. The no-match message lists that version, so the gap is visible.
- The run on the device reads `ro.build.version.sdk` and checks the condition against that number. A wrong table row thus fails the job.
- A new Android release adds one row in a normal pull request.

One version string can cover two API levels, as with Android 12 and 12L.
Our first unit records what Device Farm reports there. The table then keeps unambiguous readings alone.

### Checking on the device

The packaged run uses an environment named `devicefarm-host`.
Today that environment refuses every condition.
[`remote_condition_problems`](../../bajutsu/common/config/preconditions.py) treats the environment as remote. This item treats the reserved device as a pool of one. The run reads its facts and matches the conditions as a local run does. A device that does not meet a condition fails the run.

An Android target for Device Farm declares `runsOn.android.kind: device`, as it must today.
The submit does not read the field, but the run on the phone does.
[`_require_kind`](../../bajutsu/common/platform_lifecycle/environments/android/android_environment.py) stops an `emulator` target there. Every Device Farm phone is physical, while the schema's default is `emulator`. This item refuses conditions on an `emulator` target, even a default one.

### Conditions on a physical iPhone

The schema refuses `ios.model` and `ios.os` on a target that may run on a physical device. A physical iPhone had no pool to match. Device Farm now supplies one. This item removes the load-time rule for a scalar `kind: device` and keeps the refusal at run time. A local run on such a target still fails before any device work, with the same reason.
The load-time rule stays for `any` and for kind lists, which Device Farm refuses anyway. Without this change, the two conditions would work on Device Farm Simulators alone.

The change depends on the test machine reading facts from a physical iPhone. If our first unit finds that it cannot, we drop this change. In that case Device Farm refuses every condition on a physical iPhone, `family` included.
The worker then advertises no family token for `kind: device` either. The catalog alone is not enough. The device must confirm each condition too.

### Routing `run-set` jobs

A device-cloud worker advertises no family token today, and a `family` job thus never reaches it. A job that names `model`, `os`, `avd`, or `apiLevel` carries no token for that condition. This item adds a `match:` token prefix, reserved like the other prefixes:

| Worker | Advertises |
|---|---|
| `local` | `match:pool` |
| `devicefarm` | `match:catalog`, plus the family tokens of each kind in its `kinds` |
| `leased`, `appium` | Neither; both refuse conditions |

The server adds a token to an iOS or Android group job when its target declares a condition. Web jobs route as today. The token names the environments that can honor the condition.
Two or more of them form an any-of group ([BE-0468](../BE-0468-runson-family-and-any-of/BE-0468-runson-family-and-any-of.md)):

| Who can honor the condition | Required token |
|---|---|
| A local pool and Device Farm | `anyof:match:catalog\|match:pool` |
| A local pool alone, such as `android.avd` | `match:pool` |
| Device Farm alone, such as `os` on a physical iPhone | `match:catalog` |
| Neither | The request is refused with status 400 |

Workers that predate this item advertise no `match:` token. A conditioned job stays queued until a worker carries one.
The documented [upgrade order](../../docs/guides/self-hosting/operations.md#upgrade), server first and then every worker, already covers that wait. Jobs with no condition route as today. Adding the tokens never names a provider on the job, which keeps [BE-0484](../BE-0484-job-group-lease/BE-0484-job-group-lease.md)'s placement-free requests.

### Prime directives

- **AI never judges:** selection and matching are plain code.
- **Determinism first:** we apply and check a condition, or refuse it. We never ignore one.
- **App-agnostic:** the conditions stay in `targets.<name>`.

### Work breakdown

1. **Facts from AWS.** With a real account, record these facts. Later units depend on them.
   - The model and OS strings that `ListDevices` returns, and how it marks Simulators.
   - The limit on `ARN IN` values.
   - The behavior when every match is busy, and the run states that `GetRun` then reports.
   - The device facts that the test machine can read, above all for a physical iPhone.
2. **Eligibility and API levels.** The pure function behind the first table, and the version table.
3. **Catalog selection.** The worker side of the selection:
   - `ListDevices` in `DeviceFarmClient` and the matching
   - the `ARN IN` selection
   - the stop on no match and the stop at the cap
4. **On-device check.** The `devicefarm-host` run matches conditions against its one device.
5. **Schema rule.** Move the physical-iPhone refusal from load time to run time.
6. **Routing.** The `match:` and family tokens, and what a group job requires.
7. **Documentation.** These pages change:
   - the device-cloud guide
   - the configuration reference
   - the worker routing page
   - the glossary and the generated reference

Glossary: two terms are new.

- **device catalog**: the devices that `ListDevices` reports, for the drivers and platforms page
- **match token**: a capability token for how a worker matches conditions, for the server and workers page

Out of scope are two or more devices per job, `kind: any`, and kind lists. So is the static-pool script [`devicefarm_submit.py`](../../scripts/devicefarm_submit.py). That script keeps its pool and the default worker environment. Conditions on a physical iPhone thus stay refused in its runs.

## Alternatives considered

- **Translate conditions into Device Farm filters.** The issue maps them this way.
  It uses `OS_VERSION`, `MODEL`, and `FORM_FACTOR`, and needs no `ListDevices` call. But every filter must hold at once. The filters thus cannot express a `||` range. They cannot express a priority list either.
  Device Farm's comparison would also define each condition a second time.
- **Wait in Bajutsu for a matching device.** The worker would poll `ListDevices` before it schedules. Device Farm already queues a run. The poll would add a second queue.
- **Fail when every matching device is busy.** The result would depend on the minute of the submit. The user would have to retry.
- **One Device Farm run per condition cell.** A range over two majors would schedule two runs. One job would then hold two verdicts. A later item can add this.
- **Let the server write one job per cell.** The server holds no AWS role.
  It could not read the device catalog that this needs
  ([BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch.md)).
- **Ask users to declare the API-level table in config.** The table describes Android, not one app. Config is the wrong place.
- **Keep the physical-iPhone schema rule.** The change would be smaller. But `ios.os` would work on Simulators alone. Teams often use a device cloud to pin the OS of a real iPhone.
- **One token per condition field.** A worker would advertise `ios.os` and similar. The value decides whether Device Farm can honor a condition. A field name is not enough.
- **Keep refusing every condition.** [BE-0484](../BE-0484-job-group-lease/BE-0484-job-group-lease.md) accepted this for its own scope. Conditioned targets would stay local.
- **A static device pool per condition set.** A pool runs on every device it holds. That breaks the one-device budget of [BE-0336](../BE-0336-serve-device-farm-bounded-fan-out/BE-0336-serve-device-farm-bounded-fan-out.md).

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] Unit 1 — Facts from AWS
- [ ] Unit 2 — Eligibility and API levels
- [ ] Unit 3 — Catalog selection
- [ ] Unit 4 — On-device check
- [ ] Unit 5 — Schema rule
- [ ] Unit 6 — Routing
- [ ] Unit 7 — Documentation

## References

- [Issue #2405](https://github.com/bajutsu-e2e/bajutsu/issues/2405)
- [AWS Device Farm `DeviceFilter`](https://docs.aws.amazon.com/devicefarm/latest/APIReference/API_DeviceFilter.html)
- [`device_farm_batch_provider.py`](../../bajutsu/serve/batch_provider/device_farm_batch_provider.py)
- [`_functions.py`](../../bajutsu/common/cloud/devicefarm/_functions.py)
- [`capabilities.py`](../../bajutsu/serve/capabilities.py)
- [`ios.py`](../../bajutsu/common/config/schema/platform/ios.py)
- [BE-0336](../BE-0336-serve-device-farm-bounded-fan-out/BE-0336-serve-device-farm-bounded-fan-out.md)
- [BE-0448](../BE-0448-devicefarm-worker-dispatch/BE-0448-devicefarm-worker-dispatch.md)
- [BE-0452](../BE-0452-target-config-restructure/BE-0452-target-config-restructure.md)
- [BE-0468](../BE-0468-runson-family-and-any-of/BE-0468-runson-family-and-any-of.md)
- [BE-0469](../BE-0469-runson-destination-blocks/BE-0469-runson-destination-blocks.md)
- [BE-0484](../BE-0484-job-group-lease/BE-0484-job-group-lease.md)
- [BE-0518](../BE-0518-android-routes-and-kind-any/BE-0518-android-routes-and-kind-any.md)
- [BE-0557](../BE-0557-devicefarm-ios-simulator/BE-0557-devicefarm-ios-simulator.md)
