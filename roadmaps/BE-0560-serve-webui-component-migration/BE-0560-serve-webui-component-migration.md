**English** · [日本語](BE-0560-serve-webui-component-migration-ja.md)

# BE-0560 — Migrate the serve Web UI screens onto the design-system components

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0560](BE-0560-serve-webui-component-migration.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0560") |
| Implementing PR | [#2761](https://github.com/bajutsu-e2e/bajutsu/pull/2761) |
| Topic | Authoring experience |
| Related | [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md) |
<!-- /BE-METADATA -->

## Introduction

[BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md) built the design system for the serve Web UI. The system has four parts. The first part is a token set in `serve.tokens.css`. The second part is a catalog of components in `serve.components.mjs`. The third part is the Design tab, which draws every component in every state. The fourth part is a component method. The method uses template-function components. The method uses plain ES modules. The method needs no build step. The method uses no shadow Document Object Model (DOM). The redesign has rebuilt some screens since then. Evidence uses the catalog. The list-and-detail screens use the catalog. The rest of the Web UI does not use the catalog yet.

This item gives the migration instruction for the remaining screens. The item fixes the target method as written rules. The item then moves every screen onto the catalog components. Small units carry the move. The item splits the two monolith files. The monolith files are `serve.core.mjs` and `serve.css`. The item brings the report surfaces onto the same method. The report surfaces are `report.js` and the standalone report pages. A unit counts as done under two conditions. First, the screen renders the same and its scenarios pass. Second, the shared components produce the markup.

## Motivation

Measured on `main` at the time of writing (December 2026).

- `serve.css` holds about 1,139 lines. The catalog's `.bj-*` rules number about 129. Legacy per-screen rules number about 739 entries. The two systems coexist. A fix to a button must land in both places. A fix to a table must land in both places. Screens drift apart without both fixes.
- The Design tab exercises the catalog's `render(state)` functions. `tests/serve/test_design_catalog.py` exercises them too. Most screens still write markup of their own. The list-and-detail screens use `.bj-*` classes. Parts of Evidence use them too. Other screens show almost no `.bj-*` classes in served markup. The catalog can drift from the screens users see. No test fails when that drift happens.
- The twelve `serve.*.mjs` modules total about 5,640 lines. Rendering stays ad hoc across the modules. Modules hold about 117 `innerHTML` assignments. Modules also hold about 221 `addEventListener` calls. Each module wires events in a different way. `report.js` shows a simpler pattern. One delegated click listener serves each surface in `report.js`. The app modules do not follow that pattern.
- `serve.core.mjs` alone holds about 1,473 lines. Shared helpers live in that file. The cross-panel mutable `state` lives there too. The fetch wrapper lives there. Theme handling and Settings live there. Core and the section modules form import cycles. One condition keeps the cycles safe. Every cross-module binding sees use at call time. No binding sees use at module-evaluation time.
- `report.js` holds about 998 lines. `report.js` stays a pre-module, self-invoking function expression. `report.js` still uses ES5 style. The standalone report pages carry inline styles of their own. The pages are `stats`, `coverage`, and `flakiness`. The pages also include `usage` and `crawl`. A shared `_report_base.css` sits beside those styles. The report family follows neither the component method nor one token source. One check forms an exception. `tests/serve/test_design_tokens.py` checks the palette.

You can tell the item succeeded by four observations:

- Every serve screen builds its buttons from `serve.components.mjs`. Every screen builds its pills and fields there too. Tabs, tables, and panes come from the same file. The migration deletes the legacy per-screen rules for those parts. The rules leave `serve.css`.
- A test fails when two markups diverge. One markup comes from a catalog component. The other markup comes from a screen serving the same part.
- Each screen module wires its events through one delegated listener. No module assigns `innerHTML` with unescaped data.
- `serve.core.mjs` no longer holds screen state or Settings. No import cycle stays among the `serve.*.mjs` modules.

## Detailed design

### The target method (the rules every unit follows)

These rules are the instruction. A unit that cannot follow one rule records the reason in its PR. Existing practice records a convention deviation the same way.

1. **No new toolchain.** Plain ES modules stay. The Jinja shell stays. Cascading Style Sheets (CSS) custom properties stay. No framework enters. No virtual DOM enters. No reactive state library enters. No build step enters. No new npm dependency enters. This rule keeps the decision [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md) recorded. That decision chose template-function components. The choice beat Shadow DOM Web Components. Their isolation blocks `serve.css` and the tiling layout. The choice also beat Lit and Preact. Each rival needs a dependency or a build step.
2. **A component is a pure function.** A component takes plain data. A component returns an HTML string. `.bj-*` rules style the string. Those rules read tokens and nothing else. A component imports `esc` and its own constants. A component imports nothing else. A component touches no DOM. A component runs no `fetch`. A component holds no module state. `serve.share.mjs` already has this shape. `serve.compare.mjs` already has this shape. This shape lets node run their tests.
3. **The catalog is the runtime.** Screens call the same `render` functions. The Design tab draws those functions. A screen may need a part the catalog lacks. The team adds that part to the catalog first. The addition declares the part's states and tokens. The screen uses the part in the same PR. A screen never copies catalog markup into a template of its own.
4. **Events are delegated and named.** Each screen module registers one delegated listener. The listener sits on the module's root element. An interactive element names its action. A `data-action` attribute carries the name. `data-*` attributes carry the element's identity. The handler dispatches on the action name. Per-element `addEventListener` wiring covers three cases. Delegation cannot express those cases. The cases are drag and resize. The third case is a hookup for server-sent events. The PR states each such case. `report.js` already uses this pattern for its tabs and rows.
5. **Data is escaped at the boundary.** Every interpolated value passes through `esc`. A typed renderer can take the place of `esc`. Such a renderer escapes on its own. A reviewer can check a render function by reading the function. No raw interpolation of server data appears. No raw interpolation of user data appears.
6. **State stays plain and local.** A module owns its screen's state. The state is a plain object. Rendering writes `root.innerHTML = render(state)`. That write covers the parts that change. Cross-screen state moves through one small shared module. The core split leaves that module behind (rule 8). Cross-screen state never moves through a new global.
7. **CSS comes in four layers, in one served order.** One layer is `serve.tokens.css` with the tokens. One layer is a base layer with element defaults. One layer holds the `.bj-*` component rules. One layer holds per-view rules. The handler inlines the CSS into the shell today. The split needs no bundler for that reason. The handler concatenates the layers in order. A per-view rule may not restyle a `.bj-*` component. A view may need a variant of a component. The variant becomes a component state. The variant can also become a modifier class on the component.
8. **Modules are split by concern, with no cycles.** Pure logic sits at the bottom. Pure logic has no imports and no globals. `esc` and the other pure helpers live in that layer. Node can import a component without a DOM or a `fetch` shim. Components sit above the pure logic. Screen modules sit above the components. One small shared module serves the two impure needs. The needs are fetch and cross-screen state. No component imports that module. Imports in a module point one way. The split follows a standing preference in this repository. The preference adds a focused file. The preference avoids edits to a shared monolith.
9. **Presentation only.** The migration adds no Large Language Model (LLM) call. The migration touches no `run` and no verdict. The migration adds no per-app setting. The migration changes no Application Programming Interface (API) response. `data-testid` attributes move with the markup. The attributes stay unchanged during the move. The deterministic UI scenarios keep asserting the same surfaces.

### Unit 1 — Component runtime wiring and the divergence test

Extend `serve.components.mjs` for direct screen imports. A screen module imports a component's `render` from the catalog. A screen module imports the declared states from the catalog too. Today the catalog's shape suits the Design tab's table. Add a test beside `tests/serve/test_design_catalog.py`. The test fails under one condition. A migrated screen serves markup for a catalog part. The catalog does not render that markup. Migrate no screen in this unit. This unit makes the next units mechanical.

### Unit 2 — Migrate the high-frequency parts, screen by screen

Screens use some parts far more than others. This unit follows that order. Buttons and link buttons come first. Status pills and badges come next. Text fields and selects follow. Tabs and filter chips follow. Tables and list rows follow. Panes and the list-and-detail layout come last. Each screen gets one PR. The screens are Record and Replay. The screens include Author and Crawl. The screens include the Stats panels. Flaky, Usage, and Coverage panels join the list. Comparison, Orgs, and Trash join the list. Settings joins the list too. Each PR deletes legacy rules for the migrated parts. The deletions target that screen's rules in `serve.css`. Each PR preserves the screen's behaviour. The `demos/serve-ui/` scenarios for that screen pass unchanged. Five screens carry no scenario today. The five are Comparison, Orgs, and Trash, plus Usage and Flaky. A screen without one gets a scenario first, in the same PR, before its markup moves.

### Unit 3 — Event delegation

Move each screen module onto rule 4. Work screen by screen. One delegated listener serves each root. Every interactive element carries a `data-action` name. Remove per-element listeners. Recorded exceptions keep per-element listeners. A screen may land Unit 2 and Unit 3 in one PR. That holds when both units touch the same markup.

### Unit 4 — Split `serve.core.mjs`

Cut four modules out of `serve.core.mjs`. Rule 8 fixes the import direction for each one. The pure helpers come first. `esc` sits among the pure helpers. The pure helpers import nothing. Theme handling comes next. Settings comes next. The fetch and login wrapper and the shared cross-screen state form the last module together. That module is the one small shared module of rule 8. `serve.core.mjs` ends as that shared module. A rename can say so. No import cycle survives the split. The PR shows the module graph. A lint or test note in the PR shows the graph has no cycles.

### Unit 5 — Split `serve.css` and delete the legacy layer

Split `serve.css` into the four layers of rule 7. The handler serves the layers by concatenation. Unit 2 deletes legacy rules screen by screen. This unit removes the rest. The served CSS then holds four kinds of rules. The kinds are tokens and base rules. The kinds include `.bj-*` component rules. The kinds include per-view layout rules. `tests/serve/test_design_tokens.py` keeps passing at every step. That test forbids raw literals in `serve.css`. The literals cover hue, corner, and font size. The split must not weaken the test's reach.

### Unit 6 — Bring the report surfaces onto the method

Convert `report.js` to an ES module. The module matches the style of the app modules. `report.js` already uses delegation. `report.js` already works root-relative. Its shadow-DOM embed needs that trait. Keep both traits. Express its parts through the shared tokens. The report and the app share some parts. Pills and tables form that shared set. Both surfaces use the same component functions for those parts. Move the standalone report pages onto one generated base. Token values generate the shared styles. `test_design_tokens.py` already asserts palette equality. Each page keeps the rules that page alone needs. `_report_base.css` began that shape.

### Unit 7 — Verification strength

Add unit tests that node runs. The tests target the component render functions. The tests import the component layer and the pure layer below it. Neither layer touches the DOM or `fetch`. The tests need no DOM shim. The tests need no fetch shim. One test checks the declared modifier classes. States must render those classes. One test checks escaping. The tests feed data into a render function. The function must escape the data. Turn on ESLint's `no-undef` for the `serve.*.mjs` files. Declare the browser globals in the flat config itself. That step adds no npm package. Both steps close the deferrals in `eslint.config.mjs`.

### Prime directives

The item changes presentation and code structure alone. The item adds no LLM call. The item does not touch `run` or any verdict. The item adds no per-app setting. Every unit keeps `make check` green. Every unit lands as a PR of its own. The shipping PR updates this item's Progress.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Migrate the Web UI to React (or Vue, or Svelte) with a component library | A build step enters a Python repository. A node toolchain enters with the build step. Presentation alone drives that cost. Teams would rebuild the token contract on the framework. Teams would rebuild the theme handling too. Teams would rebuild the tiling layout as well. [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md) weighed this shape during its selection. That selection chose template-function components. |
| Adopt Lit and Web Components for the components | Shadow DOM isolation blocks `serve.css`. The isolation blocks the tiling layout too. Component internals sit beyond both. [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md) set this option aside for that reason. Lit adds a runtime dependency. The current method needs no such dependency. |
| Use htmx and server-rendered fragments | The serve API returns JSON today. The API streams job logs over Server-Sent Events. A server move rewrites the API surface. A server move rewrites the module structure too. The move saves little. The catalog already holds the render functions. |
| Rewrite the Web UI in one pass | The UI code spans about 5,600 lines. Deterministic scenarios assert its surfaces. A single rewrite breaks the per-screen check. Each unit here gets that check. A single rewrite clashes with a repository rule. The rule gives one topic to each branch. |
| Leave the legacy rules and use the catalog for new screens alone | The duplication stays in place. That duplication motivates this item. Every shared part keeps two implementations. Fixes keep landing in one implementation. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Unit 1: make the catalog importable as the runtime component set. Add the catalog-versus-screen divergence test.
- [x] Unit 2: migrate the screens onto the catalog components. Use one PR per screen. Delete each screen's legacy rules for the migrated parts.
- [x] Unit 3: move each screen module to one delegated event listener. Give every action a `data-action` name.
- [x] Unit 4: split `serve.core.mjs` by concern. Leave no import cycle behind.
- [x] Unit 5: split `serve.css` into tokens, base, components, and views. Delete the legacy rules that stay.
- [x] Unit 6: convert `report.js` to the module method. Put the standalone report pages on one token-generated base.
- [x] Unit 7: add node-run render tests. Turn on ESLint `no-undef` with hand-declared globals.
- [x] Documentation: `docs/web-ui.md` and its `docs/ja/` mirror describe the component method. The method is the way teams build screens.

Log:

- 2026-12-05 — A full inventory of the Web UI on `main` grounds this item. *Motivation* holds the file and line counts. The item follows the component method [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md) selected. No code exists yet.
- 2026-12-05 — [#2761](https://github.com/bajutsu-e2e/bajutsu/pull/2761) — All seven units and the documentation item landed on one branch. The owner directed one pull request (PR) for all units. That direction overrides the one-PR-per-unit line in this item. Screens now render their shared parts through the catalog. Each screen root carries one delegated listener. The branch splits `serve.core.mjs` and `serve.css`. The report surfaces follow the same method. Node render tests guard the component layer. ESLint `no-undef` is a local extra that a developer runs by hand. `docs/web-ui.md` describes the method.

## References

- [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md): the design system this item migrates the screens onto. [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md) selected the component method. This item applies that method.
- [BE-0191](../BE-0191-pluggable-theme-system-serve-ui/BE-0191-pluggable-theme-system-serve-ui.md): the theme system behind the token contract. The tokens layer keeps that contract.
- [BE-0263](../BE-0263-serve-author-tiling-layout/BE-0263-serve-author-tiling-layout.md): the tiling layout. The components must keep working with that layout. The CSS layers must keep working with that layout too.
- [BE-0072](../BE-0072-responsive-web-ui/BE-0072-responsive-web-ui.md): the responsive layout. The migration preserves that layout.
- [BE-0247](../BE-0247-serve-frontend-es-modules/BE-0247-serve-frontend-es-modules.md): the move to native ES modules. Units 4 and 6 complete that module structure.
- [`docs/web-ui.md`](../../docs/guides/web-ui.md): the current screens of the web interface.
