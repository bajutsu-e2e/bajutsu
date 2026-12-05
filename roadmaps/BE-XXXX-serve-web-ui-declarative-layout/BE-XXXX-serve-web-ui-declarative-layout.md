**English** · [日本語](BE-XXXX-serve-web-ui-declarative-layout-ja.md)

# BE-XXXX — Describe the serve Web UI layout as data, with sections, groups, and bound actions

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-serve-web-ui-declarative-layout.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| Topic | Authoring experience |
| Related | [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md), [BE-0556](../BE-0556-serve-web-ui-settings-admin-screens/BE-0556-serve-web-ui-settings-admin-screens.md), [BE-0072](../BE-0072-responsive-web-ui/BE-0072-responsive-web-ui.md) |
<!-- /BE-METADATA -->

## Introduction

This item lets a contributor describe the structure of the `bajutsu serve` Web UI in one data file. The contributor then tunes the interface by editing that file.

The design system gains two concepts for this: the **section** and the **group**. With the screen and the component, they name the levels of the information hierarchy. Today that hierarchy exists as a habit of Cascading Style Sheets (CSS) class names.

A **layout file** is a tree. A screen holds sections. A section holds groups. A group holds components from the design system's catalog.

A node can also carry a **binding**. A binding names the handler that runs when the user acts on the node. The file holds names. The handlers stay in the ES modules as ordinary code. An ES module is a JavaScript file that the browser loads.

The first release moves the Settings, Admin, and Insights screens onto the layout file. The default arrangement of the movable panels follows in the same item.

A user sees no new screen and no new behavior. The group type enforces one spacing and one header alignment, and that is the visible change.

## Motivation

Three parts decide what a screen of the Web UI looks like and does.

- Hand-written HTML in `serve.html.j2` decides which parts exist. It carries about 295 test ids.
- CSS class names decide the hierarchy, such as `setsection`, `setlabel`, and `yamlhead`.
- Listeners in the ES modules decide what each part does. `serve.core.mjs` alone holds 53 calls to `addEventListener`.

A listener finds its part by an id or a test id. The HTML must keep that id unchanged.

Moving a button into another group means editing the template and a CSS rule. A handler's selector may need an edit too. The three edits share no description. Nothing checks that they agree.

The design system shows the same gap one level up. The catalog in `serve.components.mjs` lists buttons, fields, and the list-and-detail layout. It has no unit between a component and a screen.

A contributor who wants a titled block of related fields copies markup. Class names then imply the block's hierarchy.

Recent fixes show the cost. Panel spacing and header alignment needed rules such as "any class that contains `head`". No node says that an element is a header.

A layout file closes the gap. It states the hierarchy once. The design system derives spacing, heading level, and alignment from the node type. Bindings tie each node to its handler by name, so a tool can list the handlers a screen needs.

The item has succeeded when three observations hold:

- Moving a group to another section, or reordering a screen's sections, edits the layout file alone.
- A name in the file that matches no catalog component or handler fails a test.
- The Settings, Admin, and Insights screens have no hand-written section markup left in `serve.html.j2`.

## Detailed design

### The levels

The layout names four levels of information. A fifth node keeps markup that has not moved yet.

| Node | What it is | Holds | What the design system decides |
|---|---|---|---|
| `screen` | One address, such as `?tab=settings` | Sections | Frame, address, list-and-detail arrangement |
| `section` | One entry of the screen's left list, with its region | Groups | List entry, region heading, role-based visibility |
| `group` | Related components under one subtitle | Components, and one level of groups | Spacing, top-aligned header, wrapping when narrow |
| `component` | One catalog entry, chosen by `use` | Nothing | The component's own markup and tokens |
| `slot` | A block of existing HTML kept during migration | Nothing | Its place in the group |

A section holds groups. A component never sits directly in a section, so every control belongs to a named group. A group may hold one level of nested groups, which suits a form with a labeled subsection.

### The layout file

The file is `bajutsu/templates/serve.layout.yaml`. The server reads and validates it at start. It then sends the file to the browser as JSON inside the page. YAML lets the file carry comments, which helps a file that people tune by hand.

```yaml
screens:
  - id: settings
    title: Settings
    sections:
      - id: config
        title: Config
        icon: file
        groups:
          - id: bound
            title: Bound config
            children:
              - use: hint
                props: { text: "Where each run's scenarios come from." }
              - use: button
                testid: nav.view-config
                props: { label: View bound config }
                when: config-bound
                on: { click: config.view-bound }
```

Every node takes the following fields.

| Field | Meaning |
|---|---|
| `id` | A name unique within its parent. The path of ids forms the default test id. |
| `testid` | An explicit test id. It overrides the path, so a node keeps the id tests use. Validation fails a layout whose rendered test ids repeat anywhere in the page, since every screen's markup shares one document, so no selector matches two nodes. |
| `title`, `icon` | The heading and the list icon of a screen, a section, or a group. |
| `use`, `props` | The catalog component and the values its render function takes. |
| `when` | The name of a predicate that decides whether the node shows. |
| `on` | A map from an event to the name of a handler. |

### Bindings and predicates

The file never contains code. A `when` value and an `on` value are names. The browser looks each name up in a registry.

- The **action registry** maps a name such as `config.view-bound` to a function. A module registers an action with `registerAction(name, fn)`. The function receives the node, its element, and the page's shared state. The function keeps owning that state.
- The **predicate registry** maps a name such as `role-admin` to a function that returns a Boolean. Today the role checks sit in scattered conditions. They move behind these names. A predicate decides what the page shows. The server keeps enforcing roles on every route, and it refuses the action of a hidden node. The server ships the whole tree. The browser hides the nodes a predicate rules out, as the role checks do today.

A name in the file that its registry lacks is an error. A Node.js test imports the modules and compares the names in the file with the registries. This repository already runs Node.js tests for `serve.share.mjs`.

The test fails on a name that nothing registers. It also fails on a registered action that no node uses. A handler cannot outlive its button unnoticed.

### Rendering

A new section module, `serve.layout.mjs`, renders the tree. Like the catalog's functions, its renderer is pure and returns an HTML string. A Node.js test can render a whole screen and assert on its test ids without a browser.

After rendering, the module attaches each binding by event delegation on the screen's root. A handler needs no listener of its own and no selector.

Two new catalog entries build the new levels.

| Catalog entry | Output |
|---|---|
| `section` | A region with a level-2 heading, plus its left-list entry |
| `group` | A block with a level-3 heading, a wrapping body, and the shared spacing |

Both entries join the design system's reference page. They show a section with and without an icon, a group that wraps when narrow, and a hidden entry.

### Slots and migration

A `slot` node names a block of existing HTML, such as `legacy:setpanel-config`. The renderer places the block unchanged inside the group. A screen can then migrate one section at a time.

The Secrets and Debug sections move first because they are small. The Config section moves last because it holds the largest form.

Once a section has a replacement, the item deletes its legacy block from `serve.html.j2`. The layout file then covers the whole screen.

### Panel defaults

The default arrangement of the movable panels is a tree of splits and panels in `serve.author.mjs`. That tree moves into the layout file as a `tiles` node whose leaves name panels.

The arrangement a user saved in `localStorage` stays unchanged. A user's own layout survives the move.

### Out of scope

- **A visual editor.** People edit the file as text.
- **Layout per user.** The server reads the file at start. An edit takes effect after a restart, like a template edit today.
- **Logic in the file.** The file holds no expressions, loops, or data fetching. A handler or a predicate holds any logic.
- **Run behavior.** The item changes the interface alone.

### Prime directives

The item adds no Large Language Model (LLM) call and changes no verdict. It reads no per-app setting. The server validates the layout file as data, and the deterministic core of `run` stays unchanged.

### Documentation and tests

`docs/web-ui.md` and `docs/ja/web-ui.md` gain a section on the layout file. The section explains the levels and how to move a group.

The tests change in three ways:

- A schema test validates the file and checks that every `use` names a catalog entry.
- A Node.js test renders each screen and checks the registries against the file.
- The `tests/serve/` tests that read test ids from the page's HTML read them from the rendered layout.

The `demos/serve-ui/` scenarios keep their selectors, because nodes keep their test ids.

## Alternatives considered

| Alternative | Why not |
|---|---|
| Render the file on the server with Jinja macros | The catalog's render functions are JavaScript, so Jinja would duplicate every component. A macro cannot bind a handler. |
| Use JSON for the file | JSON has no comments. A reason beside a value helps the next editor. The server converts YAML to JSON for the browser anyway. |
| Adopt a component framework with its own templates | BE-0553 chose no build step and no dependency. A framework would add both for a gain the layout file already gives. |
| Put handler code inside the file | Code in a data file cannot be validated by name. A reviewer cannot tell data from logic. The registries keep the file inert. |
| Keep hand-written HTML and derive spacing from data attributes | It fixes spacing alone. It cannot reorder sections or bind a handler. It is what the class-name rules do today. |

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Catalog entries for `section` and `group`, with their states on the reference page.
- [x] Layout file format, its schema check, and the server's load and validation at start.
- [x] Renderer `serve.layout.mjs`, with event delegation for bindings and the slot node.
- [x] Action and predicate registries, and the node-run test that compares them with the file.
- [ ] Settings screen moved onto the layout file, section by section, through slots.
- [ ] Admin and Insights screens moved onto the layout file.
- [ ] Default panel arrangement moved into the layout file as a `tiles` node.
- [ ] Tests and documentation: `tests/serve/`, `demos/serve-ui/`, `docs/web-ui.md`, and `docs/ja/web-ui.md`.

Log:

- 2026-12-05: Added the catalog entries, `serve.layout.yaml`, `serve.layout.mjs`, the server's start-time validation (`bajutsu/serve/layout.py`, a Python check of the file's shape rather than a separate JSON Schema document), and the registries. Settings (Secrets and Debug), Admin (Server), and the Insights list entries now render from the file; the other blocks are slots. No production action is registered yet, because the existing handlers still bind by id in their own modules. The Settings, Admin, Insights, panel-defaults, and `demos/serve-ui/` boxes stay open until the remaining slots migrate and the demos are re-run on a device.

## References

- [BE-0553](../BE-0553-serve-web-ui-design-system/BE-0553-serve-web-ui-design-system.md): the design system and the component catalog that this item extends.
- [BE-0556](../BE-0556-serve-web-ui-settings-admin-screens/BE-0556-serve-web-ui-settings-admin-screens.md): the Settings and Admin screens that move first.
- [BE-0559](../BE-0559-serve-web-ui-flat-redesign/BE-0559-serve-web-ui-flat-redesign.md): the frame that the screens render inside.
- [BE-0072](../BE-0072-responsive-web-ui/BE-0072-responsive-web-ui.md) and [BE-0263](../BE-0263-serve-author-tiling-layout/BE-0263-serve-author-tiling-layout.md): the tiling layout whose defaults move into the file.
- [BE-0247](../BE-0247-serve-frontend-es-modules/BE-0247-serve-frontend-es-modules.md): the ES-module structure that the renderer joins.
- [`docs/web-ui.md`](../../docs/web-ui.md): the current description of the web interface.
