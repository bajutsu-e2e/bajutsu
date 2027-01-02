# Selector resolution

This page states the algorithm that turns a selector and a screen snapshot into one element. It covers the rules, the errors, the tappability check, and the device-side resolver contract. Every backend shares this code, so a rule here holds on iOS, Android, and web.

Selector fields and their user-facing meaning are in the [selectors reference](../reference/scenario/selectors.md). The `Element` shape is in [drivers](drivers.md#element-and-selector).

## Entry points

| Function | Returns |
|---|---|
| [`matches(el, sel)`](../../bajutsu/common/drivers/base/_functions.py) | Whether one element meets the per-element fields. |
| [`find_all(elements, sel)`](../../bajutsu/common/drivers/base/_functions.py) | Every match in `elements` order, with `within` applied. |
| [`resolve_unique(elements, sel)`](../../bajutsu/common/drivers/base/_functions.py) | The one element, or an error. Action handlers call this. |

The input is one `query()` snapshot. The functions are pure: they read no device state and no clock.

## Rules

`matches` (every set field must hold; [`matches`](../../bajutsu/common/drivers/base/_functions.py)):

1. `css` raises `CssSelectorUnsupported`. A css selector resolves through the driver's page query, never the snapshot.
2. `id` equals the element identifier. A list is an OR: any candidate may equal it.
3. `idMatches` is a glob (`fnmatch.fnmatchcase`) on the identifier, fully anchored. A list is an OR.
4. `label` is an exact string match on the element label.
5. `labelMatches` is a regular expression (`re.search`, unanchored) on the label.
6. `traits` must be a subset of the element's traits.
7. `value` is an exact string match on the element value.
8. `tag` equals the element's lowercase `tag` field, ignoring case in the selector. An element without that field never meets it.
9. An element with a `None` identifier or label never meets `idMatches` or `labelMatches`.

`find_all` ([`find_all`](../../bajutsu/common/drivers/base/_functions.py)):

10. Pick the layer. A selector with `tag` reads the `tagOnly` elements. One without reads the rest, so the tagged layer never changes what it matches. The single-`id` index lookup takes the same filter. A `tag` selector against a plain list raises `TagSnapshotMissing`.
11. Match each element of that layer with rules 1 to 9, ignoring `within`. Keep `elements` order.
12. With `within`, resolve the container selector with `find_all`. Keep an element when its frame sits inside a container frame, and drop it otherwise. The test is edge-inclusive and geometric, because the tree is flat. `within` may nest.
13. A `within` that matches nothing yields an empty result. It never falls back to the unscoped match.

`resolve_unique` ([`resolve_unique`](../../bajutsu/common/drivers/base/_functions.py)):

14. Collapse duplicates into the first one ([`_collapse_identical_duplicates`](../../bajutsu/common/drivers/base/_functions.py)). Duplicates share identifier, label, trait set, value and exact frame. Trait order does not matter. `nativeZ` is not in the key.
15. With more than one candidate, drop those with the `other` trait unless `traits` has `other`. If every candidate is `other`, keep them all.
16. With `index`, pick from the remaining list. A negative index counts from the end. An index outside `-n <= i < n` raises `ElementNotFound`, even when `n` is 0.
17. Without `index`, zero candidates raise `ElementNotFound`.
18. Without `index`, more than one candidate raises `AmbiguousSelector`.
19. Otherwise return the one candidate.

Rule 16 comes before rule 17, so `index` against an empty list reports out of range.

## Errors

| Type | Raised when | Notes |
|---|---|---|
| [`SelectorError`](../../bajutsu/common/drivers/base/selector_error.py) | Base class. | Never raised directly. |
| [`ElementNotFound`](../../bajutsu/common/drivers/base/element_not_found.py) | Rules 16 and 17. | Message is `no match: <selector>` or `index <i> is out of range for <n> candidates`. |
| [`AmbiguousSelector`](../../bajutsu/common/drivers/base/ambiguous_selector.py) | Rule 18. | Message ends with ``add `within` or `index` to disambiguate``. |
| [`CssSelectorUnsupported`](../../bajutsu/common/drivers/base/css_selector_unsupported.py) | Rule 1. | Raised by `matches`. |
| [`TagSnapshotMissing`](../../bajutsu/common/drivers/base/tagged_elements.py) | Rule 10. | A `RuntimeError`, outside `SelectorError`: a place that takes a selector was not routed to the tagged layer. |
| [`ElementNotTappable`](../../bajutsu/common/drivers/base/element_not_tappable.py) | The element resolved but another element covers it, or (web) its center is outside the viewport. | Not a `SelectorError`. |

An ambiguous selector fails at once. The runner never retries it and never picks the first match.

## Tappability

Resolving an element does not prove a tap lands on it.

- Backends with a native hit test use it. iOS calls `isHittable` ([`xcuitest_driver.py`](../../bajutsu/common/drivers/xcuitest/xcuitest_driver.py)). Web uses `document.elementFromPoint` ([`playwright_driver.py`](../../bajutsu/common/drivers/playwright/playwright_driver.py)).
- Backends without one call [`raise_if_covered`](../../bajutsu/common/drivers/base/_functions.py), which uses [`topmost_at_point`](../../bajutsu/common/drivers/base/_functions.py). It scans elements after the target in document order and skips those inside the target's frame.
- Document order is a paint-order proxy. It can misjudge a layout whose draw order differs from tree order.
- [`redirect_candidates`](../../bajutsu/common/drivers/base/_functions.py) lists identified descendants that a refused container tap could use instead.
- The tap handler tries [`scroll_until_tappable`](../../bajutsu/common/orchestrator/actions/handlers/scroll.py) before `ElementNotTappable` fails a step.

## Contract for a device-side resolver

A resolver on the device must match the Python reference outcome for the same snapshot and selector.

- Apply rules 1 to 19 with the same engines. Use glob for `idMatches`, `search` regex for `labelMatches`, and exact string for the rest.
- Key the duplicate collapse on the same five fields that rule 14 names. A field added to the Python key must move to the device side.
- Compare frames with no tolerance. One exception is [`PositionPath.swift`](../../BajutsuKit/Sources/BajutsuRunner/PositionPath.swift). Its `resolvableMatchingIndex` re-resolves a recorded handle. It allows one point of slack because it reads each frame in a live call.
- Report `resolved`, `notFound` (reason `noMatch` or `outOfRange`), or `ambiguous` ([fixture README](../../tests/fixtures/be0408/README.md)).
- Derive the same Android label the Python reference reads ([`_derived_label`](../../bajutsu/common/drivers/adb/_functions.py)). [`tests/fixtures/be0408/android_derived_label.json`](../../tests/fixtures/be0408/android_derived_label.json) pins that rule. It covers clickable nodes with no `text` and no `content-desc`.

## Conformance tests

| Test | What it pins |
|---|---|
| [`tests/drivers/test_resolve.py`](../../tests/drivers/test_resolve.py) | The Python reference implementation. |
| [`tests/test_selector_fixtures.py`](../../tests/test_selector_fixtures.py) | Replays `selector_resolution.json` (42 cases) and `android_derived_label.json` against the reference. |
| [`tests/fixtures/be0408/selector_resolution.json`](../../tests/fixtures/be0408/selector_resolution.json) | Language-neutral cases: `name`, `note`, `elements`, `selector`, `findAll`, `resolveUnique`. |
| [`tests/driver_conformance.py`](../../tests/driver_conformance.py) | Each backend must report ambiguity as `AmbiguousSelector`. See [architecture](architecture.md#tests). |

Every fixture element spells out all five fields, with `null` or `[]` for absence. The fixtures derive from the Python reference tests. No device captured them.

## References

- [`bajutsu/common/drivers/base/_functions.py`](../../bajutsu/common/drivers/base/_functions.py)
- [`bajutsu/common/drivers/base/selector.py`](../../bajutsu/common/drivers/base/selector.py)
- [`bajutsu/common/drivers/base/selector_error.py`](../../bajutsu/common/drivers/base/selector_error.py)
- [`bajutsu/common/drivers/base/ambiguous_selector.py`](../../bajutsu/common/drivers/base/ambiguous_selector.py)
- [`element_not_found.py`](../../bajutsu/common/drivers/base/element_not_found.py)
- [`element_not_tappable.py`](../../bajutsu/common/drivers/base/element_not_tappable.py)
- [`css_selector_unsupported.py`](../../bajutsu/common/drivers/base/css_selector_unsupported.py)
- [`tests/drivers/test_resolve.py`](../../tests/drivers/test_resolve.py)
- [`tests/test_selector_fixtures.py`](../../tests/test_selector_fixtures.py)
- [`tests/fixtures/be0408/selector_resolution.json`](../../tests/fixtures/be0408/selector_resolution.json)
