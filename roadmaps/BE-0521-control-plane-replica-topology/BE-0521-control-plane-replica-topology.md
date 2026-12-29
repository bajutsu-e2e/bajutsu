**English** · [日本語](BE-0521-control-plane-replica-topology-ja.md)

# BE-0521 — Control-plane replicas behind a load balancer

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0521](BE-0521-control-plane-replica-topology.md) |
| Author | [@akira-matsuda](https://github.com/akira-matsuda) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0521") |
| Implementing PR | [#3347](https://github.com/bajutsu-e2e/bajutsu/pull/3347), [#3356](https://github.com/bajutsu-e2e/bajutsu/pull/3356), [#3366](https://github.com/bajutsu-e2e/bajutsu/pull/3366), [#3372](https://github.com/bajutsu-e2e/bajutsu/pull/3372) |
| Topic | Hosting the web UI |
| Related | [BE-0167](../BE-0167-control-plane-scale-out/BE-0167-control-plane-scale-out.md) |
| Origin | [BE-0167](../BE-0167-control-plane-scale-out/BE-0167-control-plane-scale-out.md) |
<!-- /BE-METADATA -->

## Introduction

The control plane is the `bajutsu serve` app that queues jobs and serves the web UI.
[BE-0016](../BE-0016-web-ui-self-hosting/BE-0016-web-ui-self-hosting.md) covers self-hosting the
control plane. The `deploy/self-host/` Docker Compose stack runs the control plane as one app
container. Its work is cheap HTTP over a shared database and object store. The app can thus scale
horizontally.

This proposal runs **N app replicas behind a load balancer**. The control plane then survives the
loss of one replica. It also serves more concurrent users. The pull-based job distribution stays
unchanged. This item replaces [BE-0167](../BE-0167-control-plane-scale-out/BE-0167-control-plane-scale-out.md), which proposed the same goal on an older premise.

Other items have delivered part of the application-side work. Some state still lives in one server
process. The remaining work removes that state, then adds the deployment topology and checks it by
hand. *Detailed design* keeps the parts apart.

## Motivation

Even after the Mac pool grows, the control plane stays one container. That one process is a
capacity ceiling. Every browser request, worker lease call, and run-history read goes through it.
The process is also a liveness risk. When it restarts, the whole UI goes away for a moment.

Running replicas removes both limits. The work is to make the replicas correct. No request may
depend on sticky routing, and no live log line may get lost between replicas. The work also
documents the load-balancer configuration that the topology needs.

One observable difference shows that the change arrived. An operator stops one app replica of a
two-replica stack. The UI stays reachable through the other replica. A viewer who watches a run live
keeps getting its log lines. The worker may post those lines to either replica.

## Detailed design

### What the application already provides

Implemented items have removed some of the per-process state that tied a request to one replica.
The following table lists each concern, how the code handles it today, and the item behind it.

| Concern | Current behavior | Item |
|---|---|---|
| Sign-in state | A signed Cookie names a row in the database | [BE-0106](../BE-0106-post-completion-worker-model/BE-0106-post-completion-worker-model.md) |
| Job queue | Every admitted job waits in the jobs table for a worker | [BE-0449](../BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs.md) |
| Worker lease and result | Any replica handles either call by the job's row | [BE-0449](../BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs.md) |
| Uploaded bundles | A replica fetches a missing bundle from the object store | [BE-0243](../BE-0243-upload-bundle-durable-storage/BE-0243-upload-bundle-durable-storage.md) |
| Live log lines | A Redis bus carries lines between replicas | [BE-0449](../BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs.md) |
| Database | A bucket-backed deployment must name a shared database | [BE-0449](../BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs.md) |

[BE-0167](../BE-0167-control-plane-scale-out/BE-0167-control-plane-scale-out.md) rested on a premise that no longer holds. In [BE-0167](../BE-0167-control-plane-scale-out/BE-0167-control-plane-scale-out.md), a worker
posted its result once the job ended, so no log stream crossed replicas. A worker now posts log lines
while the job runs. Each line reaches the browser over a long-lived event stream. With the default
in-memory bus, a browser misses the lines a worker posted to another replica.

The Redis bus closes that gap. Each replica reads `BAJUTSU_REDIS_URL` to find the shared Redis.
[`docs/self-hosting.md`](../../docs/guides/self-hosting/server.md) already documents that setting for a multi-replica deployment. The compose stack has no Redis
service yet.

Some state stays per replica by design, and none of it needs affinity:

- The cap on live lines counts per process, so it bounds each replica's memory.
- The cache of extracted bundles is local, and a replica without a bundle fetches it.

### What still ties a request to one replica

Running two replicas over one database showed that some state still ties a request to one replica.
The second replica's first run failed on a duplicate job id. A job created on one replica was unknown to the
other, for both its status and its live log. Reading the code found further state:

| State | Effect with two replicas | Unit |
|---|---|---|
| Job id counter | Both replicas hand out the same id | 1 |
| In-memory job registry | A job's status and live log answer 404 elsewhere | 1 |
| Config bound by a session or a token | A replica keeps running the earlier config | 2 |
| AI provider settings cache | A save is not seen elsewhere, and a later save can erase it | 2 |
| Held jobs and concurrency caps | Each replica admits up to the whole cap | 3 |

### Work breakdown

1. **Job ids and job reads.** Replicas draw job ids from one counter row in the database. A replica
   that does not hold a job answers its status and live log from the `jobs` table. A held job has no
   row yet, so unit 3 covers it.
2. **Config bindings and provider settings.** Keep each binding in the database, per session and org,
   together with the deployment fallback. Record the resolved commit and the scenario file name, so
   every replica restores the same tree. Read provider settings, output language included, from the
   database.
3. **Caps at lease time.** Keep a held job in the database and apply the caps when a worker leases
   it, as `run-set` jobs already do. A cap then holds for the deployment, whatever the replica count.
   Each org keeps its weighted share of the deployment cap: the next job leased is one of the org
   running the fewest jobs per unit of weight. A local start keeps its in-memory queue.
4. **Stateless replicas, checked by hand.** Once units 1 to 3 land, check a real topology. Sign in
   through one replica. Then read run history through the other.
5. **Load-balancer policy.** Front the replicas with Caddy or HAProxy using
   **least-connections** rather than round-robin. Event streams stay open for a long time.
   Round-robin would pile load onto the replica holding the most open streams. Today the stack's
   `Caddyfile` proxies to the one `bajutsu:8765` upstream. Under replicas, Caddy balances across the
   replica set in place of that upstream. It is the load balancer, and it ends Transport Layer
   Security (TLS) for a public hostname.
6. **Live logs across replicas.** Add a Redis service to the compose stack. Install the `redis`
   package in the control-plane image as well. None of the four extras the image installs today
   ships that package. A replica without the package raises an error on the first live log line. Set
   `BAJUTSU_REDIS_URL` on every app replica. Confirm that a viewer on one replica sees the lines a
   worker posts to the other.
7. **Compose wiring for N replicas.** Give `deploy/self-host/` a scale factor and a
   load-balancer config. Today the app service publishes its port on the machine. Under replicas,
   the load balancer publishes that port instead. Each replica serves the load balancer
   alone. The recommended tailnet front needs no new command. Its `tailscale serve` call now
   reaches the load balancer. Postgres and MinIO stay shared and unchanged. Prometheus scrapes each
   replica. The job gauges come from the database, so the dashboard takes the maximum across them.
   Document the operator steps in `deploy/self-host/README.md` and the self-hosting guide.

**Verification.** Units 1 to 3 change `bajutsu/serve/`, and tests in the gate cover them with two
server states over one database. Units 4 to 7 are deployment and operations work. The `make check`
gate runs no Docker and no multi-container topology, so we check them by hand on a deployment:

- Bring up two app replicas behind the load balancer.
- Sign in through one replica, and confirm the other accepts the next request.
- Lease a run from one replica, and read its result through the other.
- Watch a run on one replica while the worker posts to the other, and confirm the lines arrive.
- Stop one replica, and confirm the UI stays reachable.

## Alternatives considered

- **Sticky sessions at the load balancer.** We decline affinity. Affinity brings back per-replica
  coupling. It also unbalances load when a replica restarts. Sign-in state already lives in the
  database, so affinity buys nothing.
- **Round-robin load balancing.** We pick least-connections instead. Event streams stay open for a
  long time. Round-robin steadily piles open connections onto some replicas. Least-connections
  tracks the actual load.
- **Live logs without Redis.** We decline this option. A browser would miss every line a worker
  posts to a different replica. The uploaded `console.log` still arrives at the end. The loss is
  the live view, not the log.
- **One replica, scaled vertically.** This option works as a starting point but not as the end
  state. One app container stays a capacity ceiling and a single point of liveness risk.
  Horizontal replicas remove both.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Job ids and job reads shared across replicas.
- [x] Config bindings and provider settings read from the database.
- [x] Held jobs and concurrency caps applied at lease time.
- [x] Stateless replicas checked by hand, with any replica serving any request.
- [x] Load-balancer policy, with least-connections and TLS at the load balancer.
- [x] Live logs across replicas, with Redis in the stack and `BAJUTSU_REDIS_URL` set.
- [x] Compose wiring for N app replicas behind the load balancer, documented.

Log:

- 2026-12-27: added units 1 to 3 after two replicas over one database failed on job ids and job
  reads. Unit 1 landed ([#3347](https://github.com/bajutsu-e2e/bajutsu/pull/3347)).
- 2026-12-27: unit 2 landed ([#3356](https://github.com/bajutsu-e2e/bajutsu/pull/3356)). A bind without a session survives a restart until the launch config
  changes, and a replica that cannot materialize a binding answers 503.
- 2026-12-28: unit 3 landed ([#3366](https://github.com/bajutsu-e2e/bajutsu/pull/3366)).
- 2026-12-28: units 4 to 7 landed together ([#3372](https://github.com/bajutsu-e2e/bajutsu/pull/3372)). The `lb` service (`Caddyfile.lb`) publishes 8765, the
  `caddy` profile still ends TLS, and both import one replica set (`replicas.caddy`). A hand check
  with two replicas passed every step under *Verification*.

## References

- `deploy/self-host/`: the single-node compose stack this item extends.
- `bajutsu/serve/`: the control plane.
- [`docs/self-hosting.md`](../../docs/guides/self-hosting/server.md): the self-hosting guide, which documents `BAJUTSU_REDIS_URL`.
- [BE-0016](../BE-0016-web-ui-self-hosting/BE-0016-web-ui-self-hosting.md): the self-hosting umbrella this item comes from.
- [BE-0106](../BE-0106-post-completion-worker-model/BE-0106-post-completion-worker-model.md): the worker model and the database store for sign-in state.
- [BE-0449](../BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs.md): the jobs table every replica reads, and the live log bus.
- [BE-0243](../BE-0243-upload-bundle-durable-storage/BE-0243-upload-bundle-durable-storage.md): uploaded bundles that another replica can fetch.
- [BE-0168](../BE-0168-self-host-high-availability/BE-0168-self-host-high-availability.md): the sibling item that removes the remaining single points of outage.
