**English** · [日本語](BE-XXXX-serve-web-ui-settings-admin-screens-ja.md)

# BE-XXXX — Give the serve Web UI full-screen Settings and Admin screens with a list-and-detail layout

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-serve-web-ui-settings-admin-screens.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| Topic | Authoring experience |
| Related | [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md), [BE-0555](../BE-0555-serve-web-ui-run-insights-settings/BE-0555-serve-web-ui-run-insights-settings.md) |
<!-- /BE-METADATA -->

## Introduction

This item finishes the navigation cleanup that [BE-0555](../BE-0555-serve-web-ui-run-insights-settings/BE-0555-serve-web-ui-run-insights-settings.md) started in the `bajutsu serve` Web UI. Settings stops being a modal and becomes a full screen. A new **Admin** screen takes the operator-facing entries out of Settings.

The Settings screen and the Insights screen drop their row of tabs. Each shows a list on the left and the chosen entry's detail on the right. The Author screen becomes **Authoring**.

BE-0555 already moved Orgs into Settings and renamed Replay to Run inside the Run screen. It also merged five analysis views into one Insights screen. Stats and Flaky are two of them. Usage, Coverage, and Comparison are the others. This item leaves those moves alone.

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
- The header shows **Authoring** where it showed **Author**. A link saved before the rename still opens the screen.

## Detailed design

### Screens and the header

Settings and Admin become screens of their own, outside the five top tabs. Each has a header button, placed where the Settings button sits now. Clicking one hides the five tabs and shows a bar that holds a **Back** button and the screen's title.

| Part | Behavior |
|---|---|
| Back | Returns to the screen the user came from. The page opens Evidence when no screen was recorded, which happens when the user opens an address directly. |
| Address | `?tab=settings&section=<id>` and `?tab=admin&section=<id>`. The address changes with each selection and goes through the browser's history. The browser's Back button therefore steps from one entry to the previous entry, then to the previous screen. |
| Unknown section | An address naming a section that does not exist, or one the role may not see, opens the screen's first entry. |

The address parser accepts the section ids that each screen declares and no other value. It treats any other value as absent, as [`parseShareQuery`](../../bajutsu/templates/serve.share.mjs) already does for run ids.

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

The Settings and Admin screens do not use the tiling layout. A settings panel is a form, not a surface a user rearranges. Insights keeps its panels in tiles, with the list as a fixed column beside them.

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

The section views and their loaders stay as BE-0555 shipped them. So do the standalone pages at `/stats`, `/flakiness`, `/usage`, and `/coverage`. A row still opens Evidence.

The Run screen keeps its modes control for Run, Record, and Crawl. Those three are modes of one form and not entries to choose among, so they do not fit a list.

### Authoring

The label, the `data-view` value, and every `data-testid` prefix change from `author` to `authoring`. The address accepts `?tab=authoring`. It also accepts `?tab=author` and rewrites it to `authoring` without a new history entry. A link saved before the rename keeps working.

The Python side needs no change, because the server writes no `tab=author` address today. Module names, function names, and style class names keep their names. The visible name and the test ids are the public surface.

### Documentation and tests

`docs/web-ui.md` and `docs/ja/web-ui.md` describe the new navigation. The `demos/serve-ui/` scenarios and the `tests/serve/` UI tests move to the new ids. They name a renamed test id or the old Settings modal.

A new scenario covers each screen. It opens the screen, selects each entry, and uses the Back button. A role scenario checks one more point. A viewer sees the Admin button but cannot run an action that needs a higher role.

### Prime directives

The item changes screens alone. It moves no role gate. It adds no Large Language Model (LLM) call. It leaves every verdict untouched and adds no per-app setting.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Keep Settings as a modal with a left list | The modal still covers the screen the user came from. It has no address and ignores the Back button. |
| Fold Admin into Settings as a second group of list entries | The request was for a separate button. One list that mixes personal choices and server facts is what makes the AI provider hard to find today. |
| Show the Admin button to the admin role only | A viewer would lose the server version and the concurrency caps that the Server entry shows today. The entries already enforce their own gates, so hiding the button adds none. |
| Keep the five top tabs visible on the Settings and Admin screens | The user would see seven choices again, and none of the five tabs could show as selected. The dedicated bar says that the user has left the daily screens. |
| Keep `author` as the internal id and rename only the label | The screen's name and its test ids would disagree, so a reader of a test would have to translate. Accepting the old address already covers the cost of the rename. |
| Turn Run, Record, and Crawl into a left list too | They are modes of one form that share every field. A list would suggest three screens. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] List-and-detail component in the shared catalog, with its states on the reference page.
- [ ] Shell for the Settings and Admin screens: the **Back** bar, the addresses, and the browser history.
- [ ] Settings screen that replaces the modal, with five entries.
- [ ] Admin screen with the Server, Design, and Theme editor entries, and the Admin header button.
- [ ] Insights as a list on the left, replacing the sub-bar.
- [ ] Rename Author to Authoring in the label, the ids, and the address, and accept the old address.
- [ ] Tests: `demos/serve-ui/` scenarios for each screen and the viewer role, and the `tests/serve/` UI tests.
- [ ] Documentation: `docs/web-ui.md` and `docs/ja/web-ui.md`.

Log:

(none yet)

## References

- [BE-0555](../BE-0555-serve-web-ui-run-insights-settings/BE-0555-serve-web-ui-run-insights-settings.md): the item whose navigation cleanup this one finishes.
- [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md): the design system that holds the shared components.
- [BE-0544](../BE-0544-serve-evidence-share-url/BE-0544-serve-evidence-share-url.md): the share address whose parser rules the new addresses follow.
- [BE-0191](../BE-0191-pluggable-theme-system-serve-ui/BE-0191-pluggable-theme-system-serve-ui.md): the theme system whose editor moves into Admin.
- [`docs/web-ui.md`](../../docs/web-ui.md): the current description of the web interface.
