**English** · [日本語](BE-0574-evidence-collections-ja.md)

# BE-0574 — Group runs and steps into a named evidence collection, shared and exported as one unit

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0574](BE-0574-evidence-collections.md) |
| Author | [@handle](https://github.com/handle) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0574") |
| Implementing PR | [#2916](https://github.com/bajutsu-e2e/bajutsu/pull/2916) |
| Topic | Authoring experience |
<!-- /BE-METADATA -->

## Introduction

This item adds the **evidence collection** to `bajutsu serve`.
A collection is a named set of runs, scenarios, and steps that a user gathers by hand.
A run and its reruns read as one unit inside a collection.
A collection may hold more than one such unit.
A collection has one address, one archive, and one JSON API.
A sibling item, *Add evidence collection screens to the serve Web UI*, adds the screens.
A collection also checks that its members ran one app build.
It flags any member that ran another.
A collection holds references to evidence and keeps no copy of it.

The item decides no verdict. It reads stored results and groups them for people.

## Motivation

Evidence for one question seldom fits in one run.
The commonest case is a full run followed by `run --rerun-failed`.
The second run holds the scenarios that did not pass first, and nothing else.
A release sign-off needs the passing runs of three platforms.
A bug report needs the failing run, the run on the last good build, and one step from a third.
Today the evidence library ([BE-0554](../BE-0554-serve-web-ui-evidence-library/BE-0554-serve-web-ui-evidence-library.md)) lists runs one by one. The share URL ([BE-0544](../BE-0544-serve-evidence-share-url/BE-0544-serve-evidence-share-url.md)) names one run, scenario, or step. The zip export ([BE-0060](../BE-0060-run-report-zip-export/BE-0060-run-report-zip-export.md)) archives one run.

A user who needs the combined set sends a list of links in a chat message and a pile of zips. The recipient has no single place that shows the set. The set also has no name, so nobody can find it again by searching the library.

We add a named grouping that all three existing surfaces can address. Once the item ships, a user can point to four observations:

- `GET /api/collections/<slug>` returns every member and each cell's latest outcome.
- The same response carries the consistency state.
- One download returns every member's evidence.
- A collection that mixes app builds reports `mismatch` and still exports.

## Detailed design

### The collection

A collection has a slug, a title, an optional note, and an ordered list of members. A member is a reference of one of three kinds:

| Member kind | Reference | Resolves to |
|---|---|---|
| Run | `run` id | The whole run directory. |
| Scenario | `run` id and `scenario` | One scenario's evidence directory in that run. |
| Step | `run`, `scenario`, and `step` | One step, as [BE-0544](../BE-0544-serve-evidence-share-url/BE-0544-serve-evidence-share-url.md) addresses it. |

The same run may appear in more than one collection. A collection keeps references and never copies evidence. The run stays the single source of truth. Its existing masking applies unchanged.

### Storage and roles

`serve` keeps collections next to its other stored state. A local `serve` writes one JSON file per collection beside the runs. A database-backed deployment adds a `collections` table behind the existing repository seam. A collection belongs to the organization that holds its runs.

Every role may read a collection. The editor role creates, renames, edits, and deletes one. A viewer sees a member when that viewer can already open its run. A collection never widens access.

### The collection API

All routes live under `/api/collections` and follow the roles above.

| Route | Purpose | Role |
|---|---|---|
| `GET /api/collections` | List collections with member count and consistency state. | Read |
| `GET /api/collections/<slug>` | Return the resolved view: chains, cells, history, missing members, consistency. | Read |
| `GET /api/collections/<slug>.zip` | Return the archive described below. | Read |
| `POST /api/collections` | Create a collection from a slug, a title, and an optional note. | Editor |
| `PATCH /api/collections/<slug>` | Rename, edit the note, or reorder members. | Editor |
| `DELETE /api/collections/<slug>` | Delete the collection and keep every run. | Editor |
| `POST /api/collections/<slug>/members` | Add members, with an option to include the reruns of each added run. | Editor |
| `DELETE /api/collections/<slug>/members/<id>` | Remove one member. | Editor |

The server computes the resolved view.
Every client then sees the same outcomes and the same consistency state.
Adding a run set adds its runs one by one.

### The collection address

The collection address is the one URL a user shares for the whole group.
It extends [BE-0544](../BE-0544-serve-evidence-share-url/BE-0544-serve-evidence-share-url.md):

```
/?tab=evidence&collection=<slug>&org=<slug>
```

The address carries no `run`.
[BE-0544](../BE-0544-serve-evidence-share-url/BE-0544-serve-evidence-share-url.md)'s share-address reader returns nothing without a `run`.
The Web UI sibling item owns the reader that opens the address.
The `scripts/post_run_url.py` allowlist gains `collection` as a sixth parameter.
A member's address may then carry it.
`check_run_url` keeps requiring a `run`.
The script posts one run's verdict, and that `run` ties the link to it.
A CI comment reaches the collection through a member's address and its `collection` parameter.
The address grants no access beyond what the recipient already has.

### Exporting a collection

The archiver of [BE-0060](../BE-0060-run-report-zip-export/BE-0060-run-report-zip-export.md) serves two entry points:

- `GET /api/collections/<slug>.zip`
- `bajutsu export --collection <slug>`

Both return one archive.
The archive holds a top-level `<slug>/` folder, a `collection.json`, and an `index.html`.
Each member sits in its own `<runId>/` folder.
The folder follows the layout [BE-0060](../BE-0060-run-report-zip-export/BE-0060-run-report-zip-export.md) defines, so every report opens offline.
A scenario or step member adds that scenario's evidence directory and the run's `manifest.json`.
`collection.json` lists every member, including any that no longer resolves.

### Runs and their reruns as one unit

`run --rerun-failed` starts a new run whose manifest records `rerunOf`, the run it reran.
A collection treats a run and its reruns as one unit.
Adding a run can include its reruns, through the option of the members route.
A rerun started later joins every collection that holds the run named by its `rerunOf`.

The resolved view holds one entry per scenario cell, not one per run.
It groups cells by chain.
A chain is a root run plus the reruns that name it in `rerunOf`.
A rerun of a rerun belongs to the same chain.
A run outside every chain forms a chain of its own.
Runs of three platforms thus keep three separate groups.
A cell is a scenario, a data row, or a matrix cell, as `--rerun-failed` defines it.
A cell's row shows its **latest** recorded outcome.
The outcome comes from the newest run of the same chain that contains the cell.
The view keeps earlier outcomes as the cell's history.
The view also counts, per chain, the cells that pass in their latest run.
That count is a deterministic fold of recorded verdicts.
It adds no judgment, and it changes no exit code or CI gate.

### Consistency of the group

Each run's manifest records the build it ran.
The value sits under `provenance.targets.<name>.app.hash`, with a `hashKind`.
The scenario check differs.
It hashes each scenario from the run's `scenario.yaml` snapshot.
`run --rerun-failed` does the same.
The manifest's `provenance.scenarioHash` fingerprints the whole suite.
A run and its rerun always differ there.
The check does not use that field.
A collection compares these values across its members and reports one of three states:

| State | Meaning |
|---|---|
| `mismatch` | Two members record different hashes for one target. This state wins over the two below. |
| `unchecked` | No two members differ, and some member records no hash or only an unreadable one. |
| `consistent` | Every member records a readable hash, and the hashes agree for each target. |

A mismatch never blocks grouping.
The user may group runs of different builds on purpose, such as a rerun after a fix.
The mismatch is still reported:

- The collection API lists each differing hash and the members that carry it.
- The Web UI sibling item shows the state as a badge.
- The `consistency` field of `collection.json` and of the collection API holds the state and the hashes.
- `bajutsu export --collection` prints a warning on a mismatch and still writes the archive.

The scenario comparison covers a cell that appears in more than one member of a chain.
A differing scenario hash gets the same report.
The check reads recorded values and nothing else.
It runs no device and no AI, and it computes no verdict.

### Members that no longer exist

A member's run may be in the Trash or deleted for good.
The resolved view and `collection.json` then mark the member **missing**.
It returns when a user restores the run.
The zip carries on with the remaining members.
Moving a run that a collection holds to the Trash warns the user and names the collections.
The move still proceeds, because a stored run must stay removable.

### Prime directives

The item adds no Large Language Model (LLM) call. It touches no `run` path and computes no verdict. It adds no per-app setting. Grouping and export are deterministic reads of stored results.

### Out of scope

Automatic grouping, such as one collection per pull request, is a follow-up item. Retention rules that keep a collection's runs longer are a follow-up too.

## Alternatives considered

- **Reuse run labels.** An author attaches a label to a scenario before a run. It cannot gather runs after the fact, and it cannot name one step. We keep labels as a filter and add a user-curated grouping.
- **Copy evidence into the collection.** A copy would survive deletion of the run. It would also duplicate large videos. References keep one copy.
- **Block the Trash move of a run in a collection.** This protects the set. It also lets any editor's collection stop an operator from freeing disk. A warning keeps deletion possible.
- **Reuse the run set.** A run set already groups runs, holds an address, and narrows the library.
  [BE-0465](../BE-0465-serve-ui-device-farm-fan-out/BE-0465-serve-ui-device-farm-fan-out.md) defines it.
  A fan-out creates it, so a user cannot gather runs into one afterward.
  It names no scenario or step.
  Adding a run set adds its runs, each keeping its own chain.
- **Group inside the zip export alone.** A zip has no address, and the library cannot find it again.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Collection model, storage, and role checks
- [x] Collection API: collection routes and member routes
- [x] Resolved view: rerun chains and latest outcomes per cell
- [x] Consistency check over app hash and scenario hash
- [x] Missing-member state and the Trash-move warning that names the collections
- [x] `collection` address format and the `post_run_url.py` allowlist
- [x] Collection zip export (API and `bajutsu export --collection`)
- [x] Docs: `docs/guides/evidence.md` and the generated references

Log:

- [#2916](https://github.com/bajutsu-e2e/bajutsu/pull/2916) — all units except the automatic join of a later rerun: the collection model with local-file and database stores (migration `0033`), the `/api/collections` routes (PATCH now served by both transports), the resolved view with rerun chains and latest outcomes, the app-hash and scenario-hash consistency check, missing members and the Trash warning, the `collection` share parameter, and the zip export through the API and `bajutsu export --collection`. A rerun recorded after a run was added joins only through `includeReruns` on the members route; joining every holding collection on record is still open.

## References

- [BE-0554](../BE-0554-serve-web-ui-evidence-library/BE-0554-serve-web-ui-evidence-library.md): the evidence library whose screens the sibling Web UI item extends.
- [BE-0544](../BE-0544-serve-evidence-share-url/BE-0544-serve-evidence-share-url.md): the share URL whose address format this item extends.
- [BE-0060](../BE-0060-run-report-zip-export/BE-0060-run-report-zip-export.md): the archiver the collection export reuses.
- [BE-0034](../BE-0034-tags-selective-runs/BE-0034-tags-selective-runs.md): scenario labels, kept as a separate mechanism.
