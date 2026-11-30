**English** · [日本語](BE-XXXX-web-css-selector-escape-hatch-ja.md)

# BE-XXXX — Add a CSS selector escape hatch for web scenarios that the determinism audit counts

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-web-css-selector-escape-hatch.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| Topic | Scenario authoring features |
<!-- /BE-METADATA -->

## Introduction

This item adds a `css` selector field for web scenarios. The field holds one standard Cascading Style Sheets (CSS) selector, for example `css: ".date-picker__day[aria-label='15']"`. The selector is an escape hatch of last resort. The step fails unless the selector matches exactly one element.

The determinism audit counts every `css` selector as a fragile construct, so a team can track how many it uses. A scenario that uses `css` on a platform other than web fails at preflight, before any device is leased.

## Motivation

A web scenario can address an element by `id`, `label`, or `traits`. Some elements offer none of the three. Third-party date pickers, maps, charts, and editors render their inner elements without a `data-testid` or an accessible name, and a team cannot add one. A team that moves tests from another tool also carries CSS selectors, and rewriting each into a test id before the first run slows the move.

The `id` selector remains the preferred way to address an element, because a test id survives a restyle and a CSS selector does not. The escape hatch has to be visible and countable. We accept `css` on the terms that the ambiguity rule and the audit keep it honest.

The observable outcome is this. A scenario can operate an element that has no id, label, or distinguishing role, by one `css` selector and with no change to the app. The audit report lists each `css` use as a fragile selector, and the count falls when a team replaces the selectors with ids. A web demo scenario that drives an element with no id will pass in the web end-to-end (E2E) lane.

## Detailed design

### Grammar and validation

`css` is a string field of `Selector`. A selector that carries `css` carries no other field, including `index`, because a CSS selector already says everything it needs to say. The scenario loader enforces this rule. The loader also rejects `css` anywhere inside a `within` scope, because `within` resolves on the snapshot, where a CSS string cannot be evaluated.

```yaml
- tap: { css: ".date-picker__day[aria-label='15']" }
- wait: { for: { css: "#chart canvas" }, timeout: 10 }
- assert:
    - exists: { sel: { css: "#chart canvas" } }
```

### Resolution on the web backend

The web driver resolves every selector against a normalized snapshot, and the runner never parses CSS. A `css` selector resolves inside the driver. A new driver method returns the elements that the page's own `document.querySelectorAll` matches for the string. The method returns each match as a normalized `Element`, built by the same field rules as the page query. The tap therefore goes through the same coordinate path and hit test as any other element.

A new `cssSelector` capability marks the method. Only the web backend advertises it, and the capability check turns a use on another platform into a preflight failure before any device is leased. The step reads the page's top-level document. Shadow roots and every iframe, same-origin or cross-origin, are out of scope for this item.

Zero matches or two or more fail the step, and the failure reason names the CSS string and the number of matches. The step never taps the first match.

### Standard CSS only

The driver evaluates the string with the browser's own `querySelectorAll`, not with Playwright's locator engine. The browser rejects Playwright-only extensions such as `:has-text`, `text=`, and `>>`. The failure reason names the string and the syntax error. This item adds no CSS parser to the tool.

### Every place a selector appears

The `Selector` type is used by steps, by `wait`, and by assertions. Assertions resolve through the shared `find_all` on the snapshot and do not call the driver. The implementation routes `css` through the driver in all three places, and a test covers each one.

### Audit and report

The audit places a selector with `css` on the fragile tier, with its own finding kind `css-selector`. The audit report and its summary count the finding, so a team can track the number across runs. The docs describe `css` as a last resort and point to `id`.

### Codegen

The Playwright codegen emitter renders a `css` selector as `page.locator(...)`, with the string escaped for TypeScript. Today the emitter has no branch for `css`, so it would write a `// TODO` that blames `idMatches`. The XCUITest and UI Automator emitters raise `CodegenError` for `css` (BE-0297), which matches the preflight rejection on those platforms. A unit test covers each emitter.

### Out of scope

XPath, shadow-DOM piercing, iframes, `css` inside `within`, and `css` on iOS or Android are out of scope. A WebView context (BE-0037) keeps its own selector grammar.

## Alternatives considered

- **XPath as well.** It breaks easily, and CSS covers nearly every case.
- **Playwright's selector engine, with `:has-text` and `text=`.** The engine routes matching around the shared resolution core, which the web backend avoids on purpose.
- **Merge this with the `id` attribute config item.** That item is a config switch inside the existing id rule. This item adds a new selector kind and a policy exception. They differ in risk, and one can ship without the other.
- **Add `data-testid` to the product.** This is the best option, and the docs say so. It cannot reach third-party widgets.
- **Select by `label` or `traits`.** An element with no accessible name, or a row among identical names, stays ambiguous.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] `css` field, exclusivity rule, and the ban inside `within`
- [ ] `cssSelector` capability, preflight platform check, and the driver method on the web backend
- [ ] Routing through steps, `wait`, and assertions, with a test for each
- [ ] Audit finding `css-selector` in the fragile tier, counted in the report
- [ ] Codegen: Playwright locator for `css`, and loud failure in the other emitters
- [ ] Docs in both languages and a demo scenario

## References

- [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md): the web backend and its resolution through a normalized snapshot.
- [BE-0037](../BE-0037-webview-hybrid-support/BE-0037-webview-hybrid-support.md): the WebView design, whose selector grammar stays `id`, `label`, and `traits`.
- [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md): the audit that grades selectors.
- [BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion.md): the precedent for a web-only driver method behind a capability.
- The sibling item that lets a web target choose which HTML attribute counts as an id.
