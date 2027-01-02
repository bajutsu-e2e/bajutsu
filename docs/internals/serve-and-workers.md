# Serve and workers

This page explains how `bajutsu serve` and `bajutsu worker` split one job. The server queues, stores, and authorizes. A worker leases the job, runs it next to the device, and uploads the evidence. For the HTTP API, storage, and auth see [serve](serve.md). For setup see [workers](../guides/self-hosting/workers.md).

## Roles

| Process | Does | Never does |
|---|---|---|
| Server (`bajutsu serve`) | Accepts a submit, queues the job, authorizes the caller, stores runs, streams logs to the UI. | Drives a device ([`serve.py`](../../bajutsu/serve/cli/serve.py)). |
| Worker (`bajutsu worker`) | Leases a job, runs it on a device, posts logs and the result, uploads evidence. | Holds queue database or object-store credentials ([prerequisites](../guides/self-hosting/workers.md#prerequisites)). |

The server keeps the jobs in a [`Repository`](../../bajutsu/serve/server/db/repository.py). A worker reaches them through the `/api/worker/*` routes ([`operations/worker.py`](../../bajutsu/serve/operations/worker.py)).

## Why they are separate

- The runner is deterministic and needs the device, so it runs on the machine that has one. A Mac worker drives the Simulator, and a Linux worker drives Chromium ([add a worker](../guides/self-hosting/workers.md#add-a-mac-worker)).
- The control plane holds no devices. It stays a plain web service, and workers join from other machines.
- The verdict comes from the same [run pipeline](run-pipeline.md) wherever the job runs. The worker spawns [`bajutsu.run.internal`](../../bajutsu/run/internal.py), and the server never judges a run ([`worker_job.py`](../../bajutsu/serve/server/worker_job.py)).

## Process layouts

| Layout | How it starts | Notes |
|---|---|---|
| One machine | `make serve` starts the server and a local worker as two processes. | [`serve.sh`](../../scripts/serve.sh) starts the worker over loopback. `SERVE_WORKER=0` skips it. |
| Many machines | `bajutsu serve` on one machine, `bajutsu worker` on each device machine. | The queue is a hosted database ([queue](serve.md#job-queue)). |
| No server | `bajutsu run`, or `bajutsu worker --once <spec>`. | Same code path with local file I/O and no upload ([`one_shot.py`](../../bajutsu/serve/server/one_shot.py)). |

No worker runs inside the server process, so every layout queues each job. A job with no matching live worker stays queued, and the UI shows a notice ([`lacks_live_worker`](../../bajutsu/serve/operations/_common.py)). See [single machine](../guides/self-hosting/single-machine.md) and [server](../guides/self-hosting/server.md).

```mermaid
flowchart LR
    client["Client: UI, CLI, API"] -->|submit| server["bajutsu serve"]
    server -->|enqueue| queue[("Queue: Repository")]
    worker["bajutsu worker"] -->|"POST /api/worker/lease"| server
    server -->|lease| queue
    worker -->|spawns| runner["bajutsu.run.internal"]
    runner -->|drives| device["Device or browser"]
    worker -->|"PUT presigned URLs"| store[("Artifact store")]
    server -->|signs URLs| store
```

Each arrow is a call in code. [`DbQueueExecutor.dispatch`](../../bajutsu/serve/server/db_executor.py) enqueues. [`worker_lease`](../../bajutsu/serve/operations/worker.py) leases. [`run_job`](../../bajutsu/serve/jobs.py) spawns the runner. [`worker_artifact_urls`](../../bajutsu/serve/operations/worker_uploads.py) signs the upload.

## Job states

Five states exist in the queue ([`sql_repository.py`](../../bajutsu/serve/server/db/sql_repository.py)).

| State | Meaning | Left by |
|---|---|---|
| `queued` | Waits for a worker whose tokens cover the job. | A lease or a cancel. |
| `leased` | One worker holds it while it runs. | A result, a lapsed lease, a decline, or a cancel. |
| `done` | The worker posted a result with no error. | Terminal. |
| `failed` | The worker posted an error, or the attempts ran out. | Terminal. |
| `cancelled` | A cancel reached the job. | Terminal. |

Running is a phase of `leased`, not a state ([`repository.py`](../../bajutsu/serve/server/db/repository.py)). The artifact upload is a phase of `leased` too. The route `/api/worker/artifact-urls` signs while the worker holds the lease ([source](../../bajutsu/serve/operations/worker_uploads.py)). The evidence upload is the exception. The worker gets its URLs while it holds the lease. The files upload after the result post, when the job is already `done` or `failed`.
The state `done` means the worker finished the job. The run's own pass or fail lives in its manifest.

## One job, end to end

```mermaid
sequenceDiagram
    participant C as Client
    participant S as Server
    participant W as Worker
    participant R as Runner
    participant O as Artifact store
    C->>S: POST /api/run
    S->>S: enqueue (queued)
    W->>S: POST /api/worker/lease
    S-->>W: job spec (leased)
    W->>R: spawn run
    loop until the run ends
        W->>S: POST /api/worker/heartbeat
        W->>S: POST /api/worker/log
    end
    R-->>W: exit and run tree
    W->>S: POST /api/worker/artifact-urls
    S-->>W: presigned URLs
    W->>O: PUT run tree
    W->>S: POST /api/runs/RUN/upload-urls
    S-->>W: presigned URLs
    W->>S: POST /api/worker/result
    S->>S: done or failed
    W->>O: PUT evidence copy
    C->>S: read events and report
```

1. **Submit.** A dispatch route builds the job. [`DbQueueExecutor`](../../bajutsu/serve/server/db_executor.py) inserts a `queued` row with the tokens the job requires.
2. **Lease.** A worker polls `/api/worker/lease` with the tokens it advertises. The server registers it, then leases the oldest job it can serve ([`worker_lease`](../../bajutsu/serve/operations/worker.py)). That lease is where a run job's spec gets its [run id](../guides/self-hosting/workers.md#run-ids). The reply carries the spec, download URLs, and the org's stored secrets ([`_lease_body`](../../bajutsu/serve/operations/worker.py)).
3. **Run.** The worker stages a workspace. [`execute_job_spec`](../../bajutsu/serve/server/worker_job.py) then runs the job in its own process group ([`_run_slot`](../../bajutsu/serve/cli/worker_slots.py)).
   The job ends when that process exits, even if a process it left holds the output open ([`jobs.py`](../../bajutsu/serve/jobs.py)).
4. **Heartbeat and log.** The worker renews the lease and streams log lines. The server publishes them to the job's event stream ([`worker_heartbeat`](../../bajutsu/serve/operations/worker.py), [`worker_log`](../../bajutsu/serve/operations/worker.py)).
   The worker retries a log post that gets a 5xx. It does not resend one with no answer or a gateway timeout. The server can have published it. The stream states the number of lines the worker gave up on ([`worker_log.py`](../../bajutsu/serve/cli/worker_log.py)).
5. **Artifact upload.** The worker uploads the run tree with presigned URLs while it holds the lease.
   See [`_upload_outputs`](../../bajutsu/serve/server/worker_job.py).
6. **Result.** The worker posts the result with a 20-second timeout per try.
   For a transport error or 5xx it tries again, up to three tries in all, doubling the delay.
   Any other non-200 is final, a 409 for a lost lease included.
   A 409 after a try that got no answer counts as delivered.
   When no try lands, the worker logs a warning and the lease lapses.
   The server accepts the result from the lease holder.
   It sets the job `done`, `failed`, or `cancelled` ([`worker_result`](../../bajutsu/serve/operations/worker.py)).
   It also records the run in its history ([`_persist_worker_run`](../../bajutsu/serve/operations/worker.py)).
7. **Evidence upload.** The worker asks for the evidence URLs before it posts the result ([`_finish_job`](../../bajutsu/serve/cli/worker_lease.py)).
   It uploads the copy after the post.
8. **Report.** The client reads the job's events and the stored run through the server ([API](serve.md#http-api-by-area)).

The extra copy from `--evidence-store` is best-effort ([evidence upload](../guides/self-hosting/workers.md#evidence-upload)).

## Capability-token routing

Each job carries the tokens it requires. A worker advertises the tokens it covers. A lease hands a worker a job when its tokens are a subset of the advertised ones ([`can_serve`](../../bajutsu/serve/capabilities.py)).

A job that names files by path on the server machine also requires that machine's token. A worker on that machine takes it ([`routed_capabilities`](../../bajutsu/serve/capabilities.py)).

The families are in [serve](serve.md#capability-token-routing) and [workers](../guides/self-hosting/workers.md#how-jobs-are-routed).

The worker checks the job's tokens against its own routes again at claim time. Its devices can change after it registers ([`_claim_refusal`](../../bajutsu/serve/cli/worker_capabilities.py)).

## Leases and Heartbeats

- A lease binds a job to one worker. That worker alone may send a Heartbeat, a log, or a result for it ([`_lease_owner`](../../bajutsu/serve/operations/worker.py)).
- Each Heartbeat renews the lease and the worker's liveness ([`worker_heartbeat`](../../bajutsu/serve/operations/worker.py)). The worker sends one per `--heartbeat-interval` ([`worker_heartbeat.py`](../../bajutsu/serve/cli/worker_heartbeat.py)).
- On a 409 reply the server has reclaimed the lease. The worker cancels the run and posts nothing ([`_finish_job`](../../bajutsu/serve/cli/worker_lease.py)).
- A Heartbeat or log reply can carry `cancel: true`. The worker then stops the run and posts a cancelled result ([cancel semantics](../guides/web-ui.md#cancel-semantics)).
- The timeout, attempt cap, and decline window are in [leases](../guides/self-hosting/workers.md#leases).

## When a worker stops

A stopped worker sends no more Heartbeats. The server calls [`sweep_expired_leases`](../../bajutsu/serve/server/db/repository.py) every half lease timeout ([`lease_reaper.py`](../../bajutsu/serve/lease_reaper.py)). Each lease poll calls it too ([`lease_jobs`](../../bajutsu/serve/server/db/sql_repository.py)).

1. A lease with no Heartbeat for the timeout returns to `queued`, and another worker can take it.
2. A job past the attempt cap becomes `failed`, so a job that keeps stopping its worker cannot loop.
3. A job that a cancel already reached becomes `cancelled` and does not run again. A cancel of a lapsed lease ends the job at once.
4. The old worker's late result gets a 409 and cannot overwrite the new run ([`worker_result`](../../bajutsu/serve/operations/worker.py)).
5. The server drops a silent worker from the routing pool. A queued job that no live worker can serve then shows the no-worker notice.

A transient bundle fetch error leaves the lease to lapse, so the retry runs the job again. Worker-side flakiness never reaches the verdict ([`_finish_job`](../../bajutsu/serve/cli/worker_lease.py)).

## References

- [`bajutsu/serve/cli/serve.py`](../../bajutsu/serve/cli/serve.py)
- [`bajutsu/serve/cli/worker.py`](../../bajutsu/serve/cli/worker.py) and its `worker_*.py` siblings
- [`bajutsu/serve/operations/worker.py`](../../bajutsu/serve/operations/worker.py)
- [`bajutsu/serve/operations/worker_uploads.py`](../../bajutsu/serve/operations/worker_uploads.py)
- [`bajutsu/serve/operations/_common.py`](../../bajutsu/serve/operations/_common.py)
- [`bajutsu/serve/server/db_executor.py`](../../bajutsu/serve/server/db_executor.py)
- [`bajutsu/serve/server/db/repository.py`](../../bajutsu/serve/server/db/repository.py)
- [`bajutsu/serve/server/db/sql_repository.py`](../../bajutsu/serve/server/db/sql_repository.py)
- [`bajutsu/serve/server/worker_job.py`](../../bajutsu/serve/server/worker_job.py)
- [`bajutsu/serve/server/one_shot.py`](../../bajutsu/serve/server/one_shot.py)
- [`bajutsu/serve/capabilities.py`](../../bajutsu/serve/capabilities.py)
- [`bajutsu/serve/jobs.py`](../../bajutsu/serve/jobs.py)
- [`bajutsu/serve/lease_reaper.py`](../../bajutsu/serve/lease_reaper.py)
- [`bajutsu/run/internal.py`](../../bajutsu/run/internal.py)
- [`scripts/serve.sh`](../../scripts/serve.sh)
- [Serve](serve.md)
- [Workers](../guides/self-hosting/workers.md)
- [Run pipeline](run-pipeline.md)
