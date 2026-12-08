# Run on real devices and Device Farm

Run a target on a physical iPhone or iPad, or hand a batch of scenarios to AWS Device Farm. The verdict still comes from Bajutsu's own manifest, never from the provider's run result. This page covers the iOS device kind, the signing file, and the Device Farm submit and worker paths.

## Prerequisites

- A target for the platform under test. See [the config reference](../reference/config.md).
- For a local device: a Mac with Xcode, a trusted and attached device, and an Apple developer team.
- For Device Farm: the `aws` extra (`uv sync --extra aws`) and an AWS project and device pool.
- Neither path runs in a cloud sandbox. Do the build and the run on the machine that holds the device.

## Run on a real iOS device

### Choose the kind

`runsOn.ios.kind` decides where a target runs. It takes `simulator` (the default), `device`, `any`, or a list of kinds.

```yaml
targets:
  showcase-swiftui:
    platform: ios
    runsOn: { ios: { kind: device } }
    driver:
      runner:
        testRunner: BajutsuRunner.xctestrun
```

- A list runs the target once per kind. `any` runs it once, on whichever kind can.
- `bajutsu run --kind device` keeps only the named kinds of the target. A kind the target does not declare exits 2.
- A target that can run on a device cannot declare a pool condition (`model`, `os`, `family`): a physical device has no pool to match, so the load fails.

### Build the signed runner

A device needs the XCUITest runner signed with your team. The signing belongs to the person running Bajutsu, so it lives outside the repository.

1. Write the signing file. The lookup order is `--signing`, then `BAJUTSU_SIGNING_FILE`, then `~/.config/bajutsu/signing.yaml` (or under `$XDG_CONFIG_HOME`).
2. Build the runner once: `uv run bajutsu runner build --device`. A target with no `testRunner` then resolves to that build.
3. Pass `--force` to rebuild over a matching cached build. Pass `--out <dir>` to also copy the Products directory, for [Device Farm packaging](#package-and-submit-a-batch).

| Key | Meaning |
|---|---|
| `teamId` | Apple developer team. Required. |
| `bundleIdPrefix` or `bundleIds` | Exactly one. A prefix derives the host and UI-test identifiers. `bundleIds` names `host` and `uitests` outright, and they must differ. |
| `signing` | `automatic` (default) or `manual`. |
| `manual` | For `manual`: `identity`, and exactly one of `profile` or `profiles` (`host` and `runner`). |

An unknown key is an error. See [the CLI reference](../reference/generated/cli.md#bajutsu-runner-build) for the build options.

### How the host reaches the device

| Channel | How |
|---|---|
| Runner and bridges | The host dials the device over usbmuxd (`/var/run/usbmuxd`), so no extra tool is needed. A USB attachment is preferred over a network one. |
| Network collector | A device cannot reach the host's loopback. The app is offered a list of host addresses and keeps the first that answers. |

Narrow the address list with `driver.runner.hostAddress` (comma separated) or the `BAJUTSU_HOST_ADDRESS` variable, which wins. `doctor` adds a `real device reachable` check: a device usbmuxd does not list is not runnable.

### What a device skips

The `ios-device` route declares fewer capabilities than the Simulator. A scenario that needs a missing one stops at preflight. The tables in [capabilities](../reference/generated/capabilities.md) are the source.

| Missing on a device | Examples |
|---|---|
| Step capabilities | `deviceControl.*` (permissions, push, clipboard, status bar, keychain), `appTrace`, `deviceLog`, `video`, `renderGrid`. |
| Launch settings | `erase`, `install`, `seedPhotos`, `permissions.*`. |
| Kept | `locale`, `launchEnv`, `launchArgs`, `deeplink`. |

A setting the route cannot apply fails the run before device work. To run without it, declare it under `runsOn.ignoredSettings` with a reason, and the report shows that reason.

## Run on AWS Device Farm

A batch submit uploads the app and a test package, schedules one Device Farm run, polls it, and downloads the artifacts. The test spec runs `bajutsu run` for each scenario on the reserved device. The verdict is Bajutsu's: `submit` exits 0 only when every scenario passed.

### Package and submit a batch

1. Build the package and spec without submitting. This needs no AWS credentials:

   ```sh
   uv run python scripts/devicefarm_submit.py --package-only \
     --platform ios --target showcase-swiftui \
     --config demos/showcase/devicefarm/showcase.devicefarm.ios.config.yaml \
     --scenario scenarios/stable_list.yaml --app build/Showcase.ipa \
     --package demos/showcase=demos/showcase
   ```

2. Submit the same command without `--package-only`, adding `--project-arn` and `--device-pool-arn`.
3. Read the last lines: `bajutsu verdict: PASS (n/m)`, then any failed scenario names. Artifacts land in `--dest` (default `devicefarm-artifacts`).

| Option | Meaning |
|---|---|
| `--platform` | `android` (default) or `ios`. Picks the backend, device id, and app upload type. |
| `--app` | The app to install: an `.apk` for Android, an `.ipa` for iOS. |
| `--package SRC=ARCNAME` | A file or directory to put in the test package. Repeat it. |
| `--scenario` | A scenario path inside the package. Repeat it. |
| `--out`, `--dest` | The package zip, and the artifact download directory. |
| `--python-version` | The Python the host installs. Default `3.13`. |

For iOS the script reads the target's `runsOn.ios.kind` from the packaged config, so `--config` must be in a `--package` entry. It refuses a pool whose device type disagrees: `device` needs a physical pool and `simulator` a virtual one. A pool that names no type is let through.

### Limits in the code

| Limit | Value |
|---|---|
| Run wait | 150 minutes, then the submit fails. |
| Status polling | Starts at 3 s and doubles to a 30 s ceiling. |
| Control-plane region | `us-west-2`. The server path reads `DEVICEFARM_REGION` to override it. |
| App upload | Android `.apk` only (not `.aab`). iOS `.ipa`. |
| Package | Entries are zipped with pinned timestamps, so two builds of one tree match. |

### The test spec and iOS re-signing

The test spec installs Python and Bajutsu from the package, probes that the reserved device is visible, then runs each scenario. An Android run uses the `APPIUM_PYTHON` test type.

An iOS run uses `XCTEST_UI`. Device Farm re-signs that package, so the runner installs on whichever device the run reserves. The runner app sits at the package root and Bajutsu moves under a package directory. Build the runner with `bajutsu runner build --device --out <dir>` and package the Products directory. A Simulator kind names Device Farm's Simulator test host in the spec.

The demo configs under `demos/showcase/devicefarm/` are working inputs for each platform and kind.

## Fan out to Device Farm from the server

A worker can submit to Device Farm for a run-set instead of running scenarios itself. Each job becomes a Device Farm batch.

1. Give the worker host AWS credentials and set `DEVICEFARM_PROJECT_ARN`. Set `DEVICEFARM_REGION` only for an account pinned outside `us-west-2`.
2. Write a `worker.yaml` with `environment: devicefarm`. `kinds` (default `[device]`) lists `device`, `simulator`. See [the worker.yaml keys](self-hosting/workers.md#the-workeryaml-file).
3. Start the worker with `--worker-config <path>`. It takes no `--platform`.
4. Post a run-set from the UI. See [run-set fan-out](web-ui.md#run-set-fan-out).

The server registers the provider only when `DEVICEFARM_PROJECT_ARN` is set, and the worker stops at startup with that reason when it is missing. Bajutsu must run from a source checkout, because each job's package is composed from `pyproject.toml`, `tests/`, and `bajutsu/`. A worker with `environment: devicefarm` advertises `environment:devicefarm`, and jobs route to it by that token. See [how jobs are routed](self-hosting/workers.md#how-jobs-are-routed).

A Device Farm device is reserved by the worker, not read from a pool, so a target that declares a `runsOn` condition fails the job. `environment: devicefarm-host` names the run inside a package. `bajutsu worker` refuses it.

## Troubleshooting

| Symptom | Cause and fix |
|---|---|
| `usbmuxd does not list device` | The device is not attached or not trusted. Unlock it and accept the trust prompt. |
| `signing file not found` | A path from `--signing` or `BAJUTSU_SIGNING_FILE` does not exist. A missing default file means none. |
| `device pool ... reserves ... devices` | The pool type and `runsOn.ios.kind` disagree. Use a pool of the other type, or change the kind. |
| `needs boto3` | Install the `aws` extra with `uv sync --extra aws`. |
| `registered no provider` | Set `DEVICEFARM_PROJECT_ARN` for the worker. |
