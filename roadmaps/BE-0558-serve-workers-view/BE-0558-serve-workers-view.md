**English** · [日本語](BE-0558-serve-workers-view-ja.md)

# BE-0558 — List the workers the server knows in the serve web UI

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0558](BE-0558-serve-workers-view.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0558") |
| Implementing PR | [#2803](https://github.com/bajutsu-e2e/bajutsu/pull/2803) |
| Topic | Hosting the web UI |
<!-- /BE-METADATA -->

## Introduction

This item adds a Workers tab to the serve web UI. The tab lists every worker that the server knows.
Each row shows the worker's capabilities, its last poll, and the jobs it holds.

The server already keeps this data in its workers table and uses it to route jobs. No page and no
route shows the table to an operator. An admin who wants to know whether a worker runs reads the `/metrics` output.
The alternative is a guess from a job that stays queued.

The tab is for admins alone. A worker belongs to no org, and its capabilities name the machine
that runs it.

## Motivation

The server stores one row per worker in the `workers` table.
The row holds the worker id, its capability tokens, and the time of its last poll. Every lease poll refreshes the row, and so does every lease renewal
of a running job. The table comes from
[BE-0166](../BE-0166-capability-routed-queues/BE-0166-capability-routed-queues.md).

A worker counts as live while its row is newer than the lease timeout. The sweep that reclaims
expired leases deletes older rows. Three decisions already read the table. The first decides whether
a queued job is unroutable. The second decides whether to show the no-worker notice. The third
decides which device-cloud environments the Replay tab offers
([BE-0465](../BE-0465-serve-ui-device-farm-fan-out/BE-0465-serve-ui-device-farm-fan-out.md)).

The server no longer runs jobs itself
([BE-0449](../BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs.md)). A worker is now the sole
place where a job runs, so an operator needs to see the workers.
The table has no reader that returns its rows. The existing reads expose less than the table holds:

- `GET /api/environments` returns a live-worker count per device-cloud environment. It never
  returns a worker.
- `/metrics` returns the age of each worker's freshest lease renewal. A worker that holds no job
  has no such renewal, so an idle worker does not appear.
- The no-worker notice says that no live worker can serve one job. It does not name the workers
  that exist or say what each one lacks.

An admin who sees a job stay queued cannot tell three cases apart. In the first, no worker runs. In
the second, workers run, but none advertises a capability that the job requires. In the third, every
worker is busy. The admin has to log in to each worker machine to find out.

Once this item ships, an admin opens the Workers tab and reads the answer from one table. A worker
that started with the wrong platform shows the wrong capabilities. A worker that crashed
leaves the table at the next fetch, once its row ages past the lease timeout.

A reader can check the result in two places. The tab lists the same workers that
`bajutsu_unroutable_jobs` counts as live. A non-admin role receives neither the tab nor the route.

## Detailed design

### Before and after

| Concern | Today | With this item |
|---|---|---|
| Which workers the server knows | Not shown anywhere | A Workers tab with one row per live worker |
| What a worker can run | Guessed from a job that stays queued | The worker's capability tokens, grouped by axis |
| Whether a worker is idle or busy | Not shown for an idle worker | The ids of the jobs the worker holds |
| Who may look | Nobody, since no route reads the table | Admins alone |

The lease protocol, the routing rule, and the schema stay unchanged. The item adds one repository
read, one route, one authorization entry, and one page.

### The repository read

A new repository method, `list_live_workers()`, returns one entry per live worker. A worker is live
when its `last_seen` falls within the lease timeout. The methods `lacks_live_worker` and
`live_environments` use that window too. All three agree on who is live.

Each entry carries four fields:

- the worker id
- the capability tokens
- the age of `last_seen` in seconds
- the ids of the jobs in the `leased` state whose `leased_by` equals the worker id

The method reads the id, status, and `leased_by` columns of the jobs table. It never reads a job's
`spec` or `result`, which can hold a run's materials. Every implementation of the repository
protocol gets the method.

Rows older than the timeout stay out of the list, even when the sweep has not deleted them yet.
The sweep runs on a lease poll. After every worker stops, no poll runs, so stale rows can remain in
the table. Listing live rows alone keeps the page consistent with the unroutable count.

### The route and its authorization

A new route, `GET /api/workers`, returns the entries:

```json
{
  "workers": [
    {
      "id": "worker-4821",
      "capabilities": ["platform:ios", "kind:simulator", "host:darwin", "machine:3f2a"],
      "lastSeenSecondsAgo": 4.2,
      "leasedJobs": ["17"]
    }
  ],
  "leaseTimeoutSeconds": 120
}
```

The route sorts the entries by worker id. It sits beside the `/api/orgs` entry in `required_role`
and returns `admin`. An editor or a viewer receives a 403.

The reason matches the one for `/api/orgs`. The answer discloses infrastructure that no single
tenant owns. The tokens include `machine:<id>` and the connected device families.

The path is plural on purpose. The worker protocol lives under `/api/worker/`, and a shared worker
token authenticates it. The function `_is_worker_route` matches that prefix with its trailing
slash. The new path does not match it. A signed-in operator reaches the new route. With GitHub
OAuth set up, a worker token does not. A single-token deployment differs. There the shared
token still reaches every endpoint, as it already does for `/api/orgs`.

A server without a queue has no workers table. The route answers there with the same refusal that
`/api/orgs` gives without a store.

The boot read's capability block gains a `workers` entry that mirrors the `orgs` entry. The entry
reports whether the caller is an admin and whether the server has a queue. It gives a reason when
either is missing. The page asks for the list when the entry says the list is available.

### The Workers tab

The tab follows the Orgs tab. The top bar gains a button that stays hidden by default. A new section
holds a refresh button and a table. A new ES module, `serve.workers.mjs`, fetches the list and
renders it. The module escapes the worker id and every token with the `esc` helper that the other
modules use. Both values come from a worker's own lease body, which the server merely stringifies.
The entry module calls its init function. It does so after every section has evaluated, as for the
other sections.

The tab fetches the list when it opens, and the refresh button fetches it again. The page shows
the time of the fetch beside the button, so a frozen age never reads as live. The page does not
poll. An admin reads it to answer one question at a time.

Each row has four columns:

| Column | Content |
|---|---|
| Worker | The worker id |
| Capabilities | The tokens, grouped by the text before the first colon, such as `platform` or `device` |
| Last seen | The age, such as "4 s ago" |
| Jobs | The ids of the held jobs, or "idle" when the worker holds none |

The browser groups the tokens, not the server. A new routing axis then appears without a server
change. The grouping depends on the colon alone.

With no live worker, the page shows an empty state. The state says that no worker polled within
the lease timeout. Queued jobs wait until a worker starts. The page reads the timeout from the
response, so the sentence matches the server's setting.

### Tests and documentation

The repository read gets one test per rule. A stale row stays out. A leased job attaches to its
worker. A finished job does not.

The route gets a test for each role. An admin receives the list. An editor and a viewer receive
a 403. A server without a queue gets its own test.

The page gets a browser-level test that follows the pattern of the run-set tests. An admin sees the
tab with its rows, and a non-admin never sees the tab.

The web UI page under `docs/` describes the tab, and so does its mirror in `docs/ja/`. The module
list in `docs/architecture.md` and its mirror name the new module and the new route.

### Work breakdown

| Unit | Work | Depends on |
|---|---|---|
| 1 | `list_live_workers()` on the repository protocol and every implementation, with tests | none |
| 2 | `GET /api/workers`, the admin entry in `required_role`, and the `workers` capability, with tests | 1 |
| 3 | The Workers tab: the button, the section, `serve.workers.mjs`, and the browser-level test | 2 |
| 4 | The web UI and architecture documentation in both languages | 3 |

## Alternatives considered

| Alternative | Why it was not chosen |
|---|---|
| Show the list to every signed-in role | An editor or a viewer would read machine identifiers and device families that belong to no org. One tenant could then see what another tenant's workers run on. |
| Show the workers that served the caller's org | An idle worker has no org, so the page could not list it. The page would fail the question it exists to answer. |
| List stale rows with a stale mark | A stopped worker's row survives until the next lease poll. Two admins could see different pages for one fleet, and the list would disagree with the unroutable count. |
| Add the list to the Usage tab | Usage reports consumption and changes with each run. The worker list changes with the fleet and needs an admin gate that Usage lacks. |
| Add the machine name, version, and device list to each row | These need new fields in the lease request and new columns in the table. That is a schema and protocol change. A later item can add them once the page shows what the existing data cannot answer. |
| Poll the list while the tab is open | A manual refresh answers the question. Polling adds a query for every open tab. A later item can add polling if admins ask for it. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — `list_live_workers()` on the repository
- [x] Unit 2 — `GET /api/workers`, the admin gate, and the `workers` capability
- [x] Unit 3 — The Workers tab
- [x] Unit 4 — Documentation in both languages

Log:

- [#2803](https://github.com/bajutsu-e2e/bajutsu/pull/2803): shipped all four units. Workers is an entry of the Admin screen, where Orgs lives. A real worker
  advertises more than a hundred tokens, so the row summarizes platforms and devices, and a side panel shows the tokens: named axes, and a
  name-by-route table for `cap:` and `setting:`.

## References

- [BE-0166](../BE-0166-capability-routed-queues/BE-0166-capability-routed-queues.md): the workers table and the live-worker window
- [BE-0449](../BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs.md): workers as the sole place where a job runs
- [BE-0465](../BE-0465-serve-ui-device-farm-fan-out/BE-0465-serve-ui-device-farm-fan-out.md): `GET /api/environments`, the nearest existing read
- [BE-0375](../BE-0375-serve-org-lifecycle-management/BE-0375-serve-org-lifecycle-management.md): the Orgs tab, whose admin gate and tab reveal this item follows
