**English** · [日本語](BE-0553-serve-web-ui-design-system-ja.md)

# BE-0553 — Establish a design system for the serve Web UI

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0553](BE-0553-serve-web-ui-design-system.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0553") |
| Implementing PR | [#2730](https://github.com/bajutsu-e2e/bajutsu/pull/2730) (units 1–3), [#2737](https://github.com/bajutsu-e2e/bajutsu/pull/2737) (units 4–7) |
| Topic | Authoring experience |
| Related | [BE-0559](../BE-0559-serve-web-ui-flat-redesign/BE-0559-serve-web-ui-flat-redesign.md) |
<!-- /BE-METADATA -->

## Introduction

This item builds a design system for the browser interface of `bajutsu serve`. The system has four parts. The first is one set of design tokens. The second is a catalog of components. The third is a reference page that shows every component in every state. The fourth is a lightweight component method for the front-end code.

The item comes first in a series of three. Two later items build their screens from these parts. They are the evidence library item and the Run, Insights, and Settings item. Neither starts before this item selects its component method and builds its reference page.

## Motivation

The Web UI's look comes from three places that share no source. `serve.css` styles the app shell. `serve.themes.css` holds the theme tokens. `report.css` styles the embedded `report.html` with a palette of its own. The theme editor edits the tokens of the first two files, and the report does not follow. The front end is plain `.mjs` modules. Different modules restyle the same button, pill, and table.

The redesign rebuilds every screen. If each screen decides its own palette and parts, the redesign multiplies this duplication. Fixing a mismatch afterwards means revisiting every screen. The redesign also keeps three features that depend on a shared visual contract. They are the tiling layout, the theme editor, and an embedded report.

You can tell the item succeeded by three observations:

- Every Web UI screen and the embedded report draw their palette from one token set.
- A value changed in the theme editor restyles the embedded report too.
- The reference page shows each component under both built-in themes. It covers normal, hover, and focus. It also covers inactive and error.

## Detailed design

### Tokens

The existing token contract in `serve.themes.css` is the base. The item keeps what it already defines. The item adds what the contract lacks. The table below lists both. Midnight (dark) and Daylight (light) both define the full set.

| Group | Tokens |
|---|---|
| Surface, text, border, accent | Kept: `--bg`, `--bg2`, `--card`, `--canvas`, `--line`, `--scrim`, `--fg`, `--mut`, `--acc`. |
| Status | Kept: `--ok`, `--ng`, `--run`. |
| Motion | Kept: the full `--motion-*` group. |
| Warning and info | New: a distinct warning hue and a distinct info hue. |
| Type | New: the type scale. |
| Spacing | New: the spacing scale. |
| Shape | New: rounded corners. |

A token keeps its name once chosen. The theme editor builds its form from the live token contract. A new palette token appears there with no editor change. A type, spacing, or shape token does not. `parse_theme_tokens` sorts every token that is not `--motion-*` into `colors`. The editor then renders that group as palette inputs. The item extends the grouping to the type, spacing, and shape tokens. The server parser and the generated form both change. A theme dropped in with `--themes` keeps working. A token it omits falls back to the built-in value.

### Sharing tokens with the report

`report.css` reads the same token names. It carries a built-in fallback for a report opened from disk with no Web UI around it. The item defines the shared names and the fallback. The embed mode of `report.html` itself belongs to the evidence library item.

### Component catalog

The catalog covers every part the three items need:

| Group | Components |
|---|---|
| Actions | Button (primary, default, danger), icon button, link button. |
| Status | Pass and fail pill, severity stripe, evidence badge (video, network, log, `crash`). |
| Navigation | Top navigation, tabs, filter chip, breadcrumb. |
| Data | Table, list row with a thumbnail, key-value list, timeline bar, empty state. |
| Input | Text field, select, checkbox, file drop zone, write-once secret field. |
| Layout | Pane, divider, and tile grip that work with the existing tiling layout. |
| Overlay | Modal, toast, confirmation dialog. |

Each component states which tokens it reads and which states it has.

### Reference page

The Web UI serves a reference page that lists every component in every state. The page appears under both built-in themes and any dropped-in theme. It needs no bound config. The Evidence entry works the same way, because it opens without the Open config dialog. A deterministic UI scenario opens the page and checks that each listed component renders. Its home is the `demos/serve-ui/` directory.

### Component method

The front end adopts a lightweight component method. The item selects it against three criteria:

- It needs no build step beyond what `make serve` already does, or a build step that CI reproduces.
- It carries the tiling layout, the theme tokens, and the theme editor with no contract rewrite.
- The Web UI's `serve/handler.py` module allowlist can serve its output.

The item selects the method before it builds the catalog. It records the reasons in its Progress log. The method shapes every component and the reference page.

### Prime directives

The item changes presentation alone. It adds no Large Language Model (LLM) call. It does not touch `run` or any verdict. It adds no per-app setting.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Rebuild each screen with its own styling, then extract a system | Every screen would settle its own choices first, and extraction would then rewrite them. |
| Adopt an external UI kit | The theme editor, the token contract, and the tiling layout would have to be rebuilt on the kit. |
| Build the Evidence screen first and derive the system from it | The Run, Insights, and Settings screens would inherit decisions made for one screen. |
| Keep the plain `.mjs` modules without a component method | Parts such as the run list row and the comparison table repeat across screens, and duplication continues. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Keep the existing palette, status, and motion tokens. Add the warning and info hues, the type scale, the spacing scale, and the rounded corners. Define Midnight and Daylight in full.
- [x] Group the type, spacing, and shape tokens in `parse_theme_tokens` and in the editor form.
- [x] Share the token names with `report.css`, with a fallback for a report opened from disk.
- [x] Select the component method and record the reasons in the log.
- [x] Build the component catalog.
- [x] Serve the reference page and add its UI scenario under `demos/serve-ui/`.
- [x] Documentation: `docs/web-ui.md` and its `docs/ja/` mirror.

Log:

- [#2730](https://github.com/bajutsu-e2e/bajutsu/pull/2730) — landed units 1–3: the warning/info hues and the type, spacing, and shape scales in `serve.themes.css`; `parse_theme_tokens` and the theme editor group them; `report.css` defines its palette under the shared token names, with literal fallbacks on every read.
- [#2737](https://github.com/bajutsu-e2e/bajutsu/pull/2737) — landed units 4–7: selected template-function components (`serve.components.mjs` plus `.bj-*` rules that read tokens only) over Shadow DOM Web Components, whose isolation blocks serve.css, and Lit or Preact, which need a dependency or a build step; built the 28-component catalog; extended the Design tab to draw every component in every state under every registered theme; added the `demos/serve-ui/` scenario and the `docs/web-ui.md` section in both languages.

## References

- [BE-0191](../BE-0191-pluggable-theme-system-serve-ui/BE-0191-pluggable-theme-system-serve-ui.md): the theme system whose token contract this item extends.
- [BE-0263](../BE-0263-serve-author-tiling-layout/BE-0263-serve-author-tiling-layout.md): the tiling layout the components must fit.
- [BE-0072](../BE-0072-responsive-web-ui/BE-0072-responsive-web-ui.md): the responsive layout the catalog keeps.
- [BE-0442](../BE-0442-report-video-expand/BE-0442-report-video-expand.md): a recent change to `report.html` that the shared tokens must cover.
- [`docs/web-ui.md`](../../docs/guides/web-ui.md): the current tabs of the web interface.
