**English** · [日本語](BE-0526-web-html-id-attribute-selector-ja.md)

# BE-0526 — Match a web element by the HTML id or data attribute that the selector names

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0526](BE-0526-web-html-id-attribute-selector.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Rejected** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0526") |
| Topic | Scenario authoring features |
| Superseded by | [BE-0543](../BE-0543-web-id-attribute-selector-config/BE-0543-web-id-attribute-selector-config.md) |
<!-- /BE-METADATA -->

## Introduction

> **Rejected — [BE-0543](../BE-0543-web-id-attribute-selector-config/BE-0543-web-id-attribute-selector-config.md) already lets a web target match an element by its HTML `id`.**
> [BE-0543](../BE-0543-web-id-attribute-selector-config/BE-0543-web-id-attribute-selector-config.md) shipped a target-level list, `driver.idAttributes`, that names the attributes a selector
> reads. A scenario on an app without `data-testid` now passes with one line of config. This item
> rejected that list as an alternative, and [BE-0543](../BE-0543-web-id-attribute-selector-config/BE-0543-web-id-attribute-selector-config.md) in turn rejected a second identifier for each
> element. A selector field on top of the list would give two ways to name the same attribute. The
> item waits on no blocker, so it is rejected rather than deferred.

This item adds an `idAttribute` field to the selector. Consider the web step below.

```yaml
- tap: { id: checkout, idAttribute: id }
```

The step matches the element with `checkout` as its HyperText Markup Language (HTML) `id`. A selector without the field keeps reading `data-testid` alone. No existing scenario changes behavior.

The field accepts the HTML `id` or a data attribute such as `data-qa` as its value. The ambiguity rule does not change. Two elements may carry the named attribute with the same value. The step then stops with an error and taps neither element.

The field works on the web alone. Preflight checks the field before a device lease begins. A backend without the new `idAttribute` capability turns the scenario away there. In this item, the web backend alone advertises the capability.

## Motivation

A team that adds Bajutsu to an existing web app seldom finds `data-testid` on every element. Adding the attribute means changing the product. The tester often cannot make that change before the first scenario runs.

The app does carry HTML `id` attributes, though. The HTML standard requires each `id` to be unique in a document. That uniqueness fits the rule that an ambiguous selector stops the step. Other apps follow a team convention of their own, such as `data-qa` or `data-cy` in each element.

Today the web driver never reads those attributes to find an element. It reads the `id` attribute purely to name a covering element in an error message. An author who cannot add `data-testid` falls back to `label` or `traits` instead. Those two collide on repeated names and miss elements without an accessible name.

The selector names the attribute, in place of a setting for the whole target, for two reasons:

- An element may carry both `data-testid="pay"` and `id="checkout"` at once. The element stays reachable by either value. A list for the whole target would give the element one identifier instead.
- The scenario itself states which attribute each step relies on. The static audit can then grade a selector on an HTML `id` without a run. A framework can regenerate such an `id` on any release.

The outcome a reader can check after the change is twofold. First, a scenario passes on an app with no `data-testid` attribute at all. Its taps and assertions use `id:` selectors that carry `idAttribute: id` alongside. Second, `bajutsu audit` lists each such selector as moderate.

The attribute forms part of how a scenario names an element, the same as the id value. The selector is thus the natural home for the attribute. The tool, the drivers, and the runner stay the same across targets (prime directive 3). The capability gate keeps the field off the platforms that cannot honor it.

## Detailed design

**Schema.** `Selector` gains an optional `idAttribute` string. The value takes one of two forms:

- `id`, for the HTML `id` attribute
- `data-` and a rest made of lowercase letters, digits, and the marks `._-`, other than `data-testid`

HTML lowercases attribute names, so an uppercase name could never match. The schema refuses any other name at load time, such as `class` or `href`. Those attributes do not identify an element. The schema refuses `data-testid` as well. The default reads that attribute already. Naming it would merely cost the scenario its portability.

The field qualifies `id` and `idMatches`. A selector that carries the field without either one stops at load time. The field applies to every candidate of an `id` list. The field applies to every glob of an `idMatches` list too. A `within` selector counts as a selector of its own and carries its own field.

**Capability and preflight.** The design adds an `idAttribute` capability. The capability mirrors `elementAttribute` from [BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion.md). The Playwright backend advertises the capability. The iOS, Android, and BajutsuKit WebView backends do not. Preflight walks every selector position, `within` included. On a backend without the capability, preflight stops the scenario and names the platform.

The `css` field of [BE-0525](../BE-0525-web-css-selector-escape-hatch/BE-0525-web-css-selector-escape-hatch.md) works in three point actions alone. The new field, by contrast, works in every selector position. That covers actions, assertions, waits, and conditions alike. The shared matcher resolves the new field against the usual element snapshot. No selector position needs a separate path.

**Reading the attributes.** For each element it lists, the in-page query records a map of values. The map holds the HTML `id` and each `data-*` attribute other than `data-testid` itself. The map becomes a new `idValues` field of the `Element` TypedDict. The field is `NotRequired`, like `crossOriginFrame`, so other backends leave it unset. The `identifier` field keeps reading `data-testid` alone.

The query collects this fixed family of attributes, not the names one scenario uses. Two reasons lead to that choice:

- The `query()` method of the Driver protocol takes no argument. A fixed family keeps the protocol unchanged.
- The family matches the set of names the schema accepts. Any selector a scenario can write finds its attribute in the map.

The map leaves out any value longer than 256 characters. Some frameworks store serialized state in data attributes. The schema caps the `id` value of a selector with the field at the same length. The cap thus never hides a value that an `id` selector names. An `idMatches` glob never matches a value over the cap, and the docs say so.

The Playwright driver derives an extended copy of `QUERY_JS` that records the map. [BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion.md) derived `ATTRIBUTE_QUERY_JS` the same way. Every walk the driver runs uses the extended copy, for the main document and each iframe. The original `QUERY_JS` and its BajutsuKit WebView mirror stay unchanged.

**Which elements the query lists.** The set of listed elements stays the same. The query reaches an element through one of two branches of `QUERY_JS` in the table.

| Branch | Elements | What it records today |
|---|---|---|
| Tagged | `[data-testid]`, a control tag, or `[role]` | the `data-testid` value and a trait |
| Text | owns text, no tag | no identifier, and the `staticText` trait |

The text branch skips a node inside a control. The text branch also skips a label that repeats the label of its listed ancestor. Both branches record the map, and no element changes branch.

A wider selector for the tagged branch would break this property. With the HTML `id` in that selector, every text element with an `id` would move branch. Its trait would change from `staticText` to `span`, and a `traits` match would break. The design keeps three cases as they are:

- A `<span id="total">` with its own text becomes reachable and keeps the `staticText` trait.
- Consider `<button aria-labelledby="l"><span id="l">Save</span></button>` as markup. The span stays skipped as a node inside a control. The selector `label: Save` still resolves to the button alone.
- A container with an `id` and no text of its own stays unlisted. An example is `<div id="actions"><button>Save</button></div>` in a toolbar. Listing the container would give it the text of its descendants as a label. An existing `label: Save` would then turn ambiguous.

**Matching.** Suppose a selector names an attribute other than `data-testid`. Then `base.matches` compares `id` and `idMatches` against the entry for that attribute. The comparison reads the map, not the `identifier` field. An element without the attribute does not match. The other fields of the selector must still hold as well.

Take `<button data-testid="pay" id="checkout">` as an example. The selector `id: pay` resolves to the button. The selector `id: checkout, idAttribute: id` resolves to the same button. Each selector names one attribute. An element that holds the value under a different attribute never counts toward ambiguity. Two elements with the same value under the named attribute stop the step as ambiguous. The error reason already counts the matches.

**Hit check.** The Playwright tap path checks that the tapped point lands on the target. The check lives in `_point_hits` within `bajutsu/common/drivers/playwright/playwright_driver.py` today. The check looks for the target among the ancestors of the hit, by its `data-testid` value. Some targets carry no such value. For those targets, the tap path passes the attribute from the selector to the check.

The check then accepts an ancestor that carries the attribute with the same value. The ancestor's rectangle must also equal the target's frame. An unlisted node can carry the same value, as with a duplicated `id` on a page. The HTML standard forbids a duplicated `id`, but pages still ship one. Without the rectangle condition, the check would accept that node. A covered tap would then pass as a hit.

**Audit and coverage.** The static audit grades a selector that names `id` as moderate. Its `moderate-selector` finding names the attribute. A framework can regenerate a Document Object Model (DOM) `id` such as `:r3:` on any release. The grade signals that such a selector holds up less well than a `data-testid` selector.

A selector that names a `data-*` attribute keeps the grade of a `data-testid` selector. A team picks a name such as `data-qa` on purpose, the same as `data-testid`. Grading it as moderate would fill the moderate bucket with findings the team has no way to clear.

The coverage report compares the ids that scenarios reference against the snapshot identifiers. Those identifiers come from `data-testid` alone. The report thus leaves a selector with the field out of the referenced ids. An HTML `id` never shows up as an untested or unknown `data-testid` value.

The `doctor` score reads the `identifier` field alone and needs no change. The score keeps measuring how widely an app adopts `data-testid` across its elements. An app that follows a `data-qa` convention throughout still scores low. For `doctor` to recognize such a convention, a target would need to declare it. This item leaves that declaration out.

**Code generation.** The Playwright code generator keeps `getByTestId` for a selector without the field. With the field, `id` emits `page.locator()` over an attribute selector. An example is `[id="checkout"]` for the step in the introduction. For `idMatches`, the generator converts a glob to Cascading Style Sheets (CSS) as it does now. The named attribute takes the place of `data-testid` in the output.

The value goes through `_css_attr_value` for escaping. The finished selector goes through `_ts` for quoting. The argument of `page.locator()` never carries raw author text as a result. The schema pattern already limits the attribute name to characters that need no escaping.

**Out of scope.** Three changes stay out of this item:

- The `record` and `crawl` commands proposing the field for an element without `data-testid` at all. That proposal builds on the map as an additive change.
- A CSS selector, which [BE-0525](../BE-0525-web-css-selector-escape-hatch/BE-0525-web-css-selector-escape-hatch.md) covers. Neither item needs the other.
- A WebView context on iOS or Android advertising the capability later on.
- A target-level declaration of a `data-*` convention for the `doctor` score to measure.

| Unit | Contents |
|---|---|
| 1 | Field, allowed names, use with `id` or `idMatches`, value length cap |
| 2 | Capability, and the preflight check over every selector position |
| 3 | Map in both branches and every walk; `Element` field; matcher; hit check |
| 4 | Audit grade and finding; coverage leaves the field out |
| 5 | Playwright code generation with escaping |
| 6 | Fast-suite tests, and tests in real Chromium |
| 7 | Docs in both languages |

The fast suite covers each unit from the schema to the generated locator. The tests in real Chromium cover these cases from the design:

- both attributes on one element, and ambiguity
- an element with an `id` alone, and an element with a `data-qa` value
- a text element with an `id` keeping the `staticText` trait
- a container without text left unlisted, and a span inside a button left skipped
- a hit on an ancestor with the same `id` and another rectangle, reported as covered

## Alternatives considered

- **Add `data-testid` to the product.** This suits a team that owns the markup. It does not help with a third-party component, or with a screen the tester cannot change.
- **A list of attributes for the whole target.** The first version of this item used a config list. The list read `subject.idAttributes: [data-testid, id]`, and the runner tried it in order. That list leaves every scenario as written, but gives each element one identifier. The second value of an element with both attributes then never matches. The scenario also hides which attribute a step relies on, so the static audit cannot grade the step. That version had to record the source of each match at run time instead. The selector field removes both limits.
- **Always treat the HTML `id` as an id.** This choice is simpler. Every existing web scenario would resolve differently, though. A page with a generated `id` would start to match selectors it never matched before.
- **A prefix in the value, such as `id: "html:checkout"` here.** The prefix blends into the id. Generated ids such as `:r3:` contain colons, so nothing tells the two apart.
- **Accept any attribute name.** Attributes such as `class` and `href` do not identify an element. The HTML `id` and the `data-*` family cover the conventions that teams use.
- **Select by `label` or `traits` instead.** These collide on repeated names. They also miss elements with no accessible name. They remain the right choice for elements that have a stable name.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [ ] Not pursued: Field, allowed names, use with `id` or `idMatches`, and value length cap
- [ ] Not pursued: Capability, and the preflight check over every selector position
- [ ] Not pursued: Map in both branches and every walk; `Element` field; matcher; hit check
- [ ] Not pursued: Audit grade and finding; coverage leaves the field out
- [ ] Not pursued: Playwright code generation with escaping
- [ ] Not pursued: Fast-suite tests, and tests in real Chromium
- [ ] Not pursued: Docs in both languages

Log:

- 2026-12-06: Rejected. [BE-0543](../BE-0543-web-id-attribute-selector-config/BE-0543-web-id-attribute-selector-config.md) shipped the target-level list of id attributes.
  The list covers the main motivation of this item: a scenario reaching an element by its HTML `id`.
  This item drops two sub-goals. One is the audit grading such a selector as moderate.
  The other is an element staying reachable by either of its attributes.

## References

- [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md): the web backend, which fixed `data-testid` as the id convention.
- [BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion.md): the `elementAttribute` capability and the derived attribute query.
- [BE-0525](../BE-0525-web-css-selector-escape-hatch/BE-0525-web-css-selector-escape-hatch.md): the CSS selector, split off because it conflicts with the id-first policy.
- `bajutsu/common/drivers/dom.py`: the in-page query that computes the identifier.
