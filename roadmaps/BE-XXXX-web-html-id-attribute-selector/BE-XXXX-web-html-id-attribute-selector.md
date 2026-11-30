**English** · [日本語](BE-XXXX-web-html-id-attribute-selector-ja.md)

# BE-XXXX — Match a web element by its HTML id attribute through a config-selected id attribute list

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-XXXX](BE-XXXX-web-html-id-attribute-selector.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Approved** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-XXXX") |
| Topic | Scenario authoring features |
<!-- /BE-METADATA -->

## Introduction

This item lets a web target choose which HyperText Markup Language (HTML) attributes the `id` selector reads. A target lists them in its config, as `subject.idAttributes: [data-testid, id]`. The default stays `[data-testid]`, so no existing config changes behavior.

With that list, `id: checkout` matches an element whose `data-testid` is `checkout` or whose HTML `id` is `checkout`. A scenario can then drive an app that never added `data-testid`, without any change to the app.

The ambiguity rule does not change. When two elements match, the step fails instead of tapping one of them.

## Motivation

A team that adds Bajutsu to an existing web app rarely has `data-testid` on every element. Adding it is a change to the product, which the tester often cannot make before the first scenario runs. The app does carry HTML `id` attributes, though, and the HTML standard requires each to be unique in a document. That uniqueness fits the rule that an ambiguous selector fails.

Today the web driver never reads the `id` attribute to find an element. It uses the attribute only to name an element that covers another one, in a failure message. An author who cannot add `data-testid` falls back to `label` or `traits`. Those two collide on repeated names and miss elements without an accessible name.

The outcome a reader can check after the change: a scenario that taps and asserts on an app with no `data-testid` attribute passes with `id:` selectors alone, once the target lists `id` under `idAttributes`.

This is a per-app difference, so it belongs in config (prime directive 3). The selector grammar, the runner, and the other platforms stay untouched.

## Detailed design

**Config.** `subject.idAttributes` is a list of attribute names, tried in order, with the default `[data-testid]`. The schema accepts the key on a web target alone. Another platform fails validation with the unknown-key error that lists the accepted fields. Each entry must be a valid HTML attribute name. An empty list or a duplicate is rejected at load time.

**Reading the identifier.** The in-page query that builds each element record computes `identifier` as the value of the first listed attribute that the element carries. The element record keeps its single `identifier` field, so the selector matcher, the audit, and the coverage report need no change. The Playwright driver derives a parameterized copy of `QUERY_JS` and passes the list to it, the way `ATTRIBUTE_QUERY_JS` is derived for BE-0466. Every walk the driver runs takes the list: the main query, the attribute-reading query (`ATTRIBUTE_QUERY_JS`), and both iframe walks in `bajutsu/common/drivers/playwright/_functions.py` (`_FRAME_QUERY_JS`, `_FRAME_ATTRIBUTE_QUERY_JS`). An `id` then resolves the same way in a tap, an `attribute` assertion, and an iframe. `QUERY_JS` and its BajutsuKit WebView mirror stay unchanged. The Playwright tap path's hit check (`_point_hits` in `bajutsu/common/drivers/playwright/playwright_driver.py`) finds the target by `[data-testid=…]` today. It must apply the same first-present rule the query does, so each listed attribute's clause excludes the attributes listed before it (`[id="x"]:not([data-testid])`), as the generated locator below does. Trying the attributes without that exclusion would accept an ancestor whose own identifier is an earlier attribute's different value, and report a covered tap as a hit. Omitting the later attributes altogether would instead report an element identified by `id` as covered.

**Which elements the query lists.** The query today lists elements that match `[data-testid]`, a control tag, or `[role]`. It reaches an element in one of two ways. A tagged element goes through the tagged branch of `QUERY_JS`, which reads `data-testid` into `identifier`, takes its tag or role as the trait, and skips none of the text-walk checks. An element that owns text but is not tagged goes through the text branch, which sets `text: true` (so `_to_element` normalizes its trait to `staticText`), applies the skips for a node inside a control and for a label that repeats its host's, and today hardcodes `identifier: null`. Widening the tagged selector `sel` with the listed attributes would move every id-carrying text element into the tagged branch. Its trait would become `span`, and a `<button aria-labelledby="l"><span id="l">Save</span></button>` would list the span too, so `label: Save` would turn ambiguous. The design adds no attribute to `sel`. It gives the text branch a third record shape instead: the text branch reads the first listed attribute that the element carries into `identifier`, and keeps `text: true`, so the `staticText` normalization and both skips still apply. No element changes branch, and the set of listed elements stays the same. The tagged branch, which already lists every element that matches a control tag or `[role]`, likewise reads the first listed attribute into `identifier` in place of `data-testid` alone. A `<span id="total">` with its own text is then addressable and keeps `staticText`, so opting in changes no `traits` match. The button case lists the button alone, and `label: Save` stays unique. A container that carries an `id` but owns no text, such as `<div id="actions"><button>Save</button></div>`, stays unlisted. Listing it would give it its descendants' text as a label, so an existing `label: Save` would turn ambiguous.

**Both attributes on one element.** An element that carries two listed attributes with different values has the first one as its identifier. The second value does not match. This keeps `identifier` a single value. A scenario that needs the second value lists the attributes in the other order.

**Recording the source.** Each element record gains `identifierSource`, the name of the attribute that supplied `identifier`. The field is `NotRequired` on the `Element` TypedDict, the way `crossOriginFrame` is, so a backend that has one convention, such as iOS or Android, leaves it unset. Two consumers need the source, because an HTML `id` is not a `data-testid`.

- `doctor.score` computes `id_coverage` and `namespace_conformance` without the ids whose `identifierSource` names an attribute other than `data-testid`. An id with no `identifierSource` counts as before. An actionable element whose id is excluded stays in `actionable` and counts as missing an id, so it lowers `with_id`, appears in `missing_id`, and is not dropped the way a cross-origin element is. The score keeps measuring `data-testid` adoption against the `idCoverageOk` and `idCoverageFail` thresholds, and an HTML `id` such as `checkout` never counts as off-namespace. `duplicates` still counts every identifier, because a repeated identifier makes a selector ambiguous whatever its source.
- The static `audit` grades from the scenario alone, so it cannot know which attribute an `id` will match, and it keeps grading `id` as stable. On a web target with a non-default list, the step runner takes one `driver.query()` before the action and re-resolves the action's selectors against it with `base.resolve_unique`. It records, per selector, the `identifierSource` of the matched element in a new `StepOutcome` map that the manifest carries. This bookkeeping resolve is evidence alone. It skips a selector that carries `css`, which the shared matcher refuses (sibling item `web-css-selector-escape-hatch`) and which has no `identifierSource` to record. It swallows `SelectorError` and records no source for that selector, the way the attribute reads return a `SelectorError` instead of raising it, so it never fails a step that the action itself would pass. The snapshot is a different instant from the one the action resolves against, so the recorded source describes the element at that instant, which can differ from the one tapped. The Driver protocol is unchanged, and other targets pay no extra query. Assertions already resolve through `_resolve_one`, so `AssertionResult` gains the source from there. `RepeatReport` gains a `findings` list. `audit --repeat` adds a `moderate-selector` finding to it for each `id` selector that resolved through an attribute other than `data-testid`. A framework can regenerate a DOM `id` such as `:r3:` on any release. The finding sits apart from the deterministic or flaky verdict: `repeat_diff` fills it on its early deterministic returns too, and the source map stays out of the step signature, so a source difference never counts as a divergence. The docs state that the static grade does not see this.

**Ambiguity.** Two elements that match one `id`, such as one by `data-testid` and one by `id`, fail the step as ambiguous. The failure reason already counts the matches.

**Authoring surfaces.** Coverage and the audit read identifiers from the same records, so they see the new ids with no change. The Playwright code generator receives the target's `idAttributes`. For `id` and `idMatches` it emits `page.locator()` over a comma-joined attribute selector, one entry per listed attribute (for example `[data-testid="checkout"], [id="checkout"]:not([data-testid])`). Each entry excludes the attributes listed before it, so the locator applies the same first-present rule as the runner. Each attribute value goes through `_css_attr_value`, and the finished comma-joined selector goes through `_ts`, so the argument of `page.locator()` is never raw author text. An id that carries a `"` or a `\` then still emits a locator that parses. With the default list it keeps `getByTestId`.

**Out of scope.** A CSS selector is a separate item, because it conflicts with the id-first policy and carries its own audit rules. Neither item needs the other.

| Unit | Contents |
|---|---|
| 1 | Config key, validation, default |
| 2 | Identifier computed from the list in both the tagged and the text branch (no element changes branch), hit check follows the list, in every walk, iframes included |
| 3 | Playwright code generator receives the list and emits an attribute locator, with escaping of the attribute values and the selector |
| 4 | Fast-suite tests for the config validation, the passing of the attribute list into the derived in-page queries (the first-present choice itself runs in the page, so the Chromium tests below cover it), the `identifierSource` scoring in `doctor`, the source finding in `audit --repeat`, and the generated locator. Tests in real Chromium: both attributes, ambiguity, an `id`-only element, trait unchanged for a text element with an `id`, a text-less container with an `id` left unlisted, a labelled span inside a button left unlisted, a `staticText` trait selector still resolving a `<span id>` with text, a hit on an ancestor with `data-testid="y" id="x"` reported as covered |
| 5 | `identifierSource` on `Element`, the pre-action re-resolve and its map on `StepOutcome`, the source on `AssertionResult`, `doctor` scoring by source, `findings` on `RepeatReport` |
| 6 | Docs in English and Japanese |

## Alternatives considered

- **Add `data-testid` to the product.** This is the best answer when the team owns the markup. It does not help a third-party component, or a screen that is frozen for the tester.
- **Always treat the HTML `id` as an id.** This is simpler, but it changes how every existing web scenario resolves. A page with a generated `id` would start to match selectors it never matched before. An opt-in list keeps current runs unchanged.
- **Select by `label` or `traits`.** These collide on repeated names and miss elements with no accessible name. They remain the right choice for elements that have a stable name.
- **A new selector field such as `htmlId`.** It would put a web-only word into the shared grammar. The config list keeps one grammar across platforms.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] Config key `subject.idAttributes`, its validation, and its default
- [ ] Identifier computed from the list in both the tagged and the text branch (no element changes branch), hit check follows the list, in every walk, iframes included
- [ ] Playwright code generator receives the list and emits an attribute locator, with escaping of the attribute values and the selector
- [ ] Fast-suite tests, and tests in real Chromium
- [ ] `identifierSource` on `Element`, `StepOutcome`, and `AssertionResult`; `doctor` scoring by source; `findings` on `RepeatReport`
- [ ] Docs in English and Japanese

## References

- [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md): the web backend, which fixed `data-testid` as the id convention.
- Sibling item `web-css-selector-escape-hatch`: the CSS selector, split off because it conflicts with the id-first policy.
- `bajutsu/common/drivers/dom.py`: the in-page query that computes `identifier`.
- `bajutsu/common/config/schema/platform/_shared.py`: where `idNamespaces` is declared on the subject.
