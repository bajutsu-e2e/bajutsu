# Add workers

A worker is a process that leases queued jobs from the control plane, runs them, and uploads the results. Add a Mac worker for the iOS Simulator and a Linux container for web (Playwright) runs. The server never runs a job, so a queue with no matching worker waits.

## Prerequisites

- A running server. See [the server deployment](server.md) or [single-machine hosting](single-machine.md).
- The server's operator token (`BAJUTSU_SERVE_TOKEN`).
- A worker reaches only the server's URL. It needs no database or object-store credentials: uploads use presigned URLs the server signs.

## Add a Mac worker

1. Install the project on the Mac with `make setup`. The Mac must stay logged in, because the Simulator needs a GUI session.
2. Set the server address and the token, then start the worker:

   ```sh
   export BAJUTSU_SERVER_URL=https://bajutsu.example.com
   export BAJUTSU_TOKEN=<the operator token>
   export ANTHROPIC_API_KEY=...   # only for AI paths such as record
   uv run bajutsu worker --platform ios
   ```

3. Read the startup output. The worker prints `advertising capabilities:` and its workspace. A job is leased only if the worker advertises every token the job needs.

`--platform` takes a comma list from `ios`, `android`, and `web`. It defaults to `ios`. A platform whose driver the host cannot run, or that the `worker.yaml` omits, stops the worker at startup with the reason. The token travels in `BAJUTSU_TOKEN`, not in `argv`, so it stays out of the process list.

## Add a Linux web worker

A web run needs no GUI. The compose stack has an optional container for it:

```sh
cd deploy/self-host
docker compose --profile web-worker up -d --build
```

The `worker-web` service builds `worker-web.Dockerfile`, installs the `worker-web` extra and Chromium, and runs `bajutsu worker --platform web`. It reads `BAJUTSU_SERVER_URL` and `BAJUTSU_TOKEN` from the environment. The compose file sets them from `BAJUTSU_SERVE_TOKEN`, so set that in `.env`.

## Worker options

| Option | Default | Meaning |
|---|---|---|
| `--server-url` | `$BAJUTSU_SERVER_URL`, else `http://localhost:8765` | Control-plane address. |
| `--token` | `$BAJUTSU_TOKEN` | Operator token. |
| `--platform` | `ios` | Platforms this worker drives. |
| `--worker-config` | the shipped default | The `worker.yaml` in force. Replaces the default whole, never merged. |
| `--workdir` | a temporary directory | Where jobs run. Removed when the worker stops. |
| `--poll-interval` | 2.0 s | Wait between lease attempts when idle. |
| `--heartbeat-interval` | 30.0 s | Lease heartbeat during a run. Keep it under the lease timeout. |
| `--worker-id` | `worker-<pid>` | Name shown in the Workers section. |
| `--machine-id`, `--server-state-dir` | none | Join the server machine's identity. Only for a worker on the server's own machine. |
| `--once` | none | Run one job spec from a JSON file with no server and exit with its exit code. |

The full list is in [the CLI reference](../../reference/generated/cli.md#bajutsu-worker). `--capabilities` and `BAJUTSU_WORKER_CAPABILITIES` still add tokens, but print a notice. Use `worker.yaml` instead.

## The worker.yaml file

`--worker-config <path>` names the one capability file in force. The worker does not search the working directory or read an environment variable. The shipped default is `bajutsu/common/capability/worker.yaml`: `environment: local`, every driver, and builds for iOS and Android. Unknown keys fail the load. No generated schema covers this file, so the keys are listed here.

| Key | Type | Default | Meaning |
|---|---|---|---|
| `version` | `1` | required | Schema version. |
| `drivers` | list | required | Drivers offered: `xcuitest`, `adb`, `playwright`, `fake`. |
| `environment` | string | `local` | Where jobs run: `local`, `leased`, `appium`, `devicefarm`, or `devicefarm-host`. |
| `maxJobConcurrency` | integer | 1 | Jobs in flight. Above 1 needs a device-cloud environment. |
| `maxTargetsPerJob` | integer | none | Targets one scenario may declare, across drivers. |
| `realDevices` | boolean | on when unset | Whether a local `xcuitest` worker also takes attached iPhones. `false` keeps it Simulator-only. |
| `androidKinds` | list | both | `emulator`, `device`. The Android route is advertised only while a device of an allowed kind answers over adb. |
| `build` | list | `[ios, android]` | Platforms whose app this worker may build from `subject.build`. `[]` builds none. |
| `commandExecution` | map | see below | Whether a config's commands run. See [the command-execution policy](server.md#command-execution-policy). |
| `namedCommands` | map | empty | Operator-installed scripts a config may call by name. |
| `appium` | map | none | `endpoint` (an http(s) URL) and `platform: ios`. Required with `environment: appium`. |
| `lease` | map | none | `command` (argv), `acquireTimeout`, `releaseTimeout`. Required with `environment: leased`. |
| `platforms` | list | none | `ios`, `android`. Required with `environment: leased`. |
| `kinds` | list | `[device]` | `device`, `simulator`. For `environment: devicefarm` only. |

A device-cloud worker takes no `--platform`: the provider's host owns the devices. See [device cloud](../device-cloud.md).

```yaml
version: 1
environment: local
drivers: [playwright]
maxTargetsPerJob: 2
```

## How jobs are routed

Every job carries the capability tokens it needs. A worker advertises a token set and leases the oldest queued job whose tokens it covers.

| Token | Means |
|---|---|
| `platform:<name>` | The worker drives `ios`, `android`, or `web`. |
| `host:<os>` | The operating system. An iOS job requires `host:darwin`. |
| `machine:<id>` | The worker shares the server machine, for jobs that name files by their paths there. |
| `route:<route>` | The worker drives that environment route now. |
| `cap:<route>:<capability>` | The route supports a step capability. See [capabilities](../../reference/generated/capabilities.md). |
| `setting:<route>:<key>` | The route applies a launch setting. |
| `device:<family>` | A real iPhone or iPad of that family is connected. |
| `kind:<kind>` | The device kind, `simulator` or `device`, that the worker serves an iOS run-set job on. |
| `runner:resolve` | The worker resolves the XCUITest runner itself, which a real-device job with no pinned `testRunner` needs. |
| `environment:<name>` | The worker submits to that device cloud. |
| `build:<platform>` | The worker can build that platform's app. |
| `command-execution:<source>`, `named-execution:<source>`, `named-command:<name>` | What its command policy and installed scripts allow. |
| `job:run-intent` | The worker resolves a fan-out job. |

Reserved prefixes are rejected in hand-written tokens, because a forged token could pull a job onto a worker that cannot run it. A worker re-reads its connected real devices every 15 seconds, so a plugged-in phone routes within that time.

A queued job that no live worker can serve is counted by `bajutsu_unroutable_jobs`. The fix is a worker with the missing token. Check the startup output of each worker for what it advertises.

## Leases

| Setting | Default | Variable on the server |
|---|---|---|
| Lease timeout | 120 s | `BAJUTSU_LEASE_TIMEOUT_SECONDS` |
| Attempts before a job fails | 3 | `BAJUTSU_LEASE_MAX_ATTEMPTS` |
| Decline window | 3600 s | `BAJUTSU_DECLINE_WINDOW_SECONDS` |

- The worker heartbeats while a run is in flight. A heartbeat answers 409 when the lease was reclaimed, and the worker stops.
- A lease with no heartbeat for the timeout returns the job to the queue. After the last attempt the job fails.
- A worker not seen within the timeout is dropped from the routing pool.
- A result from a worker that lost the lease is ignored (409), so a stale worker cannot overwrite the winning run.
- A `leased` worker that cannot borrow a device declines the job. The job returns to the queue until the decline window closes, then it fails.
- A cancel reaches the worker as a flag on its next heartbeat. See [cancel semantics](../web-ui.md#cancel-semantics).

## Evidence upload

1. Before it posts the result, the worker asks `POST /api/worker/artifact-urls` for presigned PUT URLs and uploads the run tree. A failure here fails the job.
2. The server holds the store credentials and fixes the key prefix per org. Each worker-supplied file path is checked, so a worker cannot write outside its job's prefix.
3. With `--evidence-store` (or `BAJUTSU_EVIDENCE_STORE`) on the server, the worker also uploads a copy after the verdict through `POST /api/runs/{id}/upload-urls`. That copy is best-effort: a failure is logged and never changes the result.

Symlinks and files outside the run directory are never uploaded. The worker posts log lines to the server while the job runs. The server caps a post at 500 lines of 8 KiB each, and the full console log arrives with the upload.
