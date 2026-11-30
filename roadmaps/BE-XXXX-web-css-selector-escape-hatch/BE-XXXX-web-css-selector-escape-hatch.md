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

This item adds a `css` selector field for web scenarios. The field holds one selector.
That selector uses standard Cascading Style Sheets (CSS) syntax.
An example is `css: ".date-picker__day[aria-label='15']"`.
The selector is an escape hatch of last resort.
A step that needs a single element fails unless the selector matches one element and no more.

The determinism audit counts every `css` selector as a fragile construct.
As a result, a team can track its number of uses.
A scenario that uses `css` on a platform other than web stops at preflight.
That happens before the run leases any device.

## Motivation

A web scenario can address an element by `id`, `label`, or `traits`.
Some elements offer none of the three.
Third-party date pickers, maps, charts, and editors are common cases.
Their inner elements carry no `data-testid` and no accessible name, and a team cannot add one.
A team that moves tests from another tool also carries CSS selectors.
Rewriting each into a test id before the first run slows the move.

The `id` selector stays the preferred way to address an element.
A test id survives a restyle, and a CSS selector does not.
For that reason, the escape hatch must stay visible and countable.
We accept `css` on the condition that the ambiguity rule and the audit keep it honest.

The observable outcome is this.
Take an element that has no id, label, or distinguishing role.
A scenario can operate it by one `css` selector, with no change to the app.
The audit report lists each `css` use as a fragile selector.
The count falls when a team replaces the selectors with ids.
A web demo scenario that drives an element with no id will pass in the web end-to-end (E2E) lane.

## Detailed design

### Grammar and validation

`css` is a string field of `Selector`.
A selector that carries `css` carries no other field, including `index`.
A CSS selector already says everything it needs to say.
The scenario loader enforces this rule.
The loader also refuses `css` anywhere inside a `within` scope.
The reason is that `within` resolves on the snapshot, which cannot read a CSS string.

```yaml
- tap: { css: ".date-picker__day[aria-label='15']" }
- wait: { for: { css: "#chart canvas" }, timeout: 10 }
- assert:
    - exists: { sel: { css: "#chart canvas" } }
```

### Resolution on the web backend

The web driver resolves every selector against a normalized snapshot.
The runner never parses CSS.
A `css` selector resolves inside the driver.
A new driver method runs the page's own `document.querySelectorAll` on the string.
The method returns each match as a normalized `Element`.
The same field rules as the page query build each one.
The method also applies the page query's visibility filter.
It drops an element with `display: none`, with `visibility: hidden`, or with a zero-size box.
A `wait` on a `css` selector then waits for a visible element, as it does for any other selector.
Hence the tap goes through the same coordinate path and hit test as any other element.

A new `cssSelector` capability marks the method, and the web backend alone advertises it.
The capability check turns a use on another platform into a preflight error.
That error arrives before the run leases any device.
The step reads the page's top-level document.
Shadow roots and every iframe, same-origin or cross-origin, are out of scope for this item.

An action step needs one match.
Zero matches, or two or more, stop the step with an error.
The error message names the CSS string and the number of matches.
The step never taps the first match.
An assertion that reads one element, such as `value` or `enabled`, follows the same rule.

The driver method itself returns every match.
An `exists` assertion with `negate` and a `count` assertion still read any match count.
A `wait` also keeps its present rule, which asks whether anything matches.

### Standard CSS only

The driver evaluates the string with the browser's own `querySelectorAll`.
It does not use Playwright's locator engine.
The browser refuses Playwright extensions such as `:has-text`, `text=`, and `>>`.
The error message names the string and the syntax error.
The method catches that error inside the page and raises a selector error.
A typo then fails the step, the same way a bad `navigate` address does (BE-0464).
It never reaches the browser-fault path, which would end the run as a device fault.
This item adds no CSS parser to the tool.

### Every place a selector appears

Steps, `wait`, and assertions all take the `Selector` type.
A step and a `wait` resolve `css` through the new driver method.

An assertion evaluator receives the polled elements and no driver.
Hence it never calls the driver during evaluation.
The runner instead resolves the `css` selectors of a block in one call.
That call runs beside every tree the runner polls.
The runner hands the matches to the evaluator, the way BE-0466 passes an `attribute` read.
Every `css` assertion in one block then judges one page state.
A test covers each of the three places.

Other places take a selector too, and some of them resolve it on the snapshot.
Examples are the `forEach`, `extract`, `scroll`, and `drag` steps.
A `wait` with `until: gone` is another.
The golden `SelectorRegion` mask and the `attribute` assertion are two more.
Each such place either routes `css` the same way, or the loader refuses `css` there.
The shared `matches` also raises on a `css` key, so a missed place stops with an error.
Today it ignores an unknown key, so a `css` selector there would match every element.

### Audit and report

The audit places a selector with `css` on the fragile tier.
The finding has its own kind, `css-selector`.
The audit report and its summary count the finding, so a team can track the number across runs.
The docs describe `css` as a last resort and point to `id`.

### Codegen

The Playwright codegen emitter renders a `css` selector as `page.locator(...)`.
It escapes the string for TypeScript.
Today the emitter has no branch for `css`.
Without one, it would write a `// TODO` that blames `idMatches`.
The XCUITest and UI Automator emitters raise `CodegenError` for `css` (BE-0297).
That error matches the preflight refusal on those platforms.
A unit test covers each emitter.

### Out of scope

The following are out of scope:

- XPath
- piercing the shadow Document Object Model (DOM)
- iframes
- `css` inside `within`
- `css` on iOS or Android

A WebView context (BE-0037) keeps its own selector grammar.

## Alternatives considered

- **XPath as well.** XPath expressions break with small markup changes, and CSS covers nearly every case.
- **Playwright's selector engine, with `:has-text` and `text=`.**

  The engine routes matching around the shared resolution core.
  The web backend avoids that on purpose.
- **Merge this with the `id` attribute config item.**

  That item is a config switch inside the existing id rule.
  This item adds a new selector kind and a policy exception.
  They differ in risk, and one can ship without the other.
- **Add `data-testid` to the product.**

  This is the best option, and the docs say so.
  It cannot reach third-party widgets.
- **Select by `label` or `traits`.**

  An element with no accessible name, or a row among identical names, stays ambiguous.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] `css` field, exclusivity rule, and the ban inside `within`
- [ ] `cssSelector` capability, preflight platform check, and the driver method on the web backend
- [ ] Routing through steps, `wait`, and assertions, with a test for each
- [ ] Routing or loader refusal at every other selector place, and a `css` guard in `matches`
- [ ] Audit finding `css-selector` in the fragile tier, counted in the report
- [ ] Codegen: Playwright locator for `css`, and a loud error in the other emitters
- [ ] Docs in both languages and a demo scenario

## References

- [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md): the web backend and its resolution through a normalized snapshot.
- [BE-0037](../BE-0037-webview-hybrid-support/BE-0037-webview-hybrid-support.md): the WebView design, whose selector grammar stays `id`, `label`, and `traits`.
- [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md): the audit that grades selectors.
- [BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion.md): the precedent for a driver method that the web backend alone offers.
- The sibling item that lets a web target choose which HTML attribute counts as an id.
