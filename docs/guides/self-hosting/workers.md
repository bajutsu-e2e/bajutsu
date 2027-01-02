# Add workers

A worker is a process that leases queued jobs from the control plane. It runs them and uploads the results. Add a Mac worker for the iOS Simulator and a Linux container for web (Playwright) runs. The server never runs a job. A queue with no matching worker waits. For how the server and a worker split a job, see [serve and workers](../../internals/serve-and-workers.md).

## Prerequisites

- Linux or macOS. On Windows, run the worker inside WSL2 ([Windows](../../start/windows.md)).
- A running server. See [the server deployment](server.md) or [single-machine hosting](single-machine.md).
- The server's operator token (`BAJUTSU_SERVE_TOKEN`).
- A worker reaches the server's URL alone. It needs no database or object-store credentials.
  Uploads use presigned URLs the server signs ([`worker_upload.py`](../../../bajutsu/serve/cli/worker_upload.py)).

## Add a Mac worker

1. Install the project on the Mac with `make setup`. The Mac must stay logged in, because the Simulator needs a GUI login.
2. Set the server address and the token, then start the worker:

   ```sh
   export BAJUTSU_SERVER_URL=https://bajutsu.example.com
   export BAJUTSU_TOKEN=<the operator token>
   export ANTHROPIC_API_KEY=...   # for AI paths alone such as record
   uv run bajutsu worker --platform ios
   ```

3. Read the startup output. The worker prints `advertising capabilities:` and its workspace. The control plane leases a job to a worker that advertises every token the job needs.

`--platform` takes a comma list from `ios`, `android`, and `web`. It defaults to `ios` ([`worker_capabilities.py`](../../../bajutsu/serve/cli/worker_capabilities.py)). The worker stops at startup, with the reason, in two cases. Its driver cannot run on the machine. Or the `worker.yaml` omits the platform. The token travels in `BAJUTSU_TOKEN`, not in `argv`, so it stays out of the process list.

## Add a Linux web worker

A web run needs no GUI. The compose stack has an optional container for it:

```sh
cd deploy/self-host
docker compose --profile web-worker up -d --build
```

The `worker-web` service builds [`worker-web.Dockerfile`](../../../deploy/self-host/worker-web.Dockerfile) and installs the `worker-web` extra and Chromium. It runs `bajutsu worker --platform web`. It reads `BAJUTSU_SERVER_URL` and `BAJUTSU_TOKEN` from the environment. The compose file sets them from `BAJUTSU_SERVE_TOKEN`, so set that in `.env` ([`docker-compose.yml`](../../../deploy/self-host/docker-compose.yml)).

## Worker options

| Option | Default | Meaning |
|---|---|---|
| `--server-url` | `$BAJUTSU_SERVER_URL`, else `http://localhost:8765` | Control-plane address. Give the final URL: the worker refuses a redirect, so its token never goes to another address. |
| `--token` | `$BAJUTSU_TOKEN` | Operator token. |
| `--platform` | `ios` | Platforms this worker drives. |
| `--worker-config` | the shipped default | The `worker.yaml` in force. Replaces the default whole, never merged. |
| `--workdir` | a temporary directory | Where jobs run. Removed when the worker stops. |
| `--poll-interval` | 2.0 s | Wait between lease attempts when idle. |
| `--heartbeat-interval` | 30.0 s | Lease Heartbeat during a run. Keep it under the lease timeout. |
| `--worker-id` | `worker-<pid>` | Name shown in the Workers section. |
| `--machine-id`, `--server-state-dir` | none | Join the server machine's identity. Only for a worker on the server's own machine. |
| `--once` | none | Run one job spec from a JSON file with no server and exit with its exit code. |

The option defaults come from [`worker.py`](../../../bajutsu/serve/cli/worker.py). The full list is in the CLI docs: [the CLI reference](../../reference/generated/cli.md#bajutsu-worker). `--capabilities` and `BAJUTSU_WORKER_CAPABILITIES` still add tokens, but print a notice. Use `worker.yaml` instead.

## The worker.yaml file

`--worker-config <path>` names the one capability file in force. The worker does not search the working directory or read an environment variable. The shipped default is [`bajutsu/common/capability/worker.yaml`](../../../bajutsu/common/capability/worker.yaml). The loader is [`worker_capability.py`](../../../bajutsu/common/capability/worker_capability.py). It sets `environment: local`, every driver, and builds for iOS and Android. An unknown key stops the load. No generated schema covers this file. The table lists the keys.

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
| `commandExecution` | map | see below | Whether a config's commands run. See [the command policy](server.md#command-policy). |
| `namedCommands` | map | empty | Operator-installed scripts a config may call by name. |
| `appium` | map | none | `endpoint` (an http(s) URL) and `platform: ios`. Required with `environment: appium`. |
| `lease` | map | none | `command` (argv), `acquireTimeout`, `releaseTimeout`. Required with `environment: leased`. |
| `platforms` | list | none | `ios`, `android`. Required with `environment: leased`. |
| `kinds` | list | `[device]` | `device`, `simulator`. For `environment: devicefarm` only. |

A device-cloud worker takes no `--platform`: the provider's machine owns the devices. See [device cloud](../device-cloud.md).

```yaml
version: 1
environment: local
drivers: [playwright]
maxTargetsPerJob: 2
```

## How jobs are routed

Every job carries the capability tokens it needs. A worker advertises a token set and leases the oldest queued job whose tokens it covers.
See [`capabilities.py`](../../../bajutsu/serve/capabilities.py) and [`route_tokens.py`](../../../bajutsu/common/capability/route_tokens.py).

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

The worker refuses reserved prefixes in hand-written tokens. A forged token could pull a job onto a worker that cannot run it. A worker re-reads its connected real devices every 15 seconds. A plugged-in phone routes within that time ([`worker_capabilities.py`](../../../bajutsu/serve/cli/worker_capabilities.py)).

The `bajutsu_unroutable_jobs` metric counts a queued job that no live worker can serve. The fix is a worker with the missing token. Check the startup output of each worker for what it advertises.

## Leases

The server reads the variables in [`_functions.py`](../../../bajutsu/serve/server/db/_functions.py). The defaults live in [`sql_repository.py`](../../../bajutsu/serve/server/db/sql_repository.py).

| Setting | Default | Variable on the server |
|---|---|---|
| Lease timeout | 120 s | `BAJUTSU_LEASE_TIMEOUT_SECONDS` |
| Attempts before a job fails | 3 | `BAJUTSU_LEASE_MAX_ATTEMPTS` |
| Decline window | 3600 s | `BAJUTSU_DECLINE_WINDOW_SECONDS` |

- The worker sends a Heartbeat while a run is in flight. The server answers 409 when it reclaimed the lease, and the worker stops.
- A lease with no Heartbeat for the timeout returns the job to the queue. After the last attempt the job ends in error.
- The server drops a worker not seen within the timeout from the routing pool.
- The server ignores a result from a worker that lost the lease (409). A stale worker cannot overwrite the winning run.
- A `leased` worker that cannot borrow a device declines the job. The job returns to the queue until the decline window closes, then it ends in error.
- A cancel reaches the worker as a flag on its next log post or Heartbeat. See [cancel semantics](../web-ui.md#cancel-semantics).

## Run ids

The server decides which run id a job may name ([`run_assignment.py`](../../../bajutsu/serve/run_assignment.py)).

| Job | Run id it may name |
|---|---|
| A run on the worker | The id the server assigns at each lease. A new lease gets a new id. |
| A crawl | The run directory its `--out` names. |
| Any other, a cloud batch included | An id that no recorded run and no unfinished job holds. |

- The upload-URL routes answer 409 for any other id.
- A result that names another id also gets 409. The job ends as `failed`, or stays `cancelled`. The history gets no run.
- The run stops with exit 2 when its runs directory already holds the assigned id.
- Update workers together with the server. An older worker mints its own id for a run, so its run jobs fail.

## Evidence upload

The endpoints live in [`worker_uploads.py`](../../../bajutsu/serve/operations/worker_uploads.py) and [`worker.py`](../../../bajutsu/serve/operations/worker.py).

1. Before it posts the result, the worker asks `POST /api/worker/artifact-urls` for presigned URLs. It then uploads the run tree. An error here ends the job.
2. The server holds the store credentials and fixes the key prefix per org. The server checks each worker-supplied file path, so a worker cannot write outside its job's prefix.
3. The server may set `--evidence-store` (or `BAJUTSU_EVIDENCE_STORE`). Then the worker uploads a copy after the verdict. It gets the URLs from `POST /api/runs/{id}/upload-urls` while it holds the job's lease. The per-run prefix selects the cloud lifecycle policy. The server takes it from the job, not from the worker. That copy is best-effort. An error in it goes to the log. It never changes the result.

The worker does not follow a redirect that the object store sends for an upload. The error names the redirect target. Check first that `BAJUTSU_S3_ENDPOINT` and `BAJUTSU_S3_REGION` on the [server](server.md#bring-it-up) match the bucket.

The worker never uploads symlinks or files outside the run directory. It posts log lines to the server while the job runs. The server caps a post at 500 lines of 8 KiB each. The full console log arrives with the upload.

### Evidence store keys

In the table, `<base>` is the prefix in the `--evidence-store` URI. `<prefix>` is the `evidence_prefix` of the run request. The server appends a `/` when it lacks one. It may be empty ([`evidence.py`](../../../bajutsu/serve/operations/evidence.py)).

| Org of the run | Object key |
|---|---|
| `default` | `<base><prefix><runId>/<file>` |
| Any other | `<base><org>/<prefix><runId>/<file>` |

The server checks each `default` org run. It refuses an `evidence_prefix` whose first path segment names another org. Deleted orgs count too.

A lifecycle rule that filters by prefix matches from the start of the key:

- A rule on `<base><prefix>` covers the `default` org alone. Add a rule on `<base><org>/<prefix>` for each other org, including each org you create later.
- A rule on `<base>` covers every org.
- A rule on `<base><org>/` covers one org.

Creating an org claims its slug as a top-level segment. A `default` org `evidence_prefix` under that segment is then refused. So the admin API refuses a slug when the store already holds objects under `<base><slug>/`. The server needs permission to list the store for that check. It refuses the new org when the listing fails.

Two cases escape the check. An `orgs:` entry in the configuration creates its org without it. A prefix with no objects yet does not show in the listing. Pick a slug that no `default` org prefix uses.

A CI step that builds the location for [`--rerun-failed`](../../reference/cli-rerun-skill.md) must include the `<org>/` segment.

A local `bajutsu run --evidence-store` has no org, so its keys carry none.

## References

- [`bajutsu/serve/cli/worker.py`](../../../bajutsu/serve/cli/worker.py)
- [`bajutsu/serve/operations/worker.py`](../../../bajutsu/serve/operations/worker.py)
- [`bajutsu/serve/capabilities.py`](../../../bajutsu/serve/capabilities.py)
- [`bajutsu/common/capability/worker_capability.py`](../../../bajutsu/common/capability/worker_capability.py)
- [`bajutsu/serve/server/db/`](../../../bajutsu/serve/server/db/)
- [`deploy/self-host/`](../../../deploy/self-host/)
