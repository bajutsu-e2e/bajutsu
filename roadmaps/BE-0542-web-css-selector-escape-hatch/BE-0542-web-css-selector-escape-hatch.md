**English** · [日本語](BE-0542-web-css-selector-escape-hatch-ja.md)

# BE-0542 — Add a CSS selector escape hatch for web scenarios that the determinism audit counts

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0542](BE-0542-web-css-selector-escape-hatch.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0542") |
| Implementing PR | [#2721](https://github.com/bajutsu-e2e/bajutsu/pull/2721) (units 1–3), [#2734](https://github.com/bajutsu-e2e/bajutsu/pull/2734) (units 4–8), [#3359](https://github.com/bajutsu-e2e/bajutsu/pull/3359) (fix: `css` inside `extract`) |
| Topic | Scenario authoring features |
<!-- /BE-METADATA -->

## Introduction

This item adds a `css` selector field for web scenarios. The field holds one selector.
That selector uses standard Cascading Style Sheets (CSS) syntax.
An example is `css: ".date-picker__day[aria-label='15']"`.
The selector is an escape hatch of last resort.
A step that needs a single element fails unless the selector matches one element and no more.

The determinism audit counts every `css` selector in a scenario as a fragile construct.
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
The loader also refuses `css` inside the `within` field of a selector.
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
The page query's field rules for a tagged element build each one.
`identifier` is the value of the first id attribute the element carries.
That attribute is `data-testid` by default, and the sibling item makes the list configurable.
`role` is the `role` attribute or the tag name.
`label` is `aria-label`, or else the element's rendered `innerText`.
The page query trims that text and cuts it to 200 characters, and so does this method.
The value and state fields follow the same rules.
The page query's collection filters do not apply.
Hence a `<canvas>` or a plain `<div>` that the page query never collects can still match.
Each match is a normalized `Element`.
Hence a tap uses the same coordinate path and hit test as for any other element.
The method also applies the page query's visibility filter.
It drops an element with `display: none`, with `visibility: hidden`, or with a zero-size box.
A `wait` on a `css` selector then waits for a visible element, as it does for any other selector.

A new `cssSelector` capability marks the method, and the web backend alone advertises it.
The capability check turns a use on another platform into a preflight error.
That error arrives before the run leases any device.
The check walks `setup`, `cleanup`, and `expect`.
It walks the steps and the bodies of `if` and `forEach`.
It also walks `web:` and `app:` blocks, and the conditions and recovery steps of `interrupts`.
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
A typo then fails the step, the same way a bad `navigate` address does ([BE-0464](../BE-0464-web-navigate-step/BE-0464-web-navigate-step.md)).
It never reaches the browser-fault path, which would end the run as a device fault.
This item adds no CSS parser to the tool.

### Every place a selector appears

Every place that takes a selector accepts `css`, apart from the `within` field of a selector.
Each one resolves it through the driver method, never on the snapshot.
Steps and `wait` call the method themselves.

An assertion evaluator receives the polled elements and no driver.
Hence it never calls the driver during evaluation.
The runner instead resolves the `css` selectors of a block in one call.
That call runs beside every tree the runner polls.
The runner hands the matches to the evaluator, the way [BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion.md) passes an `attribute` read.
Every `css` assertion other than `attribute` in one block then judges one page state.
Conditions of `if` and `interrupts` get their matches the same way.

Seven places need a rule of their own.

- `forEach` iterates over every match, as today, so zero matches runs no iteration.
  It calls the method once, before the first iteration.
  Each match still needs an identifier, because the `as` variable holds that identifier.
  The nested steps address the element by it, and no other handle reaches them.
  Hence `forEach` takes a `css` selector that narrows elements which already carry an identifier.
  A match without one stops the step with an error that names the CSS string.
- `extract` needs one match and reads the property from it.
  The method runs beside the tree that the step reads.
- `scroll` calls the method again after each scroll step, for `to` and for its own `within` field.
  No match for `to` means the loop keeps scrolling.
  Two or more stop the step with an error, and so does a `within` that lacks a single match.
- `drag` and a directional `swipe` with `on` need one match and take their end points from its frame.
- `wait` with `until: gone` calls the method on every poll and passes once nothing matches.
- A `SelectorRegion` mask in the `exclude` of `visual` resolves with the block's other matches.
  No match masks nothing, one match masks its frame, and two or more fail the assertion.
- For the `attribute` assertion, `read_attributes` resolves `css` in the page call that reads ([BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion.md)).
  It needs one match.

The config key `subject.startWhen` also takes a selector.
Today the readiness wait ignores a key it does not know and falls back to counting elements.
On web, the wait resolves `css` through the driver method and passes once something matches.
On any other platform, config load refuses `css` there.
Config load also refuses `css` in the `hooks.interrupts` of a target on such a platform.
The preflight reads the scenario alone, and [BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion.md) refuses `attribute` there for the same reason.

Tests cover steps, `wait`, and assertions.
They also cover `if` and `interrupts` conditions and the seven places.
Further tests cover `startWhen` on web and its refusal elsewhere.
The shared `matches` also raises on a `css` key, so a missed place stops with an error.
The error is a programming error, outside `SelectorError` and `ValueError`.
Some callers treat those two as a miss or a passing fault, which would hide the mistake.
Today it ignores an unknown key, so a `css` selector there would match every element.

### Audit and report

The audit places a selector with `css` on the fragile tier.
The finding has its own kind, `css-selector`.
Today the audit walks the steps and `expect` alone, and it skips some fields there.
The walk grows to cover `setup`, `cleanup`, and the conditions and recovery steps of `interrupts`.
It also covers the text editing steps, `selectOption`, and `web:` and `app:` blocks.
`visual.element` and the `exclude` masks of `visual` join the walk too.
The wider walk feeds the `css-selector` finding alone.
Grades of other selectors, the stability score, and the coverage map ([BE-0050](../BE-0050-e2e-coverage-map/BE-0050-e2e-coverage-map.md)) stay as today.
The audit reads no config, so a `css` in `subject.startWhen` stays outside the count.
The audit report and its summary count the finding, so a team can track the number across runs.
The docs describe `css` as a last resort and point to `id`.

### Codegen

The Playwright codegen emitter renders a `css` selector as `page.locator(...)`.
It escapes the string for TypeScript.
The generated test can differ from the run.
Playwright's CSS engine also reaches open shadow roots and counts hidden elements.
The docs state this difference.
Today the emitter has no branch for `css`.
Without one, it would write a `// TODO` that blames `idMatches`.
The XCUITest and UI Automator emitters write a labeled `// TODO` that names `css` as for the web alone.
They do the same today for `navigate` and `attribute`, which preflight also refuses off the web.
A unit test covers each emitter.

### Out of scope

The following are out of scope:

- XPath
- piercing the shadow Document Object Model (DOM)
- iframes
- `css` inside `within`
- `css` on iOS or Android

A WebView context ([BE-0037](../BE-0037-webview-hybrid-support/BE-0037-webview-hybrid-support.md)) keeps its own selector grammar.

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

- [x] `css` field, exclusivity rule, and the ban inside `within`
- [x] `cssSelector` capability, preflight platform check, and the driver method on the web backend
- [x] Routing through steps, `wait`, and assertions, with a test for each
- [x] Routing through the seven places with their own rules, and a `css` guard in `matches`
- [x] `subject.startWhen` on web, and config load refusal elsewhere, also for `hooks.interrupts`
- [x] Audit finding `css-selector` in the fragile tier, counted in the report
- [x] Codegen: Playwright locator for `css`, and a labeled `// TODO` in the other emitters
- [x] Docs in both languages and a demo scenario

Log:

- Proposed.
- [#2721](https://github.com/bajutsu-e2e/bajutsu/pull/2721), 2026-12-02: Shipped units 1–3. The change departs from the design text in three places, to fit the tree after [BE-0525](../BE-0525-web-css-selector-escape-hatch/BE-0525-web-css-selector-escape-hatch.md):
  - `ElementSelector` carries `css`, and [BE-0525](../BE-0525-web-css-selector-escape-hatch/BE-0525-web-css-selector-escape-hatch.md)'s `PointSelector` keeps only `timeout`. The plain `Selector` still refuses `css`, so a position takes it by declaring the type.
  - Point actions keep [BE-0525](../BE-0525-web-css-selector-escape-hatch/BE-0525-web-css-selector-escape-hatch.md)'s `timeout` and hit-checked poll. A `css` text target or `selectOption` / `pinch` / `rotate` reuses that poll.
  - "Visible" requires a width and a height above zero, which is [BE-0525](../BE-0525-web-css-selector-escape-hatch/BE-0525-web-css-selector-escape-hatch.md)'s rule and stricter than the element query's.
- [#2734](https://github.com/bajutsu-e2e/bajutsu/pull/2734), 2026-12-03: Shipped units 4–8, which completes the item. The change departs from the design text in four places:
  - `clear` also accepts `css`, since it is a text target like `delete`. `visual.element`, `setPickerValue`, `handleSystemAlert`, and the `web:` block `within` stay plain `Selector`.
  - `CssSelectorUnsupported` is a `RuntimeError`, outside `SelectorError` and `ValueError`.
  - The `fake` platform does not advertise `cssSelector`, so a `fake` target refuses `css` in `startWhen` and `hooks.interrupts` at config load.
  - One typed walk reports and counts every `css-selector` finding, instead of cancelling a second walk against the graded one, which could hide or repeat an occurrence.
- [#3359](https://github.com/bajutsu-e2e/bajutsu/pull/3359), 2026-12-28: Fixed two defects in `css` selectors inside `extract`, both committed after #2734's head and so never merged: the extract bound whatever the page held when queried again instead of the settled read, and `find_css` skipped the `extract` mapping, so preflight, config load, and codegen missed a `css` selector there.

## References

- [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md): the web backend and its resolution through a normalized snapshot.
- [BE-0037](../BE-0037-webview-hybrid-support/BE-0037-webview-hybrid-support.md): the WebView design, whose selector grammar stays `id`, `label`, and `traits`.
- [BE-0050](../BE-0050-e2e-coverage-map/BE-0050-e2e-coverage-map.md): the coverage map that shares the audit's selector walk.
- [BE-0464](../BE-0464-web-navigate-step/BE-0464-web-navigate-step.md): the precedent for a step error from a bad `navigate` address.
- [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md): the audit that grades selectors.
- [BE-0525](../BE-0525-web-css-selector-escape-hatch/BE-0525-web-css-selector-escape-hatch.md): the shipped `css` field for `tap` / `doubleTap` / `longPress`, which this item widens.
- [BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion.md): the precedent for a driver method that the web backend alone offers.
- The sibling item that lets a web target choose which HTML attribute counts as an id.
