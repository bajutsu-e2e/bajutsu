# Operate a server

Day-two tasks for a server you host: read its logs and metrics, cap load, know what to back up, import runs, and upgrade. Everything here applies to [the server deployment](server.md) and, where noted, to [single-machine hosting](single-machine.md).

## Logging

The server writes one record per line to standard output.

| Variable | Values | Default |
|---|---|---|
| `BAJUTSU_LOG_FORMAT` | `json`, `text` | `json` |
| `BAJUTSU_LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` | `INFO` |

A bad value stops the server at startup. A record carries `ts`, `level`, `logger`, `event`, `msg`, and the correlation fields `request_id`, `org`, `actor`, `job_id`, and `run_id` when known:

```json
{"ts": "2026-12-08T12:47:47+00:00", "level": "INFO", "logger": "bajutsu.serve.operations", "event": "run.dispatched", "msg": "job dispatched", "org": "acme", "actor": "alice", "job_id": "7"}
```

The logger masks the operator token, the OAuth client secret, and `ANTHROPIC_API_KEY` wherever they appear, and any field whose name contains `authorization`, `token`, `secret`, `password`, `cookie`, or `api_key`. Alert on the `event` field, not on message text.

| Event | Meaning |
|---|---|
| `server.startup_warning` | A boot-time misconfiguration. The `check` field names which one. |
| `oauth.login`, `oauth.denied` | A sign-in, or a turned-away login. `bypass: true` marks an admission through an admin Team. |
| `oauth.store_unavailable` | Sign-in answered 503 because the org database was unreadable. |
| `oidc.exchange`, `oidc.denied`, `oidc.audit_failed` | A CI job's token exchange, a refusal with its real cause, or a lost audit entry. |
| `apikey.issue`, `apikey.revoke`, `apikey.use`, `apikey.denied` | The API-key lifecycle and each use. |
| `org.switch`, `org.membership.ignored`, `org.seed.failed`, `org.machineSessions.revoke` | An org move, a stale `orgs:` entry, a failed seed, an admin ending an org's machine sessions. |
| `run.dispatched`, `run.recorded`, `run.imported`, `run.import_purged`, `run.soft_deleted`, `run.restored`, `run.purged`, `runs.rescanned` | Run lifecycle. |
| `quota.rejected` | A job turned away at a concurrency cap. |
| `worker.job.started`, `worker.job.finished` | A leased job began or ended on a worker. |
| `artifact.upload.failed` | A worker upload failed. |
| `group_event.retry`, `group_event.abandoned`, `group_event.pass_failed`, `group_event.contended` | Run-set notification delivery. |

The `check` values of `server.startup_warning` include `oauth_half_configured`, `admin_teams_empty`, `admin_teams_malformed`, `admin_team_retired_name`, `oidc_without_token`, and `oidc_without_joserfc`.

Actions by a signed-in user are also written to the `audit_log` table, with the actor and org. A shared-token request has no identity and writes no audit entry.

## Metrics

`GET /metrics` serves Prometheus text. It sits behind the same authentication as the rest of the server, so a scraper needs the operator token as a bearer credential. The output holds counts, ages, and org or worker names, never a job spec or a secret.

| Series | Meaning |
|---|---|
| `bajutsu_queue_depth{org}` | Jobs waiting. |
| `bajutsu_leased_jobs{org}` | Jobs leased to a worker. |
| `bajutsu_in_flight_jobs{org}` | Jobs the control plane tracks as running. |
| `bajutsu_max_concurrent` | The configured cap. 0 means unlimited. |
| `bajutsu_worker_heartbeat_age_seconds{worker}` | Seconds since a worker's last heartbeat. Past the lease timeout means dead. |
| `bajutsu_oldest_in_flight_seconds` | Age of the oldest in-flight job, queue time included. |
| `bajutsu_unroutable_jobs` | Queued jobs no live worker can serve. Add a worker with the missing token. |
| `bajutsu_group_events_abandoned_total{format}` | Notifications given up on. |

The queue series need a database. Start the bundled Prometheus and Grafana with `docker compose --profile metrics up -d` in `deploy/self-host`. Grafana listens on `${BIND_ADDR}:3000` as `admin` with `GRAFANA_ADMIN_PASSWORD`, with a starter dashboard provisioned.

## Quotas

| Cap | Set with | Default |
|---|---|---|
| Concurrent jobs, whole server | `--max-concurrent-runs` | 4 |
| Concurrent jobs per user | `BAJUTSU_MAX_CONCURRENT_PER_USER` | 0, unlimited |
| Concurrent jobs per org | `BAJUTSU_MAX_CONCURRENT_PER_ORG` | 0, unlimited |

A single run over a cap answers 429 and logs `quota.rejected`. A run-set is accepted whole and its jobs are held back at lease time until a slot opens. A non-number or negative value stops the server at startup.

Soft-deleted runs stay in Trash for 30 days, then a lazy sweep purges them on a history read. Set `BAJUTSU_RUN_RETENTION_DAYS` to change it. A value of 0 or less keeps the trash until an admin purges a run.

## What to back up

| State | Where | Needed to restore |
|---|---|---|
| Database | `pgdata` volume, or the database you named in `BAJUTSU_DATABASE_URL` | Queue, users, orgs, roster, run history, audit log, encrypted secrets. |
| Object store | `miniodata` volume, or your bucket | Artifacts, scenarios, baselines, evidence. |
| `BAJUTSU_SECRETS_KEY` | Your `.env` or secret store | Decrypts stored secrets. Without it they are unrecoverable. |
| Config directory | The `config` folder beside the compose file | The launch config and its `orgs:` block. |
| `caddydata` volume | Compose | TLS certificates, with the `caddy` profile. |

A local start keeps its state in `.bajutsu` and `runs/` instead: back up both together. See [single-machine hosting](single-machine.md#server-state).

## Import a finished run

A script can hand a run made elsewhere to the server. Use it to publish a CI run's report.

1. Create an API key with the `editor` role. See [API keys](server.md#api-keys-for-scripts).
2. Run the upload script with the key in the environment:

   ```sh
   export BAJUTSU_SERVE_KEY=bajutsu_...
   python3 scripts/upload_run.py runs/<runId> --server https://bajutsu.example.com
   ```

   `--key-file <path>` reads the key from a file. `--dry-run` prints what would be sent.

3. The script prints the report URL. Its exit status reports whether the import succeeded, never the run's verdict.

The script uses only the standard library, so you can copy it to any machine. It refuses `http://` to a non-loopback host.

The server accepts at most 2 GiB per run. It keeps passive file types only (images, video, JSON, text, logs, YAML), and it regenerates `report.html`, `junit.xml`, and `ctrf.json` itself. The verdict is the uploaded manifest's, and the run's provenance says it was imported. An id already taken answers 409. Importing needs the editor role.

An admin can index run trees already under the runs directory with the rescan call, `POST /api/runs/rescan`. They appear under the `default` org.

## Upgrade

1. Pull the new code and rebuild: `docker compose build`. Set `GIT_COMMIT` to show the commit in the UI.
2. Run `docker compose up -d`. The `migrate` service runs `alembic upgrade head` before `bajutsu` starts, so the schema is current first.
3. Upgrade every worker to the same version. A job requires a `route:` token that an older worker never advertises.

A local start migrates its own SQLite queue at startup. Back up the database before an upgrade.
