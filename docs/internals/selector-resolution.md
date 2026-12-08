# Selector resolution

This page states the algorithm that turns a selector and one snapshot of the screen into exactly one element. It lists the numbered rules, the errors, the tappability check, and the contract for a device-side resolver. Every backend shares this code, so a rule here holds on iOS, Android, and web.

Source: `bajutsu/common/drivers/base/_functions.py`, `bajutsu/common/drivers/base/selector.py`, `bajutsu/common/drivers/base/selector_error.py`, `tests/test_resolve.py`, `tests/test_selector_fixtures.py`, `tests/fixtures/be0408/selector_resolution.json`

Selector fields and their user-facing meaning are in the [selectors reference](../reference/scenario/selectors.md). The `Element` shape is in [drivers](drivers.md#element-and-selector).

## Entry points

| Function | Returns |
|---|---|
| `matches(el, sel)` | Whether one element meets the per-element fields. |
| `find_all(elements, sel)` | Every match in `elements` order, with `within` applied. |
| `resolve_unique(elements, sel)` | The one element, or an error. Action handlers call this. |

The input is one `query()` snapshot. The functions are pure: they read no device state and no clock.

## Rules

`matches` (all set fields are ANDed):

1. `css` raises `CssSelectorUnsupported`. A css selector resolves through the driver's page query, never the snapshot.
2. `id` equals the element identifier. A list is an OR: any candidate may equal it.
3. `idMatches` is a glob (`fnmatch.fnmatchcase`) on the identifier, fully anchored. A list is an OR.
4. `label` equals the element label exactly.
5. `labelMatches` is a regular expression (`re.search`, unanchored) on the label.
6. `traits` must be a subset of the element's traits.
7. `value` equals the element value exactly.
8. An element with a `None` identifier or label never meets `idMatches` or `labelMatches`.

`find_all`:

9. Match each element with rules 1 to 8, ignoring `within`. Keep `elements` order.
10. With `within`, resolve the container selector with `find_all`. Keep an element only when its frame lies inside a container frame. The test is edge-inclusive and geometric, because the tree is flat. `within` may nest.
11. A `within` that matches nothing yields an empty result. It never falls back to the unscoped match.

`resolve_unique`:

12. Collapse candidates with the same identifier, label, trait set, value, and exact frame into the first one. Trait order does not matter. `nativeZ` is not in the key.
13. When more than one candidate remains and `traits` does not contain `other`, drop candidates that carry the `other` trait. If every candidate is `other`, keep them all.
14. With `index`, pick from the remaining list. A negative index counts from the end. An index outside `-n <= i < n` raises `ElementNotFound`, including when `n` is 0.
15. Without `index`, zero candidates raise `ElementNotFound`.
16. Without `index`, more than one candidate raises `AmbiguousSelector`.
17. Otherwise return the one candidate.

Rule 14 comes before rule 15, so `index` against an empty list reports out of range.

## Errors

| Type | Raised when | Notes |
|---|---|---|
| `SelectorError` | Base class. | Never raised directly. |
| `ElementNotFound` | Rules 14 and 15. | Message is `no match: <selector>` or `index <i> is out of range for <n> candidates`. |
| `AmbiguousSelector` | Rule 16. | Message ends with ``add `within` or `index` to disambiguate``. |
| `CssSelectorUnsupported` | Rule 1. | Raised by `matches`. |
| `ElementNotTappable` | The element resolved but another element covers it. | Not a `SelectorError`. |

An ambiguous selector fails at once. The runner never retries it and never picks the first match.

## Tappability

Resolving an element does not prove a tap lands on it.

- Backends with a native hit test use it. iOS calls `isHittable`. Web uses `document.elementFromPoint`.
- Backends without one call `raise_if_covered`, which uses `topmost_at_point`. It scans only the elements after the target in document order, and skips elements inside the target's frame.
- Document order is a paint-order proxy. It can misjudge a layout whose draw order differs from tree order.
- `redirect_candidates` lists identified descendants a refused container tap could be offered instead.
- Before `ElementNotTappable` fails a step, the tap handler tries `scroll_until_tappable` (`bajutsu/common/orchestrator/actions/handlers/scroll.py`).

## Contract for a device-side resolver

A resolver that runs on the device must give the same outcome as the Python reference for the same snapshot and selector.

- Implement rules 1 to 17 with the same matching engines: glob for `idMatches`, `search` regex for `labelMatches`, exact string for the rest.
- Key the duplicate collapse on the same five fields as rule 12. A field added to the host key must move to the device side too.
- Compare frames exactly in the collapse. `BajutsuKit/Sources/BajutsuRunner/PositionPath.swift` (`resolvableMatchingIndex`) re-resolves a recorded handle and allows one point of slack because it reads each frame in a live call.
- Report one of three outcomes: `resolved`, `notFound` (reason `noMatch` or `outOfRange`), or `ambiguous`.
- Derive the same Android label the host reads. `tests/fixtures/be0408/android_derived_label.json` pins that rule for clickable nodes with no `text` and no `content-desc`.

## Conformance tests

| Test | What it pins |
|---|---|
| `tests/test_resolve.py` | The Python reference implementation. |
| `tests/test_selector_fixtures.py` | Replays `selector_resolution.json` (42 cases) and `android_derived_label.json` against the reference. |
| `tests/fixtures/be0408/selector_resolution.json` | Language-neutral cases: `name`, `note`, `elements`, `selector`, `findAll`, `resolveUnique`. |
| `tests/driver_conformance.py` | Each backend must report ambiguity as `AmbiguousSelector`. See [architecture](architecture.md#tests). |

Every fixture element spells out all five fields, with `null` or `[]` for absence. The fixtures are ported from the Python reference tests, not captured from a device.
