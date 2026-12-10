**English** · [日本語](BE-0570-developer-device-platform-lease-ja.md)

# BE-0570 — Borrow a Developer Device Platform device through the lease command

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0570](BE-0570-developer-device-platform-lease.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0570") |
| Topic | Device-cloud execution |
| Related | [BE-0237](../BE-0237-firebase-device-streaming-adapter/BE-0237-firebase-device-streaming-adapter.md), [BE-0236](../BE-0236-device-cloud-provider-abstraction/BE-0236-device-cloud-provider-abstraction.md), [BE-0511](../BE-0511-worker-device-lease-broker/BE-0511-worker-device-lease-broker.md) |
| Origin | [BE-0237](../BE-0237-firebase-device-streaming-adapter/BE-0237-firebase-device-streaming-adapter.md) |
<!-- /BE-METADATA -->

## Introduction

This item lets a Bajutsu run borrow a remote physical Android device from Google. The service is
Developer Device Platform. We add one command, `bajutsu ddp-lease`. The command reserves a device
and connects it to the local Android Debug Bridge (`adb`). The command also releases the device.

The command follows the lease-command contract of
[BE-0511](../BE-0511-worker-device-lease-broker/BE-0511-worker-device-lease-broker.md). Bajutsu
starts the command and reads one line of JSON that names the device. Bajutsu terminates the command
to give the device back. The `leased` device provider already speaks that contract. The Android
driver and the runner stay unchanged.

Two terms recur below:

- **Developer Device Platform** is the Google Cloud service for testing on hosted devices.
- **Device Streaming** is the part of that service that connects a reserved device to a local `adb`.

## Motivation

Bajutsu offers no supported way to get a hosted physical Android device from Google. An operator
must reserve a device by hand, connect it, and pass `--udid`. The operator must also release it.
A forgotten reservation keeps billing until it expires.

An earlier item,
[BE-0237](../BE-0237-firebase-device-streaming-adapter/BE-0237-firebase-device-streaming-adapter.md),
proposed a Firebase adapter for the same need. Three facts changed after that proposal:

- Google deprecated Firebase Test Lab. The service shuts down on September 30, 2027.
  Developer Device Platform replaces it.
- Device Streaming continues as a feature of Developer Device Platform. Android now ships a Command Line
  Interface (CLI) for it. `android device remote` reserves a device without Android Studio.
- Bajutsu gained the `leased` provider ([BE-0511](../BE-0511-worker-device-lease-broker/BE-0511-worker-device-lease-broker.md)). It owns borrowing and releasing. A new
  provider kind would duplicate that life cycle.

We will know the change works from one run. The operator names `bajutsu ddp-lease` in `worker.yaml`.
The operator runs a scenario with no `--udid` and no manual `adb connect`. After the run,
`android device remote list` shows no active reservation from it.

## Detailed design

### What the operator writes

The operator signs in once on the worker machine with `android auth login`. A `worker.yaml` then
names the command:

```yaml
version: 1
environment: leased
platforms: [android]
drivers: [adb]
androidKinds: [device]
lease:
  command: ["bajutsu", "ddp-lease", "--project", "my-project", "--model", "tokay/34"]
  acquireTimeout: 90s
  releaseTimeout: 60s
```

`--model` takes the `<codename>/<api>` form. `android device remote models` prints the choices. The two
timeouts are starting values. Unit 1 confirms them by measurement.

The target under test declares `runsOn.android.kind: device`. Such a target cannot declare
`runsOn.android.avd`. That field fills the `{device}` placeholder of a lease command. The model goes
into the command's own arguments instead. One `worker.yaml` thus serves one model.

`androidKinds: [device]` keeps emulator jobs off this worker, which lends physical devices alone.

`bajutsu worker` borrows through this command. So does `bajutsu run --worker-config`.

### What the command does

| Phase | Behavior |
|---|---|
| Acquire | Run `android device remote create --connect=false`, then `connect` |
| Ready | Wait until `adb` reports the connected serial in the `device` state |
| Answer | Print one JSON line whose `device.address` is that serial |
| Hold | Extend the reservation in short steps while the run holds the device |
| Release | Run `disconnect`, then `remove`, then exit |

The command creates the reservation before it connects. The reservation ID is thus known before the
slower step. A termination signal during that step can still remove the reservation.

The command releases the device on each of these exit paths:

- a termination signal
- end of file on standard input
- an error of its own

When a step before the answer breaks, the command writes its reason to standard error. It then exits
non-zero, and Bajutsu treats the borrow as declined. The lease ends on an unsuccessful extension
after the answer. Bajutsu then reports that the lease ended before the run gave the device back.
Output that the command cannot parse counts as an error too. A guessed serial would drive the wrong
device.

A process that the system stops by force cannot release anything. The command keeps the end time of
the reservation close to the present. It extends the reservation again and again while it runs. An
orphaned reservation then expires soon.

### Where the code lives

- `bajutsu/common/cloud/ddp/` wraps the `android device remote` subcommands. It takes the process
  runner as a parameter, which gives the tests one mock point.
- `bajutsu/cli/commands/ddp_lease.py` implements the lease-command contract on top of the wrapper.

The code runs `android` and `adb` as subprocesses. It adds no Python dependency and no optional
extra.

[BE-0511](../BE-0511-worker-device-lease-broker/BE-0511-worker-device-lease-broker.md) states that the repository ships no lease broker. This item narrows that statement. The
lease contract stays neutral. `ddp-lease` is one cloud adapter that implements the contract. The
repository already carries an adapter for Amazon Web Services (AWS) Device Farm.

### The borrow budget of a worker

A worker today allows 90 seconds in all to borrow the devices of one job ([BE-0511](../BE-0511-worker-device-lease-broker/BE-0511-worker-device-lease-broker.md)). Every device of
the job shares that time. Reserving a hosted device may take longer. A job that needs two devices
could then decline the second one every time. Each retry would bill a new reservation.

The budget grows with the number of devices that the job requires. The new value is the larger of:

- 90 seconds
- the `acquireTimeout` of the broker, times the number of required devices

A ceiling caps that value, since the schema puts no upper bound on `acquireTimeout`. Unit 1 sets
the ceiling from the measured time to a ready device. The ceiling fits at least two such
reservations. A worker that spends the whole budget declines the job, as it does today.

Extra lanes for `--workers` still borrow from the remaining time. The rule applies to every lease
broker.

A code comment bounds the budget below the job-lease timeout of the server. The worker borrows on
the run thread, while another thread keeps renewing the job lease. A longer budget thus does not
lose the job. The same change
corrects that comment.

### Cost and access

Device Streaming bills by the minute after a monthly free allowance. `--workers` may borrow extra
parallel devices, and each one is another billed reservation. The signed-in account needs permission.
It must be able to use device streaming in the named project. The documentation states both facts next to the
command.

### Out of scope

- **iOS.** Device Streaming offers Android devices alone.
- **Batch runs through Device Run.** See *Alternatives considered*.
- **Unattended sign-in on a throwaway CI machine.** The Android CLI documents a browser sign-in.
  It documents no service-account path. A long-lived worker signs in once.
- **Choosing the model from the scenario or the target.** One command serves one model.

### Work breakdown

1. **Measure the real service.** The official documentation omits facts that the design depends on.
   Record each of them against a billed project:
   - the output of `create` and `connect`
   - the serial form that `adb` shows
   - the time from `create` to a ready device
   - the default reservation length and the meaning of `extend --duration`
   - how `adb forward`, `adb reverse`, and `adb install` behave over the connection
2. **Android CLI wrapper.** Add `bajutsu/common/cloud/ddp/`. Build its parsers from the recorded
   output.
3. **Lease command.** Add `bajutsu ddp-lease` with the phases above.
4. **Borrow budget.** Apply the rule above in `bajutsu/serve/cli/worker_devices.py`. Correct its
   comment.
5. **Tests.** Fake the `android` and `adb` processes, and assert these:
   - the answer line
   - the borrow budget for jobs of one device and of two, and its ceiling
   - the release on each exit path
   - the extension while the command holds the device
   - the loud error on unparsable output
6. **Documentation.** Describe setup, sign-in, cost, and access in `docs/self-hosting.md`.
   Mirror the text under `docs/ja/`. Revise the sentence that says Bajutsu ships no broker. Update
   `docs/architecture.md`.
7. **Live verification.** Run one showcase scenario on a hosted device, directly and through a
   worker. Confirm that each of these leaves no active reservation:
   - a passing run
   - a failing run
   - a cancelled run

   Also stop the command by force once, and confirm that the orphaned reservation expires.

### Prime-directive compliance

- **AI stays out of the gate.** The command calls no AI model and has no part in the verdict.
- **Determinism first.** Readiness is a condition on `adb` with a deadline, with no fixed pause.
- **App-agnostic.** The project and the model live in `worker.yaml`. No app detail enters the code.

## Alternatives considered

| Alternative | Why not |
|---|---|
| A `ddp-streaming` provider kind, like the Firebase kind of [BE-0237](../BE-0237-firebase-device-streaming-adapter/BE-0237-firebase-device-streaming-adapter.md) | Duplicates the life cycle that `leased` owns, and widens the `worker.yaml` schema |
| A sample script outside the package | Each operator would maintain a copy, and the gate could not test for leaked reservations |
| Batch runs through Device Run | It accepts instrumentation, on-device executables, and XCTest, and documents no machine that runs a Python runner. It was in Preview at the time of writing |
| Calling the Device Streaming Application Programming Interface (API) directly | It reserves a device but documents no way to connect `adb` |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] Measure the real service
- [ ] Android CLI wrapper
- [ ] Lease command (`bajutsu ddp-lease`)
- [ ] Borrow budget
- [ ] Tests
- [ ] Documentation
- [ ] Live verification

## References

- [Migrate from Firebase Test Lab to Developer Device Platform](https://firebase.google.com/docs/test-lab/migrate)
- [Android Device Streaming](https://developer.android.com/studio/run/android-device-streaming)
- [`android device remote` command reference](https://developer.android.com/tools/agents/android-cli/commands/device_remote.md.txt)
- [Developer Device Platform, Device Run](https://docs.cloud.google.com/developer-device-platform/device-run)
- [BE-0007 — Android backend](../BE-0007-android-backend/BE-0007-android-backend.md)
- [BE-0511 — Lease a device from a lease broker](../BE-0511-worker-device-lease-broker/BE-0511-worker-device-lease-broker.md)
