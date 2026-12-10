**English** · [日本語](BE-0525-web-css-selector-escape-hatch-ja.md)

# BE-0525 — Add a web-only CSS selector as an audited last-resort escape hatch

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0525](BE-0525-web-css-selector-escape-hatch.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0525") |
| Implementing PR | [#2680](https://github.com/bajutsu-e2e/bajutsu/pull/2680) |
| Topic | Scenario authoring features |
<!-- /BE-METADATA -->

## Introduction

This item adds a `css` selector field that a web scenario can use when no `id`, `label`, or role reaches the element. An author writes `tap: { css: ".date-picker__day[aria-label='15']" }`. The runner finds the element with a standard Cascading Style Sheets (CSS) selector.

The field is an escape hatch, not a peer of `id`. It follows the ambiguity rule: zero matches or two or more matches fail the step, and the reason reports the count. The audit grades every `css` selector as fragile and lists it in its report. The documentation steers authors to `id` first.

The field works in three point actions alone: `tap`, `doubleTap`, and `longPress`. Assertions and waits cannot use it, so `css` never picks the element an assertion checks. It can fail a run only when its target is missing, ambiguous, or covered.

A backend that does not advertise the `cssSelector` capability rejects the field in preflight, before a device is leased. In this item, the web backend alone advertises it.

## Motivation

Some elements cannot take a `data-testid` or an HTML `id`. A third-party date picker, a map, a chart, or a rich-text editor renders its own markup. Icon-only buttons often carry no accessible name. In these cases the author has no selector today, and the scenario stops at that step.

Teams that move tests from another tool hold the same gap. Their scenarios already name elements by CSS, and rewriting each one into an id comes before the first run.

The outcome a reader can check after the change: a scenario can tap an element inside a third-party component with no change to the app. Running `bajutsu audit` on that scenario then counts the `css` selector as fragile, so the team can track how many remain and retire them over time.

The field conflicts with the id-first policy, which is why it sits in its own item. The conflict is contained by making the cost visible. The audit counts each use, the docs discourage it, and a match that is not unique still fails.

## Detailed design

**Schema.** `Selector` gains a `css` string. It stands alone: combining it with `id`, `label`, `traits`, `value`, or `within` fails validation, because the intersection of two query languages has no clear meaning. `index` is rejected too, since nth-of-many is the pattern the audit already calls fragile. A bare `css` is the single condition.

**Where `css` is accepted.** The runner resolves most selectors against the element snapshot through the shared matcher (`base.matches`). That snapshot holds semantic nodes alone, so the matcher cannot evaluate CSS. A `css` selector is accepted in `tap`, `doubleTap`, and `longPress`, which the driver resolves to one point. The check is an allow-list: a `css` key anywhere else fails at load time, naming the step and the field. That covers every other action's selector (`type`, `scroll`, `swipe`, `drag`, `selectOption`, and the rest), every assertion, `wait`, `if`, `forEach`, `extract`, `within`, and every config selector such as `startWhen`. `base.matches` also raises a `SelectorError` subclass when it meets a `css` key, so a path this list misses fails instead of matching every element.

**Standard CSS alone.** The driver resolves the field with the page's own `querySelectorAll`, so only standard CSS can run. Playwright's extensions (`:has-text`, `text=`, `>>`, `xpath=`) fail at load time with a message naming the construct. A selector the browser rejects as invalid fails the step with the browser's reason.

**Resolution.** The driver returns the matched elements' count and the first rectangle. It counts only elements that are not `display: none` and not `visibility: hidden`, as in the element query's filter, and, stricter than that filter, whose width and height are both above zero, so the count matches Playwright's `visible` (see Code generation). A hidden copy then neither makes a match ambiguous nor becomes the target. A single match proceeds. Two or more fail the step at once, and zero keeps the poll below running until its timeout. Either failure reason carries the count and the selector text. A `css` match need not appear in the element query's listing, since the query lists only semantic nodes. The tap path therefore acts on the matched element's rectangle through the [BE-0349](../BE-0349-tap-target-hittability-check/BE-0349-tap-target-hittability-check.md) hit check, which compares the hit against the matched node itself (`target.contains(hit)`) in the same page script that resolved it. It does not use the rect-and-label fallback that an element without an `identifier` uses today, because an icon-only target has no label and the rect alone would accept an overlay sized exactly to it. The runner's tap recovery (`_tap_with_recovery` in `bajutsu/common/orchestrator/actions/handlers/gestures.py`) re-resolves its target through the element snapshot, so it does not run for a `css` selector. The bounded poll takes its place, as the next paragraph describes.

**Waiting for the target.** A `wait` cannot name a `css` target, so the tap waits for its own target. The driver re-runs the search until exactly one visible element matches and that element passes the [BE-0349](../BE-0349-tap-target-hittability-check/BE-0349-tap-target-hittability-check.md) hit check, or until a bounded timeout passes. A cover that is still animating out, such as a toast, delays the tap instead of failing it, the way the scroll-and-retry recovery does for an `id` tap. The step sets the bound with an optional `timeout`, in seconds, which defaults to 10 and is capped at 60. `timeout` is a `Selector` field, because `tap` and `doubleTap` are a `Selector` themselves and `longPress` carries one as `sel`. The schema accepts it only alongside `css`, and `Selector._non_empty` does not count it as a condition, so `tap: { timeout: 5 }` fails validation. `timeout` stays out of `base.Selector`, so no backend's matcher and no audit description sees it. `as_selector()` drops it. The runner reads it from the scenario model and passes it as a keyword argument, `timeout: float | None = None`, on `Driver.tap`, `Driver.double_tap`, and `Driver.long_press`. This is a signature change across the protocol, so every backend accepts the argument. Only the web driver uses it. The other backends never receive a `css` selector, because preflight rejects it, so they ignore the argument. Zero matches keep the poll going, since the target may not have rendered yet. Two or more visible matches fail the step at once, as the ambiguity rule requires. When the timeout passes, the step fails with the count from the last search, or with `ElementNotTappable` naming the last cover when one match stayed covered. This is a condition wait, so an author never needs a `sleep` before a `css` tap.

**Scope of the search.** `querySelectorAll` does not enter a shadow root or an `<iframe>`. The first version searches the top document only. A selector that needs either fails with zero matches, and the docs say so.

**Capability and preflight.** A new `cssSelector` capability follows the pattern [BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion.md) set for `elementAttribute`. Only the web backend advertises it. A scenario that uses `css` on iOS or Android fails in preflight, naming the platform. The gate keys on the capability, not on the platform. A WebView context on iOS or Android also has a DOM ([BE-0037](../BE-0037-webview-hybrid-support/BE-0037-webview-hybrid-support.md)), but this item leaves it out of scope. Making that context advertise `cssSelector` later is an additive change to the capability set, with no change to the gate.

**Audit.** The tier function places any selector with `css` in the fragile tier, the tier that `index` already uses. The audit report adds a count of `css` uses per scenario.

**Code generation.** The Playwright generator emits `page.locator(<css>).filter({ visible: true })`. It writes the selector text through the same single-quoted string-literal escaper the other locators use (`_ts` in `bajutsu/codegen/playwright.py`), not raw. An author's selector often carries a `'`, as in `[aria-label='15']`, and the gate never parses generated test output. The `.filter({ visible: true })` keeps a hidden copy from tripping Playwright's strict mode, which counts hidden matches the runner skips. Two differences separate the generated locator from the runner, and this item closes the second. Playwright's CSS engine reaches into open shadow roots and the runner's does not, so the generated locator can match more elements. Playwright's `visible` also requires a non-empty bounding box, with width and height both above zero, while the element query drops an element when both are zero. To close that second gap, the `css` resolution requires width and height both above zero for its own count, so the runner and the emitted locator agree on what is visible. The docs state the shadow-root difference. The XCUITest and UI Automator generators raise, in line with the fail-loudly rule.

| Unit | Contents |
|---|---|
| 1 | `css` field, exclusivity checks, accepted positions, load-time rejection of extensions, a `SelectorError` subclass raised in `base.matches` |
| 2 | Driver protocol keyword `timeout` on the three point actions, driver resolution with a bounded poll, count in the failure reason, hit check inside the poll against the matched node |
| 3 | Capability and preflight |
| 4 | Audit tier and per-scenario count |
| 5 | Playwright code generation and the raise on other platforms |
| 6 | Fast-suite tests (exclusivity and allow-list rejection, the `timeout` rules, the `base.matches` raise, the preflight gate, the audit tier and count, the emitted locator), tests in real Chromium for the poll and the hit check, and docs in English and Japanese |

## Alternatives considered

- **Add `data-testid` to the product.** The best answer when the team owns the markup. A third-party component does not allow it.
- **Select by `label` or `traits`.** These miss icon-only buttons, and they collide on repeated names.
- **Allow Playwright's selector engine in full.** `:has-text`, `text=`, and `xpath=` would let a scenario depend on visible text and structure that the run's determinism audit cannot grade. Standard CSS keeps the surface small.
- **Accept `css` in every selector position.** Assertions and waits would need a driver-side resolve path that every selector consumer routes through. That change reaches the backend-agnostic core for a field meant as a last resort. It would also let a fragile selector decide a verdict.
- **Allow XPath.** It breaks on small layout changes, and CSS covers most cases.
- **Merge this with the HTML `id` item.** The two have different risk. The `id` list is a config choice that keeps the id-first policy. The `css` field adds a fragile path. Separate items let a reviewer accept one and defer the other.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] `css` field, exclusivity checks, accepted positions, load-time rejection of extensions, a `SelectorError` subclass raised in `base.matches`
- [x] Driver protocol keyword `timeout` on the three point actions, driver resolution with a bounded poll, count in the failure reason, hit check inside the poll against the matched node
- [x] Capability and preflight
- [x] Audit tier and per-scenario count
- [x] Playwright code generation and the raise on other platforms
- [x] Fast-suite tests, tests in real Chromium for the poll and the hit check, and docs in English and Japanese

Log:

- Proposed.
- [#2680](https://github.com/bajutsu-e2e/bajutsu/pull/2680), 2026-12-01: Shipped all six units in one change. The change departs from the design text in four
  places, to fit today's tree:
  - The allow-list is a type. A new `PointSelector` subclass carries `css` and `timeout` for the
    three point actions. The plain `Selector` refuses both keys, so a new action or assertion refuses
    `css` with no list to update.
  - The runner passes `timeout=` to the driver for a `css` selector alone. The schema allows
    `timeout` beside `css` alone, and a snapshot selector keeps its old call.
  - The load-time check refuses more Playwright syntax than the four named constructs. It covers the
    `css=`, `id=`, and `internal:` engines, a leading `//`, and pseudo-classes such as `:visible`.
    The check skips quoted attribute values.
  - A target whose center sits outside the viewport fails the step. The existing check for an `id`
    tap counts that case as hit. A click there lands on nothing, and no `scroll` step can name a
    `css` target. The message names the miss: a cover, `pointer-events: none`, or the viewport.

## References

- [BE-0037](../BE-0037-webview-hybrid-support/BE-0037-webview-hybrid-support.md): the WebView item, whose design mentions CSS selectors while its grammar stays `id` / `label` / `traits`.
- [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md): the determinism audit that grades selector stability.
- [BE-0349](../BE-0349-tap-target-hittability-check/BE-0349-tap-target-hittability-check.md): the tappability check that the tap path reuses.
- [BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion.md): the precedent for a web-only feature behind a capability and a preflight requirement.
- Sibling item `web-html-id-attribute-selector`: the config-selected id attributes, which should be tried before this field.
- `bajutsu/analysis/audit/_functions.py`: `_tier`, the stability ladder.
