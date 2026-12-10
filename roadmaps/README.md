**English** · [日本語](README-ja.md)

# Bajutsu roadmap / backlog

> [!IMPORTANT]
> **Ownership of open items lives in GitHub Issues, not in this file.** Every open item (`Status`
> `Approved` or `In progress`) has a matching GitHub issue. That issue's **Assignees** are the single
> source of truth for who, if anyone, is working on the item. No field in this repo tracks that.
> Browse [issues labeled `roadmap-tracking`](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+is%3Aopen+label%3Aroadmap-tracking):
> use `no:assignee` for the unclaimed backlog and `assignee:<user>` for one person's plate. See
> [BE-0109](BE-0109-roadmap-tracking-issues/BE-0109-roadmap-tracking-issues.md) for
> details.

> This document tracks features planned for future implementation. Each item has its own file
> (one BE ID per item). Add unformed thoughts to [Unsorted ideas](#unsorted-ideas) first, then
> promote them to a numbered item once the scope is clear.
>
> - **Every item's status** lives on the
>   [roadmap dashboard](https://bajutsu-e2e.github.io/bajutsu/api/roadmap.html), not on this page.
>   An item moves from Approved to Implemented, or ends as Deferred or Rejected. In progress marks
>   one whose delivery has only partly landed.
>   The dashboard lets you browse, filter, and search every item, grouped by topic with live progress
>   bars. This page covers what a roadmap item *is* and how to add one, never a snapshot of who stands
>   where.
> - **What exists today**, as prose rather than a per-item list, is in
>   [architecture.md#implementation-status](../docs/internals/architecture.md).
> - The design rationale is in [`DESIGN.md`](../docs/concepts.md).
> - **The overall strategic direction** is in [vision.md](../docs/concepts.md).

## Adding a roadmap item — BE IDs

Every roadmap item lives under `roadmaps/`. The single source of truth for the full procedure is
[`docs/ai-development.md`](../docs/contributing/README.md). The procedure covers
the directory layout, ID allocation, both language files, and the format.

Once an item exists, its `Status` field alone decides where the item shows up on the
[dashboard](https://bajutsu-e2e.github.io/bajutsu/api/roadmap.html). Nothing on this page needs
editing to reflect it.

---

## Not adopting (already covered / out of scope)

| Idea | Why we do not adopt it |
|---|---|
| **Change history / version management** | Already covered, since scenarios are YAML files under Git. |
| **Cloud device farm / real-device runs as the *default*** | The deterministic core stays local-first and friendly to continuous integration (CI): Simulator, headless browser, and emulator, not real hardware or device clouds ([DESIGN §1](../docs/concepts.md)). Hosted device-cloud runs are not the default. They are no longer flatly out of scope either: opt-in proposals under the device-cloud topic track them. The *Platform support* items likewise hold multi-platform work. |
| **Per-step screenshots / UI tree on error / device logs** | The evidence subsystem already covers these through `capturePolicy` and the `result:error` safety net. |
| **Natural-language-to-test generation (Autopilot equivalent)** | Overlaps with the existing `record` command and the *Authoring experience* items. |
| **Scheduling / Slack / TestRail integration** | Belongs to the CI and notification layer. Low priority, to handle separately if needed. |
| **Automatic retry of tests that did not pass** | Conflicts with determinism first: no fixed sleeps, condition waits alone. A retry can hide flakiness. Any adoption should stay limited to quarantine use and needs careful thought first. |

---

## Unsorted ideas

> Add unformed thoughts here. Promote them to a numbered BE item later.

- **Selecting among a project's past config bindings, not only its current one**. A project holds
  one active config-source binding at a time. [BE-0225](BE-0225-config-project-hub/BE-0225-config-project-hub.md)
  defines that binding. The binding already goes through durable, content-addressed storage, which
  [BE-0243](BE-0243-upload-bundle-durable-storage/BE-0243-upload-bundle-durable-storage.md) and
  [BE-0268](BE-0268-composable-upload-artifacts/BE-0268-composable-upload-artifacts.md) built. That
  storage could support a history list and a way to rebind to an earlier entry. No such list or
  rollback UI exists yet.
- **Compressing the Android resident server's tree replies on a remote device**. Each read through
  that server returns the whole view hierarchy as uncompressed XML. The Android step-latency report
  of [BE-0407](BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md)
  puts one dump at 50–200 KB. That figure is an estimate, not a measurement. A mutating step reads
  the tree at least three times. On a local emulator, those bytes cross the loopback interface and
  cost little. A device-cloud lease sends the same bytes over a network link instead. Bajutsu reaches
  such a lease through `adb connect`
  ([BE-0236](BE-0236-device-cloud-provider-abstraction/BE-0236-device-cloud-provider-abstraction.md)).
  In one possible design, the driver sends `Accept-Encoding: gzip` with each read. The server then
  compresses any `GET /source` body above a size threshold. The same rule covers the tree that a
  confirmed `POST /act` reply already carries ([BE-0407](BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md) unit 19). The decoded XML matches the uncompressed
  reply byte for byte, so determinism holds. Nobody has measured a remote lease yet. The step's
  `after.png` screen capture also crosses the same link. Promote the idea once a benchmark shows tree
  transfer on the critical path of a remote lease.
  [BE-0538](BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md) proposes that
  step-latency benchmark.
