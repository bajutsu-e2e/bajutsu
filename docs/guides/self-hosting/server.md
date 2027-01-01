# Deploy the multi-user server

Run the control plane for a team. It has an API server. The server brings GitHub sign-in, roles, and organizations. It also has a Postgres database and an object store. Runs happen on [workers](workers.md) that you add separately. For one Mac and one shared token, use [single-machine hosting](single-machine.md) instead.

## Prerequisites

- A Linux machine with Docker and Docker Compose.
- Outbound access from that machine for the image builds, to these services:
  - Docker Hub, over HTTPS.
  - PyPI over HTTPS: `pypi.org` and `files.pythonhosted.org`.
  - Go modules over HTTPS: `proxy.golang.org`, `sum.golang.org`, and `storage.googleapis.com`.
  - Debian packages from `deb.debian.org` over HTTP, for the `web-worker` profile alone.
  - The Playwright browser download at `cdn.playwright.dev` over HTTPS, for the same profile.
- A GitHub OAuth app for sign-in.
- A GitHub organization whose Teams map to roles.
- A config file for the apps under test, mounted into the server.
- At least one worker. See [workers](workers.md).

## Components

| Component | Role | In the compose stack |
|---|---|---|
| API server | [`bajutsu serve --asgi`](../../../bajutsu/serve/cli/serve.py): UI, API, auth, queue front end. Runs no job. | `bajutsu` |
| Database | Postgres ([`db/`](../../../bajutsu/serve/server/db/)): queue, logins, orgs, run history, audit log, encrypted secrets. | `postgres` |
| Object store | S3-compatible or Google Cloud Storage (GCS) ([`object_store.py`](../../../bajutsu/serve/server/object_store.py)): artifacts, scenarios, baselines, evidence. | `minio`, `minio-init` |
| Schema migration | Alembic ([`migrations/`](../../../bajutsu/serve/server/migrations/)), run once to bring the schema to head. | `migrate` |
| Workers | Lease jobs, run them, upload results. | Outside the stack, or `worker-web` |
| Redis | Shares the live log between server replicas, through `BAJUTSU_REDIS_URL` ([`queue_logbus.py`](../../../bajutsu/serve/server/queue_logbus.py)). | `redis` |
| Load balancer | Caddy. Sends each request to the replica with the fewest open connections ([`replicas.caddy`](../../../deploy/self-host/replicas.caddy)). | `lb` |
| TLS load balancer | Optional. Caddy with a public hostname ([`Caddyfile`](../../../deploy/self-host/Caddyfile)). | profile `caddy` |
| Metrics | Optional. Prometheus and Grafana. | profile `metrics` |

Setting `BAJUTSU_SERVER_STORE` makes a deployment hosted. A hosted server hides the server-side file browser. It also refuses device takeover. Override with `BAJUTSU_HOSTED=true|false|1|0` ([`hosted_from_env`](../../../bajutsu/serve/server/local_start.py)).

The server refuses to start in two cases. One is a bucket without `BAJUTSU_DATABASE_URL`. The other is a database without `BAJUTSU_SECRETS_KEY` ([`__init__.py`](../../../bajutsu/serve/__init__.py), [`local_start.py`](../../../bajutsu/serve/server/local_start.py)).

## Bring it up

All files are under [`deploy/self-host/`](../../../deploy/self-host/). The stack is [`docker-compose.yml`](../../../deploy/self-host/docker-compose.yml).

1. Copy the environment file and edit it:

   ```sh
   cd deploy/self-host
   cp .env.example .env
   ```

   The image build leaves `.env` out ([`.dockerignore`](../../../.dockerignore)).

2. Fill in at least these variables:

   | Variable | Meaning |
   |---|---|
   | `BAJUTSU_SERVE_TOKEN` | Operator token. Workers use it, and are refused without it. With OAuth off, every request needs it. |
   | `POSTGRES_PASSWORD` | Database password. Compose derives `BAJUTSU_DATABASE_URL` from it. |
   | `BAJUTSU_SECRETS_KEY` | Fernet key that encrypts stored secrets. Without it they cannot be recovered. |
   | `BAJUTSU_SERVER_STORE` | Bucket URI, either `s3://bucket` or `gs://bucket`, with an optional `/prefix`. |
   | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | Object-store credentials. MinIO uses them as its root user. |
   | `BAJUTSU_S3_ENDPOINT`, `BAJUTSU_S3_REGION` | S3 endpoint and region. The compose default points at MinIO. |
   | `BIND_ADDR` | Network interface for published ports. Default `127.0.0.1`. |
   | `BAJUTSU_REPLICAS` | Number of API servers behind the load balancer. Default 1. |

   Generate the secrets key with Python's Fernet:

   ```sh
   python3 -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'
   ```

3. Create a `config` folder beside the compose file and put `bajutsu.config.yaml` in it. The compose file mounts it at `/config` with the `ro` flag.

4. Start the stack:

   ```sh
   docker compose up -d
   ```

   Expected result: `redis` and `postgres` turn healthy. `minio-init` and `migrate` run to completion. Then `lb` listens on `${BIND_ADDR}:8765`.

   The first start builds the images, so it takes longer than later starts. [`object-store.Dockerfile`](../../../deploy/self-host/object-store.Dockerfile) compiles MinIO and its `mc` client from pinned upstream source. The upstream project publishes no further security fixes for them.

   To update a running stack, follow [Upgrade](operations.md#upgrade).

5. Front the server. For a tailnet, run `tailscale serve --bg 8765`. For a public hostname, set `BAJUTSU_PUBLIC_HOST` and run `docker compose --profile caddy up -d`. With more than one replica, any of them serves any request.

6. To show the commit in the UI's version badge, set `GIT_COMMIT` when you build:

   ```sh
   GIT_COMMIT=$(git rev-parse HEAD) docker compose build bajutsu
   ```

The stack runs one copy of Postgres, MinIO, and the load balancer. Read [what has no spare](backup.md#what-has-no-spare), and [schedule a backup](backup.md#schedule-the-backup) before the team relies on the server. Keep `BIND_ADDR` on loopback or a tailnet address. MinIO must never be public. The server image installs `.[server,worker,db,oauth,redis]` ([`Dockerfile`](../../../deploy/self-host/Dockerfile)). In your own image, add `gcs` for a `gs://` store and `githubapp` for GitHub App credentials.

## Sign in with GitHub

1. Create a GitHub OAuth app. Set its callback URL to `https://<your-host>/api/oauth/callback`. Bajutsu requests the `read:user` and `read:org` scopes ([`git_hub_o_auth_client.py`](../../../bajutsu/serve/server/oauth/git_hub_o_auth_client.py)).
2. Set all three variables. If one is missing, OAuth stays off and the shared-token login stays on ([`__init__.py`](../../../bajutsu/serve/__init__.py)).

   | Variable | Value |
   |---|---|
   | `BAJUTSU_OAUTH_GITHUB_CLIENT_ID` | The app's client id. |
   | `BAJUTSU_OAUTH_GITHUB_CLIENT_SECRET` | The app's client secret. |
   | `BAJUTSU_OAUTH_GITHUB_REDIRECT_URI` | The callback URL from step 1. |
   | `BAJUTSU_OAUTH_ADMIN_TEAMS` | Comma-separated `<github-org>/<team-slug>` admin Teams. Lowercase slugs. |

3. Restart the server and sign in. Check the startup log for `server.startup_warning` events.

With OAuth on, the shared token does not sign a human in. It authorizes worker routes alone, and the worker routes refuse every signed-in user ([`gate.py`](../../../bajutsu/serve/gate.py)).
The server turns away a login that matches no org's membership ([`oauth_callback`](../../../bajutsu/serve/authz.py)).
An admin Team login is the exception. An admin Team member can always sign in, so an admin can repair a broken membership list. List a GitHub organization you control, and no other. Anyone who can create a Team there with a matching slug can sign in as admin.

The Account tab shows a user's login, org, and role ([Web UI guide](../web-ui.md)). **Sign out** ends that one sign-in and emits an `oauth.logout` event. The lifetime below bounds a sign-in nobody ends.

`BAJUTSU_SESSION_TTL` sets the login lifetime in seconds. The default is 604800 (7 days) ([`sessions/_shared.py`](../../../bajutsu/serve/server/sessions/_shared.py)). The server recomputes roles from Team membership at every sign-in ([`role_for`](../../../bajutsu/serve/authz.py)).

An expired sign-in stops working at once. A new sign-in deletes up to 1000 expired rows from the `sessions` table. It does so at most once a minute per server process ([`sql_session_store.py`](../../../bajutsu/serve/server/sessions/sql_session_store.py)).

## Roles

Each route declares its role in the [route table](../../../bajutsu/serve/routes/_shared.py).

| Role | How a login gets it | May do |
|---|---|---|
| viewer | Admitted to the org. | Read runs, reports, and insights. |
| editor | Direct member of an org `editorTeams` Team. | Run, fan out, record, crawl, capture, enrich, save scenarios, triage, check readiness (`doctor`). Also approve baselines, cancel, delete, restore, and hold runs, import runs. |
| admin | Direct member of a `BAJUTSU_OAUTH_ADMIN_TEAMS` Team. | Everything above. Also bind configs, upload bundles, set secrets and AI credentials. Also manage orgs and keys, purge runs, release holds, read the worker list and `/metrics`. |

## Organizations and members

An organization is a tenant with its own runs, artifacts, secrets, and members ([`orgs.py`](../../../bajutsu/serve/orgs.py)). One org named `default` always exists and stays out of reach of create and delete.

Run ids are one namespace for the whole server. A run whose id another org's run already holds gets no history row. The server logs an error that names the run and the org whose write it refused ([`jobs.py`](../../../bajutsu/serve/jobs.py)).

Membership starts in the launch config's `orgs:` block. On the first start with an empty orgs table the server copies it into the database. After that the database owns membership, and `orgs:` entries keep `targets` alone. Manage membership in Admin, Orgs, or through the API. Changes apply at each member's next sign-in.

```yaml
orgs:
  acme:
    githubOrgs: [acme-inc]
    editorTeams: [acme-inc/qa]
    targets: [web-demo]
```

| Key | Admits |
|---|---|
| `members` | Listed GitHub logins. |
| `githubOrgs` | Members of those GitHub organizations. |
| `githubTeams` | Direct members of those Teams, at viewer. |
| `editorTeams` | Direct members of those Teams, at editor. |
| `targets` | The targets the org owns. Stays in config. |
| `weight` | The org's share of the pool while jobs wait at a cap. A whole number from 1, default 1. Stays in config. |
| `allowedRepositories` | Repositories whose CI jobs may act as the org. See [CI job auth](#authenticate-a-ci-job). |

A login in more than one org lands in the best match: `members`, then `githubOrgs`, then Teams. The header selector switches among the orgs that admit the login. A target no org claims belongs to `default`.

A job's status and live log follow the same rule as cancelling it. A member reads a job of any org they belong to, so switching org does not hide a run they started. Any other job answers 404, the same reply as an id that names nothing.

The admin API needs the admin role throughout. A slug is lowercase letters a to z, digits, `-`, or `_`.
It has up to 64 characters ([`orgs.py`](../../../bajutsu/serve/operations/orgs.py)).

| Call | Effect |
|---|---|
| `POST /api/orgs` with `{"slug","name"}` | Create an org with empty membership. |
| `POST /api/orgs/{slug}/membership` | Replace the roster. Send four lists: `members`, `githubOrgs`, `githubTeams`, `editorTeams`. |
| `DELETE /api/orgs/{slug}` | Retire the org. Its slug stays taken. |

## Config sources

The spec parser is [`config_source/`](../../../bajutsu/common/config_source/). The org's bound config comes from [`operations/config.py`](../../../bajutsu/serve/operations/config.py).

| Source | Notes |
|---|---|
| Launch `--config` | The compose command passes `/config/bajutsu.config.yaml`. Also accepts `github:<owner>/<repo>[@<ref>][:<path>]`. Also accepts `git+https://<host>/<owner>/<repo>.git[@<ref>][#<path>]`. |
| Git, bound in the UI | The server resolves the ref to a commit and caches the checkout by that commit. Bind again to follow the branch. |
| Upload | A `.zip` of config, scenarios, and binary. Limits: 1 GiB sent, 4 GiB unpacked, 100000 entries ([`bounded_zip_receiver.py`](../../../bajutsu/serve/uploads/bounded_zip_receiver.py), [`uploads/_functions.py`](../../../bajutsu/serve/uploads/_functions.py)). |
| Artifacts | Config, scenarios, and binary uploaded separately and composed. |

Binding needs the admin role. A run reads the config of its own login, or of the org's last bind.

A hosted server keeps each binding in the database. Every replica reads the same one ([`shared_bindings.py`](../../../bajutsu/serve/state/shared_bindings.py)). A bind without a login, such as a CI token's, survives a restart. Deploying a changed launch config discards it. A replica that cannot fetch a bound config answers 503 rather than run another one. The server also reads saved AI provider settings from the database.

### Private repositories

The server picks the first credential that exists, in this order ([`resolve_github_credential`](../../../bajutsu/common/config_source/_functions.py)):

1. A GitHub App installation. Set `BAJUTSU_GITHUB_APP_ID` with a private key. The key is `BAJUTSU_GITHUB_APP_PRIVATE_KEY` or `BAJUTSU_GITHUB_APP_PRIVATE_KEY_FILE`. Add `BAJUTSU_GITHUB_APP_INSTALLATION_ID` to pin an installation. The server mints a token per fetch.
2. A credential an admin entered in Settings. The server stores it encrypted per org and never shows it again.
3. `BAJUTSU_GIT_CONFIG_TOKEN`, then `GITHUB_TOKEN`, then `GH_TOKEN`, then `gh auth token`.

With none, the fetch is anonymous.

## Command policy

A config can declare commands that run on the worker ([`command_policy.py`](../../../bajutsu/common/capability/command_policy.py)). They are `hooks` commands, `subject.build`, and `driver.runner.build`. The `external-command` posture strategy adds `posture.command` and `posture.readback`. The worker's own `worker.yaml` decides whether each runs, by the source of the config.

| Source | The config came from |
|---|---|
| `uploaded` | A bundle a browser user uploaded. |
| `remote` | A Git config bound in the UI after the server started. |
| `operator` | The config the server started with, or one a terminal or CI run names. |

Set one mode per source under `commandExecution` in `worker.yaml`:

| Mode | A `hooks` command | A build command |
|---|---|---|
| `allow` | Runs on the worker. | Runs on the worker. |
| `sandbox` | Runs in a Docker container. | Skipped. |
| `named` | Refused. | Skipped. |
| `deny` | Refused. | Skipped. |

Defaults: `uploaded: sandbox`, `remote: sandbox`, `operator: allow` ([`CommandExecution`](../../../bajutsu/common/capability/command_policy.py)). A `named` command is a script the worker's operator installed under `namedCommands` in `worker.yaml`. It runs on the worker's machine in every mode except `deny`. A config reaches it by name and may set the variables the entry lists, and no others. The worker refuses a script inside the config's own directory.

The same mode limits the environment variables a config names. See [`secret_scope.py`](../../../bajutsu/common/capability/secret_scope.py). Under `allow`, `evidence.secrets` and `ai.keyEnv` read the worker's environment. Under any other mode they read the organization's stored secrets alone. The run prints the `evidence.secrets` names it left unbound. `manifest.json` records them under [`provenance.unboundSecrets`](../../reference/outputs.md#manifestjson). The report lists them. A withheld `ai.keyEnv` name is not recorded there. One exception holds in every mode. An `ai.keyEnv` left at its default `ANTHROPIC_API_KEY` reads the worker's environment.

A posture command runs under `allow` alone. A container has no Mac to pose a Simulator on. Under any other mode the `setPosture` step fails and names the source and the mode ([posture config](../../reference/config-posture.md#external-command)).

A worker that sets `sandbox` itself exits at startup when `docker` is missing from its path ([`worker.py`](../../../bajutsu/serve/cli/worker.py)). A default `sandbox` without Docker leaves that source unadvertised. Such a job waits for a worker that can run it. A `hooks` component file from a stricter source applies the stricter mode. The run manifest records each decision, and the report prints it.

```yaml
version: 1
environment: local
drivers: [playwright]
commandExecution:
  uploaded: deny
  remote: sandbox
  operator: allow
```

## API keys for scripts

A script uploads a finished run with an org's or a person's API key, with no browser login. See [API keys](api-keys.md).

## Authenticate a CI job

A CI job has no browser. It trades its platform's OIDC token for a short-lived machine login ([`oidc.py`](../../../bajutsu/serve/oidc.py), [`operations/oidc.py`](../../../bajutsu/serve/operations/oidc.py)).

1. Set `BAJUTSU_OIDC_AUDIENCE` on the server. Unset turns the exchange off. Optional: `BAJUTSU_OIDC_PROVIDER` (default `github-actions`), `BAJUTSU_OIDC_ISSUER`. Optional: `BAJUTSU_OIDC_MAX_TOKEN_AGE` (300 seconds), `BAJUTSU_OIDC_SESSION_TTL` (900 seconds).
2. List the repositories an org trusts in `allowedRepositories`. An entry is `owner/repo`. It can also be an object that adds `environment`, `ref`, or `workflowRef` bounds. An object with `attest: true` also marks every run that workflow uploads as `bound`. It needs a `workflowRef` and a `ref` or `environment`. See [bound runs](executors.md#bind-a-run-to-a-ci-job).
3. In the job, `POST /api/oidc/exchange` with `{"token": "<oidc token>", "org": "<slug>"}`. The reply sets the login Cookie.

The exchange needs the `oauth` extra (it ships `joserfc`), a database, and a configured token. A token is single use. A machine login reaches these calls, scoped to its org, and no others ([`_MACHINE_PATHS`](../../../bajutsu/serve/gate.py)).

- `POST /api/artifacts/config`, `/scenarios`, `/binary`, and `/bundle`.
- `GET /api/artifacts/exists`.
- `POST /api/run` and `POST /api/run-set`.
- `POST /api/runs/import`.
- `POST /api/runs/chain`, the step hashes of the job's own run.
- `GET /api/runs`, and the job and group status reads.

To end a pipeline's logins, call `POST /api/orgs/{slug}/machine-sessions/revoke`. Do this after you change an `allowedRepositories` entry. It takes an optional body of the form `{"repository": "owner/repo"}`.

## References

- [`bajutsu/serve/server/`](../../../bajutsu/serve/server/)
- [`bajutsu/serve/authz.py`](../../../bajutsu/serve/authz.py)
- [`bajutsu/serve/orgs.py`](../../../bajutsu/serve/orgs.py)
- [`bajutsu/serve/gate.py`](../../../bajutsu/serve/gate.py)
- [`bajutsu/serve/oidc.py`](../../../bajutsu/serve/oidc.py)
- [`bajutsu/serve/api_keys.py`](../../../bajutsu/serve/api_keys.py)
- [`bajutsu/common/capability/command_policy.py`](../../../bajutsu/common/capability/command_policy.py)
- [`bajutsu/common/config_source/`](../../../bajutsu/common/config_source/)
- [`deploy/self-host/`](../../../deploy/self-host/)
