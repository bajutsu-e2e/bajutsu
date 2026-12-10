**English** · [日本語](BE-0543-web-id-attribute-selector-config-ja.md)

# BE-0543 — Let a web target choose which HTML attribute counts as an element id

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0543](BE-0543-web-id-attribute-selector-config.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0543") |
| Implementing PR | [#2710](https://github.com/bajutsu-e2e/bajutsu/pull/2710) |
| Topic | Scenario authoring features |
| Related | [BE-0526](../BE-0526-web-html-id-attribute-selector/BE-0526-web-html-id-attribute-selector.md) |
<!-- /BE-METADATA -->

## Introduction

This item lets a web target choose which HyperText Markup Language (HTML) attributes act as an id.
A target lists the attributes in priority order, for example `idAttributes: [data-testid, id]`.
Take the selector `id: foo`.
It matches an element whose first present listed attribute equals `foo`.

The default stays `[data-testid]`, so no existing scenario changes.
The ambiguity rule does not change.
A selector that matches zero elements, or two or more, stops the step with an error.

## Motivation

The web backend reads `data-testid` and no other attribute as an element id.
A page that lacks it exposes elements by role and accessible name alone.
Role here means an Accessible Rich Internet Applications (ARIA) role or the tag name.
A scenario author then has no stable handle on a form field or a container.
The same holds for an icon button with no accessible name.

Most pages already carry `id` attributes.
The HTML specification requires an `id` to be unique within a document.
That property suits a tool that stops on ambiguity.
Each application picks its own id attribute.
Hence the choice belongs in the target's config (prime directive 3).
The rule that an id is the preferred selector stays intact.

The observable outcome is this.
A scenario can tap and assert elements that carry an `id` attribute and no `data-testid`.
It takes one config line and no change to the app.
Today the same scenario finds no matching element.
A web demo page whose elements have no `data-testid` will prove it.
It runs in the web end-to-end (E2E) lane.
A negative check will confirm that the scenario stops passing without the config line.

## Detailed design

### Config

The web target gains an optional ordered list of attribute names.
The key sits in the web `driver` group, beside `headless`.
That group holds web settings, so a target on another platform refuses the key as unknown.

```yaml
targets:
  web:
    platform: web
    driver:
      idAttributes: [data-testid, id]   # default: [data-testid]
```

Each entry is an HTML attribute name.
Config load refuses an empty list or a repeated name.
Names that differ in letter case alone count as a repeat, as in HTML.
It also refuses a name outside the pattern `[A-Za-z_][A-Za-z0-9_-]*`.
The page query splices each name into a CSS selector.
Some characters would break that selector inside the page.
Examples are brackets, quotes, and spaces.
A colon and a dot do the same.
Every query of the run would then fail, in place of the config load.

### Element collection and identifier

The page query takes the list as an input.
It collects every element that carries a listed attribute.
It also keeps collecting buttons, links, form fields, and elements with an ARIA role.
Each element's `identifier` is the value of the first listed attribute the element has.

An element can enter the query through an added attribute alone.
An added attribute is any listed attribute beyond the default `data-testid`.
Such an element keeps a label where today's query already reports it as a text element.
An example is `<h1 id="title">Welcome</h1>`, which keeps its label and `staticText` trait.
Any other such element gains the identifier and no label.
Two examples are `<div id="save-row">` around a button and `<span id="s">Save</span>` inside one.
Either would otherwise repeat the button's label `Save`.
A `label: Save` selector that passes today would then turn ambiguous after the config change.
The rule covers the added attributes alone, so labels under the default list stay as they are today.
The text walk also keeps finding a text element's tagged ancestor with today's selector.
Hence an element that enters through an added attribute alone never becomes that ancestor.
Take `<div data-testid="row"><div id="inner"><p>Save</p></div></div>`.
Today the `<p>` repeats the row's label and stays out of the snapshot.
With `#inner` as that ancestor, the `<p>` would appear as a second `Save`.
A unit test covers each case and the default.

The list reaches both the page query and the walk over each iframe.
The query's parameter defaults to `['data-testid']`.
Hence a caller that passes nothing behaves as it does today.
The attribute variant of the query ([BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion.md)) derives from the same source and takes the list too.
Its derivation is `ATTRIBUTE_QUERY_JS`.
That derivation and its guarding assertion change with the new function head.

The WebView bridge in BajutsuKit mirrors the query by hand and evaluates it with no argument.
The mirror copies the new query, and the default keeps the bridge on `[data-testid]`.
We update the test that pins the mirror, so it keeps passing.

The normalized `Element` keeps a single `identifier`.
The runner, the assertions, and the other backends see no change.
Take an element that carries both `data-testid="a"` and `id="b"`.
The selector `id: a` matches it, and `id: b` does not.
Two different elements may resolve to the same identifier.
The selector is then ambiguous, and the step stops with an error.

### Hit test and cover naming

The tappability check ([BE-0349](../BE-0349-tap-target-hittability-check/BE-0349-tap-target-hittability-check.md)) finds the element under a point.
It uses `closest('[data-testid="…"]')` to do so.
The check also names a covering element by `data-testid`, or else by tag and `id`.
Both read the configured list.
Hence a tap on an element that has an `id` alone does not report that element as its own cover.

### Codegen

The Playwright codegen emitter writes `getByTestId` for an id today.
A list that differs from `[data-testid]` makes `getByTestId` name the wrong attribute.
With two or more entries, the emitter also cannot know which attribute matched at run time.
Hence the emitter takes the list as a new input.
With the default list, it keeps emitting `getByTestId` as today.
The next sentences apply to any other list.
It emits a locator that accepts any listed attribute, such as `[data-testid="x"], [id="x"]`.
The whole CSS string passes through the TypeScript string escape, after the attribute value escape.
Today `getByTestId` escapes an id, but the `page.locator` path leaves an apostrophe as is.
Without the escape, an id with an apostrophe would produce a file that does not parse.
The generated test can differ from the run in one case.
That case is an element that carries two listed attributes with different values.
The `idMatches` path writes a `data-testid` attribute selector today, so it takes the list too.
It emits one attribute selector per listed attribute, joined by commas.

### Documentation and tests

`docs/` and its mirror under `docs/ja/` describe the key.
They also state that tools can generate unstable `id` values.
A unit test covers the identifier rule and the ambiguity case.
A demo scenario and its negative check cover the end-to-end outcome.
The determinism audit cannot tell a hand-written `id` from a generated one.
It keeps grading every `id` selector as stable.

## Alternatives considered

- **Add `data-testid` to the product.**

  This is the best option.
  It cannot reach third-party widgets or screens the team cannot edit.
- **Select by `label` or `traits`.**

  An element with no accessible name, or a row among identical names, becomes ambiguous.
- **Let an element carry two or more identifiers.**

  A matching `id: b` on the element above would be convenient.
  The change adds a list to the shared `Element` and touches every backend, for a rare case.
- **Hard-code `id` as a second fallback.**

  This changes behavior for every existing web scenario.
  Some pages never meant their `id` values as handles.
  Such a value could then make a selector ambiguous.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Config key `idAttributes` with load-time validation
- [x] Page query, iframe walk, and attribute query use the list, with the WebView mirror in step
- [x] Hit test and cover naming read the configured list
- [x] Playwright codegen emits a locator for the list, for both `id` and `idMatches`
- [x] Docs in both languages, unit tests, and a demo scenario with a negative check

Log:

- [#2710](https://github.com/bajutsu-e2e/bajutsu/pull/2710), 2026-12-02: All five units landed. The item adds `driver.idAttributes` with load-time
  validation. The page query reads the list, and so do the iframe walk and the attribute query. The
  hit test, the cover naming, and the Playwright codegen read it too.
  The WebView mirror, the docs in both languages, and a demo lane with a negative check came with it.
  Playwright passes `null` for an omitted argument, so the page scripts apply the default
  themselves.

## References

- [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md): the web backend and its `data-testid` convention.
- [BE-0349](../BE-0349-tap-target-hittability-check/BE-0349-tap-target-hittability-check.md): the tappability check that reads the identifier.
- [BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion.md): the attribute read whose query derives from the page query.
- [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md): the audit that grades selectors.
- The sibling item that adds a Cascading Style Sheets (CSS) selector escape hatch for web scenarios.
