# Running on AWS Device Farm

[AWS Device Farm](https://docs.aws.amazon.com/devicefarm/latest/developerguide/welcome.html) is a
device cloud: you run tests there against real and virtual devices that Amazon hosts. Bajutsu runs
there through Device Farm's **custom test environment**. It drives the Android (adb) backend against
the reserved device. The deterministic core does not change.

## The batch model, and why this is a submitter, not a driver

Device Farm is a **batch** service, not a live-device provider. It does not lend you a device to
drive over the network. It runs *your commands on its host*, and that host already has `adb`
connected to the reserved device. The deliverable is thus a **CI-side submitter**, not a runtime
driver. No device exists to acquire. The submitter takes four actions:

- It packages Bajutsu plus your scenarios.
- It uploads them with a test spec that runs `bajutsu run --backend adb`.
- It lets Device Farm execute the spec on the host.
- It collects the artifacts.

The submitter core lives entirely outside the deterministic core, at
[`bajutsu/common/cloud/devicefarm.py`](https://github.com/bajutsu-e2e/bajutsu/blob/main/bajutsu/common/cloud/devicefarm.py)
(`render_test_spec` / `build_package` / `submit_and_collect` and the `DeviceFarmClient` / `Transfer`
seams, BE-0336). Any caller can reuse it. The CLI at
[`scripts/devicefarm_submit.py`](https://github.com/bajutsu-e2e/bajutsu/blob/main/scripts/devicefarm_submit.py)
is now a thin wrapper that holds only argument parsing and the real boto3 / urllib adapters.

Nothing in the upload / poll / download machinery touches the `run`/CI verdict path. Bajutsu runs
inside Device Farm exactly as it does locally, with the same deterministic core and the same
pass/fail from machine-checkable assertions. The verdict the submitter reports thus comes from
**Bajutsu's own `manifest.json`**. It never comes from Device Farm's own PASSED/FAILED
classification.

## Batch-topology caveats

These are properties of Device Farm itself. The submitter documents and handles them so that a
future Device Farm change does not silently break the flow.

- **Raw adb is a by-product, not a guarantee.** Device Farm's first-class custom-environment path is
  Appium. `adb` against the reserved device is available because it is part of the host toolchain.
  Amazon does not promise it. Bajutsu's Android backend needs only "a host with `adb` connected
  to a device". The custom environment provides one. Treat that as a by-product that a future
  platform change could remove.
- **150-minute hard cap.** A single custom-environment execution is capped at 150 minutes. The
  submitter polls for no longer than that, then fails loudly instead of blocking a CI job forever.
- **APK only.** Device Farm's Android app upload accepts an `.apk`; it does not accept an `.aab`.
  Build a debug APK for the run.
- **Per-Appium-command timeout.** Device Farm's per-command Appium timeout does not apply to the
  raw-adb path Bajutsu uses; the 150-minute execution cap is the effective bound.

iOS on Device Farm runs on real devices, which adds the two constraints in
[iOS: re-signing and real-device capabilities](#ios-re-signing-and-real-device-capabilities) below.

## iOS: re-signing and real-device capabilities

Moving to a real device changes two things that Bajutsu accounts for up front (BE-0238). Both are
properties of a physical device rather than of Device Farm's classification. They hold for any
real iOS device the XCUITest backend drives (`runsOn.ios.kind: device`), whether the device is on
Device Farm or attached locally.

- **Re-signing strips entitlements.** Device Farm re-signs the uploaded `.ipa` with its own
  provisioning profile so that it installs on the reserved device. The re-sign drops the
  entitlements the new profile does not carry, commonly Push (`aps-environment`) and App Groups
  (`com.apple.security.application-groups`). An app feature that depends on a dropped entitlement
  (remote-push registration, an App-Group shared container) does not work under the re-signed
  build. A scenario that asserts on such a feature should thus expect the re-signed behavior, not
  the App Store one.
- **simctl device control and permissions do not apply.** Bajutsu's iOS device control
  (`setLocation`, the clipboard steps, `push`, `clearKeychain`, `background` / `foreground`, and the
  status-bar overrides) and its permission grants are all backed by `simctl`, which reaches only the
  Simulator, never a physical device. On a real device the XCUITest backend thus advertises
  neither. The preflight (BE-0082) **skips** a scenario that uses one before any device work, with
  a clear reason, rather than letting it fail late with a `simctl` error mid-run. The on-device
  capabilities the XCTest runner drives itself (query, elements, screenshots, taps, and two-finger
  gestures) are unaffected.
- **Two routes join the host and the app.** A physical device has its own loopback. Bajutsu bridges the runner and the in-app responders over usbmuxd. The app
  reports network exchanges to a host address that each run offers it, or to the one that
  `BAJUTSU_HOST_ADDRESS` names. Run `bajutsu doctor --udid "$DEVICEFARM_DEVICE_UDID" --environment-only` on the Device Farm host
  before `bajutsu run`. It fails when usbmuxd does not list the reserved device. It also lists the
  host addresses that the app would receive. A fresh install also lacks the iOS Local Network permission that the second route needs. Nobody
  has verified either route on Device Farm yet
  ([iOS on a real device](ios-device-cloud.md#reaching-a-real-devices-channels)).

## The test spec

Device Farm drives the run from a
[custom-environment test spec](https://docs.aws.amazon.com/devicefarm/latest/developerguide/custom-test-environment-test-spec.html):
a YAML file with `install` / `pre_test` / `test` / `post_test` phases of shell commands. The
submitter renders a spec with these phases:

1. **install** — bootstraps Python 3.13 with uv and installs Bajutsu from the uploaded test package
   into a venv on it. Device Farm's host tops out at Python 3.12 (`devicefarm-cli use python` only
   offers the runtimes Amazon preinstalls), while Bajutsu requires 3.13. The phase thus installs uv
   with the host's base pip, has uv fetch a standalone 3.13, and installs into that venv. This
   workaround is temporary and goes away once Device Farm ships 3.13 (see
   `_python_bootstrap_commands` in the submitter). The adb backend is pure subprocess, so the base
   install (no extras) is enough.
2. **pre_test** — runs `adb devices` to prove the reserved device is visible (the serial-resolution
   check). A caller may append its own device-side setup here through `render_test_spec`'s
   `pre_test_commands` parameter. The submitter splices the commands in verbatim, in order, after the
   probe. They cover whatever one deployment's backend needs before the run (a network relay, a
   VPN client).
   Paired with `build_package`'s `extra_texts` (which ships the setup script into the package),
   `pre_test_commands` keeps that per-deployment setup entirely outside `bajutsu/`. It is a Python-API-only hook:
   no `serve` endpoint, config field, or batch-request field wires to it, so no client-supplied
   value reaches a shell on the host holding the run's AWS role.
3. **test** — one `bajutsu run --backend adb --udid booted` per scenario, so a scenario that fails
   still leaves a manifest for the others.
4. **post_test** — copies the whole `runs/` tree into `$DEVICEFARM_LOG_DIR` so the artifacts come
   back.

A checked-in reference spec for two showcase scenarios is at
[`demos/showcase/devicefarm/testspec.yml`](https://github.com/bajutsu-e2e/bajutsu/blob/main/demos/showcase/devicefarm/testspec.yml).

## Using the submitter

Install the optional extra:

```bash
uv sync --extra aws        # pulls in boto3
```

Build the package and spec locally without any AWS credentials (useful to inspect what will be
uploaded):

```bash
uv run python scripts/devicefarm_submit.py \
  --scenario scenarios/firstlook.yaml --scenario scenarios/controls.yaml \
  --target showcase-compose --config showcase.devicefarm.config.yaml \
  --app-apk app-debug.apk \
  --package .=. \
  --package demos/showcase/devicefarm/showcase.devicefarm.config.yaml=showcase.devicefarm.config.yaml \
  --package demos/showcase/scenarios=scenarios \
  --package-only
```

The run uses `showcase.devicefarm.config.yaml`, a Device Farm variant of the `showcase-compose`
target that carries **no `subject.path`**. Device Farm installs the uploaded APK on the reserved
device itself, so the adb backend launches the pre-installed app instead of `adb install`ing a
local file (a None `app_path` is the runner's "run against the already-installed app" path). This
is a per-environment difference, so it lives in config, not in the tool.

Each `--package SRC=ARCNAME` adds a file or directory to the test package under `ARCNAME` (the
arcname `.` packs a directory at the package root). The scenario and config paths you pass are the
paths *inside* the package. Packaging Bajutsu with `--package .=.` puts its `pyproject.toml` and
`tests/` directory at the root. The submitter synthesizes an empty root `requirements.txt`, so the
upload satisfies Device Farm's APPIUM_PYTHON_TEST_PACKAGE validation while the test spec still does
the real install. To submit the run, drop `--package-only` and add `--project-arn` /
`--device-pool-arn`, with AWS credentials configured in the environment. The submitter then polls
the run to completion, downloads the artifacts, and prints Bajutsu's verdict. The process exit code
is `0` only when every scenario passed.

For the iOS showcase, pass `--platform ios` to select the XCUITest backend and the iOS app upload
type. Build the device-signed `.ipa` and runner first (BE-0288). The runner build reads your
[signing file](ios-device-cloud.md#the-signing-file) (BE-0456):

```bash
make -C demos/showcase swiftui-ipa-device    DEVELOPMENT_TEAM=<your-10-char-team-id>
make -C demos/showcase runner-build-device
```

Then run the submitter (dry-run with `--package-only`; drop it and add `--project-arn` /
`--device-pool-arn` to submit):

```bash
uv run python scripts/devicefarm_submit.py \
  --platform ios \
  --scenario scenarios/firstlook.yaml \
  --target showcase-swiftui \
  --config showcase.devicefarm.ios.config.yaml \
  --app demos/showcase/ios/swiftui/build/export-device/BajutsuShowcaseSwiftUI.ipa \
  --package .=. \
  --package demos/showcase/devicefarm/showcase.devicefarm.ios.config.yaml=showcase.devicefarm.ios.config.yaml \
  --package demos/showcase/scenarios=scenarios \
  --package BajutsuKit/Runner/build/dd-device/Build/Products=. \
  --package-only
```

`showcase.devicefarm.ios.config.yaml` sets `runsOn.ios.kind: device` (the XCUITest backend
drives a physical device instead of a Simulator) and carries no `subject.path` (Device Farm
installs the uploaded `.ipa` on the reserved device itself). The `--package
BajutsuKit/Runner/build/dd-device/Build/Products=.` line places the device-signed `.xctestrun` and
its test bundles at the package root, where the config's `driver.runner.testRunner: BajutsuRunner.xctestrun`
resolves them. The re-signing and simctl caveats described [above](#ios-re-signing-and-real-device-capabilities)
apply to this run.

A Device Farm job cannot use a device condition such as `runsOn.ios.model` or `runsOn.ios.os`
([configuration](configuration.md#device-conditions-runson)). Bajutsu reads each device before a
run and matches the conditions against it. A reserved Device Farm device offers nothing to read
beforehand. The provider thus refuses a job whose target declares a condition, or still writes a
`runsOn` field flat, from before the destination blocks. It refuses before any upload, and names
each field. `runsOn.ios.locale` and `runsOn.ios.seedPhotos` stay
allowed: they are device state rather than conditions. `runsOn.ignoredSettings` stays allowed too.
It records the settings this environment cannot apply, not a condition to match against a device.

## The GitHub Actions workflow

[`.github/workflows/devicefarm.yml`](https://github.com/bajutsu-e2e/bajutsu/blob/main/.github/workflows/devicefarm.yml)
wraps the submitter as a **manual, opt-in** workflow. The trigger is `workflow_dispatch` only, never push
or pull request, so it is not on the merge path and is not a required check. It mints a short-lived
AWS credential by exchanging the workflow's GitHub OpenID Connect (OIDC) token for the
`AWS_DEVICEFARM_ROLE_ARN` role (no static key), scoped to a `devicefarm` Environment. It reads the
project and device-pool Amazon Resource Names (ARNs) from the `DEVICEFARM_PROJECT_ARN` /
`DEVICEFARM_DEVICE_POOL_ARN` repository variables. With any of the three unset, the job is a green
no-op (a `::notice::`, never red), so it stays dormant until an operator wires up an account.

The workflow's `route` input picks what it submits. `android`, the default, builds the showcase
Compose APK and submits it to the pool above. `ios-simulator` runs on a macOS runner: it builds the
unsigned SwiftUI Simulator `.ipa` and runner, then submits them to a pool of Device Farm iOS
Simulators ([An iOS Simulator target](#an-ios-simulator-target)). That pool comes from its own
`DEVICEFARM_SIMULATOR_POOL_ARN` repository variable, since a pool holds physical or virtual devices,
never both. With that variable unset, the `ios-simulator` route is a green no-op as well.

## Dispatching from serve

The submitter and the workflow above are the headless path: one run packages the whole suite and
executes its scenarios back to back on a single reserved device. `bajutsu serve` (BE-0336) adds a
second path on the surface operators already use to dispatch runs and watch history, and the shape
changes. Instead of one serialized run, serve **fans the suite out one Device Farm run per
scenario**, so scenarios run in parallel. Worker job budgets and server concurrency caps bound how many run at once, not a single
device.

Neither the target nor the fan-out request names a batch provider (BE-0484). Each fan-out job routes
by its target's platform. Any worker serving that platform can take it, local or Device Farm. The
workers a deployment runs decide where the jobs land. The target needs a `subject.path` alone. That
file is the binary Device Farm installs on the reserved device:

```yaml
targets:
  showcase-compose:
    platform: android
    subject:
      id: com.example.showcase
      path: app-debug.apk         # the APK Device Farm installs on the reserved device
    paths:
      scenarios: demos/showcase/scenarios
```

The server does not submit these runs itself (BE-0448). Each fan-out job waits in the queue for a
worker, and a Device Farm worker is one that can take it. Such a worker's capability file,
`worker.yaml`, sets `environment: devicefarm`. That worker packages the run and submits it. It then
polls the run and posts the verdict back. The AWS role thus lives in the worker's environment, never
in the server's. The server and the worker may share one machine as two processes. Start the worker
with the file and no `--platform`:

```yaml
# devicefarm.worker.yaml
version: 1
environment: devicefarm
maxJobConcurrency: 4    # hold at most four Device Farm runs at once
drivers: [adb, xcuitest]
```

```bash
DEVICEFARM_PROJECT_ARN=arn:aws:devicefarm:us-west-2:123456789012:project:abc \
  bajutsu worker --worker-config devicefarm.worker.yaml --server-url http://localhost:8765
```

The worker reaches AWS through its own environment, not the config file. No ARN or credential lands
in a checked-in target. **`DEVICEFARM_PROJECT_ARN`** names the project. boto3 finds the AWS
credentials itself: an instance role, the `AWS_*` variables, or a named profile.
**`DEVICEFARM_REGION`** overrides the default `us-west-2` for an account pinned elsewhere. At
startup, the worker exits with the reason unless all three conditions below hold:

- The environment names `DEVICEFARM_PROJECT_ARN`, and the provider and its hooks load.
- The worker runs from a Bajutsu source checkout. Each run's package carries the checkout's
  `pyproject.toml`, `tests/`, and `bajutsu/`, which an installed Bajutsu lacks.
- The command line names no `--platform`. The phone belongs to the Device Farm host, so the worker
  drives no device of its own.

Once registered, the worker prints `provider registered: devicefarm`. It advertises these routing
tokens:

- `environment:devicefarm`, which keeps plain runs off the worker
- `host:<os>`, the token every worker advertises for its machine
- `job:run-intent`, which says the worker can turn a fan-out job into a batch
- one `kind:<kind>` token for each entry of its `worker.yaml`'s `kinds` list, which defaults to
  `[device]`; `kinds: [simulator]` thus advertises `kind:simulator` and no `kind:device`
  ([An iOS Simulator target](#an-ios-simulator-target))
- `platform:android` and `platform:ios`, the platforms Device Farm serves
- `route:android-device`, plus `route:ios-device` and `route:ios-simulator` for each iOS kind the
  worker opts into, the routes of the devices it reserves

It advertises no device-family token, since Device Farm picks a device by nothing more than its
platform and, on iOS, its device type
([BE-0557](../roadmaps/BE-0557-devicefarm-ios-simulator/BE-0557-devicefarm-ios-simulator.md)). A target
that names `runsOn.ios.family` thus never routes to a Device Farm worker. Its jobs wait for a
local worker that holds the family. Until one is live, they count in `bajutsu_unroutable_jobs`.

A fan-out job requires its target's `platform:<p>` token and `job:run-intent`. It also requires the
`route:<route>` token of its target's route, and its scenario's own `cap:` and `setting:` tokens,
which this worker never advertises, so the server sets them aside for it. A `kind: any` target
carries one `routeset:` token in their place
([capability routing](self-hosting.md#capability-routed-queues-be-0166)). An Android `any` target can
reach this worker through `route:android-device`. An iOS `any` target reaches it through its
Simulator set alone, on a worker that opts into Simulators. Its real-device set needs
`runner:resolve`, which local workers advertise and this worker does not. An iOS job adds its
target's device-family tokens. It
adds one `kind:<kind>` token per kind its runs take. A listed `runsOn.ios.kind` names those kinds.
Without one, the target's driver implies the kind. An iOS target meant for Device Farm thus declares
the scalar `kind: device`, or `kind: simulator` for a worker that opts into Simulators. A fan-out
job requires no `host:` or `environment:` token. A worker from
before BE-0484 lacks `job:run-intent` and leaves the job queued.

A worker advertising `environment:devicefarm` leases a fan-out job and no other job. Plain runs thus
never reach a Device Farm worker. A local worker serving the same platform may lease a fan-out job
as well. Registration alone puts an `environment:` token on a worker. `--capabilities` and
`$BAJUTSU_WORKER_CAPABILITIES` refuse that prefix at startup. They refuse `platform:`, `kind:`,
`route:`, and `runner:` as well. A worker given one refuses to start and names the prefix.

A fan-out job that no live worker can serve stays queued as unroutable, like any other job. A server
with no queue has no worker to take the fan-out, so it refuses `POST /api/run-set`.

The worker that leases a fan-out job decides where it runs. The same scenario may thus pass on a
Simulator and fail on a cloud device. The worker records its environment in the run's provenance,
as `workerEnvironment`. The report then names that environment. It also warns that another run of
the job may land elsewhere.

Unlike the headless submitter, the worker reserves one device per run through a device-selection
filter. It needs no device-pool ARN.

> **Config and scenario placement.** The worker composes a separate package for each job. The
> package holds those three parts of the source checkout, plus the readme and license files
> `pyproject.toml` names, which the install needs. The job's bundle directory goes under `bundle/`.
> The request names the config and the scenario relative to that directory. Where the bundle comes
> from depends on where the config lives:
>
> - **A config on the server's disk.** At the fan-out, the server zips the config's whole directory
>   into its object store. Every job of the fan-out carries that one archive, and the lease signs a
>   download link for it. The archive leaves out what a Device Farm package leaves out, such as
>   `.git`, `runs/`, and `tmp/`. A scenario thus keeps the fixtures, components, and binary it
>   references. The config travels as `bajutsu.config.yaml`, the name a worker looks for. The job
>   names no path on the server's machine, so a worker on any machine can lease it (BE-0465). With
>   the default `file://` store, the link points at the server itself.
> - **An uploaded bundle.** The job carries the bundle itself.
> - **The scenario store.** The job carries the config and the scenario text, and nothing else.
>
> A scenario outside the config's directory makes `POST /api/run-set` return a 400 error. The
> target's `subject.path` travels as written, and the worker resolves a relative one against the bundle
> directory. A missing binary fails the job before the worker uploads anything.
>
> **Application delivery.** A config on the server's disk carries its binary inside the archive. A
> job off the scenario store carries no binary. For such a job, the server stores the file that
> `subject.path` names in its object store during the fan-out. The lease then carries a signed download link for that file. The
> worker downloads the binary to the same `subject.path` inside the job's directory. It then checks the
> file's digest against the one the job names. Such a `subject.path` must name a file inside the config's directory, and the server
> needs an object store. Otherwise `POST /api/run-set` returns a 400 error.

> **The run on the device.** Device Farm installs the app upload on the reserved device before the
> test spec starts. The package thus leaves the binary out and carries a `devicefarm-host.worker.yaml`
> instead. Every run in the test spec takes that file as its `--worker-config`. Its `devicefarm-host`
> environment tells the run that the device is booted and the app is installed. The run then
> launches the installed build and never installs `subject.path`, on Android and iOS alike (BE-0465). A
> scenario cannot replace the build there. `reinstall: clean` keeps the installed build and clears
> its data. An `install` step fails, since the package holds no binary. On an iOS device, `erase` and
> permission grants fail, as on any real device.

> **The device kind.** An Android target sets `runsOn.android.kind: device`
> ([BE-0518](../roadmaps/BE-0518-android-routes-and-kind-any/BE-0518-android-routes-and-kind-any.md)).
> Device Farm reserves a real phone, and an Android target runs on an emulator by default. A job
> without the key requires `route:android-emulator`, which a Device Farm worker never advertises, so
> it waits in the queue for a worker that holds an emulator.

### An iOS target

An iOS target fans out like an Android one, with these differences:

- The target sets `platform: ios` and `runsOn.ios.kind: device`. Its `subject.path` names the
  `.ipa`, signed for Device Farm's devices (see
  [iOS re-signing](#ios-re-signing-and-real-device-capabilities)).
- The target declares `install` under `runsOn.ignoredSettings`. A run on a real iOS device cannot
  install `subject.path`, so the run refuses the setting unless the target declares it. On Device
  Farm, the device already holds the build, and the declaration records that fact:

  ```yaml
  runsOn:
    ignoredSettings:
      install: "Device Farm installs the .ipa before the test spec starts"
  ```
- Its `driver.runner.testRunner` names the device-build `.xctestrun`. To build the runner, run
  `make -C demos/showcase runner-build-device`. Copy the build's whole `Products` directory into the
  config's directory. The runner needs a signature from any development certificate, and its profile
  need not list Device Farm's devices.
- The config's directory travels whole, with no size cap. Keep it to the config, the scenarios, the
  `.ipa`, and the runner's products. Build output beside the config, such as `DerivedData/` or an
  `.xcarchive`, would travel too.
- The Device Farm worker's `drivers` lists `xcuitest`.

The worker submits an iOS job as an `XCTEST_UI` run, not the `APPIUM_PYTHON` run an Android job
takes. An iPhone refuses a runner whose profile does not list the device (`0xe8008012`). An
`APPIUM_PYTHON` run delivers the runner with its own signature. For an `XCTEST_UI` run, Device Farm
re-signs the test package for the device it reserves. The package carries the runner app at its
root. Bajutsu and the job's bundle sit beside it under `bajutsu-package/`, without the runner's
products. Before the run, the test spec copies Device Farm's re-signed runner to the path that
`driver.runner.testRunner` names.

The fan-out carries no secret to the Device Farm host. A scenario that reads `${secrets.*}` gets no
value there.

### An iOS Simulator target

A Device Farm worker can also run an iOS target on one of Device Farm's iOS Simulators
([BE-0557](../roadmaps/BE-0557-devicefarm-ios-simulator/BE-0557-devicefarm-ios-simulator.md)).
A Simulator target differs from the device target above in four ways:

- The target sets `runsOn.ios.kind: simulator`. Its `subject.path` names the Simulator `.ipa` inside
  the config's directory, the file the worker uploads. Device Farm installs it before the test spec
  starts, and the run drives that build. The headless submitter takes the `.ipa` from `--app`
  instead, so the showcase config below names no `subject.path`.
- The app upload is an unsigned Simulator build. `make -C demos/showcase swiftui-ipa-simulator`
  places the Simulator `.app` at `Payload/<name>.app` inside an `.ipa`. Device Farm does not re-sign
  a Simulator build.
- Its `driver.runner.testRunner` names the unsigned Simulator runner from
  `make -C demos/showcase runner-build`. Copy that build's whole `Products` directory, as for a
  device runner. Both builds need arm64.
- The rendered test spec sets `ios_test_host: macos_tahoe`, the only host that runs Simulators as of
  2026-12. Device Farm's
  [iOS custom host guide](https://docs.aws.amazon.com/devicefarm/latest/developerguide/custom-test-environments-hosts-ios.html)
  asks a Simulator run to name that host.

The worker reserves a device of type `VIRTUAL` for such a target and `PHYSICAL` for a device
target. A Device Farm pool holds devices of one type alone, so the headless submitter refuses a
`--device-pool-arn` whose pool reserves the other type, before it uploads anything. The showcase
config [`showcase.devicefarm.ios-simulator.config.yaml`](https://github.com/bajutsu-e2e/bajutsu/blob/main/demos/showcase/devicefarm/showcase.devicefarm.ios-simulator.config.yaml)
holds a complete Simulator target and the submit command.

A Simulator run takes the `ios-managed-simulator` settings route
([Configuration](configuration.md)). Device Farm boots the Simulator and installs the app, so the
run never erases, reboots, or replaces it. A scenario that needs `erase`, `install`, or
`seedPhotos` stops on the Device Farm host before any device work. Device Farm has reserved, and
bills for, the Simulator by then. A Device Farm worker advertises no `cap:` or `setting:` token, so
serve does not hold such a scenario back from it. The clipboard, `background`, `foreground`,
`clearKeychain`, and device-group steps are skipped by the preflight with a reason, since a Device
Farm host has not been shown to run them.

A Device Farm worker leases no Simulator job until its `worker.yaml` opts in with `kinds`:

```yaml
version: 1
environment: devicefarm
kinds: [device, simulator]
drivers: [adb, xcuitest]
```

The default is `[device]`, so an existing worker keeps Simulator fan-outs on the local workers that
served them before. The list replaces that default rather than extending it: a worker advertises
`kind:<kind>` for each kind it lists, so `kinds: [simulator]` drops `kind:device`. With the
opt-in, a Simulator fan-out may go to a local worker or to the Device Farm worker, and the first
worker to lease the job decides. The run's `workerEnvironment` records which one ran it. One target
does not suit both workers: a local worker installs a `.app`, while the Device Farm worker uploads an
`.ipa`. Run no local iOS Simulator worker beside a Device Farm worker that opts into Simulators.

Device Farm always bills an iOS Simulator run by the metered device minute. iOS device slots cover
physical devices alone, so an unmetered plan does not cover a Simulator run
([device slots](https://docs.aws.amazon.com/devicefarm/latest/developerguide/how-to-purchase-device-slots.html)).
Size `maxJobConcurrency` (below) with that bill in mind.

### The job budget

The worker owns the budget. The top-level `maxJobConcurrency` of its `worker.yaml` caps the jobs it
holds in flight. A job counts from its lease until the worker posts its result. While every slot
holds a job, the worker sends no lease request. Each running job keeps renewing its lease, which
keeps the worker registered as live. The queued Device Farm jobs thus never show as unroutable
during a backlog. A job that has posted its result and still uploads its evidence no longer counts.
The worker may then lease again.

Each job in flight holds one Device Farm device. With one worker, `maxJobConcurrency` is the exact
device cap. With two or more workers, the devices in use are the sum of their jobs in flight. The
operator keeps the sum of their `maxJobConcurrency` values within the account's quota. An omitted
`maxJobConcurrency` means one job at a time, a safe default for a Device Farm quota. `N` single-job
workers remain a valid alternative to one worker with `maxJobConcurrency: N`. They cost `N` copies
of the AWS environment, the source checkout, and the process.

A worker whose `maxJobConcurrency` is above one runs each job in a **slot**. A slot is a thread that
owns one leased job and its lease renewals. A slot also owns a workspace under `.slots/<n>/` and the
job's log. The workspace holds the job's run output, and the application binary unless the job's
`run-set` group stages one (see below). A workspace returns to the pool once its job has uploaded
its evidence. The next job thus never reuses a tree that an earlier job still uploads from. Size the
disk for one application binary per slot, one more per staged group under `.batch-groups/`, plus the
run trees still uploading.

The slots of one `run-set` fan-out share their uploads (BE-0484):

- **The application upload.** The first slot to need the binary uploads it. The other slots wait
  for that upload. A slot reuses it while any job with the same config, binary, platform, and target
  is in flight.
- **The test package.** A slot reuses a package of the same fan-out that holds its scenario. A
  lifecycle hook that sets a launch environment turns that reuse off. The packaged config then
  belongs to that one job.

A fan-out with no uploaded bundle stages its scenario files in `.batch-groups/<group id>/`. The
worker builds the package from that directory. The package thus holds every staged scenario of the
fan-out. The worker removes the directory once the fan-out's last job on the worker has finished.
When a shared upload fails, every slot that waited on it fails too. When Device Farm refuses a run
on a reused upload, the slot uploads its own copy and retries. When that retry succeeds, the worker
stops sharing and uploads once per job until it restarts. A retry that fails leaves sharing on. The
same error codes cover other bad arguments, so a refusal alone never turns sharing off.

Before it uploads anything, the worker checks each leased scenario against its `worker.yaml`. The
check is the one `bajutsu run --worker-config` makes
([Drivers](drivers.md#worker-capability-check-be-0450)). The worker judges every target on the
driver that Device Farm runs. That driver is `adb` for an Android request and `xcuitest`
for an iOS one. A scenario fails when `drivers` lacks that driver. It also fails when it declares
more targets than `maxTargetsPerJob` allows. A scenario file the worker cannot read fails too. The
job then fails with a `worker-capability-unsupported:` reason. The worker posts that reason through
the ordinary result route. Device Farm receives nothing. A job that resumes a stored run skips the
check, since an earlier attempt already submitted that run.

The server holds no budget of its own. It used to read a target's `cloudBatchBudget` and a request's
`deviceBudget`; BE-0452 removed both. A request that still names
`deviceBudget` gets a 400 error that points at `maxJobConcurrency`.

The server's concurrency caps apply to a fan-out's jobs at lease time (BE-0484). The caps are
global, per user, and per org. A fan-out's queued job holds no slot under them, while a plain run
waiting in the queue still holds one. A fan-out larger than the caps thus queues every scenario,
and workers run the jobs in turns. A worker asks for every free slot in one lease request. The
server fills those slots with jobs of one fan-out, up to the headroom the caps leave.

### Fanning a target out

The Replay tab dispatches a fan-out from the browser
([web UI](web-ui.md#replay--run-a-scenario-and-read-its-report)). Check **Fan out to workers**,
pick scenarios, and press Run. The tab offers the checkbox for every target, a web target included.

A `POST /api/run-set` request fans a target out. It needs the editor role, like `POST /api/run`.
Its body names the `target`. An optional `scenarios` subset narrows the run:

```json
{ "target": "showcase-compose", "scenarios": ["firstlook.yaml", "controls.yaml"] }
```

Omitting `scenarios` runs every scenario in the target's directory. Every requested name resolves to
its scenario **before** any dispatch, so one unknown name fails the whole request closed rather than
fanning out the good ones and erroring on the bad one. serve queues one job per scenario. The
workers serving the target's platform lease the jobs as their budgets allow. serve refuses the
request outright when it cannot honor it at all:

- any `environment` field. The server routes each job by its target's platform, so the request
  names no placement;
- a target whose platform is not `android`, `ios`, or `web`;
- an Android or iOS target with no `subject.path`. A web target needs none, and no Device Farm
  worker serves `platform:web`;
- a job that no live worker can serve, while live workers drive its route. Each of those workers
  lacks one of the scenario's `cap:` or `setting:` tokens. The response names the scenario. It
  lists the absent tokens in `missing`. The whole request fails, and serve queues no job;
- a config or scenario outside the config's directory, which the worker packages;
- for a config on the server's disk, a server with no object store to deliver the archive through;
- for a config on the server's disk, a path the archive cannot carry. A config path that leaves the
  directory is one, such as an absolute `paths.scenarios`. A `subject.path` or scenario under a
  left-out directory such as `tmp/` is another. The refusal spares an upload that would fail on
  the device cloud.
- a `scenarios` list that names one scenario more than once.

A continuous integration (CI) pipeline can fan out a project it uploaded (BE-0530). The request names a stored project bundle by its sha256 in `bundleArtifact`.
The fan-out then lists that bundle's scenarios directory. Each job carries the bundle, so the worker
packages the bundle's own tree. The request may also name a `binaryArtifact`, which replaces the
app at the target's `subject.path`:

```json
{ "target": "demo", "bundleArtifact": "<sha256>", "binaryArtifact": "<sha256>" }
```

Without a bundle, `serve` refuses both `binaryArtifact` and `scenariosArtifact` on a fan-out.
With one, `serve` refuses `scenariosArtifact` alone. The self-hosting guide shows how to build and
upload a bundle. See [the guide](self-hosting.md#running-a-ci-verdict-off-a-project-bundle-be-0530).

The jobs of one request form a **group** (BE-0484). The response names the group as `groupId`,
beside the `jobIds` it queued:

```json
{ "groupId": "5f0c…", "jobIds": ["41", "42"] }
```

`GET /api/run-set/<groupId>` reads the group back. Each job carries its status, its run's
`exitCode`, and its `runId`. The `conclusion` field sums up the group:

| `conclusion` | when |
|---|---|
| `pending` | a job is still queued or leased |
| `failure` | every job finished, and one that was not cancelled exited non-zero or reported no verdict |
| `cancelled` | every other job exited with code 0, and one was cancelled |
| `success` | every job finished with exit code 0 |

A job whose `status` is `done` has finished, whatever its assertions found. The exit code carries
the verdict. A continuous integration (CI) pipeline polls this route until `conclusion` leaves
`pending`. A group holds every scenario the request named. Either each scenario becomes a queued
job, or the request fails and queues none.

A pipeline may name the group itself with `groupKey`. The key holds at most 128 characters of
letters, digits, and `. _ / : -`. The key makes a retried request safe:

- The same key with the same request returns the existing group and queues nothing new. Its
  `jobIds` follow the order of the *first* request, not of the retry, so a pipeline that reorders
  its scenario list cannot pair the two by position.
- The same key with a different request gets a 409 error.

Two requests count as the same when they agree on each of these:

- the target
- the set of scenarios, in any order
- the config
- the application
- the run label
- the `failFast` flag
- the `notify` selections and the repository they publish to, when the request names any

The comparison leaves the placement out, since a request names none. A key registered before
BE-0484 unit 5 also covered the environment. Repeating that key after the upgrade returns 409.
BE-0499 added `failFast` to the comparison. A key registered before that change also
returns 409 after the upgrade.

A GitHub Actions job builds its key from four variables:

- `GITHUB_RUN_ID`
- `GITHUB_RUN_ATTEMPT`
- `GITHUB_JOB`
- `strategy.job-index`, the index of its matrix leg

A retry within one attempt then reuses the group, and a deliberate re-run gets a new one.

`POST /api/run-set/<groupId>/cancel` cancels every unfinished job of the group. Each job goes
through the same cancel as `POST /api/jobs/<id>/cancel`. The route needs the editor role in the
group's org. The response lists the jobs it cancelled. A queued job becomes `cancelled` at once. A
leased job keeps its `leased` status until its worker stops the run. Until then, `conclusion`
stays `pending`.

A request may also set `failFast: true` to stop the group once its first job fails (BE-0499).
The flag defaults to `false`, and serve refuses a value other than a boolean with a 400 error. A
job fails when it ends `failed`, or ends `done` without a cancel and reports an exit code other
than 0 — reporting none at all included, which the `conclusion` table above calls *reported no
verdict*. That is the same rule `conclusion` uses. The first such job cancels every unfinished job
of its group, as the group cancel does. A queued job becomes `cancelled` at once, and a leased
job stops at its worker's next lease renewal.

The flag never changes the verdict. A group with a failing job concludes `failure` with or
without it. Lease order decides which other scenarios ran before the stop. Two runs of one group
can thus differ in the set of scenarios they ran.

Each job of the group read carries `cancelReason`. A job that a cancel route stopped reads
`user`. A job that the group's own stop cancelled reads `failFast`. Every other job reads
`null`, a job its worker stopped on its own included. A job keeps the first reason recorded. A
job that a person cancelled thus reads `user` even when a sibling fails before its worker stops.

A request may also name a `notify` list of sinks that publish the group (BE-0500). The operator
defines each sink in the file that `serve` reads at startup. A request thus names a sink and
never a URL. A `github-check` sink writes the group as a GitHub check run. The check goes on the
commit that `headSha` names:

```json
{ "target": "demo", "notify": [{ "sink": "github", "headSha": "<40 lowercase hex digits>" }] }
```

serve refuses the request with a 400 error in these cases:

- `notify` is not a list of objects, or a selection carries a field other than `sink` and
  `headSha`;
- a selection names a sink the server does not define, or names one sink twice;
- a `github-check` selection has no `headSha` of 40 lowercase hexadecimal digits;
- the caller has no machine session. The check goes to the repository the session verified. A
  browser session or the shared token thus cannot name a `github-check` sink.

[Self-hosting](self-hosting.md#publishing-a-run-set-as-a-github-check-run-optional-be-0500) covers
the sink file, the GitHub App, and what the check shows.

Both routes answer 404 for a group of an org the caller does not belong to. The cancel route also
answers 404 to a member below the editor role in the group's org. A `GET` still reads that group. A pipeline reaches the
groups of its own org alone, and may read them but not cancel them. The machine allowlist opens
`POST /api/run-set` and `GET /api/run-set/<groupId>`. The group cancel stays a person's act.

### Restart and lease loss

A run is **durable across a restart** of the server or the worker. Device Farm names each scheduled
run by an Amazon Resource Name (ARN). The worker sends that ARN to the server over HTTP as soon as
Device Farm accepts the run. The server stores the ARN for the worker that holds the job's lease. It
refuses every other worker. A repeat of the ARN it already holds succeeds from any worker. The
worker retries a transport error or a `5xx` for up to six minutes. A worker that leases the job
later receives the stored ARN with its lease. That worker resumes polling the same run without
uploading or scheduling anything again. The job thus holds one device for the whole 150-minute
poll. No worker needs a database connection for it.

Each run carries its job id as its name on Device Farm, so an operator can find the run of a job.
A worker may stop after Device Farm schedules a run but before the server stores the run's ARN.
That run then has no owner. The job submits again, and the first run keeps its device until Device
Farm ends it.

A worker gives a run up in five ways:

| Event | What happens to the run | What the worker posts |
|---|---|---|
| The server relays the job's cancel to the worker, or a stop signal reaches a worker whose `maxJobConcurrency` is one | The worker stops the run through Device Farm's `StopRun` call | The job, as cancelled |
| A stop signal reaches a worker whose `maxJobConcurrency` is above one | The worker leaves a run whose ARN the server stored, and the next worker to lease the job resumes it. It stops a run whose ARN the server does not hold, since nobody could resume that run | Nothing; each lease lapses, and the next worker posts the result |
| The lease is lost after the server stored the ARN | The run continues, and the next worker to lease the job resumes it | Nothing; the next worker posts the result |
| The server answers `409` to the ARN because the lease is gone | No worker could resume the run, so the worker stops it | A result the server ignores, since the lease moved on |
| The server refuses the ARN with another `4xx` (a server or configuration error), or six minutes of retries run out | The server holds no ARN to resume from, so the worker stops the run and logs the error | The job's error, so the job ends without a verdict |

A cancel that arrives while the worker is still uploading schedules no run at all. A slot worker
treats a stop signal as a shutdown, not as a cancel. The signal ends the lease requests, and every
lease in flight lapses. A restart or another worker then picks the jobs up. The worker waits for its
slots to leave their runs and for uploads already under way. Then it exits. A second SIGINT exits
without waiting.
`bajutsu worker --once <spec.json>` with the same `worker.yaml` submits one batch spec with no
server. Its `batch.app_path` is a path on that machine, and it stores no ARN. A SIGINT, SIGTERM, or SIGHUP
stops its scheduled run the same way a cancel does.

None of this touches the verdict. Each Device Farm run reports pass or fail from Bajutsu's own
`manifest.json`, exactly as a local run does. The worker lands the downloaded run and uploads it.
serve's report viewer and history then render it like any other run. A submission that fails before
any verdict posts its reason as the job's error. The submission and polling
machinery stays off the `run`/CI verdict path, with no large language model (LLM) call on it (prime
directive 1).

## Batch lifecycle hooks (BE-0435)

`render_test_spec`'s `pre_test_commands` hook (BE-0432) handles **device-host setup**: commands that run as shell on the Device Farm host, during the run. Some per-run setup cannot run there. It must happen in the worker that submits the run, before packaging. Minting a short-lived credential that the app must receive through its launch environment is one example.

`BatchLifecycleHook` covers that gap. A hook runs in the worker whose environment is `devicefarm`, around one `DeviceFarmBatchProvider.submit` call. The server runs none:

- **`before_submit(ctx)`** — called before the package is built. It may populate `ctx.launch_env` with key/value pairs. Bajutsu merges them into the packaged config's `targets.<target>.subject.launch.env` before upload, so the app receives them as launch environment variables.
- **`after_run(ctx, verdict)`** — called in a `finally` after the verdict is collected (or with `verdict=None` when the run fails before a verdict is available), in reverse hook order so teardown mirrors setup. A hook whose `after_run` raises does not stop the remaining hooks. Once `submit` collects a verdict, it logs every teardown error and raises none. A failed credential release thus never discards a finished run. Without a verdict, `submit` raises one teardown error and logs the others. The raised one comes from the last-registered hook that raised.

`BatchContext` carries the run's `request`, `work_dir`, `job_id` (the stable per-job identifier, useful for looking up per-job state across a restart), and the mutable `launch_env` dict.

Since the worker dispatch (BE-0448), `work_dir` is the job's bundle directory. The request names
`request.config` and `request.scenario` by their paths inside it. `request.app_path` keeps the
target's `subject.path` as written. A hook that reads the binary resolves a relative value against
`ctx.work_dir`, not its own working directory. The slots of one `run-set` fan-out may share one
`work_dir` (BE-0484). Other jobs then reuse the package built from it. A hook must treat
`ctx.work_dir` as read-only. A worker that runs from a source checkout puts the
bundle under `bundle/` inside the package. A `pre_test_commands` command that names a file beside
the config needs the `bundle/` prefix on the Device Farm machine.

### Wiring hooks

Hooks are wired at **process start only**, through the `BAJUTSU_BATCH_HOOKS` environment variable, a comma-separated list of `module:factory` paths. Bajutsu imports each module and calls the named factory (no arguments) to produce one hook instance. A worker whose `maxJobConcurrency` is above one shares that instance across its slots. Its hooks may then run at the same time, so a hook must be thread-safe and keep per-run state keyed by `ctx.job_id`:

```bash
BAJUTSU_BATCH_HOOKS=myapp.hooks:make_proxy_hook,myapp.hooks:make_audit_hook \
  bajutsu worker --worker-config devicefarm.worker.yaml
```

A deployment ships its hook module in the worker's image and names it in that variable. A hook that fails to load stops the worker at startup. No `serve` endpoint, config field, or batch-request field may select or configure a hook. Hook identity comes only from the deploy-time environment (the same trust boundary as `pre_test_commands`).

```python
# myapp/hooks.py
from bajutsu.serve.batch_provider import BatchContext, BatchLifecycleHook

class ProxyHook(BatchLifecycleHook):
    def before_submit(self, ctx: BatchContext) -> None:
        psk = _mint_session_key(ctx.job_id)      # caller-owned credential store
        ctx.launch_env["PROXY_HOST"] = "proxy.internal"
        ctx.launch_env["PROXY_PSK"] = psk

    def after_run(self, ctx: BatchContext, verdict) -> None:
        _revoke_session_key(ctx.job_id)           # caller-owned credential store

def make_proxy_hook() -> ProxyHook:
    return ProxyHook()
```

> **Security note.** Values injected through `ctx.launch_env` land in the packaged run config. That config is stored as a Device Farm artifact, visible to principals with access to the deployment's own Device Farm project. Hooks that inject secrets should mint **short-lived, per-run values** (the motivating case) rather than long-lived ones.

### Key-collision guard

On-device, the launch-environment merge order is `{**target_env, **preconditions.subject.launch.env}`, so a scenario's `preconditions.subject.launch.env` wins over the target-level value. If a hook injects a key that a scenario's preconditions also set, the scenario would silently override the injected value. To surface this early, `submit` checks the scenario file and **fails loudly at submit time**, naming the scenario, the key, and the file, before any upload happens.

### Checkpoint-resume behaviour

When a run restarts mid-poll (the worker re-leases the job), `before_submit` is skipped because the run is already scheduled and packaged. `after_run` still runs once the resumed run's verdict is collected. A hook that mints credentials in `before_submit` should persist them keyed by `ctx.job_id`, so that `after_run` can retrieve and release them after a restart.

## The manual serial-resolution proof of concept

The one empirical unknown is whether Bajutsu's Android backend picks up the Device Farm host's
reserved device. The `pre_test` `adb devices` should list it, and `bajutsu run --udid booted`
should resolve it. Proving this end to end needs a real AWS account, credentials, a Device Farm
project, and billing. The proof is thus **not** part of the deterministic `make check` gate, which
must run anywhere with no cloud account. The proof itself is a manual, human procedure:

1. Create a Device Farm project and a device pool in `us-west-2`; note their ARNs.
2. Build the showcase Compose debug APK: `make -C demos/showcase/android compose-build`.
3. Run the submitter (or the workflow) against one scenario, e.g. `scenarios/firstlook.yaml`.
4. Confirm from the downloaded artifacts that `adb devices` listed the reserved device and the
   scenario produced a `manifest.json` with the expected verdict. The submitter extracts the
   CUSTOMER_ARTIFACT zip (the `runs/` tree with the manifests) into the destination. It writes
   Device Farm's plain-file artifacts, the device and test-spec logs that carry the `adb devices`
   output, under a `logs/` subdirectory alongside it.

Once confirmed for your account, the workflow can run the fuller scenario set on demand.

## The manual iOS device-signing proof of concept

iOS adds an unknown that the Android route never faces: the batch upload must carry a **signed
device build**. Device Farm installs the app on a physical device, so it needs a device `.ipa`
rather than the unsigned Simulator `.app` that the Simulator lanes emit. The XCUITest runner must
also already carry a device-valid signature, because Device Farm re-signs the app but not the
runner (BE-0288). Proving the iOS route end to end thus needs both an **Apple Developer account**,
to sign the build, and an **AWS Device Farm account**. The proof is **not** part of the
deterministic `make check` gate, which stays unsigned and runs anywhere with no Apple or AWS
account. The proof itself is a manual, human procedure:

1. Create a Device Farm project and a device pool of iOS devices in `us-west-2`; note their ARNs.
2. Build the two device-signed artifacts. The app takes your 10-character Apple Team ID. Sign that
   team into Xcode, so `-allowProvisioningUpdates` can mint the development profile. The runner
   reads your [signing file](ios-device-cloud.md#the-signing-file) instead (BE-0456). Pass
   `SIGNING=<path>` to name one explicitly:

   ```bash
   make -C demos/showcase swiftui-ipa-device    DEVELOPMENT_TEAM=<your-10-char-team-id>
   make -C demos/showcase runner-build-device
   ```

   The first emits the app `.ipa` at `demos/showcase/ios/swiftui/build/export-device/BajutsuShowcaseSwiftUI.ipa`;
   the second emits the device-signed `BajutsuRunner.xctestrun` under
   `BajutsuKit/Runner/build/dd-device/Build/Products`. An app build with `DEVELOPMENT_TEAM` unset,
   or a runner build with no signing file, fails fast with a clear message rather than producing an
   unsigned artifact.
3. Run the submitter against one scenario, e.g. `scenarios/firstlook.yaml`, with the iOS platform
   selected. Use the same `--platform ios` command from [Using the submitter](#using-the-submitter)
   above, drop its `--package-only` dry-run flag, and add `--project-arn <project-arn>
   --device-pool-arn <device-pool-arn>` to submit the run. That command already packages the
   runner's whole `Products` directory (`--package BajutsuKit/Runner/build/dd-device/Build/Products=.`),
   so the `.xctestrun`'s `__TESTROOT__` test bundles beside it travel with the upload; the file alone
   is not enough. `--platform ios` selects the XCUITest backend, the `IOS_APP` upload type, and the
   `--udid "$DEVICEFARM_DEVICE_UDID"` argument the reserved device resolves through.
4. Confirm from the downloaded artifacts that the scenario produced a `manifest.json` with the
   expected verdict. As on the Android route, the submitter extracts the CUSTOMER_ARTIFACT zip (the
   `runs/` tree with the manifests) into the destination and writes Device Farm's plain-file
   artifacts under a `logs/` subdirectory alongside it. Read the verdict from Bajutsu's own
   `manifest.json`, never from Device Farm's PASSED/FAILED classification. Expect the re-signed
   behavior for any feature that depends on a dropped entitlement. Expect the preflight to skip a
   scenario that uses `simctl`-backed device control or a permission grant. These are the two
   [real-device caveats](#ios-re-signing-and-real-device-capabilities) above.

Once confirmed for your account, the workflow can run the fuller iOS scenario set on demand, the same
way it does for Android.

## The manual iOS Simulator proof of concept

A manual proof of concept for the [iOS Simulator target](#an-ios-simulator-target) ran on
2026-12-01. An unsigned showcase build passed `scenarios/firstlook.yaml` on a Device Farm iPhone 16
Simulator, and the verdict came from the `manifest.json` Bajutsu wrote on the test machine. That
run, with a sweep of the `simctl` capabilities on the same host, settled what Device Farm's
documentation left open for iOS
([BE-0557](../roadmaps/BE-0557-devicefarm-ios-simulator/BE-0557-devicefarm-ios-simulator.md)):

| Question | Finding |
|---|---|
| Whether Device Farm boots the Simulator and installs the app before `pre_test` | yes |
| Whether `$DEVICEFARM_DEVICE_UDID` names the Simulator | yes |
| Whether the test spec can call `xcrun simctl` | yes, except `pbcopy` |
| Whether the `IOS_APP` upload type accepts a Simulator `.ipa` | yes |
| Whether an `XCTEST_UI` run on a Simulator follows a custom test spec | yes |

Two questions stay open:

| Question | What depends on the answer |
|---|---|
| Whether `ios_test_host: default` can replace the `macos_tahoe` pin for a Simulator | the test host the spec pins |
| Whether a platform-only selection can reserve an Android emulator | the Android device selection |

The proof of concept pinned the host, so it left the first question open. An iOS run cannot answer
the second. To repeat the proof, create a pool of iOS Simulators (`DEVICE_TYPE` `VIRTUAL`) in
`us-west-2`, then run the submit command in the showcase Simulator config, or dispatch the workflow
with `route: ios-simulator`. Read the verdict from Bajutsu's own `manifest.json`, never from Device
Farm's PASSED/FAILED classification.
