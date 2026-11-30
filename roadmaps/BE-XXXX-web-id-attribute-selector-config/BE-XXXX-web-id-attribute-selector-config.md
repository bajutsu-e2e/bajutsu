**English** · [日本語](BE-XXXX-web-id-attribute-selector-config-ja.md)

# BE-XXXX — Let a web target choose which HTML attribute counts as an element id

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-web-id-attribute-selector-config.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| Topic | Scenario authoring features |
<!-- /BE-METADATA -->

## Introduction

This item lets a web target choose which HyperText Markup Language (HTML) attributes count as an element id. A target lists the attributes in priority order, for example `idAttributes: [data-testid, id]`. The selector `id: foo` then matches an element whose first present listed attribute equals `foo`.

The default stays `[data-testid]`, so no existing scenario changes. The ambiguity rule does not change: a selector that matches zero elements or two or more fails the step.

## Motivation

The web backend reads only `data-testid` as an element id. A page that lacks it exposes elements by role and accessible name alone. A scenario author then has no stable handle on a form field, a container, or an icon button with no accessible name.

Most pages already carry `id` attributes. The HTML specification requires an `id` to be unique within a document, which suits a tool that fails on ambiguity. Which attribute serves as the id differs per application, so the choice belongs in the target's config (prime directive 3). The rule that an id is the preferred selector stays intact.

The observable outcome is this. A scenario can tap and assert elements that carry only an `id` attribute, after one config line and with no change to the app. Today the same scenario fails with no matching element. A web demo page whose elements have no `data-testid` will prove it in the web end-to-end (E2E) lane. A negative check will confirm that the scenario fails when the config line is removed.

## Detailed design

### Config

The web target gains an optional ordered list of attribute names.

```yaml
targets:
  web:
    platform: web
    selectors:
      idAttributes: [data-testid, id]   # default: [data-testid]
```

Each entry is an HTML attribute name. An empty list or a repeated name fails at config load.

### Element collection and identifier

The page query takes the list as an input. It collects every element that carries a listed attribute, besides the buttons, links, form fields, and ARIA-role elements it collects now. Each element's `identifier` is the value of the first listed attribute the element has.

An element that the query collects only because it carries a listed attribute, and that owns no text of its own, gets no label. An example is `<div id="save-row">` wrapping a button. An element that owns text, such as `<h1 id="title">Welcome</h1>`, keeps the label and `staticText` trait it has today and only gains the identifier. Its inner text would otherwise duplicate the label of the button inside it, and a `label: Save` selector that passes today would become ambiguous after the config line is added. A unit test covers both cases.

The list reaches both the page query and the walk over each iframe. The attribute variant of the query (BE-0466) derives from the same source and takes the list too. The WebView bridge in BajutsuKit mirrors the query by hand, and keeps the default `[data-testid]`. The test that pins that mirror is updated rather than broken.

The normalized `Element` keeps a single `identifier`, so the runner, the assertions, and the other backends see no change. An element that carries both `data-testid="a"` and `id="b"` is matched by `id: a` and not by `id: b`. Two different elements that resolve to the same identifier make the selector ambiguous, and the step fails.

### Hit test and cover naming

The tappability check (BE-0349) finds the element under a point with `closest('[data-testid="…"]')`. The check also names a covering element by `data-testid`, or else by tag and `id`. Both read the configured list, so a tap on an `id`-only element is not reported as covered by itself.

### Codegen

The Playwright codegen emitter writes `getByTestId` for an id today. Whenever the list differs from the default `[data-testid]`, `getByTestId` no longer names the right attribute. With several entries, the emitter also cannot know which attribute matched at run time. The emitter therefore takes the list as a new input and emits a locator that accepts any listed attribute, such as `[data-testid="x"], [id="x"]`. The generated test differs from the run only for an element that carries two listed attributes with different values.

### Documentation and tests

`docs/` and its Japanese mirror describe the key and state that `id` attributes can be generated and unstable. A unit test covers the identifier rule and the ambiguity case. A demo scenario and its negative check cover the end-to-end outcome. The determinism audit keeps grading an `id` selector as stable, so it cannot tell a hand-written `id` from a generated one.

## Alternatives considered

- **Add `data-testid` to the product.** This is the best option, but it cannot reach third-party widgets or screens the team cannot edit.
- **Select by `label` or `traits`.** An element with no accessible name, or a row among identical names, becomes ambiguous.
- **Let an element carry several identifiers.** A matching `id: b` on the element above would be convenient. The change adds a list to the shared `Element` and touches every backend, for a rare case.
- **Hard-code `id` as a second fallback.** This changes behavior for every existing web scenario. The id of a page that never meant it as a handle could then make a selector ambiguous.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] Config key `idAttributes` with load-time validation
- [ ] Page query, iframe walk, and attribute query collect and name elements by the configured attributes, with the WebView mirror and its sync test kept in step
- [ ] Hit test and cover naming read the configured list
- [ ] Playwright codegen emits a locator for the list
- [ ] Docs in both languages, unit tests, and a demo scenario with a negative check

## References

- [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md): the web backend and its `data-testid` convention.
- [BE-0349](../BE-0349-tap-target-hittability-check/BE-0349-tap-target-hittability-check.md): the tappability check that reads the identifier.
- [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md): the audit that grades selectors.
- The sibling item that adds a web-only CSS selector escape hatch.
