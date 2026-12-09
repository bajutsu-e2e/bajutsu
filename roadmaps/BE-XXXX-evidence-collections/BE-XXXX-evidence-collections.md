**English** · [日本語](BE-XXXX-evidence-collections-ja.md)

# BE-XXXX — Group runs and steps into a named evidence collection, shared and exported as one unit

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-evidence-collections.md) |
| Author | [@handle](https://github.com/handle) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| Topic | Authoring experience |
<!-- /BE-METADATA -->

## Introduction

This item adds the **evidence collection** to `bajutsu serve`.
A collection is a named set of runs, scenarios, and steps that a user gathers by hand.
A run and its reruns read as one unit inside a collection.
A collection may hold more than one such unit.
A collection has one address and one archive.
The Evidence library lists collections and filters by them.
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

We add a named grouping that all three existing surfaces can address. Once the item ships, a user can point to five observations:

- One link opens a page that lists every member of the collection.
- One download returns every member's evidence.
- After a full run and a rerun, the page shows each scenario's latest outcome.
- The page flags a member that ran a different app build.
- Typing the collection's name into the library's filter lists its members as one bundle.

## Detailed design

### The collection

A collection has a slug, a title, an optional note, and an ordered list of members. A member is a reference of one of three kinds:

| Member kind | Reference | Resolves to |
|---|---|---|
| Run | `run` id | The whole run directory. |
| Scenario | `run` id and `scenario` | One scenario's evidence directory in that run. |
| Step | `run`, `scenario`, and `step` | One step, as BE-0544 addresses it. |

The same run may appear in more than one collection. A collection keeps references and never copies evidence. The run stays the single source of truth. Its existing masking applies unchanged.

### Storage and roles

`serve` keeps collections next to its other stored state. A local `serve` writes one JSON file per collection beside the runs. A database-backed deployment adds a `collections` table behind the existing repository seam. A collection belongs to the organization that holds its runs.

Every role may read a collection. The editor role creates, renames, edits, and deletes one. A viewer sees a member when that viewer can already open its run. A collection never widens access.

### Building a collection

The Evidence library gains an **Add to collection** action.
The action sits on a run row, a scenario row, and a step in the action pane.
The action offers an existing collection or a new one.
Multi-select on the run list adds a batch of runs in one action.
The collection page lets the editor reorder and remove members and edit the note.

### Opening and finding a collection

The library gets a Collections filter and a collections list. Selecting a collection filters the run list to its members. The filter box also matches a collection's slug and title.

The collection page lists each scenario cell with the facts the run list already shows.
These are the latest outcome, the failing step, and the evidence badges.
Each row links to the member's own address.
The page decides no verdict of its own.
It shows recorded outcomes and the consistency state, and nothing more.

The collection address is the one URL a user shares for the whole group.
It extends BE-0544:

```
/?tab=evidence&collection=<slug>&org=<slug>
```

The collection address carries no `run`.
It needs a reader of its own ahead of the `tab=evidence` view.
BE-0544's share-address reader returns nothing without a `run`.
That view reads `kind` alone.
Today both `collection` and `org` would vanish.
The `scripts/post_run_url.py` allowlist gains `collection` as a sixth parameter.
A member's address may then carry it.
`check_run_url` keeps requiring a `run`.
The script posts one run's verdict, and that `run` ties the link to it.
A CI comment reaches the collection through a member's address and its `collection` parameter.
A recipient who can sign in opens the address and lands on the collection page.
The page shows the latest outcomes, the reruns, and the consistency state together.
A member's own address, from BE-0544, keeps working and gains an optional `collection` parameter.
The parameter lets the recipient step back to the collection.
The address grants no access beyond what the recipient already has.

### Exporting a collection

The archiver of BE-0060 serves two entry points:

- `GET /api/collections/<slug>.zip`
- `bajutsu export --collection <slug>`

Both return one archive.
The archive holds a top-level `<slug>/` folder, a `collection.json`, and an `index.html`.
Each member sits in its own `<runId>/` folder.
The folder follows the layout BE-0060 defines, so every report opens offline.
A scenario or step member adds that scenario's evidence directory and the run's `manifest.json`.
`collection.json` lists every member, including any that no longer resolves.

### Runs and their reruns as one unit

`run --rerun-failed` starts a new run whose manifest records `rerunOf`, the run it reran.
A collection treats a run and its reruns as one unit.
Adding a run offers to add its reruns too.
A rerun started later joins every collection that holds the run named by its `rerunOf`.

The page shows one row per scenario cell, not one row per run.
The page groups rows by chain.
A chain is a root run plus the reruns that name it in `rerunOf`.
A rerun of a rerun belongs to the same chain.
A run outside every chain forms a chain of its own.
Runs of three platforms thus keep three separate groups.
A cell is a scenario, a data row, or a matrix cell, as `--rerun-failed` defines it.
A cell's row shows its **latest** recorded outcome.
The outcome comes from the newest run of the same chain that contains the cell.
Earlier outcomes stay one click away as history.
The page also counts, per chain, the cells that pass in their latest run.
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

- A badge on the collection page lists each differing hash and the members that carry it.
- A badge appears on the collection's entry in the library list.
- The `consistency` field of `collection.json` and of the collection API holds the state and the hashes.
- `bajutsu export --collection` prints a warning on a mismatch and still writes the archive.

The scenario comparison covers a cell that appears in more than one member of a chain.
A differing scenario hash gets the same report.
The check reads recorded values and nothing else.
It runs no device and no AI, and it computes no verdict.

### Members that no longer exist

A member's run may be in the Trash or deleted for good.
The member then shows as **missing** on the page and in `collection.json`.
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
- **Group inside the zip export alone.** A zip has no address, and the library cannot find it again.
- **Reuse the run set.** A run set already groups runs, holds an address, and narrows the library.
  [BE-0465](../BE-0465-serve-ui-device-farm-fan-out/BE-0465-serve-ui-device-farm-fan-out.md) defines it.
  A fan-out creates it, so a user cannot gather runs into one afterward.
  It names no scenario or step.
  A collection reuses the library's drilldown instead of adding a second one.
  Adding a run set adds its runs, each keeping its own chain.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] Collection model, storage, and role checks
- [ ] Add-to-collection actions, rerun grouping, and the collection page with latest outcomes
- [ ] Consistency check over app hash and scenario hash
- [ ] Missing-member state and the Trash-move warning that names the collections
- [ ] Collections filter in the evidence library
- [ ] `collection` address parameter
- [ ] Collection zip export (API and `bajutsu export --collection`)
- [ ] Docs: `docs/guides/web-ui.md`, `docs/guides/evidence.md`, and the generated references

## References

- [BE-0554](../BE-0554-serve-web-ui-evidence-library/BE-0554-serve-web-ui-evidence-library.md): the evidence library this item extends.
- [BE-0544](../BE-0544-serve-evidence-share-url/BE-0544-serve-evidence-share-url.md): the share URL whose address format this item extends.
- [BE-0060](../BE-0060-run-report-zip-export/BE-0060-run-report-zip-export.md): the archiver the collection export reuses.
- [BE-0034](../BE-0034-tags-selective-runs/BE-0034-tags-selective-runs.md): scenario labels, kept as a separate mechanism.
