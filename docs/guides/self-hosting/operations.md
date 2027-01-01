# Operate a server

Day-two tasks for a server you run, from reading logs to upgrading it. Everything here applies to [the server deployment](server.md). Where noted, it also applies to [single-machine hosting](single-machine.md).

## Logging

The server writes one record per line to standard output ([`oplog`](../../../bajutsu/serve/oplog/_functions.py)). A line break inside a logged value appears as `\n` or `\r`, so a request cannot forge a record.

| Variable | Values | Default |
|---|---|---|
| `BAJUTSU_LOG_FORMAT` | `json`, `text` | `json` |
| `BAJUTSU_LOG_LEVEL` | `DEBUG`, `INFO`, `WARNING`, `ERROR`, `CRITICAL` | `INFO` |

A bad value stops the server at startup ([`make_handler`](../../../bajutsu/serve/oplog/_functions.py)). A record carries `ts`, `level`, `logger`, `event` and `msg`. It also carries these correlation fields when known: `request_id`, `org`, `actor`, `job_id` and `run_id`.

```json
{"ts": "2026-12-08T12:47:47+00:00", "level": "INFO", "logger": "bajutsu.serve.operations", "event": "run.dispatched", "msg": "job dispatched", "org": "acme", "actor": "alice", "job_id": "7"}
```

The logger masks the operator token, the OAuth client secret and `ANTHROPIC_API_KEY` anywhere ([`serve`](../../../bajutsu/serve/__init__.py)).

It also masks any field whose name contains one of these words ([`_SENSITIVE_KEYS`](../../../bajutsu/serve/oplog/_functions.py)):

- `authorization` or `token`.
- `secret` or `password`.
- `cookie` or `api_key`.

Alert on the `event` field, not on message text. The names come from [`EVENTS`](../../../bajutsu/serve/oplog/_functions.py).

| Event | Meaning |
|---|---|
| `server.startup_warning` | A boot-time misconfiguration. The `check` field names which one. |
| `oauth.login`, `oauth.denied` | A sign-in, or a turned-away login. `bypass: true` marks admission via an admin Team. |
| `oauth.logout` | A user signed out from the Account tab. |
| `oauth.store_unavailable` | Sign-in answered 503 because the org database was unreadable. |
| `oidc.exchange`, `oidc.denied`, `oidc.audit_failed` | A CI token exchange, a refusal with its cause, or a lost audit entry. |
| `apikey.issue`, `apikey.revoke` | Issuing or revoking an API key, an org's or a person's |
| `executor.register`, `executor.revoke` | Registering or revoking a signing environment. |
| `apikey.use`, `apikey.denied` | An API key used, or turned down. |
| `org.switch`, `org.membership.ignored` | An org move, or a stale `orgs:` entry. |
| `org.seed.failed`, `org.machineSessions.revoke` | A seed error, or an admin ending an org's machine sessions |
| `run.dispatched`, `run.recorded`, `run.imported`, `run.import_purged` | Run lifecycle, first half. |
| `run.soft_deleted`, `run.restored`, `run.purged`, `runs.rescanned` | Run lifecycle, second half. |
| `run.held`, `run.released` | A run's hold placed or released. |
| `collection.created`, `collection.updated`, `collection.deleted` | An evidence collection created, edited, or deleted. |
| `collection.member_added`, `collection.member_removed` | A collection's members changed. |
| `collection.protected`, `collection.unprotected` | A collection's protection placed or released. |
| `quota.held` | A job held at a concurrency cap until a slot frees. |
| `quota.rejected` | A job turned away because its org's held queue is full. |
| `worker.job.started`, `worker.job.finished` | A leased job began or ended on a worker. |
| `artifact.upload.failed` | A worker upload ended in an error. |
| `lease.sweep_failed` | A sweep of lapsed leases raised. The next sweep runs as usual. |
| `group_event.retry`, `group_event.abandoned`, `group_event.pass_failed`, `group_event.contended` | Run-set notices. |

The `check` values of `server.startup_warning` ([`serve`](../../../bajutsu/serve/__init__.py)) include:

- `oauth_half_configured`, `admin_teams_empty`, `admin_teams_malformed`.
- `admin_team_retired_name`, `oauth_without_token`, `oidc_without_token`, `oidc_without_joserfc`.

Actions by a signed-in user are also written to the `audit_log` table ([`model`](../../../bajutsu/serve/server/models/audit_log.py)), with the user and org. A shared-token request has no identity and writes no audit entry. A baseline approval records the run id, the scenario id, and the baseline name. It also records the SHA-256 of the new image and of the replaced one. A first approval has no old hash.

## Sign-in transport

Over HTTPS the server marks its cookies `Secure` and sends the `Strict-Transport-Security` header. A proxy that terminates TLS must send `X-Forwarded-Proto: https`. In the self-host stack, `tailscale serve` sends it to `lb`. Then `lb` passes it to the replicas ([`Caddyfile.lb`](../../../deploy/self-host/Caddyfile.lb)). The server answers a wrong login token after one second ([`gate.py`](../../../bajutsu/serve/gate.py), [`authz.py`](../../../bajutsu/serve/authz.py)).

## Metrics

`GET /metrics` serves Prometheus text ([`bajutsu/serve/operations/metrics.py`](../../../bajutsu/serve/operations/metrics.py)). It sits behind the same authentication as the rest of the server. A scraper needs the operator token as a bearer credential. With GitHub OAuth on, that token is for workers and cannot read the page. An admin's sign-in can. The output holds counts, ages, and org or worker names. It never holds a job spec or a secret.

The stack's Prometheus scrapes each replica. The queue, job, and worker series come from the database, so every replica reports the same value. The [dashboard](../../../deploy/self-host/grafana/dashboards/bajutsu-serve.json) shows the highest one. The `bajutsu_group_events_abandoned_total` counter differs. Each replica counts the events its own process gave up on, so sum it across replicas.

| Series | Meaning |
|---|---|
| `bajutsu_queue_depth{org}` | Jobs waiting. On a hosted server this includes the held ones. |
| `bajutsu_leased_jobs{org}` | Jobs leased to a worker. |
| `bajutsu_in_flight_jobs{org}` | Jobs the control plane tracks as running. A hosted server counts leased and queued jobs that no cap holds. |
| `bajutsu_held_jobs{org}` | Jobs held at a concurrency cap, waiting for a slot. |
| `bajutsu_max_concurrent` | The configured cap. 0 means unlimited. |
| `bajutsu_worker_heartbeat_age_seconds{worker}` | Seconds since a worker's last `heartbeat`. Past the lease timeout, the worker is gone. |
| `bajutsu_oldest_in_flight_seconds` | Age of the oldest in-flight job, queue time included. On a hosted server that covers time held at a cap. |
| `bajutsu_unroutable_jobs` | Queued jobs no live worker can serve. Add a worker with the missing token. |
| `bajutsu_group_events_abandoned_total{format}` | Notifications given up on. |

The queue series need a database. Start Prometheus and Grafana with `docker compose --profile metrics up -d` in [`deploy/self-host`](../../../deploy/self-host/). Grafana listens on `${BIND_ADDR}:3000`. Sign in as `admin` with `GRAFANA_ADMIN_PASSWORD`. A starter dashboard comes with it.

## Quotas

| Cap | Set with | Default |
|---|---|---|
| Concurrent jobs, whole server | [`--max-concurrent-runs`](../../../bajutsu/serve/cli/serve.py) | 4 |
| Concurrent jobs per user | [`BAJUTSU_MAX_CONCURRENT_PER_USER`](../../../bajutsu/serve/__init__.py) | 0, unlimited |
| Concurrent jobs per org | [`BAJUTSU_MAX_CONCURRENT_PER_ORG`](../../../bajutsu/serve/__init__.py) | 0, unlimited |

A job over a cap waits as `queued` and logs `quota.held`. The job carries a notice that says why it waits. On a local start, the registry starts held jobs as slots free ([`job_registry.py`](../../../bajutsu/serve/state/job_registry.py)):

- Each org has its own queue. Each freed slot goes to the next org in weighted round-robin order. One org's burst thus cannot keep the others waiting. An org at its own cap sits the turn out.
- The `weight` key of an org's `orgs:` entry sets its share. An org of weight 3 gets three turns to each turn of an org at weight 1, the default. The server reads weights from the launch config alone. An uploaded bundle thus cannot raise its org's share.
- Within an org, jobs start in arrival order. A user at their own cap does not block a colleague. A later job of someone under their cap starts first.
- `BAJUTSU_MAX_PENDING_PER_ORG` bounds the jobs one org may hold. The default is 100, and `0` lifts the bound. A job still held beyond the bound answers 429 and logs `quota.rejected`. A job that can start at once is never refused.
- Held jobs live in the server's memory, and a restart drops them.
- A queued job that no live worker can serve holds no slot against a job some worker can serve. It still counts against another job no worker can serve. A worker lease checks the caps again, so a worker that joins later starts no job beyond a cap.

A hosted server keeps a held job in the jobs table. It applies the caps when a worker leases one ([`sql_repository.py`](../../../bajutsu/serve/server/db/sql_repository.py)). A cap then covers every replica, and any replica shows and cancels a held job. Two rules differ from the list above:

- Orgs share the server-wide cap by weight. The next lease takes a job of the org running the fewest jobs per unit of `weight`. That holds before the cap fills too. A weight thus sets a share of the slots rather than a turn order. Orgs with equal load go in arrival order, so one org's older backlog can go first.
- The bound counts every job of an org left waiting, at a cap or for a worker. The server checks it before each insert, so submissions that arrive together can pass it.

A run-set skips this queue. The server takes it whole and holds its jobs back at lease time until a slot opens ([`dispatch.py`](../../../bajutsu/serve/operations/dispatch.py)). A non-number or negative value stops the server at startup.

The registry keeps 1000 finished jobs in memory, the last ones registered. It evicts the rest, earliest-registered first, and releases their output and environment. The jobs table row stays the durable record. The live endpoints answer an evicted job from that row. They answer the same way on any replica for a job another replica created. On a local start, a held job has no row yet.

## Trash and holds

Soft-deleted runs stay in Trash for 30 days. A lazy sweep then purges them on a history read. It skips a held run and a protected collection's run. Set `BAJUTSU_RUN_RETENTION_DAYS` to change it ([`_run_retention_from_env`](../../../bajutsu/serve/__init__.py)). A value of 0 or less keeps the trash until an admin purges a run.

A hold keeps every purge away from one run's evidence ([`holds.py`](../../../bajutsu/serve/operations/holds.py)). Use it for a release sign-off or an audit:

| Route | Effect | Role |
|---|---|---|
| `GET /api/runs/{id}/hold` | Read the run's `hold` and `protectedBy`. | viewer |
| `POST /api/runs/{id}/hold` | Hold the run with a `reason` of 1 to 500 characters. A second hold replaces it. | editor |
| `DELETE /api/runs/{id}/hold` | Release the hold. | admin |
| `/api/crawl/runs/{id}/hold` | The same two methods for a crawl run. | editor, admin |

To keep a whole group, protect its evidence collection. A protected collection holds the run of every member, including one added later. A scenario member or a step member holds its whole run.

| Route | Effect | Role |
|---|---|---|
| `POST /api/collections/{slug}/protection` | Protect the collection with a `reason` of 1 to 500 characters. A second call replaces it. | editor |
| `DELETE /api/collections/{slug}/protection` | Release the protection. | admin |

A protected collection still accepts new members, a new title, a new note, and a new order. Removing a member or deleting the collection answers 409 with the error `protected`. Either edit would drop a hold.

A held run still opens, exports, and moves to the Trash. A purge of it answers 409 with the error `held`, and a bulk purge keeps it and lists it under `held`. Every run listing and the Trash carry a `hold` field for the run's own hold. They also carry a `protectedBy` list that names its protected collections. A run released past the window goes at the next sweep. An unreadable collection file makes a purge or a collection delete answer 503.

A hold lives in serve alone. An S3 or Google Cloud Storage lifecycle rule or object lock still deletes the objects behind it.

## What to back up

The volume names come from [`deploy/self-host/docker-compose.yml`](../../../deploy/self-host/docker-compose.yml).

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

1. Create an API key with the `editor` role. See [API keys](api-keys.md).
2. Run the upload script ([`scripts/upload_run.py`](../../../scripts/upload_run.py)) with the key in the environment:

   ```sh
   export BAJUTSU_SERVE_KEY=bajutsu_...
   python3 scripts/upload_run.py runs/<runId> --server https://bajutsu.example.com
   ```

   `--key-file <path>` reads the key from a file. `--dry-run` prints what the script would send.

3. The script prints the report URL. Its exit status reports whether the import succeeded, never the run's verdict.

The script uses the standard library alone, so you can copy it to any machine. It refuses `http://` to a non-loopback server.

The server accepts at most 2 GiB per run ([`bajutsu/serve/uploads/run_bundle.py`](../../../bajutsu/serve/uploads/run_bundle.py)). It keeps passive file types alone: images and video, JSON and YAML, text and logs. It regenerates `report.html`, `junit.xml`, and `ctrf.json` itself. The verdict comes from the uploaded manifest. The run's provenance records the import, the uploader, and the executor with its trust. The server checks a signed run first: see [sign a run](api-keys.md#sign-a-run). An id already taken answers 409 ([`bajutsu/serve/operations/run_import.py`](../../../bajutsu/serve/operations/run_import.py)). Importing needs the editor role.

An admin can index run trees already under the runs directory with `POST /api/runs/rescan` ([route](../../../bajutsu/serve/routes/_shared.py)). They appear under the `default` org.

## Upgrade

1. Pull the new code and rebuild: `docker compose build`. Set `GIT_COMMIT` to show the commit in the UI.
2. Run `docker compose up -d`. The `migrate` service in [`docker-compose.yml`](../../../deploy/self-host/docker-compose.yml) runs `alembic upgrade head` first.
3. Upgrade every worker to the same version. A job requires a `route:` token that an older worker never advertises.

A local start migrates its own SQLite queue at startup. Back up the database before an upgrade.

## References

- [`bajutsu/serve/oplog/`](../../../bajutsu/serve/oplog/)
- [`bajutsu/serve/operations/metrics.py`](../../../bajutsu/serve/operations/metrics.py)
- [`bajutsu/serve/operations/dispatch.py`](../../../bajutsu/serve/operations/dispatch.py)
- [`bajutsu/serve/operations/run_import.py`](../../../bajutsu/serve/operations/run_import.py)
- [`bajutsu/serve/operations/holds.py`](../../../bajutsu/serve/operations/holds.py)
- [`bajutsu/serve/uploads/run_bundle.py`](../../../bajutsu/serve/uploads/run_bundle.py)
- [`scripts/upload_run.py`](../../../scripts/upload_run.py)
- [`bajutsu/serve/__init__.py`](../../../bajutsu/serve/__init__.py)
- [`deploy/self-host/docker-compose.yml`](../../../deploy/self-host/docker-compose.yml)
