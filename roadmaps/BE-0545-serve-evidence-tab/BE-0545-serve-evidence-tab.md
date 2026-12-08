**English** · [日本語](BE-0545-serve-evidence-tab-ja.md)

# BE-0545 — An Evidence tab in serve for browsing past runs

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0545](BE-0545-serve-evidence-tab.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0545") |
| Implementing PR | [#2685](https://github.com/bajutsu-e2e/bajutsu/pull/2685) |
| Topic | Hosting the web UI |
<!-- /BE-METADATA -->

## Introduction

This item adds an **Evidence** tab to the web interface of `bajutsu serve`. The tab lists past runs
and shows the report of the run you pick. It carries no control that starts a run.

The report holds the evidence of a run: screenshots, video, logs, and network captures. A reader can
open a run, download the run as a zip, and delete runs. The existing History sub-tab inside the Replay tab does not change.

## Motivation

Today the way to browse past runs in `serve` is the History sub-tab of the Replay tab. The Replay
tab is the screen for running scenarios. A person who came to read a result thus passes through
target pickers and run controls first. The same screen also offers actions that change stored state:

- Triage can apply a fix and run the scenario again.
- A visual check in the report has an **Approve as baseline** button.

A reviewer who merely reads evidence needs none of these actions. A dedicated tab separates reading
from running.

You can tell the change arrived by two observations. One click on the navigation bar opens the list
of past runs. The screen that opens shows no control that runs a scenario or changes a baseline.

## Detailed design

### The tab

A new top tab named **Evidence** sits next to **Replay**. The tab has two panes: the run list on the
left and the report on the right.

| Area | Behavior |
|---|---|
| Run list | Newest first. Each row shows the pass state, the run id, the counts, and the scenario names. |
| Label filter | The list follows the run-history label selector, as the History sub-tab does. |
| Report | The row you click opens its `report.html` inline, with the download and full-page links. |
| Deletion | Each row has a delete button. Checkboxes allow deleting several runs at once. |
| Empty states | The list says when it holds no run, and when the read did not succeed. |

Deleting moves a run to the Trash tab. Trash already restores a run within the retention window.
Deleting stays an editor action, and the server keeps enforcing the role. A `serve` with no signed-in
identity has no roles, as today.

### What the tab leaves out

The tab offers neither Triage nor **Approve as baseline**. The Replay tab and the Evidence tab show the same report document. The Evidence tab hides the
approve button in its own copy. Hiding a button is a matter of
screen layout, not of access control. The role checks on the server stay as they are.

### Shared code with the History sub-tab

The two lists render the same rows from the same `GET /api/runs` response. The rendering and the
delete handling move into functions that take their elements as arguments. The two screens keep
separate state for the selected run, so a click on one never moves the other. The inline report
renderer likewise takes an option that turns off the Triage and approve controls.

The change stays in the frontend under `bajutsu/templates/`:

- `serve.html.j2` and `serve.css`
- the `serve.*.mjs` modules

A new module needs an entry in the module allowlist of `serve/handler.py`. The
server needs no new endpoint.

### Opening without a bound config

On load, `serve` opens the **Open config** dialog if the user has not opened a config. Reading past runs
needs no config. A page that starts on the Evidence tab skips the dialog. The address
`/?tab=evidence` opens the tab directly.

### Prime directives

The tab reads stored results. The change adds no Large Language Model (LLM) call. It does not touch `run`, the verdict, or per-app settings.

## Alternatives considered

| Alternative | Why not |
|---|---|
| A separate page such as `/evidence` | It keeps run code off the page, but adds a second shell with its own sign-in and header handling. |
| A read-only server mode | It suits a machine that cannot run scenarios, but changes far more of the server. |
| Moving History out of the Replay tab | Checking a result right after a run would then need a tab switch. The Stats drill-down would move too. |
| A gallery of screenshots across runs | The need is to read one run at a time. A gallery needs an index and paging of its own. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Shared list and report rendering, with separate selection state per screen.
- [x] The Evidence tab itself: list, label filter, report pane, and empty states.
- [x] Deletion in the tab, single and bulk.
- [x] No Triage and no approve button in the tab's report.
- [x] The `?tab=evidence` entry, without the config dialog.
- [x] Tests: the `serve` UI scenarios under `demos/serve-ui/`, including the left-out controls.
- [x] Documentation: `docs/web-ui.md` and its `docs/ja/` mirror.

Log:

- 2026-12-01: [#2685](https://github.com/bajutsu-e2e/bajutsu/pull/2685) shipped every unit: the shared list and report rendering, the Evidence tab with single
  and bulk deletion, the read-only report, the `?tab=evidence` entry, tests, and documentation.

## References

- [BE-0239](../BE-0239-deletable-runs-serve/BE-0239-deletable-runs-serve.md): run deletion and Trash.
- [BE-0241](../BE-0241-stats-run-drilldown/BE-0241-stats-run-drilldown.md): the Stats drill-down into History.
- [BE-0068](../BE-0068-regenerable-reports/BE-0068-regenerable-reports.md): rendering a report on view.
- [`docs/web-ui.md`](../../docs/guides/web-ui.md): the current tabs of the web interface.
