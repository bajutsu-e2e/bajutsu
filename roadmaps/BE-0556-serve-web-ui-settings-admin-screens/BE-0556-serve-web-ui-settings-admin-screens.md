**English** · [日本語](BE-0556-serve-web-ui-settings-admin-screens-ja.md)

# BE-0556 — Give the serve Web UI full-screen Settings and Admin screens with a list-and-detail layout

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0556](BE-0556-serve-web-ui-settings-admin-screens.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0556") |
| Implementing PR | [#2746](https://github.com/bajutsu-e2e/bajutsu/pull/2746) |
| Topic | Authoring experience |
| Related | [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md), [BE-0555](../BE-0555-serve-web-ui-run-insights-settings/BE-0555-serve-web-ui-run-insights-settings.md) |
<!-- /BE-METADATA -->

## Introduction

This item finishes the navigation cleanup that [BE-0555](../BE-0555-serve-web-ui-run-insights-settings/BE-0555-serve-web-ui-run-insights-settings.md) started in the `bajutsu serve` Web UI. Settings stops being a modal and becomes a full screen. A new **Admin** screen takes the operator-facing entries out of Settings.

The Settings screen and the Insights screen drop their row of tabs. Each shows a list on the left and the chosen entry's detail on the right. The Author screen becomes **Authoring**.

[BE-0555](../BE-0555-serve-web-ui-run-insights-settings/BE-0555-serve-web-ui-run-insights-settings.md) already moved Orgs into Settings and renamed Replay to Run inside the Run screen. It also merged five analysis views into one Insights screen. Stats and Flaky are two of them. Usage, Coverage, and Comparison are the others. This item leaves those moves alone.

## Motivation

Settings is a modal that lists seven entries as a row of tabs. Config, AI, and Secrets come first. Server, Orgs, Theme, and Design follow. A modal fits a short confirmation. It does not fit a place where a user reads a server's configuration or edits a provider.

The modal covers the screen the user came from. The user cannot look at a run while reading the secrets list. The browser's Back button does not close the modal, and no address names it. A row of seven tabs also leaves no room for an eighth entry.

The seven entries serve two kinds of reader. Config, AI, Secrets, and Theme hold choices a user makes about the user's own work. Server and Design describe the running server and the interface itself. The theme editor changes what every user of an instance sees.

Today both kinds sit in one row. A user looking for the AI provider reads past the server's concurrency caps.

Insights has the same layout problem on a smaller scale. Its five sections sit in a sub-bar under the top tabs. Comparison appears and disappears from that bar as the bound config gains or loses targets. The other tabs then shift position. A hidden list entry leaves no gap, so its neighbors stay where they are.

The name Author is a noun for a person. The other four tabs name a thing the screen shows or an action it performs. The screen captures, edits, and enriches a scenario, which is authoring.

You can tell the item succeeded by three observations:

- Clicking **Settings** opens a full-screen Settings. The browser's Back button returns to the previous screen.
- The Settings screen, the Admin screen, and the Insights screen each show a list on the left. The right side shows the selected entry.
- The header shows **Authoring** where it showed **Author**, and the screen's test ids follow the new name.

## Detailed design

### Screens and the header

Settings and Admin become screens of their own, outside the five top tabs. Each has a header button, placed where the Settings button sits now. Clicking one hides the five tabs and shows a bar that holds a **Back** button and the screen's title.

| Part | Behavior |
|---|---|
| Back | Returns to the screen the user came from. The page opens Evidence when no screen was recorded, which happens when the user opens an address directly. |
| Address | `?tab=settings&section=<id>` and `?tab=admin&section=<id>`. The address changes with each selection and goes through the browser's history. The browser's Back button therefore steps from one entry to the previous entry, then to the previous screen. |
| Unknown section | An address naming a section that does not exist opens the screen's first entry. A section the role may not see yet also opens the first entry, and the page switches to the named section once the role check reveals it. The Orgs entry works this way. |

The address parser checks the shape of a section id. The screen falls back to its first visible entry for an id it does not declare. [`parseShareQuery`](../../bajutsu/templates/serve.share.mjs) already treats run ids this way.

Two modals stay as they are: the Open config file browser and the theme editor. Each is a short task that returns a result, which suits a modal.

The **Open Settings** shortcut stays too. A banner shows it when Claude is unreachable. It now navigates to the Settings screen on the AI entry.

### List and detail

One component serves all three screens. It has two panes. A vertical list of entries sits on the left, and the selected entry's panel sits on the right. It joins the component catalog of [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md). Its reference page shows each state: selected, hidden, and narrow.

| Concern | Behavior |
|---|---|
| Entry order | Declared in markup, so a screen adds an entry without a script change. |
| Hidden entry | An entry with `hidden` leaves no gap and takes no keyboard focus. Selection falls back to the first visible entry. |
| Keyboard | The list is a `tablist` with vertical orientation. The arrow keys move the selection and the panel follows. |
| Narrow window | Below phone width the list and the detail stack. The list shows first. Choosing an entry shows its panel with a **Back to list** control, so no feature is lost. |

The Settings and Admin screens do not use the tiling layout. A settings panel is a form, not a surface a user rearranges. Insights does not tile either. Each of its sections is one card that fills the detail side.

### Settings entries

| Entry | Content |
|---|---|
| Config | Open config, Compose from artifacts, and the view of the bound config. Unchanged. |
| AI | The provider, model, reasoning effort, and output language. Unchanged. |
| Secrets | The write-once fields for the secrets the bound config declares. Unchanged. |
| Orgs | Org membership, for an admin on a database-backed deployment. Appears on the same condition as today. |
| Theme | The theme picker. The theme editor button leaves this entry. |

Every entry keeps its present behavior and its role gate.

### Admin entries

| Entry | Content |
|---|---|
| Server | The running server's configuration, read only. Unchanged. |
| Design | The design-token reference page. Unchanged. |
| Theme editor | The button that opens the theme editor, with its save, upload, export, and import actions. |

The Admin button shows to every role. The Server entry already shows to every role. A hosted deployment withholds the server machine's paths from it. This item keeps that choice.

The name says who the entries are for, but it does not gate them. A viewer can read the server's version and concurrency caps. A mutating action keeps the role it needs today. **Upload to Server** in the theme editor still needs an instance started with `--themes`.

The theme picker stays in Settings, because the browser remembers a theme choice for one user. Editing a theme's tokens belongs in Admin. An uploaded theme reaches every user of the instance.

### Insights

The sub-bar under the top tabs goes away. The Insights screen shows its five sections as a list on the left. Stats and Flaky come first. Coverage, Comparison, and Usage follow. Comparison shows when the bound config declares more than one target, as it does now.

The section views and their loaders stay as [BE-0555](../BE-0555-serve-web-ui-run-insights-settings/BE-0555-serve-web-ui-run-insights-settings.md) shipped them. So do the standalone pages at `/stats`, `/flakiness`, `/usage`, and `/coverage`. A row still opens Evidence.

The Run screen keeps its modes control for Run, Record, and Crawl. Those three are modes of one form and not entries to choose among, so they do not fit a list.

### Authoring

The label and the `data-view` value change from `author` to `authoring`. So do the view's element id and every `data-testid` prefix. The Evidence action reads **Open in Authoring**. No address names a top tab today, so no saved link breaks and there is no old address to accept.

The Python side needs no change. Module names, function names, and style class names keep their names. The visible name and the test ids are the public surface.

The new screens take test ids of the same shape. The header buttons are `nav.settings` and `nav.admin`. The bar's Back button is `nav.back`. Settings keeps the `settings` prefix for its ids, and the Admin entries take the `admin` prefix. The button that opens the theme editor keeps its `nav.open-theme` id. The editor dialog keeps its present form.

### Documentation and tests

`docs/web-ui.md` and `docs/ja/web-ui.md` describe the new navigation. The `demos/serve-ui/` scenarios and the `tests/serve/` UI tests move to the new ids. They name a renamed test id or the old Settings modal.

A new scenario covers each screen. It opens the screen, selects an entry, and uses the Back button. No role gate moves, so the existing tests of each gate keep covering a viewer.

### Prime directives

The item changes screens alone. It moves no role gate. It adds no Large Language Model (LLM) call. It leaves every verdict untouched and adds no per-app setting.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Keep Settings as a modal with a left list | The modal still covers the screen the user came from. It has no address and ignores the Back button. |
| Fold Admin into Settings as a second group of list entries | The request was for a separate button. One list that mixes personal choices and server facts is what makes the AI provider hard to find today. |
| Show the Admin button to the admin role only | A viewer would lose the server version and the concurrency caps that the Server entry shows today. The entries already enforce their own gates, so hiding the button adds none. |
| Keep the five top tabs visible on the Settings and Admin screens | The user would see seven choices again, and none of the five tabs could show as selected. The dedicated bar says that the user has left the daily screens. |
| Keep `author` as the internal id and rename only the label | The screen's name and its test ids would disagree, so a reader of a test would have to translate. No address names the tab, so the rename breaks no saved link. |
| Turn Run, Record, and Crawl into a left list too | They are modes of one form that share every field. A list would suggest three screens. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] List-and-detail component in the shared catalog, with its states on the reference page.
- [x] Shell for the Settings and Admin screens: the **Back** bar, the addresses, and the browser history.
- [x] Settings screen that replaces the modal, with five entries.
- [x] Admin screen with the Server, Design, and Theme editor entries, and the Admin header button.
- [x] Insights as a list on the left, replacing the sub-bar.
- [x] Rename Author to Authoring in the label and the ids.
- [x] Tests: `demos/serve-ui/` scenarios for each screen, and the `tests/serve/` UI tests.
- [x] Documentation: `docs/web-ui.md` and `docs/ja/web-ui.md`.

Log:

(none yet)

## References

- [BE-0555](../BE-0555-serve-web-ui-run-insights-settings/BE-0555-serve-web-ui-run-insights-settings.md): the item whose navigation cleanup this one finishes.
- [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md): the design system that holds the shared components.
- [BE-0544](../BE-0544-serve-evidence-share-url/BE-0544-serve-evidence-share-url.md): the share address whose parser rules the new addresses follow.
- [BE-0191](../BE-0191-pluggable-theme-system-serve-ui/BE-0191-pluggable-theme-system-serve-ui.md): the theme system whose editor moves into Admin.
- [`docs/web-ui.md`](../../docs/guides/web-ui.md): the current description of the web interface.
