**English** · [日本語](BE-0554-serve-web-ui-evidence-library-ja.md)

# BE-0554 — Make an evidence library the serve Web UI's home screen

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0554](BE-0554-serve-web-ui-evidence-library.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0554") |
| Implementing PR | [#2743](https://github.com/bajutsu-e2e/bajutsu/pull/2743) |
| Topic | Authoring experience |
<!-- /BE-METADATA -->

## Introduction

This item turns the Evidence tab of the `bajutsu serve` Web UI into an **evidence library**. The library becomes the screen the Web UI opens on. It lists past runs with enough detail to choose one without opening it. It embeds the run's own `report.html`. It also compares two runs of the same scenario side by side.

The item builds on the design system item. That item defines the tokens and components used here. The item also revises one decision of [BE-0545](../BE-0545-serve-evidence-tab/BE-0545-serve-evidence-tab.md). The tab may offer Triage and **Approve as baseline** after the user explicitly enters a review mode. Until then, both stay hidden.

## Motivation

Evidence lives in three screens today. The first is the History sub-tab of the Replay tab. The second is the Evidence tab. The third is the Crawl History sub-tab. Each lists stored results and keeps a selection of its own. A run row shows a pass or fail dot, the run id, and the scenario names. A user has to open the report to learn which step did not pass. The same click reveals whether a video or a network capture exists.

The report itself is complete, but it lacks surroundings. Nothing compares runs. Nothing filters by the kind of evidence a run holds. The list gives no hint of what a run contains. The report renders inline in a shadow root. It redefines its own palette there, so it ignores the Web UI's theme.

You can tell the item succeeded by three observations:

- The Web UI opens on the list of past runs, with no config bound.
- A failing run's row names the failing step and shows which evidence kinds exist, before any click.
- Choosing two runs of one scenario shows the differing steps in one table. Both reports are one click away.

## Detailed design

### Home screen and entry

The Web UI opens on the Evidence screen. The screen needs no bound config, as the existing `?tab=evidence` entry already does. The Replay History list and the Crawl History list disappear as separate surfaces. Their contents become part of the library.

A crawl writes no `manifest.json` and no `report.html`, so it does not fit the run rows. Its rows come from `screenmap.json`. They show the screen, transition, and `crash` counts. The center pane shows the crawl map as a static view, with its `crashes/` and `flows/` links. "Continue a past crawl" moves to the action pane. Verdict, failing step, and comparison do not apply to a crawl.

### Run list

Each row shows these items:

| Item | Source |
|---|---|
| Verdict, run id, time, platform | `manifest.json` of the run. |
| Counts and scenario names | `manifest.json` of the run. |
| Failing step | The first step whose recorded outcome did not pass. |
| Evidence badges | Whether video, network, device log, and `crash` evidence exist for the run. |
| Thumbnail | The failing step's `after.png`, else the first screenshot. |

A search box and filter chips narrow the list. The filters cover text, verdict, and evidence kind. They also cover platform, label, and time range. The list follows the existing label selector. Every value comes from stored run data. The list involves no device and no AI, and it computes no verdict.

### Embedded report

The center pane embeds the run's `report.html`. It reuses the report's Steps table, video playback, element-tree viewer, and visual comparison. The item adds an embed mode to `report.html` itself. The embedding page passes the mode as an option when it renders the report, like today's `readOnly`. The mode is not a query parameter. The mode drops the header items that the list already shows. The report takes its palette from the shared tokens, so the embedded report follows the theme.

The shadow root stays. Cascading Style Sheets (CSS) custom properties pass into the root. That works once `report.css` reads its palette with fallbacks. Two reports side by side need two `report.js` instances. So the global `window.__bajutsuReportRoot` singleton must go.

Selecting a step inside the report dispatches a step-selection event to the embedding page. That page then updates the action pane and the address. The address update follows [BE-0544](../BE-0544-serve-evidence-share-url/BE-0544-serve-evidence-share-url.md), which defines the `scenario` and `step` parameters. The reverse direction already works: opening an address with those parameters selects the step.

### Action pane and review mode

The right pane shows the selected step's facts and three actions. A user can copy a link to the step. A user can open the scenario in the Author screen at that step. A user can also download the run as a zip. Triage and **Approve as baseline** stay hidden until the user turns on review mode in the header. Review mode is a per-screen toggle. **Approve as baseline** already needs the editor role. This item also adds `POST /api/triage` to the editor tier. A signed-in viewer can call it today, and it writes `triage.json` into the run. The server then enforces both actions of review mode. A user without edit rights never sees an action that changes stored state. [BE-0545](../BE-0545-serve-evidence-tab/BE-0545-serve-evidence-tab.md) hid both controls as a matter of screen layout. It left the role checks untouched. Gating them on the server is this item's own decision.

### Run comparison

A user ticks two runs, and the center pane switches to the comparison. The comparison needs both runs to share one scenario content fingerprint. It aligns steps by position. For each step it shows each run's outcome and the duration difference. The table marks a step whose outcome differs. Below the table, the two reports open side by side, scrolled to the first differing step.

The comparison displays recorded facts. It decides nothing about which run is correct. The Flaky ranking can open its representative passing and failing runs here with one click.

### Address

The address grows a `compare` parameter that names the second run. It joins the `run`, `scenario`, `step`, and `org` parameters of [BE-0544](../BE-0544-serve-evidence-share-url/BE-0544-serve-evidence-share-url.md) itself. An address names the same state for everyone who may open it. The server's checks on access stay unchanged.

### List data

The list needs thumbnails, evidence flags, and the failing step for a whole page of runs at once. The item first derives these from each run's `manifest.json`. A run whose manifest lacks the data shows no thumbnail and no badge, never a wrong one. A follow-up item decides whether a database-backed deployment stores these values per run. It decides after measuring list latency.

### Layout and roles

The three panes run on the existing tiling layout, so the user can resize and rearrange them. Reading stays available to every role. Deleting needs the editor role, as today. Review mode needs it too.

### Prime directives

The library reads stored results and renders them. The item adds no Large Language Model (LLM) call. It leaves `run` and every verdict untouched. It adds no per-app setting. The comparison and the filters are deterministic.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Rebuild the report as separate components | It repeats the Steps table, the playback sync, and the visual comparison, which the report already does. |
| Keep three history screens | Every improvement to the list would need three implementations. |
| Keep Triage and approve hidden in this screen for good | The failing step is where a user decides, and a separate screen forces a detour. |
| Compare runs by screenshot diff alone | A pixel diff would stand in for a verdict, and the fingerprint rule would lose its guard. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Open the Web UI on the Evidence screen with no bound config.
- [x] Merge the Replay History and Crawl History lists into the library.
- [x] Crawl rows from `screenmap.json`. Put the static crawl map in the center pane and "Continue a past crawl" in the action pane.
- [x] Run list rows with the failing step, evidence badges, and thumbnail, and the filters.
- [x] Embed mode for `report.html`, passed as a render option. Add the step-selection event to the embedding page.
- [x] Let `report.css` read its palette with fallbacks. Remove the global `window.__bajutsuReportRoot` singleton, so two reports sit side by side.
- [x] Action pane and review mode.
- [x] Add `POST /api/triage` to the editor tier.
- [x] Run comparison and the `compare` address parameter.
- [x] Tests: `demos/serve-ui/` scenarios for the list, the embedded report, review mode, and the comparison.
- [x] Documentation: `docs/web-ui.md`, `docs/reporting.md`, and their `docs/ja/` mirrors.

Log: [#2743](https://github.com/bajutsu-e2e/bajutsu/pull/2743) shipped every unit on 2026-12-03, in one change. The Web UI now opens on the
library. The library lists runs and crawls and embeds the report beside an action pane. Review
mode and the run comparison landed with it. `POST /api/triage` joined the editor tier. Three
choices differ from the design text:

| Design text | What shipped |
|---|---|
| Filter chips cover the label. | The header's label selector stays the label filter. |
| Review mode is a toggle in the header. | The toggle sits in the library pane's header. |
| The crawl map moves to the center pane. | **Open in Crawl** also keeps the past-crawl view in the Crawl tab. |

## References

- [BE-0545](../BE-0545-serve-evidence-tab/BE-0545-serve-evidence-tab.md): the Evidence tab this item revises.
- [BE-0544](../BE-0544-serve-evidence-share-url/BE-0544-serve-evidence-share-url.md): the address parameters this item extends.
- [BE-0239](../BE-0239-deletable-runs-serve/BE-0239-deletable-runs-serve.md): run deletion and Trash.
- [BE-0180](../BE-0180-crawl-history-viewer/BE-0180-crawl-history-viewer.md): the crawl history this item folds into the library.
- [BE-0442](../BE-0442-report-video-expand/BE-0442-report-video-expand.md): the video and step panel sync in `report.html`.
- [`docs/reporting.md`](../../docs/reference/outputs.md): what each part of `report.html` contains.
