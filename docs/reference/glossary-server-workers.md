# Glossary: server and workers

These terms belong to `bajutsu serve`, `bajutsu worker`, and the self-hosted control plane around them. Entries sit under subheadings and are alphabetical within each. For the CLI, config, and scenario terms see [the glossary](glossary.md).

## Queue and routing

- **Capability token**: A string that a job requires and a worker advertises. Examples are `platform:ios` and `route:<route>`. A worker leases the oldest queued job whose tokens it covers. See [routing](../internals/serve.md#capability-token-routing), [workers](../guides/self-hosting/workers.md#how-jobs-are-routed), [`capabilities.py`](../../bajutsu/serve/capabilities.py), and [`route_tokens.py`](../../bajutsu/common/capability/route_tokens.py).
- **Control plane**: The role of the server. It holds the queue and database and routes jobs. It signs upload URLs and never drives a device. See [serve and workers](../internals/serve-and-workers.md) and [`db_executor.py`](../../bajutsu/serve/server/db_executor.py).
- **Group notify sink**: A sink from the `--group-notify-config` file. A run-set request selects it with `notify`. A `github-check` sink posts the group as a GitHub check run. See [run-set fan-out](../guides/web-ui.md#run-set-fan-out) and [`group_notify/`](../../bajutsu/serve/group_notify/).
- **Handoff relay**: The channel for a [handoff](glossary-ai-authoring.md) prompt. It runs from a worker's job to the web UI. The answer returns through `HandoffRelay`. See [serve](../internals/serve.md#how-a-worker-runs-a-job) and [`worker_relay.py`](../../bajutsu/serve/cli/worker_relay.py).
- **Job group**: The jobs that one `POST /api/run-set` request writes together, all or nothing. `failFast` stops the rest after the first job that does not pass. A `groupKey` makes a retried request idempotent. See [run-set fan-out](../guides/web-ui.md#run-set-fan-out) and [`job_group.py`](../../bajutsu/serve/server/models/job_group.py).
- **Metrics endpoint**: `GET /metrics`, an authenticated Prometheus text page. It lists queue depth, held jobs, and worker `heartbeat` ages. It never holds a job spec or a secret. See [operations](../guides/self-hosting/operations.md#metrics) and [`metrics.py`](../../bajutsu/serve/operations/metrics.py).
- **Weighted round-robin dispatch**: On a local start, each org has its own queue. Freed slots go to orgs in weighted turns. A hosted server ranks orgs by load instead, under the server-wide cap. That cap comes from `--max-concurrent-runs`, whose default is 4 jobs. The server leases from the org running the fewest jobs per unit of weight. A weight thus sets a share of the slots rather than a turn order. Under `--max-concurrent-runs 0` it leases in arrival order. The `weight` key of an org's `orgs:` entry sets its share, which defaults to 1. See [quotas](../guides/self-hosting/operations.md#quotas) and [`orgs.py`](../../bajutsu/serve/orgs.py).

## Workers, devices, and commands

- **Batch provider**: The seam that submits one scenario to a batch cloud such as AWS Device Farm. It waits and returns the verdict. The verdict comes from Bajutsu's manifest, not the cloud's result. See [device cloud](../guides/device-cloud.md#fan-out-to-device-farm-from-the-server) and [`batch_provider.py`](../../bajutsu/serve/batch_provider/batch_provider.py).
- **Command-execution policy**: The `commandExecution` map in `worker.yaml`. It decides per config source whether the config's own commands run on the worker. The sources are `uploaded`, `remote`, and `operator`. The modes are `allow`, `sandbox`, `named`, and `deny`. See [command policy](../guides/self-hosting/server.md#command-policy) and [`command_policy.py`](../../bajutsu/common/capability/command_policy.py).
- **Device provider**: Where a worker gets its device. The kinds are `local`, `appium`, `leased`, and `devicefarm-host`. See [serve](../internals/serve.md#lease-broker) and [`device_provider/`](../../bajutsu/common/runner/device_provider/).
- **Lease broker**: A program that a `leased` worker runs as its lease command to borrow a device. The command keeps running while it holds the device. It ends the lease when told to stop. See [serve](../internals/serve.md#lease-broker) and [`_leased_provider.py`](../../bajutsu/common/runner/device_provider/_leased_provider.py).
- **Named command**: A script the worker's operator installs under `namedCommands` in `worker.yaml`. A config calls it with `use:` and may set the variables the entry lists, and no others. See [config hooks](config-hooks.md) and [`command_policy.py`](../../bajutsu/common/capability/command_policy.py).
- **Worker capability**: What one worker can run, declared in `worker.yaml`. Keys include `environment`, `drivers`, `maxJobConcurrency`, and `maxTargetsPerJob`. See [the worker.yaml file](../guides/self-hosting/workers.md#the-workeryaml-file) and [`worker_capability.py`](../../bajutsu/common/capability/worker_capability.py).
- **Worker environment**: The `worker.yaml` `environment` value that says where a worker's jobs run. It takes `local` or `leased`. The cloud values are `appium`, `devicefarm`, and `devicefarm-host`. See [the worker.yaml file](../guides/self-hosting/workers.md#the-workeryaml-file) and [`worker_capability.py`](../../bajutsu/common/capability/worker_capability.py).

## Storage and uploads

- **Hold**: A record on a run, with a reason, that keeps every purge away from the run's evidence. An editor places it and an admin releases it. The run still moves to the Trash. See [trash and holds](../guides/self-hosting/operations.md#trash-and-holds) and [`holds.py`](../../bajutsu/serve/operations/holds.py).
- **Object store**: The abstraction behind uploaded evidence and artifacts. It has S3-compatible, Google Cloud Storage, and signed `file://` implementations. A worker uploads through URLs the server signs. See [serve](../internals/serve.md#storage-seams) and [`object_store.py`](../../bajutsu/serve/server/object_store.py).
- **Per-org provider settings**: The AI provider, model, and effort that serve keeps for each org. A provider settings store persists them across restarts. See [serve](../internals/serve.md#storage-seams) and [`provider_settings_store.py`](../../bajutsu/serve/provider_store/provider_settings_store.py).
- **Scenario scope**: The `ScenarioScope` protocol. It confines scenario list, read, and write operations to one app's scenarios. A client string never reaches a path on the machine. See [serve](../internals/serve.md) and [`scenario_scope.py`](../../bajutsu/serve/scenarios/scenario_scope.py).
- **Secret store**: The `SecretStore` behind the Secrets panel of the web UI. It holds a value for each `${secrets.X}` the bound config declares. A field is write-once: you can set or replace it, but never read it back. See [web UI](../guides/web-ui.md#tabs) and [`secret_store.py`](../../bajutsu/serve/secrets/secret_store.py).
- **Storage seams**: The pluggable stores of serve. They cover artifacts, scenarios, secrets, and sessions. A `StoreBundle` groups the stores of one org. `BAJUTSU_HOSTED` swaps files and memory for object storage, a database, and Redis. See [serve](../internals/serve.md#storage-seams) and [`store_bundle.py`](../../bajutsu/serve/state/store_bundle.py).
- **Trash**: The soft-delete state of a run. You can restore a trashed run, and an admin can purge it. A sweep purges runs left there after 30 days by default. It skips a held run and a [protected collection](glossary-evidence-reporting.md)'s member. See [trash and holds](../guides/self-hosting/operations.md#trash-and-holds) and [web UI](../guides/web-ui.md#tabs).
- **Upload artifacts**: The config, scenarios, and binary, uploaded as three blobs addressed by sha256. A run composes them into one tree. A new binary then does not re-send the text. See [web UI](../guides/web-ui.md) and [`upload_artifacts.py`](../../bajutsu/serve/upload_artifacts.py).
- **Upload bundle**: A `.zip` of config, scenarios, and app binary that an admin uploads. The server binds it as the active config. A bounded receiver caps its size and entry count. See [config sources](../guides/self-hosting/server.md#config-sources) and [`bounded_zip_receiver.py`](../../bajutsu/serve/uploads/bounded_zip_receiver.py).

## Auth, orgs, and executors

- **Admin team**: A GitHub Team listed in `BAJUTSU_OAUTH_ADMIN_TEAMS`. Its direct members get the admin role. They can sign in even when no org's membership admits them. See [sign in with GitHub](../guides/self-hosting/server.md#sign-in-with-github) and [`git_hub_o_auth_client.py`](../../bajutsu/serve/server/oauth/git_hub_o_auth_client.py).
- **API key**: A bearer token that lets a script act on serve without a browser login. It looks like `bajutsu_<id>_<secret>`. An org key is `viewer` or `editor`. A personal key acts as its holder. See [API keys](../guides/self-hosting/api-keys.md) and [`api_keys.py`](../../bajutsu/serve/api_keys.py).
- **Executor key**: An Ed25519 key pair from `bajutsu executor-key new`. The seed stays on the machine that runs scenarios. The server holds the public key. A run it signs imports as `attested`. See [registered environments](../guides/self-hosting/executors.md) and [`executor_key.py`](../../bajutsu/cli/commands/executor_key.py).
- **Executor stamp**: The record of who or what ran a run. The run row keeps it as `executor` and `original_executor`. A trust mark sits beside it. The mark is `verified` for an org API key's signature. `attested` marks a registered executor key. See [registered environments](../guides/self-hosting/executors.md#what-an-import-does) and [`executors.py`](../../bajutsu/serve/executors.py).
- **Machine login**: A short-lived login for a CI job. The job trades its platform's OIDC (OpenID Connect) token at `POST /api/oidc/exchange`. It reaches one org and a fixed list of routes. Serve keeps its claims in `provenance.ciAttestation`. See [authenticate a CI job](../guides/self-hosting/server.md#authenticate-a-ci-job) and [`oidc.py`](../../bajutsu/serve/operations/oidc.py).
- **Organization**: A tenant of the control plane. It has its own runs and artifacts. It also has its own secrets, members, and queue. An org named `default` always exists. See [organizations and members](../guides/self-hosting/server.md#organizations-and-members) and [`orgs.py`](../../bajutsu/serve/orgs.py).
- **Run import**: `POST /api/runs/import`, which takes a finished run as a zip. It checks the zip, stores the run, and replies with the report URL. A taken run id answers 409. See [import a finished run](../guides/self-hosting/operations.md#import-a-finished-run) and [`run_import.py`](../../bajutsu/serve/operations/run_import.py).
- **Transport hardening**: The first request check of serve. It applies a `Host` allowlist, which is off on a wildcard bind. It checks that `Origin` equals `Host` and adds security headers. See [serve](../internals/serve.md#auth-layers) and [`gate.py`](../../bajutsu/serve/gate.py).

## Web UI areas

- **Authoring tab**: The area where a person builds a scenario. Capture appends steps from taps on the live screen. Edit picks a selector from the screen. Enrich proposes assertions that the person accepts or declines. It never gates a run. See [web UI](../guides/web-ui.md#tabs) and [`operations/`](../../bajutsu/serve/operations/).
- **Workers view**: The Admin section that lists connected workers and the jobs they hold. It shows when the server has a queue. See [web UI](../guides/web-ui.md#tabs) and [`worker.py`](../../bajutsu/serve/operations/worker.py).

## References

- [`docs/internals/serve.md`](../internals/serve.md)
- [`docs/internals/serve-and-workers.md`](../internals/serve-and-workers.md)
- [`docs/guides/web-ui.md`](../guides/web-ui.md)
- [`docs/guides/device-cloud.md`](../guides/device-cloud.md)
- [`docs/guides/self-hosting/server.md`](../guides/self-hosting/server.md)
- [`docs/guides/self-hosting/workers.md`](../guides/self-hosting/workers.md)
- [`docs/guides/self-hosting/operations.md`](../guides/self-hosting/operations.md)
- [`docs/guides/self-hosting/executors.md`](../guides/self-hosting/executors.md)
- [`docs/guides/self-hosting/api-keys.md`](../guides/self-hosting/api-keys.md)
- [`docs/reference/config-hooks.md`](config-hooks.md)
- [`bajutsu/serve/`](../../bajutsu/serve/)
- [`bajutsu/common/capability/`](../../bajutsu/common/capability/)
- [`bajutsu/common/runner/device_provider/`](../../bajutsu/common/runner/device_provider/)
