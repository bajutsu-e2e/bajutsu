**English** · [日本語](BE-0577-web-tag-selector-ja.md)

# BE-0577 — Select a web element by its HTML tag name with a tag selector field

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0577](BE-0577-web-tag-selector.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0577") |
| Implementing PR | [#2925](https://github.com/bajutsu-e2e/bajutsu/pull/2925) |
| Topic | Scenario authoring features |
<!-- /BE-METADATA -->

## Introduction

This item adds a `tag` field to the selector for web scenarios.
The field takes a HyperText Markup Language (HTML) element name, such as `nav`, `dialog`, or `h2`.
Any visible element in the Mozilla Developer Network (MDN) element reference can serve as a target.
A custom element can serve too.
An example is `assert: { exists: { tag: h2, within: { tag: dialog }, label: Confirm } }`.

The field combines with every other selector field.
An ambiguous selector still stops the step with an error.
The determinism audit grades a `tag` selector on the same ladder as `traits`.
A scenario that uses `tag` on a platform other than web stops at preflight, before any device lease.

## Motivation

A web scenario addresses an element by one of three fields today:

- `id`
- `label`
- `traits`

The id comes from the `data-testid` attribute.
An attribute that `driver.idAttributes` lists works too.
Most pages give the elements that carry their structure none of these.
Examples are a `<dialog>`, a `<nav>`, a `<table>`, or a heading.
The page query lists a fixed set of elements.
The set holds elements with a test id, a role, or text of their own, plus form controls.
Hence a bare `<dialog>` or `<table>` is absent from the snapshot.
No `id`, `label`, or `traits` selector reaches it.

The existing `css` selector reaches such an element, yet it falls short for two reasons.
It stands alone, so it cannot take a `label`, a `within`, or an `index` beside it.
The audit also counts each `css` use as fragile, though `nav` names a stable part of the page.
A tag name states what the element is, and a restyle seldom changes it.

The observable outcome is this.
A scenario can open a page that has no `data-testid` and no `id` on a dialog.
It can assert that the dialog's `h2` reads `Confirm`, with no change to the app.
It can then tap the dialog's `button` by `within: { tag: dialog }`.
The audit report lists each `tag` selector as moderate, not fragile.
A web demo page and its scenario in the web end-to-end (E2E) lane will prove it.
A negative check will show that the same scenario fails preflight on iOS.

## Detailed design

### Grammar and validation

`Selector` gains an optional `tag` string.
The value is an element name made of letters, digits, and hyphens, and it starts with a letter.
A custom element such as `my-widget` is valid.
So is a Scalable Vector Graphics (SVG) element such as `svg`.
The comparison ignores letter case on both sides, as HTML does for element names.
The loader refuses any other value at load time.

`tag` combines with every other field, `index` and `within` included.
A `within` selector takes its own `tag`.
`css` keeps its rule of standing alone, so `tag` beside `css` fails to load.
A `tag` field counts as one field, so a selector with `tag` alone is valid.

### The tagged snapshot

The page query keeps its present set of elements and its script.
Every step without a `tag` selector keeps using it.
A step whose selectors hold a `tag` also runs a new tagged query beside it.

The tagged query is a separate script, built the way `CSS_QUERY_JS` is ([BE-0542](../BE-0542-web-css-selector-escape-hatch/BE-0542-web-css-selector-escape-hatch.md)).
It cannot derive from the page query by replacement, as `ATTRIBUTE_QUERY_JS` does ([BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion.md)).
That derivation appends a field to each record.
The tagged query must instead widen which elements the walk collects.
Widening the shared walk would edit `QUERY_JS`.
The hand-kept copy of `QUERY_JS` in the BajutsuKit WebView bridge would then change too.
A sync test pins the two together.
A separate script leaves `QUERY_JS`, the copy, and the sync test untouched.

The tagged query lists every visible element of the document and applies no collection filter.
Visible means what the page query means by it.
The element is neither `display: none` nor `visibility: hidden`.
Its box is not zero in both width and height.
It walks the same documents that the page query walks.

Each record from the tagged query carries a `tag` field with the lowercase element name.
It also carries `tagOnly: true`.
The tap-time hit check (`_point_hits`) compares `tag` beside the rect and the accessible name.
A wrapper and the child it wraps then no longer match each other when their tag names differ.
A `<div>` nested in a `<div>` shares the tag, the rect, and the name.
Hence `tag` alone does not separate that pair.
A `tagOnly` record carries no identifier.
A record with no accessible name matches by rect alone.
The check then reports a hit for any node that shares the rect, a same-sized cover included.
Both fields are `NotRequired` in the `Element` TypedDict, like `crossOriginFrame`.
Other backends leave them unset.
The snapshot of such a step holds the page query's records plus the tagged query's records.
The page query's records carry neither field.
An element that the page query lists appears twice, once in each layer.

A tagged record follows the field rules that the page query applies to a tagged element.
The script reuses those rules, lifted out of the page query as the `css` query does.
`identifier` is the first listed id attribute the element carries.
`label` is `aria-label`, or else the rendered text, trimmed and cut to 200 characters.
`role` and the value fields follow the same rules.

### Matching rule

A selector with a `tag` field matches a tagged record whose `tag` equals the value.
Every other field of the selector matches as before.
A selector without a `tag` field sees the page query's records alone.
It never sees one element twice.
A selector with one sees the tagged query's records alone.
The layer filter runs in `find_all`, not inside the matcher `matches`.
`find_all` applies it to the selector it receives, and again to each `within` selector it recurses on.
Each selector in the chain reads its own layer, independent of the others.
A nested `tag` then reads the tagged layer whether the enclosing fields read the page layer or the tagged one.
`find_all` resolves a single-id selector through its identifier index and never calls the matcher.
A filter inside the matcher would let `{ id: save }` see both layers.
A `count` assertion would then report two elements.
Hence the tagged snapshot never changes what a selector without `tag` matches.
Take the selector `{ label: Save, within: { tag: dialog } }`.
Its `label` field sees the same candidates as before.
Ambiguity stays unchanged.
Zero matches, or two or more, stop the step with an error that names the selector.

### Every place a selector appears

The runner asks the driver for the tagged snapshot when any of these holds a `tag` selector:

- a step
- an assertion block
- a `wait`
- a condition

The selector may sit anywhere in it, inside a `within` field too.
The runner fetches it with every tree it polls.
The evaluators receive the result like any other snapshot.
Every assertion in one block then judges one page state.
The same rule covers these:

- the conditions of `if` and `interrupts`
- `forEach` and `extract`
- `scroll`, `drag`, and `swipe`

Six of the seven places that [BE-0542](../BE-0542-web-css-selector-escape-hatch/BE-0542-web-css-selector-escape-hatch.md) lists for `css` read the polled snapshot.
They take the tagged one with no extra rule.
The `attribute` assertion is the exception, because `read_attributes` walks the page itself ([BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion.md)).
When the read's selector holds `tag`, the tagged query reads the attributes in the same call.
The `css` query does the same.
The read then sees the same elements and `tag` fields.

A place that the routing misses would match nothing.
It would then pass `negate`, `count: 0`, and `until: gone` in silence.
Each snapshot records whether the tagged query ran.
The shared evaluation raises a programming error in one case.
The case is a `tag` selector that meets a snapshot without that record.
The error stays outside `SelectorError` and `ValueError`, as [BE-0542](../BE-0542-web-css-selector-escape-hatch/BE-0542-web-css-selector-escape-hatch.md) does for `css`.

`forEach` still needs an identifier on each match, because the `as` variable holds it.
A `tag` selector there narrows elements that carry one, and a match without one stops the step.
The `visual` assertion's `element` field and its `exclude` masks accept `tag`.
They resolve against the same snapshot as the block's other selectors.

The keys `subject.startWhen` and `hooks.interrupts` take a selector too.
Config load refuses `tag` there on a platform without the capability.
On web, the readiness wait polls the tagged snapshot when `startWhen` holds `tag`.
The wait counts `tag` as a per-element condition, so it never falls back to counting elements.
A `tag` in a target's `hooks.interrupts` reaches further than one step.
The interrupt guard evaluates against the tree the loop already holds.
Every polled tree of every scenario on that target is then the tagged one.
This one key pays the cost for the whole run.

### Capability and preflight

A new `tagSelector` capability marks the tagged query.
The web backend advertises it.
Preflight walks every selector position, `within` included.
It also walks the `setup`, `cleanup`, and `expect` blocks.
On a backend without the capability, preflight stops the scenario and names the platform.

### Audit and report

`tag` alone grades as moderate, with `traits`.
A selector that also holds `id` keeps the stronger grade.
One that holds `index` keeps the fragile grade.
The report adds a `tag-selector` finding kind, so a team can count the uses across runs.
A typed walk of its own emits the finding, as it does for `css-selector`.
The graded walk still grades a selector that carries `tag` and counts it on the ladder.
It hands the finding to the typed walk, so each occurrence appears once.
The typed walk also emits it for a selector that holds `id` too, which grades stable.
The docs name `id` as the preferred field.
They describe `tag` as a way to narrow an element, or to reach one with no id.

### Codegen

The Playwright codegen emitter renders a `tag` selector as a CSS locator on the tag name.
It joins an `id` field as an attribute selector in the same locator.
Some combinations have no locator form, such as `label` with `within`.
For those, the emitter writes a labeled `// TODO`.
The XCUITest and UI Automator emitters write a labeled `// TODO` that names `tag` as for the web alone.
They do the same today for `css`, `navigate`, and `attribute`.
A unit test covers each emitter.

### Out of scope

The following are out of scope:

- piercing the shadow Document Object Model (DOM)
- iframes the page query does not walk
- a tag on iOS or Android
- tag names with a namespace prefix

A WebView context ([BE-0037](../BE-0037-webview-hybrid-support/BE-0037-webview-hybrid-support.md)) keeps its own selector grammar.

### Documentation and tests

The selectors page under `docs/reference/scenario/` describes the field.
Its copy under `bajutsu/scenario_author_skill/references/` changes with it.
A test fails when the two drift apart.
Both pages state that a `tag` match covers every visible element.
Unit tests cover the grammar, the matching rule, and the `tagOnly` filter.
They also cover each place that takes a selector.
A test pins that `QUERY_JS` and its WebView copy stay unchanged.
A negative test shows that a selector without `tag` ignores a `tagOnly` element.
Running `make docs-reference` regenerates the output under `docs/reference/generated/`.

## Alternatives considered

- **Use `css: nav`.**
  `css` stands alone, so it cannot take a `label` or a `within`.
  The audit also grades it as fragile.
  `css` stays the last resort for what a tag cannot name.
- **Grow `traits` to cover tag names.**
  The web backend already reports an unmapped tag as a trait.
  It does so for an element the page query lists, when the element has no `role` attribute.
  The mapping also renames some tags, such as `a` to `link`.
  Widening traits would change what existing `traits` selectors match on every web element.
  A tag name also has no counterpart on iOS or Android.
- **Extend the page query for every step.**
  Listing every element each time slows every web run.
  It also changes which elements a `label` selector sees.
  The tagged query pays that cost in a step that asks for it.
- **A `role:` or `tag:` prefix inside `id`.**
  The prefix would give one field two meanings.
  The `idMatches` field would inherit both.
  A separate field keeps the audit and the schema clear.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] `tag` field, its validation, and the exclusivity with `css`
- [x] `tagSelector` capability, preflight check, and the separate tagged query script on the web backend
- [x] The `tag` and `tagOnly` element fields, and the matching rule
- [x] Routing the tagged snapshot through every place that takes a selector
- [x] Config refusal for `subject.startWhen` and `hooks.interrupts` off the web
- [x] The `tag` comparison in the tap-time hit check
- [x] Audit grade and the `tag-selector` finding, counted by a typed walk
- [x] Codegen: Playwright locator, and a labeled `// TODO` in the other emitters
- [x] Docs, tests, and a demo scenario with a negative check

Log:

- Proposed.
- 2026-12-10: [#2925](https://github.com/bajutsu-e2e/bajutsu/pull/2925) Shipped all nine units in one change. The change departs from the design text in four places:
  - The runner reads the tagged layer for the whole run once a `tag` appears in any selector the scenario, its `interrupts`, or a target's `interrupts` holds, instead of per step. A selector without `tag` never sees the layer, so no other match changes, and one typed walk replaces a per-position rule that a new position could miss. The mode is set explicitly each way at the start of every run, so a reused driver never carries the last run's mode.
  - A tagged snapshot is a `TaggedElements`, a `list` subclass, and `find_all` raises `TagSnapshotMissing` (a `RuntimeError`, outside `SelectorError` and `ValueError`) for a `tag` selector against any other list. The check sits in `find_all`, which every evaluator reaches, and not in a per-evaluator record.
  - The web driver reads the page records and the tagged records in one page call, and iframes the same way, so both layers describe one instant. A `tag` selector in a tap resolves against the tagged layer whatever the driver's mode.
  - The readiness wait turns the mode on for itself when `startWhen` holds a `tag`, and restores the mode it found, since a relaunch re-enters the wait while the run's own mode is on.

## References

- [BE-0542](../BE-0542-web-css-selector-escape-hatch/BE-0542-web-css-selector-escape-hatch.md): the `css` selector, whose routing through every selector position this item reuses.
- [BE-0543](../BE-0543-web-id-attribute-selector-config/BE-0543-web-id-attribute-selector-config.md): the id attribute list that an added element's identifier follows.
- [BE-0466](../BE-0466-web-attribute-assertion/BE-0466-web-attribute-assertion.md): the attribute query whose derivation from the page query this item copies.
- [BE-0049](../BE-0049-determinism-flakiness-audit/BE-0049-determinism-flakiness-audit.md): the audit that grades selectors.
- [BE-0037](../BE-0037-webview-hybrid-support/BE-0037-webview-hybrid-support.md): the WebView design, which keeps its own selector grammar.
- [BE-0041](../BE-0041-web-playwright-backend/BE-0041-web-playwright-backend.md): the web backend and its resolution through a normalized snapshot.
