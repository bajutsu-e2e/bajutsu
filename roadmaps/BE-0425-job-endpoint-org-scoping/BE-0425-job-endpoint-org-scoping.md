**English** · [日本語](BE-0425-job-endpoint-org-scoping-ja.md)

# BE-0425 — Scope the job endpoints to the caller's org

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0425](BE-0425-job-endpoint-org-scoping.md) |
| Author | [@paihu](https://github.com/paihu) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0425") |
| Implementing PR | [#2929](https://github.com/bajutsu-e2e/bajutsu/pull/2929) |
| Topic | Hosting the web UI |
| Related | [BE-0015](../BE-0015-web-ui-public-hosting/BE-0015-web-ui-public-hosting.md), [BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md), [BE-0375](../BE-0375-serve-org-lifecycle-management/BE-0375-serve-org-lifecycle-management.md) |
<!-- /BE-METADATA -->

## Introduction

Four endpoints of a hosted `bajutsu serve` resolve a job by its id alone. None checks that the job belongs to the caller's org. A signed-in member of one tenant can read another tenant's job, cancel its run, answer its handoff prompt, and stream its live log, using nothing but the job id. This item closes the gap by scoping all four endpoints to the org the caller is acting as. Every neighbouring read already applies that rule.

## Motivation

Serve enforces multi-tenancy per operation, not through a single gate. Each read resolves the caller's org and scopes its own store access. `list_scenarios`, `read_scenario`, and the artifact routes all pass through `state.org_of(actor)`. `runs_payload` passes through `state.org_for(actor, machine_org)`, described below. Both happen before the read touches anything ([BE-0015](../BE-0015-web-ui-public-hosting/BE-0015-web-ui-public-hosting.md)). The job endpoints are the exception. They read `state.jobs.get(job_id)` and go straight to work:

| Endpoint | Operation | Org check today |
|---|---|---|
| `GET /api/jobs/{job_id}` | `job_view` | machine principal only |
| `POST /api/jobs/{job_id}/cancel` | `cancel_job` | none |
| `POST /api/jobs/{job_id}/respond-human` | `respond_human` | none |
| `GET /api/jobs/{job_id}/events` | `job_sse` / `job_log_events` | none |

The role gate does not cover the gap. `required_role` marks the two writes editor-only, so a viewer is refused. That gate answers "is this caller an editor", never "is this caller an editor *of the org that owns this job*". An editor of any tenant clears it for every tenant's jobs.

[BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md) unit 3 closed the first row for a CI machine principal. Its endpoint allowlist opens the job poll, and a pipeline had to stay confined to the org its token was exchanged for. [BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md) deliberately left the human path alone. Narrowing that path is a tenant-boundary change of its own, and widening a machine-session item to carry it would have mixed two decisions in one change. This item is that follow-up.

The exposure does not require a caller who already knows an id. A job id is the decimal form of a single counter shared by every org. `JobRegistry._register` assigns `str(self._seq)`, and the counter is seeded across the whole jobs table at startup. Ids therefore run "1", "2", "3", and an editor of any tenant reaches every other tenant's jobs by walking the range. The gap is an open door, not a lock that needs a secret. Beyond the door lies more than disclosure. Cancelling another tenant's run destroys work in progress. Answering its handoff prompt injects input into a run that the tenant is watching.

**Verifiable outcome.** Take a member of org A who is not a member of org B and who holds the id of a job dispatched by org B. That member is refused on all four endpoints. The refusal is a 404, not a 403, so it is the reply an id that names no job gets. A viewer is refused the two writes by the role gate ahead of this check, with a 403, which is unchanged. A member of both orgs reaches the job from either org, whichever one is active. The boundary follows the orgs the caller belongs to, and does not shut a member out of a run they started.

## Detailed design

The work is mutually exclusive and collectively exhaustive (MECE) across three units:

- the three operations the uniform route table serves
- the streaming route each backend serves with its own plumbing
- the tests and documentation

### The rule: the orgs the caller belongs to

Each of the four endpoints admits a caller who belongs to the job's own org. A machine principal is admitted only for the org its token was exchanged for. A caller with no signed-in identity keeps the unscoped read. The read endpoints share one helper, `may_read_org`, which `job_group_view` already used. A job carries the org it was dispatched for (`Job.org`). The dispatchers `start_run`, `start_run_set`, `start_record`, `start_crawl`, and `start_triage` stamp it, and it travels in the job spec to a worker. The comparison therefore needs no new state.

The two writes already followed this rule when this item was implemented ([BE-0449](../BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs.md)). `cancel_job` and `respond_human` check the caller's stored membership of the job's org and require editor there, because the route's role gate checked only the role in the active org. The reads use the same membership and ask for no role.

**A member who switches org keeps sight of the jobs they started.** A job's org is frozen at dispatch, while `set_active_org` rewrites the caller's active org. Scoping by the active org alone would answer 404 to a member about a run they started seconds earlier, merely because they looked at another org in between. Membership has no such failure, and it is the rule the writes already use.

**Refuse with 404, not 403.** The reason is not that 404 withholds much. While ids are sequential, an enumerating caller learns which ids are live either way. The shared counter already leaks cross-tenant volume: a caller's own ids jumping from 41 to 58 discloses how many jobs other tenants dispatched in between. 404 is chosen for three reasons:

- It costs nothing.
- It matches what each of the four endpoints already returns for an id that names no job.
- It matches the answer `job_view` adopted for a machine principal under [BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md).

Nothing here argues for making job ids unguessable. An id is not a credential, and a design whose safety rested on keeping one secret would be the defect rather than the fix. The tenant check is the whole of what is missing.

### Unit 1 — The three uniform operations

`job_view` (`bajutsu/serve/operations/reads.py`) carried the check for a machine principal alone. It compared `job.org` against `machine_org` and took no `actor` at all. This unit gives `job_view` the `actor` argument its sibling reads take, and it checks through `may_read_org`, so the check runs whoever the caller is.

`cancel_job` and `respond_human` already take `actor` and `machine_org` and scope by membership ([BE-0449](../BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs.md)), so the writes need no change. The route table (`bajutsu/serve/routes/_shared.py`) now passes `ctx.actor()` to `job_view` as well.

A machine principal reaches neither write. The [BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md) allowlist names neither path, so `machine_org` arrives None for them in practice. The operations take the argument anyway, because the allowlist is a separate gate that could open a path later.

`job_view`'s docstring records the narrowing as deliberate and the widening as a separate change. This unit rewrites that docstring to state the rule above.

### Unit 2 — The live log stream

`GET /api/jobs/{job_id}/events` is `off_loop`. Each backend serves it with its own streaming plumbing: the stdlib handler through `_sse_job` → `ops.job_log_events`, and the FastAPI app through `ops.job_sse`. Neither entry point resolves an org, and neither takes an actor.

Both entry points gain the same pair of arguments and the same check. The check runs **before the first frame**, not per frame. The caller's orgs are fixed for the request. Re-checking on every frame would cost a resolution per frame and still would not end a stream whose caller left an org mid-stream. A stream already open when its caller switches org keeps running to the job's end.

Revocation is the case that this equivalence does not cover. `delete_org` drops every member's session at once. An admin may retire a tenant while someone holds an open stream on one of its long-running jobs. That stream then keeps delivering log lines until the job ends, because the once-only check never re-consults the session. This item accepts that bound and does not close it. Ending a live stream on revocation is a session-lifecycle change, and it belongs with the revocation path, not with the tenant check.

Refusing before the stream opens lets each backend answer with an ordinary 404. Otherwise the refusal would have to be expressed inside an event stream that a client has already begun reading.

### Unit 3 — Tests and documentation

The fast Python suite covers the following, with no Simulator and no browser:

- A member of org A who does not belong to org B is refused on all four endpoints for a job dispatched by org B, and the refusal is 404 on each. A viewer is refused the two writes by the role gate first, with a 403. That is the existing behaviour, asserted so the two gates stay distinguishable.
- The refusal is indistinguishable from the answer for a job id that names nothing at all.
- A member of both orgs reaches the job on all four endpoints, whichever org is active.
- A member who started a run in org A and then switched to org B still sees it. The boundary follows membership, not where the member last looked.
- The editor gate still applies within the org: a viewer of org B is refused the two writes on org B's own job.
- A machine principal reads its own org's job alone, as [BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md) unit 3 already established. Its allowlist still refuses the two writes and the stream.
- A single-tenant deployment (local serve, no database) is unaffected. Every caller resolves the same `default` org, so all four endpoints behave exactly as before.
- Both backends enforce the stream's check identically.
- Two frontend call sites would otherwise pass a refusal silently. `cancelJob` discards the response, and `streamJob` has an `EventSource` with no `error` handler. Both now report the refusal. A Stop button in a tab left on the old org says the job is no longer reachable, instead of hanging on "Stopping…". A stream refused before its first frame does not leave the panel stuck on "running". The handoff reply already reports a non-ok status and needs no change.

`docs/guides/self-hosting/server.md` gains a short note under the multi-tenancy material. The note says that a job's status and live log follow the same rule as cancelling it, so a member reads a job of any org they belong to, and any other job answers 404.

## Alternatives considered

| Alternative | Why we did not take it |
|---|---|
| Scope by the active org alone (`state.org_for`) | It is the rule most neighbouring reads use, and it needs no membership lookup. It would answer 404 to a member about a run they started, as soon as they switched org while it ran, because a job's org is frozen at dispatch and the active org is not. It would also narrow the two writes, which already admit any org the caller is an editor of ([BE-0449](../BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs.md)), or leave the reads and the writes on two different rules. |
| Answer 403 rather than 404 | A 403 is more honest about why the request failed, but it discloses that the id names a real job in another tenant. The id is all the caller holds, so confirming it is exactly the leak worth avoiding. `job_view` already chose 404 under [BE-0414](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md), and matching it keeps one answer across the four endpoints. |
| Check the org inside `ServeState.jobs` / `JobRegistry` instead of per operation | This is appealing, because one guard would cover every caller at once. The registry already knows about orgs: `in_flight_by_org` aggregates by org for `/metrics`. But the registry is keyed by id, and the runner, the worker-result path, and the metrics reader all consult it without an actor. An org-aware lookup there would need an optional actor threaded through every one of them, and it would silently change what those internal callers see. Serve enforces tenancy per operation everywhere else, and this item follows that. |
| Re-check the org on every frame of the live stream | This would end a stream whose caller switched org mid-stream. It costs an org resolution per frame, and the switch already takes effect on the caller's next request everywhere else. A stream that died halfway through would be a stricter rule than the rest of the interface applies, not a safer one. |
| Make job ids unguessable instead of adding the tenant check | An opaque id would stop the walk described in Motivation, but it would be the wrong repair. An id is an addressing handle, not a credential. Substituting secrecy for authorization leaves the endpoints willing to serve any caller who obtains an id, through a log, a shared link, or a browser history. A configuration whose safety depends on callers not guessing an identifier is the thing worth fixing. Motivation names sequential ids to show that no secrecy bounds the exposure today. It does not propose adding some. |
| Leave the two reads and scope the writes alone | Cancelling and answering a handoff are the destructive pair, so the writes matter more. But reading another tenant's job view and its live log still discloses scenario names, step progress, and log output. That is the confidentiality half of the same boundary. Splitting the two would leave the item half-done for no saving. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1 — `job_view` widened from a machine principal to every caller, with the same 404 the
      writes answer, wired through the shared route table (`cancel_job` / `respond_human` already
      carried it); `job_view`'s docstring, which records the
      narrowing as deliberate and the widening as a separate change, is rewritten to the rule above.
- [x] Unit 2 — The live log stream's two entry points (`job_log_events` on the stdlib backend,
      `job_sse` on the FastAPI one) given the same check, applied once before the first frame.
- [x] Unit 3 — Tests for each endpoint and both backends, including the case where a member switches org and still sees the job
      and the single-tenant no-op; `cancelJob` and `streamJob` changed to report a refusal instead of
      discarding it or leaving the stream hanging; plus the self-hosting note in both languages.

## References

- [BE-0015 — Public hosting of the web UI](../BE-0015-web-ui-public-hosting/BE-0015-web-ui-public-hosting.md)
  — the multi-tenancy and role model these endpoints are the exception to.
- [BE-0414 — Authenticate a CI job to serve with a GitHub Actions OIDC token](../BE-0414-ci-oidc-machine-identity/BE-0414-ci-oidc-machine-identity.md)
  — closed `job_view` for a machine principal and introduced `ServeState.org_for`, the resolver this
  item reuses.
- [BE-0375 — Database-backed org lifecycle and membership management for serve](../BE-0375-serve-org-lifecycle-management/BE-0375-serve-org-lifecycle-management.md)
  — `set_active_org` and the membership roster behind the org a caller is acting as.
- [BE-0370 — Finish a cancelled run gracefully so it is recorded as a failed run](../BE-0370-graceful-run-cancel/BE-0370-graceful-run-cancel.md)
  — what a cancellation does once admitted, which this item only decides who may ask for.

Log:

- [#2929](https://github.com/bajutsu-e2e/bajutsu/pull/2929) — Units 1-3. By the time this was built, `cancel_job` and `respond_human` already took
  `actor` / `machine_org` and scoped by membership with an editor check ([BE-0449](../BE-0449-server-runs-no-jobs/BE-0449-server-runs-no-jobs.md)), so the writes
  needed no change. The reads (`job_view`, `job_log_events`, `job_sse`) now share one membership rule
  (`may_read_org`) instead of the active-org rule written above: it matches the shipped writes, and a
  member who switches org keeps seeing the run they started. Refusal is 404, checked once before the
  first stream frame. `cancelJob` and `streamJob` report a refusal; `docs/guides/self-hosting/server.md`
  has the note.
