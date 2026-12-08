# Deploy the multi-user server

Run the control plane for a team: an API server with GitHub sign-in, roles, organizations, a Postgres database, and an object store. Runs execute on [workers](workers.md) that you add separately. For one Mac and one shared token, use [single-machine hosting](single-machine.md) instead.

## Prerequisites

- A Linux host with Docker and Docker Compose.
- A GitHub OAuth app for sign-in, and a GitHub organization whose Teams map to roles.
- A config file for the apps under test, mounted into the server.
- At least one worker. See [workers](workers.md).

## Components

| Component | Role | In the compose stack |
|---|---|---|
| API server | `bajutsu serve --asgi`: UI, API, auth, queue front end. Runs no job. | `bajutsu` |
| Database | Postgres: queue, sessions, orgs, run history, audit log, encrypted secrets. | `postgres` |
| Object store | S3-compatible or GCS: artifacts, scenarios, baselines, evidence. | `minio`, `minio-init` |
| Schema migration | Alembic, run once to bring the schema to head. | `migrate` |
| Workers | Lease jobs, run them, upload results. | Outside the stack, or `worker-web` |
| Redis | Optional. Shares the live log between several server replicas. Set `BAJUTSU_REDIS_URL`. | none |
| TLS proxy | Optional. Caddy with a public hostname. | profile `caddy` |
| Metrics | Optional. Prometheus and Grafana. | profile `metrics` |

A deployment is hosted when `BAJUTSU_SERVER_STORE` is set. A hosted server hides the server-side file browser and refuses device takeover. Override with `BAJUTSU_HOSTED=true|false|1|0`.

The server refuses to start in two cases: a bucket is set without `BAJUTSU_DATABASE_URL`, and a database is set without `BAJUTSU_SECRETS_KEY`.

## Bring it up

All files are under `deploy/self-host/`.

1. Copy the environment file and edit it:

   ```sh
   cd deploy/self-host
   cp .env.example .env
   ```

2. Fill in at least these variables:

   | Variable | Meaning |
   |---|---|
   | `BAJUTSU_SERVE_TOKEN` | Operator token. Workers use it. Required on every request when OAuth is off. |
   | `POSTGRES_PASSWORD` | Database password. Compose derives `BAJUTSU_DATABASE_URL` from it. |
   | `BAJUTSU_SECRETS_KEY` | Fernet key that encrypts stored secrets. Losing it makes them unrecoverable. |
   | `BAJUTSU_SERVER_STORE` | Bucket URI: `s3://bucket[/prefix]` or `gs://bucket[/prefix]`. |
   | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` | Object-store credentials. MinIO uses them as its root user. |
   | `BAJUTSU_S3_ENDPOINT`, `BAJUTSU_S3_REGION` | S3 endpoint and region. The compose default points at MinIO. |
   | `BIND_ADDR` | Host interface for published ports. Default `127.0.0.1`. |

   Generate the secrets key with `python3 -c 'from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())'`.

3. Create a `config` folder beside the compose file and put `bajutsu.config.yaml` in it. The compose file mounts `./config` read-only at `/config`.

4. Start the stack:

   ```sh
   docker compose up -d
   ```

   Expected: `postgres`, `minio`, `minio-init`, and `migrate` run to completion or health, then `bajutsu` listens on `${BIND_ADDR}:8765`.

5. Front the server. Run `tailscale serve --bg 8765` for a tailnet, or `docker compose --profile caddy up -d` with `BAJUTSU_PUBLIC_HOST` set for a public hostname.

6. Build with `GIT_COMMIT=$(git rev-parse HEAD) docker compose build bajutsu` to show the commit in the UI's version badge.

Keep `BIND_ADDR` on loopback or a tailnet address. MinIO must never be public. The server image installs the `server`, `worker`, `db`, and `oauth` extras. Add `gcs` for a `gs://` store and `githubapp` for GitHub App credentials in your own image.

## Sign in with GitHub

1. Create a GitHub OAuth app. Set its callback to `https://<your-host>/api/oauth/callback`. Bajutsu requests the `read:user` and `read:org` scopes.
2. Set all three variables. If one is missing, OAuth stays off and the shared-token login stays on.

   | Variable | Value |
   |---|---|
   | `BAJUTSU_OAUTH_GITHUB_CLIENT_ID` | The app's client id. |
   | `BAJUTSU_OAUTH_GITHUB_CLIENT_SECRET` | The app's client secret. |
   | `BAJUTSU_OAUTH_GITHUB_REDIRECT_URI` | The callback URL from step 1. |
   | `BAJUTSU_OAUTH_ADMIN_TEAMS` | Comma list of `<github-org>/<team-slug>` admin Teams. Lowercase slugs. |

3. Restart the server and sign in. Check the startup log for `server.startup_warning` events.

With OAuth on, the shared token does not sign a human in. It authorizes worker routes only. A login that matches no org's membership is turned away unless the login belongs to an admin Team. An admin Team member can always sign in, so an admin can repair a broken membership list. Only list a GitHub organization you control: anyone who can create a Team with a matching slug there can sign in as admin.

`BAJUTSU_SESSION_TTL` sets the login session lifetime in seconds. The default is 604800 (7 days). Roles are recomputed from Team membership at every sign-in.

## Roles

| Role | How a login gets it | May do |
|---|---|---|
| viewer | Admitted to the org. | Read runs, reports, and insights. |
| editor | Direct member of an org `editorTeams` Team. | Run, fan out, record, crawl, save scenarios, triage, approve baselines, cancel, delete and restore runs, import runs. |
| admin | Direct member of a `BAJUTSU_OAUTH_ADMIN_TEAMS` Team. | Everything above, plus bind configs, upload bundles, set secrets and AI credentials, manage orgs and keys, purge runs, read the worker list. |

## Organizations and members

An organization is a tenant: it has its own runs, artifacts, secrets, and members. One org named `default` always exists and cannot be created or deleted.

Membership starts in the launch config's `orgs:` block. On the first start with an empty orgs table the server copies it into the database. After that the database owns membership, and `orgs:` entries keep only `targets`. Manage membership in Admin, Orgs, or through the API. Changes apply at each member's next sign-in.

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
| `allowedRepositories` | Repositories whose CI jobs may act as the org. See [CI job authentication](#authenticate-a-ci-job). |

A login in several orgs lands in the best match: `members`, then `githubOrgs`, then Teams. The header selector switches among the orgs that admit the login. A target no org claims belongs to `default`.

Admin API, all admin-only. The slug is lowercase ASCII letters, digits, `-`, and `_`.

| Call | Effect |
|---|---|
| `POST /api/orgs` with `{"slug","name"}` | Create an org with empty membership. |
| `POST /api/orgs/{slug}/membership` | Replace the roster. Send `members`, `githubOrgs`, `githubTeams`, and `editorTeams` as lists. |
| `DELETE /api/orgs/{slug}` | Retire the org. Its slug stays taken. |

## Config sources

| Source | Notes |
|---|---|
| Launch `--config` | The compose command passes `/config/bajutsu.config.yaml`. Also accepts `github:<owner>/<repo>[@<ref>][:<path>]` and `git+https://<host>/<owner>/<repo>.git[@<ref>][#<path>]`. |
| Git, bound in the UI | The server resolves the ref to a commit and caches the checkout by that commit. |
| Upload | A `.zip` of config, scenarios, and binary. Limits: 1 GiB on the wire, 4 GiB uncompressed, 100000 entries. |
| Artifacts | Config, scenarios, and binary uploaded separately and composed. |

Binding needs the admin role. A run reads the config of its own session, or of the org's last bind.

### Private repositories

The server picks the first credential that exists, in this order:

1. A GitHub App installation: set `BAJUTSU_GITHUB_APP_ID` with `BAJUTSU_GITHUB_APP_PRIVATE_KEY` or `BAJUTSU_GITHUB_APP_PRIVATE_KEY_FILE`. Add `BAJUTSU_GITHUB_APP_INSTALLATION_ID` to pin an installation. The token is minted per fetch.
2. A credential an admin entered in Settings. The server stores it encrypted per org and never shows it again.
3. `BAJUTSU_GIT_CONFIG_TOKEN`, then `GITHUB_TOKEN`, then `GH_TOKEN`, then `gh auth token`.

With none, the fetch is anonymous.

## Command-execution policy

A config can declare commands that run on the worker: `hooks` commands, `subject.build`, and `driver.runner.build`. The worker's own `worker.yaml` decides whether each runs, by the source of the config.

| Source | The config came from |
|---|---|
| `uploaded` | A bundle a browser user uploaded. |
| `remote` | A Git config bound in the UI after the server started. |
| `operator` | The config the server started with, or one a terminal or CI run names. |

Set one mode per source under `commandExecution` in `worker.yaml`:

| Mode | A hook command | A build command |
|---|---|---|
| `allow` | Runs on the worker. | Runs on the worker. |
| `sandbox` | Runs in a Docker container. | Skipped. |
| `named` | Refused. | Skipped. |
| `deny` | Refused. | Skipped. |

Defaults: `uploaded: sandbox`, `remote: sandbox`, `operator: allow`. A `named` command is a script the worker's operator installed under `namedCommands` in `worker.yaml`. It runs on the host in every mode except `deny`. A config reaches it by name and may set only the variables the entry lists. A script inside the config's own directory is refused.

A worker that sets a source to `sandbox` itself exits at startup when `docker` is not on its PATH. A default `sandbox` without Docker leaves that source unadvertised, so such a job waits for a worker that can run it. A hooks component file from a stricter source applies the stricter mode. Each decision is recorded in the run manifest and printed in the report.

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

An API key lets a script import a finished run without a browser session. A key belongs to one org.

1. As an admin, create it. The reply holds the key once.

   ```sh
   curl -b cookies.txt -X POST https://<host>/api/orgs/acme/keys \
     -H 'Content-Type: application/json' \
     -d '{"name":"ci-import","role":"editor","expiresInDays":90}'
   ```

2. Send it as `Authorization: Bearer bajutsu_<id>_<secret>`.

| Field | Rule |
|---|---|
| `role` | `viewer` or `editor`. A key is never admin. |
| `expiresInDays` | 1 to 365. Default 90. |
| Reach | `POST /api/runs/import` only, and only within the key's role. |

List keys with `GET /api/orgs/{slug}/keys` and revoke with `DELETE /api/orgs/{slug}/keys/{key_id}`. The script `scripts/upload_run.py` imports a run and reads the key from `BAJUTSU_SERVE_KEY`.

## Authenticate a CI job

A CI job has no browser. It trades its platform's OIDC token for a short-lived machine session.

1. Set `BAJUTSU_OIDC_AUDIENCE` on the server. Unset turns the exchange off. Optional: `BAJUTSU_OIDC_PROVIDER` (default `github-actions`), `BAJUTSU_OIDC_ISSUER`, `BAJUTSU_OIDC_MAX_TOKEN_AGE` (300 seconds), and `BAJUTSU_OIDC_SESSION_TTL` (900 seconds).
2. List the repositories an org trusts in `allowedRepositories`. An entry is `owner/repo`, or an object that adds `environment`, `ref`, or `workflowRef` bounds.
3. In the job, `POST /api/oidc/exchange` with `{"token": "<oidc token>", "org": "<slug>"}`. The reply sets the session cookie.

The exchange needs the `oauth` extra (it ships `joserfc`), a database, and a configured token. A token is single use. A machine session reaches only these calls, scoped to its org: `POST /api/artifacts/config`, `/scenarios`, `/binary`, and `/bundle`, `GET /api/artifacts/exists`, `POST /api/run`, `POST /api/run-set`, `GET /api/runs`, and the job and group status reads.

To end a pipeline's sessions after you change an `allowedRepositories` entry, call `POST /api/orgs/{slug}/machine-sessions/revoke` with an optional `{"repository": "owner/repo"}`.
