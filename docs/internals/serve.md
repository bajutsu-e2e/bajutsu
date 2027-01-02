# Serve

This page describes the control plane behind `bajutsu serve` and `bajutsu worker`. It covers the process model, the HTTP API, and the job queue. It also covers routing, the lease broker, storage, and auth. It ends with how a worker runs a job through the same runner as `bajutsu run`. For how the two processes share one job see [serve and workers](serve-and-workers.md). For setup steps see [self-hosting](../guides/self-hosting/server.md).

## Process model

| Process | Command | Role |
|---|---|---|
| Server | [`bajutsu serve`](../../bajutsu/serve/cli/serve.py) | HTTP API, web UI, job queue, run storage. Runs no job itself. |
| Worker | [`bajutsu worker`](../../bajutsu/serve/cli/worker.py) | Leases a job, runs it on a device, uploads results. |

- Every job waits in the queue for a worker. `make serve` starts a worker beside the server.
- A non-loopback `--host` requires a token ([`serve.py`](../../bajutsu/serve/cli/serve.py)).
- Server defaults: `--port` 8765 and `--max-concurrent-runs` 4 ([`serve.py`](../../bajutsu/serve/cli/serve.py)).
- Worker defaults: `--poll-interval` 2.0 seconds and `--heartbeat-interval` 30.0 seconds ([`worker.py`](../../bajutsu/serve/cli/worker.py)).
- `bajutsu worker --once <spec>` runs one job spec with no server. The public `bajutsu run` uses the same path ([`one_shot.py`](../../bajutsu/serve/server/one_shot.py), called from [`bajutsu/run/cli.py`](../../bajutsu/run/cli.py)).
- `make docs-reference` generates the CLI flag reference. See [cli](../reference/generated/cli.md).

## Two transports, one route table

[`ROUTES`](../../bajutsu/serve/routes/_shared.py) holds every route. Two transports dispatch from it into [`bajutsu/serve/operations/`](../../bajutsu/serve/operations/).

| Transport | Module | Used when |
|---|---|---|
| Standard library `ThreadingHTTPServer` | [`bajutsu/serve/handler.py`](../../bajutsu/serve/handler.py) | Local default. |
| FastAPI on Asynchronous Server Gateway Interface (ASGI) | [`bajutsu/serve/server/app.py`](../../bajutsu/serve/server/app.py) | `--asgi`, which a local file object store forces ([`bootstrap.py`](../../bajutsu/serve/bootstrap.py)). |

[`Route`](../../bajutsu/serve/routes/route.py) has these fields:

- `method`, `path`, and `handle`
- `off_loop`, where the route writes its own response, so each transport dispatches it itself
- `local_only` and `content_type`
- `max_body` (32 MiB)

The standard library transport bounds a request body in four ways:

- The handler parses `Content-Length` once, and the gate refuses an unusable one. A value that is not a plain decimal number, or two headers that disagree, gets `400`.
- The handler drains at most 64 KiB of the body of a request it refuses. It leaves a larger body unread and closes the connection.
- A JSON body over its route's `max_body` gets `413` before the transport reads it. A raw upload over its own cap gets the same answer.
- Each read of a request body times out after 60 seconds. A client that declares a body and never sends it holds a handler thread for at most that long.

## HTTP API by area

| Area | Paths |
|---|---|
| Reads | `/api/scenarios`, `/api/targets`, `/api/config*`, `/api/runs`, `/api/jobs`, `/api/jobs/{id}`, `/api/jobs/{id}/events` (SSE), `/runs/{rel}`, `/runs/{id}/archive.zip` |
| Dispatch | `POST /api/run`, `/api/run-set`, `/api/record`, `/api/crawl`, `/api/triage` |
| Authoring | `/api/scenario`, `/api/lint`, `/api/enrich`, `/api/codegen`, `/api/approve`, `/api/doctor`, `/api/coverage`, `/api/audit` |
| Capture | `/api/capture/*` (`local_only`) |
| Artifacts and uploads | `/api/artifacts/*`, `/api/upload`, `/api/runs/import`, `/api/compose` |
| Run lifecycle | `/api/runs/{id}/upload-urls`, `/api/runs/bulk-delete`, `/api/runs/rescan`, `/api/runs/{id}/restore`, `DELETE /api/runs/{id}`, `GET/POST/DELETE /api/runs/{id}/hold` |
| Evidence collections | `GET/POST /api/collections`, `GET/PATCH/DELETE /api/collections/{slug}`, `POST /api/collections/{slug}/members`, `DELETE /api/collections/{slug}/members/{member}`, `POST/DELETE /api/collections/{slug}/protection`, `GET /api/collections/{slug}.zip` |
| Orgs and keys | `/api/orgs*`, `/api/orgs/{slug}/keys` |
| Auth | `/api/login`, `/api/logout`, `/api/oauth/*`, `/api/oidc/exchange` |
| Account | `GET /api/account` |
| Settings | `/api/provider`, `/api/secrets`, `/api/apikey` |
| Worker | `/api/worker/{lease,decline,heartbeat,log,artifact,chain,handoff,handoff-response,batch-run,result,artifact-urls,scenario-url}` |
| Metrics | `/metrics`, `/stats`, `/flakiness`, `/usage` |

The paths come from [`routes/_shared.py`](../../bajutsu/serve/routes/_shared.py). To add an endpoint, add a `Route` and put the logic in `operations/`. Then set its role in [`authz.required_role`](../../bajutsu/serve/authz.py).

## Live log stream

Both transports serve `/api/jobs/{id}/events` from [`operations/sse.py`](../../bajutsu/serve/operations/sse.py).

A `LogBus` stream never blocks. It yields a `Pause` where it has to wait ([`pause.py`](../../bajutsu/serve/logbus/pause.py)). The FastAPI app awaits the pause on the event loop, so an open stream holds no pool thread. The standard library server waits on its request thread.

Each line's event carries an `id`, made of the line count and a checksum of the lines. A browser sends it back as `Last-Event-ID` when it reconnects. The server then sends the later lines.

The log might not begin with the lines the browser has. The server then sends `reset` and the whole log, and the page empties its pane.

## Jobs across a reload or restart

A process might not hold a job. The job view and stream then read its jobs-table row and check the org. `GET /api/jobs` lists the caller's unfinished jobs from the same table ([`active_jobs.py`](../../bajutsu/serve/operations/active_jobs.py)).

The page keeps the ids of a running run, record, crawl, and run set in `sessionStorage`. On load it reattaches the log and Stop to them.

## Job queue

`JobKind` is `run`, `run-set`, or `record`. It can also be `crawl` or `triage`. The `Repository` Protocol ([`repository.py`](../../bajutsu/serve/server/db/repository.py)) is the queue. It composes one Protocol per concern, such as `RunStore`, `JobStore`, and `LeaseStore`. [`JobKind`](../../bajutsu/serve/state/job.py) lists the kinds.

| Method | Meaning |
|---|---|
| `enqueue_job` | [`DbQueueExecutor`](../../bajutsu/serve/server/db_executor.py) inserts a `queued` row. |
| `lease_jobs` | Atomic. Returns the oldest servable job, plus its run-set group's followers. Applies concurrency caps. |
| `heartbeat_job` | Extends the lease. A 409 reply tells the worker to stop. |
| `sweep_expired_leases`, `reclaim_expired_leases` | Returns jobs of silent workers to the queue. |
| `complete_job`, `fail_job`, `cancel_job`, `decline_job` | Terminal and release transitions. |
| `register_worker`, `touch_worker`, `lacks_live_worker`, `retire_stale_route_jobs` | Worker liveness. A queued job no live worker can serve is retired. |

- [`DEFAULT_LEASE_TIMEOUT_SECONDS`](../../bajutsu/serve/server/db/sql_repository.py) is 120.0. [`DEFAULT_LEASE_MAX_ATTEMPTS`](../../bajutsu/serve/server/db/_shared.py) is 3. The queue marks a job past the attempt cap as `failed`.
- The local default is a SQLite queue under `.bajutsu/` ([`local_start.py`](../../bajutsu/serve/server/local_start.py)). `BAJUTSU_DATABASE_URL` selects a hosted database ([`bootstrap.py`](../../bajutsu/serve/bootstrap.py)).
- Handoff methods carry the human prompts of `record` and `crawl` between the worker and the UI.

## Capability-token routing

A job requires a set of tokens. A worker cannot lease it unless that set is a subset of the tokens the worker advertises. The check is [`can_serve`](../../bajutsu/serve/capabilities.py). Any one member satisfies an `anyof:` group.

| Family | Meaning |
|---|---|
| `platform:`, `kind:`, `environment:`, `host:` | What the worker can drive. |
| `machine:`, `device:`, `build:` | Which machine, device, or build the job pins. |
| `cap:<route>:<capability>`, `setting:<route>:<key>`, `route:<route>` | From [`route_tokens.py`](../../bajutsu/common/capability/route_tokens.py). |

- [`worker_capabilities`](../../bajutsu/serve/capabilities.py), `simctl_capabilities`, and `devicectl_capabilities` build the advertised set. `route_refusal` explains a mismatch.
- `worker.yaml` is the worker capability file. It has `version`, `environment`, and `drivers`. It also has `build` and `commandExecution`. The default is [`worker.yaml`](../../bajutsu/common/capability/worker.yaml). Pass another with `--worker-config` ([`worker.py`](../../bajutsu/serve/cli/worker.py)).

## Lease broker

A worker may borrow a device from a broker instead of owning one. `DeviceProvider` kinds are `local`, `appium`, `leased`, and `devicefarm-host`. They live in [`bajutsu/common/runner/device_provider/`](../../bajutsu/common/runner/device_provider/).

- [`lease_command.py`](../../bajutsu/common/runner/device_provider/lease_command.py) runs the broker command. The command keeps running while it holds the device and prints one line naming the device. It ends the lease when told to stop or on stdin EOF.
- `JobDevices.prepare` and `release` borrow after the worker claims a job. They live in [`worker_devices.py`](../../bajutsu/serve/cli/worker_devices.py). A job that needs more than one device gets all or none.
- When a borrow fails, the worker calls [`worker_decline`](../../bajutsu/serve/operations/worker.py) and the job returns to the queue.

## Storage seams

[`StoreBundle`](../../bajutsu/serve/state/store_bundle.py) groups the stores of one org.

| Seam | Local | Hosted |
|---|---|---|
| `ArtifactStore` | Files under the run root | [`ObjectStorageArtifactStore`](../../bajutsu/serve/server/artifacts.py) (S3 or Google Cloud Storage, `BAJUTSU_SERVER_STORE`) |
| `ScenarioStore`, `BaselineStore` | Files | Object storage |
| `SecretStore` | Env-based store | [`DbSecretStore`](../../bajutsu/serve/server/secrets.py), Fernet, key in `BAJUTSU_SECRETS_KEY` |
| `ProviderSettingsStore` | File | [`DbProviderSettingsStore`](../../bajutsu/serve/server/provider_store.py) |

Other seams:

- `SessionStore` (in memory, SQL, or Redis), in [`sessions/`](../../bajutsu/serve/sessions/) and [`server/sessions/`](../../bajutsu/serve/server/sessions/)
- `LogBus` (in memory, or Redis through `BAJUTSU_REDIS_URL`), in [`logbus/`](../../bajutsu/serve/logbus/) and [`server/logbus/`](../../bajutsu/serve/server/logbus/)
- [`ObjectStore`](../../bajutsu/serve/server/object_store.py)
- [`FileObjectStore`](../../bajutsu/serve/server/file_object_store.py) (signed `file://` routes)

`BAJUTSU_HOSTED` switches the defaults to the hosted set ([`local_start.py`](../../bajutsu/serve/server/local_start.py)). Setup is in [self-hosting](../guides/self-hosting/server.md).

## Auth layers

Both transports call one function, `gate.decide`. It returns a refusal or the admitted caller. See [`gate.py`](../../bajutsu/serve/gate.py), [`authz.py`](../../bajutsu/serve/authz.py). Each transport still reads the request and writes the reply itself. Both also call `gate.upload_refusal` to check a raw upload's length.

Checks run in this order for each request. Steps 2 to 5 apply when the deployment has a token or GitHub OAuth. With neither, every endpoint is open.

1. **Transport hardening.** A `Host` allowlist (off on a wildcard bind). A CSRF check that `Origin` equals `Host`. Security headers. See [`gate.py`](../../bajutsu/serve/gate.py). The FastAPI app checks `Origin` here. The standard library handler checks it after step 5 and the body-size check. An anonymous cross-origin write gets 401 there and 403 on FastAPI.
2. **Open routes.** The index, `/api/login`, and frontend modules. Also OAuth login and callback. Also `/api/oidc/exchange` when OIDC settings exist ([`gate.py`](../../bajutsu/serve/gate.py)).
3. **Bearer token.** `BAJUTSU_SERVE_TOKEN` reaches everything. With GitHub OAuth configured it reaches worker routes alone. Those routes then take nothing else. A signed-in user of any role gets 403 on `/api/worker/*` and `/api/runs/{id}/upload-urls`.
4. **`_SESSION_COOKIE`.** The identity kind is `human`, `machine`, or `api-key` ([`principal.py`](../../bajutsu/serve/sessions/principal.py)). With GitHub OAuth configured, one that names no user gets 401.
5. **Role check.** Roles are viewer, editor, and admin, taken from GitHub Team membership. Each route declares its role ([`Route.role`](../../bajutsu/serve/routes/route.py)), and `authz.required_role` reads it from the matched route. A write that matches no route asks for admin.

The gate decides the authentication method once per request ([`Caller`](../../bajutsu/serve/gate.py)). Handlers read that answer. The stored secrets and the live relays go to a shared-token caller alone. A server with neither a token nor OAuth gives them to any caller.

- `POST /api/logout` ends the caller's sign-in. Each transport answers it itself, like `/api/login`, because it clears the browser credential. `GET /api/account` has no role gate. The machine and API-key allowlists omit both routes, so those callers get 403.
- A machine identity may reach an allowlist alone. The list is `_MACHINE_PATHS` in [`gate.py`](../../bajutsu/serve/gate.py), plus job and group polls.
- API keys look like `bajutsu_<id>_<secret>`. The server stores a SHA-256 hash ([`api_keys.py`](../../bajutsu/serve/api_keys.py)). It limits keys to `_API_KEY_PATHS` ([`gate.py`](../../bajutsu/serve/gate.py)). A key is an org's or a person's (`api_keys.user_id`).
  - `admit` caps a personal key by the role in `user_orgs`. Each sign-in rewrites that table. A key whose row has vanished gets 401.
  - A run imported by key sets `runs.uploaded_via_key`.
  - A personal key also sets `runs.created_by` to its holder. Its audit entries name the holder as `actor_id`.
  - Every run row records `executor` and `original_executor` with their ids. Serve resolves the executor from the authenticated caller when it dispatches a run. It writes the value over the manifest's claim ([`executors.py`](../../bajutsu/serve/executors.py)). A login shaped like an address never reaches a manifest. No hash of it would stay hidden from a guesser. Serve stamps nothing for it, so the run keeps its own claim. An import stores `verified` for a valid signature from a key of the org. `GET /api/runs?executor=<id>` matches either id, whatever the trust, so read the trust mark beside it. A manifest that no import vetted, such as a worker's, reads as `declared`.
- `BAJUTSU_OIDC_*` and `BAJUTSU_OAUTH_*` configure OIDC and OAuth ([`oidc.py`](../../bajutsu/serve/oidc.py)).

## How a worker runs a job

The server never calls a driver. A worker runs the same code path as `bajutsu run`.

1. `lease_jobs` hands the worker a job spec.
2. [`execute_job_spec`](../../bajutsu/serve/server/worker_job.py) calls [`run_job`](../../bajutsu/serve/jobs.py).
3. `run_job` boots devices, builds the app, and spawns `job.cmd` in its own process group. For a run, `cmd` is [`python -m bajutsu.run.internal`](../../bajutsu/run/internal.py), so the verdict comes from the [run pipeline](run-pipeline.md).
4. A pipe named by [`PARENT_FD_ENV`](../../bajutsu/run/__init__.py) lets the child cancel itself when the caller exits.
5. Log lines go to `/api/worker/log`. The worker uploads the run tree through presigned URLs, so it holds no cloud credentials.
   The run also prints the hash of each finished step. The worker lifts it out of the log and posts it to `/api/worker/chain`. Serve keeps the hashes to compare with the manifest ([`operations/run_chain.py`](../../bajutsu/serve/operations/run_chain.py)).
6. The worker posts the result to `/api/worker/result`. A result that names another [run id](../guides/self-hosting/workers.md#run-ids) gets 409. A cancelled result ends `cancelled`. A result with `error`, or with `ok: false` and no nonzero integer exit code, ends `failed`. Any other result ends `done` and keeps its `runId` and `exitCode`, whatever the exit code. A 409 reply to `heartbeat_job` or to the log route stops the run ([`operations/worker.py`](../../bajutsu/serve/operations/worker.py)).

The worker keeps one concern per module under [`bajutsu/serve/cli/`](../../bajutsu/serve/cli/):

| Module | Concern |
|---|---|
| [`worker.py`](../../bajutsu/serve/cli/worker.py) | The command and its one-job-at-a-time poll loop. |
| [`worker_slots.py`](../../bajutsu/serve/cli/worker_slots.py) | Several jobs at once on a device-cloud worker. |
| [`worker_capabilities.py`](../../bajutsu/serve/cli/worker_capabilities.py) | Advertised tokens and startup checks. |
| [`worker_lease.py`](../../bajutsu/serve/cli/worker_lease.py) | Lease, decline, and result posts, and abandoning a lost run. |
| [`worker_heartbeat.py`](../../bajutsu/serve/cli/worker_heartbeat.py) | Lease renewal and watching for a lost lease. |
| [`worker_log.py`](../../bajutsu/serve/cli/worker_log.py) | Live log, relay posts, and `console.log`. |
| [`worker_execution.py`](../../bajutsu/serve/cli/worker_execution.py) | Running a job, leased or `--once`. |
| [`worker_workspace.py`](../../bajutsu/serve/cli/worker_workspace.py) | Workspaces, bundles, overrides, and baselines. |
| [`worker_upload.py`](../../bajutsu/serve/cli/worker_upload.py) | Presigned run-tree and evidence uploads. |
| [`worker_http.py`](../../bajutsu/serve/cli/worker_http.py) | The HTTP transport the others share. |
| [`worker_devices.py`](../../bajutsu/serve/cli/worker_devices.py) | Borrowing a claimed job's devices from the lease broker. |

`record` and `crawl` jobs use [`worker_relay.py`](../../bajutsu/serve/cli/worker_relay.py). `ArtifactStreamer` streams artifacts while the job runs. `HandoffRelay` carries human prompts to the UI and back.

## References

- [`bajutsu/serve/`](../../bajutsu/serve)
- [`bajutsu/serve/routes/`](../../bajutsu/serve/routes)
- [`bajutsu/serve/operations/`](../../bajutsu/serve/operations)
- [`bajutsu/serve/server/`](../../bajutsu/serve/server)
- [`bajutsu/serve/cli/serve.py`](../../bajutsu/serve/cli/serve.py)
- [`bajutsu/serve/cli/worker.py`](../../bajutsu/serve/cli/worker.py)
- [`bajutsu/serve/capabilities.py`](../../bajutsu/serve/capabilities.py)
- [`bajutsu/common/runner/device_provider/lease_command.py`](../../bajutsu/common/runner/device_provider/lease_command.py)
- [`bajutsu/serve/gate.py`](../../bajutsu/serve/gate.py)
- [`bajutsu/serve/authz.py`](../../bajutsu/serve/authz.py)
- [`bajutsu/serve/jobs.py`](../../bajutsu/serve/jobs.py)
- [`bajutsu/serve/state/`](../../bajutsu/serve/state/)
- [`bajutsu/run/internal.py`](../../bajutsu/run/internal.py)
