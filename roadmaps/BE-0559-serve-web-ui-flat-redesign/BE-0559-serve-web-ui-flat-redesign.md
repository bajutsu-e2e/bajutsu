**English** · [日本語](BE-0559-serve-web-ui-flat-redesign-ja.md)

# BE-0559 — Redesign the serve Web UI as a flat interface with a sidebar and an appearance mode

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0559](BE-0559-serve-web-ui-flat-redesign.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0559") |
| Implementing PR | [#2749](https://github.com/bajutsu-e2e/bajutsu/pull/2749) |
| Topic | Authoring experience |
| Related | [BE-0191](../BE-0191-pluggable-theme-system-serve-ui/BE-0191-pluggable-theme-system-serve-ui.md), [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md) |
<!-- /BE-METADATA -->

## Introduction

This item gives the browser interface of `bajutsu serve` a new visual language and a new frame. The visual language is flat. It uses neutral gray surfaces, thin borders, one blue accent, and a green primary action. The frame is a two-row top bar above a contextual left sidebar and one content area.

The item also removes the pluggable theme system. A single appearance menu replaces the theme picker. The menu offers System, Light, and Dark.

The item builds on the design system that [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md) shipped. It also builds on the full-screen Settings and Admin screens of [BE-0556](../BE-0556-serve-web-ui-settings-admin-screens/BE-0556-serve-web-ui-settings-admin-screens.md). It keeps the token names, the `.bj-*` component catalog, and the reference page. It changes the values behind the tokens and restyles every screen. No feature changes. The roles, the runs, the verdicts, and the `data-testid` of every control stay as they are.

## Motivation

The interface looks busy before the user reads a word. The header stacks up to four rows. They hold the title, the config, the five tabs, and the modes of the Run screen. The page background is a saturated navy. The accent fills every active tab and every primary button.

The stylesheet `serve.css` also drifts from its own tokens. It rounds corners at nine pixel sizes beside the `--radius-*` tokens. The sizes run from 3 to 14 pixels. Its type sizes mix em, rem, and pixel units. A new component has no single look to copy.

Two causes sit under the busy look. The first is that navigation lives in a header. The header must also hold the config name, the org badge, and two selectors. It wraps whenever one of them appears.

The second cause is the pluggable theme system. It asks every component to look right under any palette. A component author cannot lean on a fixed contrast relation. Each new state needs a check per theme. The theme editor, the upload route, and the manifest parser keep that promise. Six test files guard them.

You can tell the item succeeded by four observations:

- The header is two rows, of about 48 and 40 pixels. Each screen gains the height of the rows that left.
- `serve.css` holds no corner-rounding or font-size literal outside the token file. A test fails on a new one. The palette of `report.css` equals the token values.
- A user picks System, Light, or Dark from the top bar. The choice survives a reload, and System follows the operating system live.
- `bajutsu serve --themes <dir>` exits with an unknown-option error.

## Detailed design

### Visual language

The table below replaces the palette in the token file. The token names stay, so every rule that reads `var(--bg)` keeps working. Two modes define the full set: Dark and Light. The tokens that the table omits keep their roles. Unit 1 gives them matching values.

| Token | Dark | Light | Role |
|---|---|---|---|
| `--bg` | `#0d1117` | `#ffffff` | Page and top bar |
| `--bg2` | `#010409` | `#f6f8fa` | Sidebar, inset wells, table headers |
| `--card` | `#161b22` | `#ffffff` | Panels and modals |
| `--line` | `#30363d` | `#d0d7de` | Every border and divider |
| `--fg` | `#e6edf3` | `#1f2328` | Primary text |
| `--mut` | `#8d96a0` | `#59636e` | Secondary text |
| `--acc` | `#2f81f7` | `#0969da` | Links, selection, focus ring |
| `--ok` | `#3fb950` | `#1a7f37` | Pass |
| `--ng` | `#f85149` | `#d1242f` | Fail and destructive actions |
| `--run` | `#d29922` | `#9a6700` | In progress |
| `--cta` | `#238636` | `#1f883d` | New token, the fill of the primary action |
| `--on-cta` | `#ffffff` | `#ffffff` | New token, the text on the primary action |

The token `--acc` stops filling buttons and tabs. It tints links, the selected sidebar item, and the focus ring. The new `--cta` token fills the one primary action of a screen, such as Run, Record, or Save.

The `--on-*` tokens keep their meaning. A unit test checks every fill against its text. Each pair must reach a contrast ratio of 4.5 to 1 in both modes.

The type scale drops to five sizes, from 12 to 20 pixels. The body text is 14 pixels. Text uses the system sans-serif stack. Code uses the system monospace stack.

The corner scale drops to three steps. Small marks take 3 pixels, controls and panels take 6 pixels, and modals take 12 pixels. The interface uses no shadows. A 1-pixel border separates surfaces. A focused control gets a 3-pixel ring in `--acc` at 30 percent opacity.

The motion tokens stop being a theme concern. They stay `--motion-*` custom properties, so the Design page and the author view keep reading them. Their override role ends, and the values become fixed. The `prefers-reduced-motion` setting still collapses all motion.

### Frame: top bar and sidebar

The header becomes a top bar of two rows. The first row holds these items from left to right:

- the product name with the version badge;
- the bound config name with its origin mark;
- the org badge or switch, and the run-history label selector.

The second row is the global menu. The five screens of the table below sit at its left, with a line under the one on view. Settings, Admin, and the appearance menu sit at its right end.

A selector that is absent today stays absent under the same conditions.

The sidebar lists the parts of the screen on view, not the screens. Evidence lists Runs and Crawls. Run lists its three modes. Insights keeps its own list inside the screen, as [BE-0556](../BE-0556-serve-web-ui-settings-admin-screens/BE-0556-serve-web-ui-settings-admin-screens.md) shipped it.

| Menu item | Parts in the sidebar | Test ids |
|---|---|---|
| Evidence | Runs, Crawls | `nav.evidence`, `evidence.kind-runs`, `evidence.kind-crawls` |
| Run | Run, Record, Crawl | `nav.run`, `nav.replay`, `nav.record`, `nav.crawl` |
| Authoring | none | `nav.authoring` |
| Insights | none | `nav.insights` |
| Trash | none | `nav.trash` |

The parts of the screen on view stay visible, so every view is one click away. A click on Run opens the view that Run showed last. Comparison stays hidden until the bound config declares two targets.

The global menu and the sidebar replace the old tab row and the Run modes row. The items keep their `data-view` values, so `showView` needs no change. The Insights list keeps its five section ids.

The sidebar has one width of 200 pixels, with an icon and a label per item. It has no toggle, no rail, and no drawer.

A screen with parts to list shows the sidebar. Every other screen sets `html[data-side="0"]`, which hides it and gives its column back.

A window narrower than 640 pixels turns the sidebar into a strip of items above the screen.

Each screen opens with a content header of one row. The row names the screen and, for a nested view, the group. The actions of the screen sit at the right of the row. Settings and Admin list their own entries inside the screen, so neither shows the sidebar. Choosing another tab leaves the screen, so neither carries a Back bar.

The tiling layout fills the area below the row and stays unchanged. The drag, the swap, and the stored arrangement keep working.

### Components

The `.bj-*` catalog keeps its entries and states. That includes the list-and-detail component of [BE-0556](../BE-0556-serve-web-ui-settings-admin-screens/BE-0556-serve-web-ui-settings-admin-screens.md). The item restyles them and adds two entries.

| Component | Look |
|---|---|
| Button | 32 pixels high with a 1-pixel border. Primary uses `--cta`. Danger uses `--ng`. Ghost shows no border until hover |
| Input and select | 32 pixels high, `--bg` fill, 1-pixel border, and the focus ring above |
| Label | A small bordered mark for status and evidence kind, in place of the filled pills |
| Underline tab (new) | Text tabs with a 2-pixel `--acc` bar under the selected one |
| Counter (new) | A rounded number beside a tab or a filter, such as a count of failing runs |
| Table | Flat, with a `--bg2` header row, a divider per row, and a hover tint |
| Panel | A 1-pixel border, 6-pixel corners, and an optional `--bg2` header strip |

The report uses the underline tab. The list-and-detail screens keep their vertical list. The remaining rules in `serve.css` that hold a corner or size literal move onto tokens. A test scans `serve.css` and fails on a literal that the token file does not define. A second test checks that the palette in `report.css` equals the token values.

### Screens

Every screen keeps its feature set and its panes. The item changes how the panes look and where their controls sit.

| Screen | Change |
|---|---|
| Evidence | One toolbar holds the search box, the filter menus, and the counters. Run rows become two-line list rows with a status icon. The center pane embeds the report |
| Run | One form in a panel. The scenario drop zone, the picker, and the binary field stack above one green Run button. The modes move into the sidebar |
| Authoring | A toolbar row sits over the editor. The tiled panes keep their current split |
| Insights | The list stays on the left. Each section opens with a row of counters, then a flat table or a chart panel |
| Trash | A flat table with Restore and Delete in each row |
| Settings | The list-and-detail screen lists Config, AI, Secrets, and Orgs. The Theme entry is gone, and the screen takes the new look |
| Admin | The list-and-detail screen lists Server and Design. The Theme editor entry is gone |

The report that the Evidence screen embeds reads the same tokens. The standalone pages read them too. Those pages are the stats, flakiness, usage, and coverage pages and the crawl report.

The stylesheet `report.css` keeps its own palette and literal fallbacks. The embedded report then never inherits the surrounding page's text hue. Those values become the new Light and Dark values. A report opened from disk follows `prefers-color-scheme`.

### Appearance mode

The top bar holds a menu button with the test id `nav.appearance`. The menu offers System, Light, and Dark as radio items. Their test ids are `nav.appearance-system`, `nav.appearance-light`, and `nav.appearance-dark`.

The browser stores the choice under the key `bajutsu-appearance`. A script in the page head resolves the mode before first paint, so no wrong-mode flash occurs. In System mode, a `matchMedia` listener switches the page when the operating system changes.

The root element carries `data-theme="dark"` or `data-theme="light"`. The embedded report and the Design page read the mode from that attribute. The menu dispatches the `bajutsu:theme` event on each change. The old `bajutsu-theme` key is not read. A browser that holds it starts in System.

### Removing the theme system

The removal is a breaking change. The item makes it in one step with no deprecation window.

| Removed | Effect |
|---|---|
| `--themes <dir>` on `bajutsu serve` | An unknown-option error at startup |
| `ui.default_theme` | The `serve` command stops reading the key and logs a warning when it finds one. The core already drops the whole `ui:` block, so a shared config still loads |
| The `bajutsu/serve/themes/` package and `operations/theme_editor.py` | Deleted, with the manifest parser and the upload path. The token parser moves first |
| `GET /api/themecontract` and `POST /api/theme` | Deleted |
| The theme picker, the editor modal, the Theme entry of Settings, and the Theme editor entry of Admin | Deleted |
| The theme tests and the `theme` and `theme-editor` dogfood scenarios | Deleted |

The Design reference page needs the token list that the removed route supplied. The route `GET /api/design-tokens` replaces it and never writes. The route parses the renamed token file, `serve.tokens.css`. It returns the same grouped list and offers no write path.

### Constraints and prime directives

The item changes presentation alone. It touches no driver, no runner, and no assertion. It adds no Large Language Model (LLM) call anywhere.

A run still drives its browser with `prefers-reduced-motion` forced on. The new styles cannot change a deterministic result. The item adds no per-app setting. Every `data-testid` that a dogfood scenario uses survives, except those of the removed theme controls.

### Work breakdown and order

The units land in the order of the Progress list. Units 1 to 3 touch no layout. Unit 4 moves the navigation. Units 5 to 7 restyle the content. Each unit is one pull request or less.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Keep top tabs and restyle them as underline tabs | Five tabs plus a sub-tab row still stack three header rows. The sidebar shows every view with no extra row |
| A two-tier group tab bar with sub-tabs | Reaching a view takes two clicks. The dogfood scenarios would need rewrites |
| A sidebar fixed at full width | Five screens tile their panes. A fixed 220 pixels narrows every pane on a laptop screen |
| A sidebar that overlays on hover | A touch screen has no hover. A pointer that crosses the rail opens the overlay by accident |
| Keep the theme system and change the built-in palettes | The cost stays: the editor, the drop-in parser, and a contrast check per theme for every new state. Two modes cover the need |
| Keep `--themes` as a flag that warns | A flag that does nothing hides the removal. An unknown-option error shows the removal at startup, where the operator can fix the unit file |
| An accent hue of the project's own | The contrast pairs need a fresh review in both modes. Blue links and a green primary action follow a convention that users already know |
| Two items: the removal, then the redesign | Both changes share the token file. One item with ordered units keeps each pull request small and reviewable |

A deployment that later needs brand hues could bring back a minimal override of the token values. That override would be a new item.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1. Tokens: rename `serve.themes.css` to `serve.tokens.css`. Set the two modes and add `--cta`.
- [x] Unit 1b. Tokens: shrink the type and corner scales. Fix the `--motion-*` values. Add the contrast test.
- [x] Unit 2. Move the token parser out of `serve/themes/`. Add `GET /api/design-tokens` and point the Design page at it.
- [x] Unit 2b. Theme removal: delete the flag, the package, the editor, and both routes. Delete the theme tests too.
- [x] Unit 3. Appearance mode: add the menu, the pre-paint script, and the live System listener. Rewire the embedded report and the Design page.
- [x] Unit 4. Frame: build the two-row top bar and the contextual sidebar. Keep every `nav.*` test id.
- [x] Unit 5. Components: restyle the `.bj-*` catalog. Add the underline tab and the counter.
- [x] Unit 5b. Components: add the literal-scan test for `serve.css` and the palette test for `report.css`.
- [x] Unit 6. Screens: restyle the five screens, Settings, and Admin.
- [x] Unit 7. Report pages: point `report.css` and the standalone templates at the new tokens.
- [x] Unit 8. Dogfood: add scenarios for the appearance menu and the sidebar. Run the whole `demos/serve-ui/` set.
- [x] Unit 9. Documentation: update `docs/web-ui.md`, `docs/cli.md`, `docs/architecture.md`, and their mirrors.
- [x] Unit 9b. Documentation, once `main` allocates the id. Add a `Superseded by` row to [BE-0191](../BE-0191-pluggable-theme-system-serve-ui/BE-0191-pluggable-theme-system-serve-ui.md). Add a reciprocal `Related` note to [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md).

Log:

- Implementing PR [#2749](https://github.com/bajutsu-e2e/bajutsu/pull/2749): landed units 1 to 9 in one change with this proposal. The tokens now live in `serve.tokens.css`, with a dark block and a light block. The change deletes the theme package, the theme editor, `--themes`, and both theme routes. `GET /api/design-tokens` lists the tokens for the Design page. The top bar, the sidebar, and the appearance menu replace the header tabs and the theme picker. New tests check contrast, scan `serve.css` for literals, and compare the report palette. The dogfood gains `appearance.yaml` and `sidebar.yaml`.
- Unit 9b waits for the allocated id. The placeholder id may appear inside this item's directory and nowhere else. [BE-0191](../BE-0191-pluggable-theme-system-serve-ui/BE-0191-pluggable-theme-system-serve-ui.md) and [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md) can link this item once the merge allocates its id.
- Unit 9b, completed: `main` allocated the id BE-0559. Added a `Superseded by` row to [BE-0191](../BE-0191-pluggable-theme-system-serve-ui/BE-0191-pluggable-theme-system-serve-ui.md), pointing here, since this item deletes the theme system [BE-0191](../BE-0191-pluggable-theme-system-serve-ui/BE-0191-pluggable-theme-system-serve-ui.md) built. Added a reciprocal `Related` row to [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md), pointing here, since this item restyles the design system [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md) shipped.
- The frame changed in review. The top bar now has two rows. The second row is the global menu. Five screens sit at its left. Settings, Admin, and the appearance menu sit at its right. The sidebar became contextual. It lists Runs and Crawls on Evidence, lists the three modes on Run, and is absent elsewhere. It has no toggle, rail, or drawer. The Back bar left, because choosing a tab leaves a screen. The evidence filters moved into a popover.

## References

- [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md): the design system whose tokens and catalog this item restyles.
- [BE-0555](../BE-0555-serve-web-ui-run-insights-settings/BE-0555-serve-web-ui-run-insights-settings.md): the five-screen navigation that the sidebar carries.
- [BE-0556](../BE-0556-serve-web-ui-settings-admin-screens/BE-0556-serve-web-ui-settings-admin-screens.md): the full-screen Settings and Admin screens, the Insights list, and the Authoring name.
- [BE-0554](../BE-0554-serve-web-ui-evidence-library/BE-0554-serve-web-ui-evidence-library.md): the evidence library that opens the interface.
- [BE-0191](../BE-0191-pluggable-theme-system-serve-ui/BE-0191-pluggable-theme-system-serve-ui.md): the theme system that this item removes.
- [BE-0263](../BE-0263-serve-author-tiling-layout/BE-0263-serve-author-tiling-layout.md): the tiling layout that stays unchanged.
- [BE-0072](../BE-0072-responsive-web-ui/BE-0072-responsive-web-ui.md): the responsive rules that the narrow-window sidebar strip extends.
