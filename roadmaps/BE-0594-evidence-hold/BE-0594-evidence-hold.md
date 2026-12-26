**English** · [日本語](BE-0594-evidence-hold-ja.md)

# BE-0594 — Hold a run or a collection so no purge removes its evidence

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0594](BE-0594-evidence-hold.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue%20label%3Aroadmap-tracking%20in%3Atitle%20%22BE-0594%22) |
| Implementing PR | [#3146](https://github.com/bajutsu-e2e/bajutsu/pull/3146), [#3273](https://github.com/bajutsu-e2e/bajutsu/pull/3273) |
| Topic | Hosting the web UI |
<!-- /BE-METADATA -->

## Introduction

This item lets a `bajutsu serve` user place a **hold** on a run or **protect** an evidence
collection. No purge then removes the held evidence. The automatic Trash sweep skips it, and an
admin's "delete forever" refuses it. A hold carries a reason and the name of its author. An admin
alone can release a hold, and the audit log records both actions.

A hold leaves every other behavior of the run unchanged. A held run still opens, exports, and
moves to the Trash like any other run. A hold guards one step: the irreversible removal of the
run's evidence. A protected collection refuses two edits: removing a member and
deleting the collection. Either edit would drop a hold without an admin.

The item adds no Large Language Model (LLM) call, computes no verdict, and touches no `run` path.
It adds no per-app setting. Every hold operation is a deterministic read or write of stored state.

## Motivation

[BE-0239](../BE-0239-deletable-runs-serve/BE-0239-deletable-runs-serve.md) gave `serve` a Trash. An editor moves a run there, and the run stays restorable for a while.
The retention window lasts 30 days by default, set by `BAJUTSU_RUN_RETENTION_DAYS` in the
environment. After the window, a sweep purges the run on the next history read. No person starts
the sweep, so nobody confirms the removal. An admin can also purge a run at once. Both paths delete
every evidence file of the run for good.

Some evidence must outlive that window on purpose:

- the runs a team used to sign off a release;
- the run attached to a bug report that stays open for months;
- the runs an auditor may ask for later.

Today nothing marks such a run. An editor who tidies the history moves it to the Trash along with
the noise. Thirty days later the sweep purges it, and nobody watches the Trash in the meantime. The
one lever is global: a retention of 0 or less keeps every trashed run until an admin purges it.
That lever keeps the noise too, and it does not stop an admin's purge.

Evidence collections ([BE-0574](../BE-0574-evidence-collections/BE-0574-evidence-collections.md)) make the gap sharper. A team groups a release's runs into one
collection for the sign-off. The Trash and the sweep can still remove a member's run. The
collection then marks that member **missing** for good. [BE-0574](../BE-0574-evidence-collections/BE-0574-evidence-collections.md) lists "retention rules that keep a
collection's runs longer" as a follow-up item. This item is that follow-up.

Once this item ships, a user can check one difference. Take a held run, move it to the Trash, and
leave it past the retention window. The run still appears in the Trash and still restores. An
admin purge of that run answers HTTP 409 and names the hold. A run in a protected collection
behaves the same way.

## Detailed design

The work breaks into five units. Units 1 and 2 guard a single run against every purge. Unit 3
extends the hold to a collection. Unit 4 shows both in the Web UI. Unit 5 closes side doors.

Each unit updates the documentation page for its behavior in the same change.

### Unit 1: the hold and its routes

A hold is a small record with three fields: its author `by`, its time `at`, and its `reason`.

A run keeps its hold where its listing already reads the run's Trash state:

| Run | Where the hold lives |
|---|---|
| A run with a `runs` row | Nullable `hold_by`, `hold_at`, and `hold_reason` columns on that row. |
| Any other run | A `.hold` entry beside its `.deleted` tombstone, as a file or an object key. |

The hosted run history reads the `runs` table, where `deleted_at` marks a trashed run. A column
there shows the hold with no extra read per row. Other runs keep their Trash state in the artifact
store. Every crawl run is one, and so is every run of a local `serve` with no database. A local
`.hold` file moves with its run into the Trash. One seam of three methods hides the two homes:

- `hold_run(run_id, record)` writes the hold;
- `release_run(run_id)` removes the hold;
- `run_hold(run_id)` reads the hold, or returns `None`.

The repository and both artifact stores provide the seam. Serve asks both homes and treats a hold
in either as holding the run. A `None` from the repository cannot tell a run with no row from a row
with no hold. `sweep_expired_trash` already reads both homes the same way. A write goes to one home
alone. A run with a row gets the columns, and any other run gets the `.hold` entry.
One migration adds the three columns. A purge of the run removes its hold with it.

The routes follow the run routes of [BE-0239](../BE-0239-deletable-runs-serve/BE-0239-deletable-runs-serve.md). They share the same organization scoping. A run in
another organization answers 404, as it does for a read.

| Route | Effect | Role |
|---|---|---|
| `POST /api/runs/{run_id}/hold` | Place a hold with a required reason. | Editor |
| `DELETE /api/runs/{run_id}/hold` | Release the hold. | Admin |
| `/api/crawl/runs/{run_id}/hold` | The same two methods for a crawl run. | Editor, Admin |

The request body is `{"reason": "…"}`, from 1 to 500 characters. A second hold on a held run
replaces the reason. The routes use `POST` and `DELETE`. The existing cross-site request forgery
(CSRF) Origin check covers them unchanged. The role gate does not cover them yet.
The run prefixes are `/api/runs/` and `/api/crawl/runs/`. There, `required_role` gates two `POST`
routes with the editor role: `bulk-delete` and `restore`. A hold `POST` there gets no role. A `DELETE` there and under
`/api/collections/` gets the editor role. Unit 1 adds a role case for each hold and protection
route. An admin check inside the operation also works, as `_forbidden_purge` does for a purge.

The run listings and the Trash listing gain a `hold` field. The field holds the hold record, or `null`
for a run with no hold. Each change writes an audit entry with the reason, named `run.hold` or
`run.release`. Each change also emits an `oplog` event, named `run.held` or `run.released`.

Release stays an admin action for one reason: it re-enables an irreversible removal. Purge is
an admin action for the same reason, so the irreversible path keeps one gate.

### Unit 2: purges honour the hold

One helper, `run_holds(state, org, run_id, docs=None)`, returns every hold that covers a run. Unit 1
supplies the run's own hold, and unit 3 adds the protected collections. The helper extends the
shipped `collections_holding` and walks the collection members once. Every purge path asks the
helper first:

| Path | Behavior for a held run |
|---|---|
| `sweep_expired_trash` | Skips the run. The run stays in the Trash past the window. |
| `DELETE /api/runs/{id}?purge=true` | Answers 409 with the error `held` and the list of holds. |
| `POST /api/runs/bulk-delete` with `purge` | Keeps the run and lists it under a new `held` key. |
| Soft delete, single or bulk | Proceeds. The response lists the holds, as it lists collections. |

The bulk purge still removes the other ids of the request. The soft delete stays allowed on
purpose. A stored run must stay removable from the history lists. [BE-0574](../BE-0574-evidence-collections/BE-0574-evidence-collections.md) applies the same rule to
collection members. The hold blocks the one step that nobody can undo.

The sweep runs on every history read, so it logs no event for a skipped run. An event there would
repeat on each read. The Trash listing shows the `hold` field instead.

A released run may have a deletion time older than the window. The next sweep then purges the run
at once. The release confirmation states this outcome.

### Unit 3: protected collections

A collection document gains a `protection` field. The field holds a record of the same shape as a
run hold, or `null`. `CollectionStore` keeps the document as JSON, so neither store needs a
migration.

| Route | Effect | Role |
|---|---|---|
| `POST /api/collections/<slug>/protection` | Protect the collection with a required reason. | Editor |
| `DELETE /api/collections/<slug>/protection` | Release the protection. | Admin |

A protected collection holds the run of every member. A purge removes a whole run at a time. A
scenario member or a step member thus holds its whole run. `run_holds` reads the collection
documents once per sweep or bulk request. `bulk_delete_runs` already reads them the same way for
its Trash warning.

A protected collection accepts new members, a new title, a new note, and a new order. It refuses
two edits with 409 and the error `protected`:

- removing a member;
- deleting the collection.

Either edit would release a hold without the admin role. An editor who needs either edit asks an
admin to release the protection first. A hold cannot bring back evidence that a purge already
removed. A member whose run is already gone stays missing.

A rerun joins a protected collection through the members route with `includeReruns`. [BE-0574](../BE-0574-evidence-collections/BE-0574-evidence-collections.md) still
leaves the automatic join of a later rerun open. `run_holds` reads the members at sweep time.
A rerun that joins by either path thus gains the hold from then on.

The audit entries are `collection.protect` and `collection.unprotect`. The `oplog` events are
`collection.protected` and `collection.unprotected`.

### Unit 4: the Web UI

The Web UI templates (`bajutsu/templates/serve.*.mjs`) gain these affordances:

- a **Hold** action that asks for the reason, and a lock badge on held runs in every list;
- a **Release** action for admins, with its own confirmation;
- in the Trash view, the reason on a held run and an inactive "Delete forever" button;
- in the delete confirmation of a held run, a note that the run stays in the Trash;
- a **Protect** action on a collection, which turns off "Remove member" and "Delete".

### Unit 5: closing the side doors

Two paths could otherwise place or bypass a hold:

- **The archives.** The run zip and the collection zip leave out `.hold`. A hold is
  lifecycle state of `serve`, not evidence. An exported run thus carries no hold into another
  deployment.
- **Run bundle uploads.** The bundle reader in `run_bundle.py` refuses a `.deleted` entry today.
  The reader refuses a `.hold` entry the same way. Every hold thus goes through the role check and
  the audit log of unit 1.

### Glossary

- **Hold**: a record on a run, with a reason, that keeps every purge away from the run's evidence.
  The entry goes in `docs/reference/glossary-server-workers.md`.
- **Protected collection**: a collection whose protection holds the run of every member. The entry
  goes in `docs/reference/glossary-evidence-reporting.md`.
- **Trash**: the existing entry in `glossary-server-workers.md` gains one fact. The sweep skips a
  held run. Unit 2 also rewrites the sweep sentence in `docs/guides/self-hosting/operations.md`.

### Out of scope

- A hold with an expiry date, which returns the run to the normal retention afterwards.
- A hold placed from the CLI or from a CI upload, such as for the runs of a release tag.
- Bucket lifecycle rules and object locks in S3 or Google Cloud Storage (GCS). Those rules delete
  objects outside `serve`. The operations guide states that a hold does not reach them.

## Alternatives considered

- **Refuse to move a held run to the Trash.** This option is stricter. It breaks the rule that a
  stored run stays removable from the lists. An editor could no longer tidy the history without an
  admin. The Trash stays reversible, so a guard on the purge suffices.
- **A `.hold` entry in the store for every run.** The hosted run history reads the `runs`
  table. A key in the object store would cost one extra read per listed row.
  A run that exists in the database alone would also gain a prefix with no evidence in it. The
  column follows the existing split, where `deleted_at` already marks a trashed run.
- **Protected collections alone.** A user who keeps one run would first
  need a collection. A reason per run would also lack a home. The run hold forms the base, and the collection reuses its shape and its checks.
- **The global retention setting alone.** A `BAJUTSU_RUN_RETENTION_DAYS` of 0 or less exists
  today. The setting keeps every trashed run, and an admin can still purge any run. The setting
  cannot single out the runs that matter.
- **Let the author release a hold.** An editor could then re-enable an irreversible removal
  alone. A release by an admin matches a purge by an admin, so the irreversible path keeps one
  gate.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1: the hold storage, its routes, audit, and `oplog`
- [x] Unit 2: `run_holds` and the sweep, purge, and bulk paths that honour it
- [x] Unit 3: collection protection, its routes, and the refused edits
- [x] Unit 4: Web UI for holds, Trash, and protected collections
- [x] Unit 5: `.hold` left out of the archives and refused in run bundle uploads

Log:

- 2026-12-17 — Units 1, 2, and 5 landed in [#3146](https://github.com/bajutsu-e2e/bajutsu/pull/3146): the hold record, its two homes and routes, every purge path
  honouring it, and the closed side doors. Three deviations from the design. The Trash listing reads
  the artifact store alone, so a run trashed only in the database stays unlisted as before; its
  entries merge the repository's hold. Both artifact stores also refuse to serve `.hold` from
  `/runs/<id>/`, as the local store refuses `.trash/`. And a run held before it had a row, such as
  one `bajutsu run` wrote outside the server, has its `.hold` moved onto the row that indexing or
  job completion writes later, so the hold keeps one home and the DB-backed history lists it.
- 2026-12-21 — Units 3 and 4 landed in [#3273](https://github.com/bajutsu-e2e/bajutsu/pull/3273): collection protection, its routes and refused edits, and the
  Web UI. Additions beyond the design. Listings name protections in a `protectedBy` field beside
  `hold`, so **Release** on a run only ever offers the run's own hold. `GET /api/runs/{id}/hold`
  reads one run older than the listing's window, and each collection member carries its `hold`.
  Collection edits now read and save under one lock or transaction, so a concurrent edit cannot drop
  a protection. A purge also refuses to proceed past a collection file the system fails to read.

## References

- [BE-0239](../BE-0239-deletable-runs-serve/BE-0239-deletable-runs-serve.md): the Trash, the retention sweep, and the purge that this item guards.
- [BE-0574](../BE-0574-evidence-collections/BE-0574-evidence-collections.md): evidence collections, which named this retention rule as a follow-up item.
- [BE-0575](../BE-0575-evidence-collections-web-ui/BE-0575-evidence-collections-web-ui.md): the
  collection screens that unit 4 extends.
- [BE-0055](../BE-0055-operational-logging/BE-0055-operational-logging.md): the `oplog` events the
  new actions emit.
