**English** · [日本語](BE-0575-evidence-collections-web-ui-ja.md)

# BE-0575 — Add evidence collection screens to the serve Web UI

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0575](BE-0575-evidence-collections-web-ui.md) |
| Author | [@handle](https://github.com/handle) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0575") |
| Implementing PR | [#2922](https://github.com/bajutsu-e2e/bajutsu/pull/2922) |
| Topic | Authoring experience |
<!-- /BE-METADATA -->

## Introduction

This item adds the **collection screens** to the Evidence library of `bajutsu serve`.
A user builds a collection from run rows, scenario rows, and steps.
The user then opens the collection page and shares its address.

The screens read the data and the API of a sibling item.
Its title is *Group runs and steps into a named evidence collection, shared and exported as one unit*.
Its slug is `evidence-collections`.
They add no storage and no verdict of their own.

## Motivation

The sibling item defines the collection and its storage.
It also defines the API, the archive, and the consistency check.
With that item alone, a user has a JSON API and a command line.
The people who gather evidence for a sign-off or a bug report work in the Web UI.
They need to build a collection where they already browse runs, and to read it in one place.

Once the item ships, a user can point to four observations:

- Ticking three runs in the library and choosing **Add to collection** creates one collection.
- The collection page lists one row per scenario cell with its latest outcome.
- A collection that mixes app builds shows a `mismatch` badge in the list and on the page.
- A recipient who opens the shared address lands on the collection page.

## Detailed design

### Where the screens live

The screens live inside the Evidence library of [BE-0554](../BE-0554-serve-web-ui-evidence-library/BE-0554-serve-web-ui-evidence-library.md).
The library stays the home screen, and the item adds no top-level tab.
The left pane gains a Collections section above the run list.
Selecting a collection opens its page in the center pane.
The right pane shows the share and export actions.
The panes use the existing tiling layout and the shared design tokens.

### The collections list

Each row shows the title, the slug, the member count, and the consistency badge.
The filter box matches a collection's slug and title.
Selecting a collection also narrows the run list to its members.
The narrowing reuses the run-set drilldown of [BE-0465](../BE-0465-serve-ui-device-farm-fan-out/BE-0465-serve-ui-device-farm-fan-out.md) in its `ids` and `label` mode.
The drilldown gains no third mode.
A later change to the narrowing then lands in one place.

### Adding to a collection

An **Add to collection** action sits on a run row, a scenario row, and a step in the action pane.
Multi-select on the run list adds a batch of runs in one action.
The action offers an existing collection or a new one with a slug and a title.
Adding a run offers to include its reruns, and the offer is on by default.
Adding a run set adds its runs one by one.
The editor role alone sees the action.

### The collection page

The page groups rows by chain, as the sibling item defines.
Each row is one scenario cell.
A row shows the latest outcome, the source run, the failing step, and the evidence badges.
A row opens its history of earlier outcomes.
A chain header counts the cells that pass in their latest run.
A member whose run no longer exists shows as **missing**.
Each row links to the member's own address, with the `collection` parameter attached.
The editor reorders and removes members and edits the note on this page.

### Consistency in the page

A badge shows `mismatch`, `unchecked`, or `consistent`, using the precedence the sibling item sets.
On a mismatch, a panel lists each differing hash and the members that carry it.
The panel states that grouping stays valid.
The page computes nothing itself.
It renders the `consistency` field of the collection API.

### Share and export

A **Copy link** button copies the collection address.
A **Download zip** button calls the collection archive endpoint of the sibling item.
The page also shows the matching `bajutsu export --collection` command.

### The address reader

The collection address carries no `run`.
The page-load code needs a reader for it ahead of the `tab=evidence` view.
That reader keeps `collection` and `org` and opens the collection page.
An unknown slug shows a not-found message and leaves the user on the library.
A member's address with a `collection` parameter shows a link back to the collection.
The server-side checks on access stay unchanged.

### Roles

Every role reads a collection.
The editor role sees the write controls.
They create a collection and add members.
They also reorder and remove members and edit the note.
The server enforces the role on each call.
Hiding a control is a convenience and not the check.

### Prime directives

The item adds no Large Language Model (LLM) call and touches no `run` path.
The page renders recorded outcomes and a consistency state.
It computes no verdict and adds no per-app setting.

## Alternatives considered

- **A separate top-level Collections tab.**
  The library is the home screen.
  A second tab would split evidence across two places.
- **Add a collection mode to the drilldown.**
  The drilldown already takes run ids and a label.
  A third mode would double every later change.
- **Fold the screens into the data item.**
  The screens change with the design-token and layout work.
  The data item does not.
  One review would then mix two kinds of change.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Collections list and library filter
- [x] Add-to-collection actions
- [x] Collection page with chains, latest outcomes, and history
- [x] Consistency badge and mismatch panel
- [x] Copy link and Download zip actions
- [x] Address reader for `collection` and the back link on a member address
- [x] Docs: `docs/guides/web-ui.md`

Log:

- [#2922](https://github.com/bajutsu-e2e/bajutsu/pull/2922) — all units: the Collections list and filter, Add to collection from the run list and the action pane, the collection page with chains, latest outcomes, history, and the consistency badge and mismatch panel, Copy link and Download zip, and the `collection` address reader with the back link on a member address.

## References

- [BE-0554](../BE-0554-serve-web-ui-evidence-library/BE-0554-serve-web-ui-evidence-library.md): the evidence library these screens extend.
- [BE-0544](../BE-0544-serve-evidence-share-url/BE-0544-serve-evidence-share-url.md): the share address the reader extends.
- [BE-0465](../BE-0465-serve-ui-device-farm-fan-out/BE-0465-serve-ui-device-farm-fan-out.md): the run-set drilldown the narrowing reuses.
- The sibling item on evidence collections: the data, API, archive, and consistency check.
