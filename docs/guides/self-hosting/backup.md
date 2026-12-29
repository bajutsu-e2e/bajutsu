# Back up and restore a server

The [server deployment](server.md) runs on one Linux machine. Its database, object store, and load balancer each run as one copy. This page says what each loss costs. It then covers how to copy the data off the machine and restore it.

## What has no spare

| Component | What its loss stops | How to recover |
|---|---|---|
| Postgres (`postgres`) | Sign-in, the job queue, quotas, run history, the audit log. | Restart it. If the `pgdata` volume is lost, [restore](#restore). |
| MinIO (`minio`) | Reports and evidence, stored scenarios and baselines, result uploads from workers. | Restart it. If the `miniodata` volume is lost, [copy the bucket back](#copy-the-bucket-back-alone). |
| Caddy (`lb`) | Every request on port 8765, from browsers and workers. | Restart it. |
| Caddy (`caddy`, optional) | The public HTTPS hostname. | Restart it. Without its `caddydata` volume it requests new certificates itself. |

Redis (`redis`) carries the live log between API server replicas and keeps nothing to back up. [`BAJUTSU_REPLICAS`](server.md#bring-it-up) adds API servers, not a second copy of the services above.

The compose file sets no restart policy. A stopped container or a rebooted machine thus stays down until you start it. Run `docker compose up -d`, with your profiles. A lost machine takes them all at once, and you restore onto a new one.

A single node suits a team that accepts these risks and has rehearsed the restore.

## What to back up

The volume names come from [`docker-compose.yml`](../../../deploy/self-host/docker-compose.yml).

Legend: ✅ copied, ❌ not copied.

| State | Where | Copied by `backup.sh` |
|---|---|---|
| Database: queue, sessions, users, orgs, run history, audit log, encrypted secrets | `pgdata` volume | ✅ |
| Artifacts, scenarios, baselines, evidence | `miniodata` volume | ✅ |
| `BAJUTSU_SECRETS_KEY` and the rest of `.env` | The `.env` file beside the compose file | ❌ |
| Launch config and its `orgs:` block | The `config` folder beside the compose file | ❌ |
| TLS certificates, with the `caddy` profile | `caddydata` volume | ❌, Caddy requests new ones |

Keep your own copy of `.env` and `config/` away from the machine. You need `BAJUTSU_SECRETS_KEY` to decrypt the stored secrets.

A local start keeps its state in `.bajutsu` and `runs/` instead: back up both together. See [single-machine hosting](single-machine.md#server-state).

## Schedule the backup

You need an S3-compatible store on another machine, with a bucket for the backups. [`backup.sh`](../../../deploy/self-host/backup.sh) covers the bundled MinIO alone, and refuses any other store. For an external store, use the provider's own backup for the bucket. Copy off a database dump that you take with the command at the end of this section.

1. Set the target in `.env`, beside the compose file:

   | Variable | Value |
   |---|---|
   | `BACKUP_S3_ENDPOINT` | The target's URL. Use HTTPS, because the dumps hold logins and encrypted secrets. |
   | `BACKUP_S3_ACCESS_KEY`, `BACKUP_S3_SECRET_KEY` | Credentials for the target. |
   | `BACKUP_S3_PATH` | An existing bucket, with an optional prefix. |
   | `BACKUP_RETENTION_DAYS` | Days a dump is kept. Default 14. |

2. Run it once, and check that it ends with `backup complete:`:

   ```sh
   ./backup.sh
   ```

3. Schedule it in the machine's crontab, under a user that may run Docker:

   ```text
   0 3 * * * /path/to/bajutsu/deploy/self-host/backup.sh >>"$HOME/bajutsu-backup.log" 2>&1
   ```

   The script exits nonzero when a step fails. Alert on that.

Each run does the following:

1. Runs `pg_dump` in the `postgres` container, into the `backups` folder beside the script.
2. Mirrors the bucket to `<BACKUP_S3_PATH>/bucket/` with `mc mirror`.
3. Uploads the dump to `<BACKUP_S3_PATH>/postgres/`.
4. Deletes dumps older than the retention, on the target and on the machine.

A step that exits nonzero stops the run before it deletes anything.

The target records which database the dumps come from. A fresh `pgdata` volume is a different database, so the run refuses to upload or prune. [Restore](#restore) the data. To start over with the new database instead, run this and back up again:

```sh
docker compose --profile backup run --rm backup forget
```

To take a dump by hand, run this in `deploy/self-host`:

```sh
docker compose exec -T postgres pg_dump -U bajutsu -d bajutsu --format=custom > bajutsu.dump
```

### Size the target

The mirror never deletes, so a run you purge on the server stays on the target. Delete it there too when a retention policy requires that. Videos make up much of the bucket, and the target grows with every run.

Start with the bucket's current size. Add its daily growth for as long as you plan. Then add one dump for each retained day. This command reads the current size:

```sh
docker run --rm -v self-host_miniodata:/data:ro postgres:16 du -sh /data
```

### What a restore loses

A restore keeps nothing written after the last dump. With the nightly schedule, that is up to a day of runs, queue changes, and sign-ins. Run the script more often to lose less. Or archive the Postgres transaction log ([continuous archiving](https://www.postgresql.org/docs/16/continuous-archiving.html)).

## Restore

1. Stop every worker, so none leases a restored job before you review the queue.
2. On the new machine, check out the same Bajutsu version or a newer one.
   Put back your copies of `.env` and `config/`.
   On a machine that lost `pgdata` alone, run `docker compose down`.
   Then run `docker volume rm self-host_pgdata`.
3. In `deploy/self-host`, restore the newest dump and the bucket:

   ```sh
   ./restore.sh
   ```

   To pick an older dump, pass its name, such as `./restore.sh bajutsu-20261201T030000Z.dump`. The script refuses a database that already has tables, and a running server. If the database load stops partway, the database stays empty, so run it again. If the bucket copy stops partway, [run that step alone](#copy-the-bucket-back-alone).

4. Undo what the restore brought back. The restore discards each revocation made after the dump.
   Signed-out logins, revoked API keys and environments, removed org members, and purged runs return.
   This ends every sign-in:

   ```sh
   docker compose exec postgres psql -U bajutsu -d bajutsu -c "delete from sessions"
   ```

   Once the server is up, revoke those keys and environments again.
   Remove those members and purge those runs again too.

5. Start the server, which first migrates the schema to head:

   ```sh
   docker compose up -d
   ```

6. Review the queue while the workers are still stopped:

   ```sh
   docker compose exec postgres psql -U bajutsu -d bajutsu -c "select id, org_id, status from jobs where status in ('queued', 'leased')"
   ```

   Cancel each job that must not run again with `POST /api/jobs/{id}/cancel`. Send it as a signed-in editor. With OAuth off, the operator token works.

7. Start the workers.

8. Accept the restored database for backups, which otherwise refuse to run.
   Skip this on a [rehearsal](#rehearse-the-restore).

   ```sh
   docker compose --profile backup run --rm backup forget
   ```

### Jobs in the queue at dump time

| Status in the dump | After the restore |
|---|---|
| `queued` | Stays `queued` and runs when a worker leases it, even if it had finished after the dump was taken. |
| `leased` | A lease expires 120 seconds after its last Heartbeat. The next lease poll then queues the job again and counts an attempt. A job on its third attempt ends `failed`. A job with a pending cancel ends `cancelled`. |
| `done`, `failed`, `cancelled` | Unchanged. It does not run again. |

`BAJUTSU_LEASE_TIMEOUT_SECONDS` and `BAJUTSU_LEASE_MAX_ATTEMPTS` change the two limits ([`db/`](../../../bajutsu/serve/server/db/)).

### Copy the bucket back alone

```sh
docker compose up -d minio
docker compose run --rm minio-init
docker compose --profile backup run --rm backup pull
```

This copies the objects the bucket lacks, and keeps the ones it has. `mc` prints `Overwrite not allowed` for each differing object it keeps.

## Rehearse the restore

Run this drill on a spare machine after you set up the backup, and again after you change the stack. Stop or isolate its workers, so restored jobs do not run. Do not run `backup forget` or `backup.sh` there, because it shares the live target.

1. [Restore](#restore) the latest dump.
2. Sign in, and check that the run history is there.
3. Open a restored run's report, and check that its screenshots and video load.
4. Compare the queued jobs with [the table above](#jobs-in-the-queue-at-dump-time).

## References

- [`deploy/self-host/backup.sh`](../../../deploy/self-host/backup.sh)
- [`deploy/self-host/restore.sh`](../../../deploy/self-host/restore.sh)
- [`deploy/self-host/object-backup.sh`](../../../deploy/self-host/object-backup.sh)
- [`deploy/self-host/docker-compose.yml`](../../../deploy/self-host/docker-compose.yml)
