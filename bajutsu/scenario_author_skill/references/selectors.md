# Selectors

A selector addresses one element on screen. This page covers the fields, the uniqueness rule, and what a match that finds nothing does. It also shows how each platform fills the fields.

The generator writes the field tables: [Selector](../generated/scenario-assertions.md#selector), [ElementSelector](../generated/scenario-assertions.md#elementselector), and [PointSelector](../generated/scenario-steps.md#pointselector).

## Fields

All fields written in one selector must all match. A selector needs at least one field ([`Selector`](../../../bajutsu/common/scenario/models/selector.py)).

| Field | Matches | Rule |
|---|---|---|
| `id` | The element identifier, exactly | A string, or a list of candidates (any one matches). |
| `idMatches` | The identifier against a glob | Case-sensitive `fnmatch` glob. A string or a list of globs (any one matches). |
| `label` | The label, exactly | |
| `labelMatches` | The label against a regex | Regex search, so a plain substring also works. See [rejected values](assertions.md#rejected-values). |
| `traits` | The element's trait set | Every listed trait must be present (subset test). |
| `value` | The value, exactly | |
| `within` | A container scope | The element's frame must sit inside a matched container's frame. |
| `index` | The nth of several matches | Negative counts from the end. Last resort. |
| `tag` | An HTML element name (web) | Letters, digits, and hyphens, starting with a letter. Compared ignoring case. |
| `css` | A CSS selector (web) | Stands alone. Only in positions that accept it. |
| `timeout` | A `css` tap's wait in seconds | Only in a point selector, and only beside `css`. |

Common traits are `button`, `link`, `notEnabled`, and `selected`. Backends map their element types onto them ([`trait.py`](../../../bajutsu/common/drivers/base/trait.py)).

## Id candidate lists

A list in `id` or `idMatches` matches an element whose identifier equals any candidate. One scenario can then carry each platform's spelling of an id:

```yaml
- tap: { id: [stable.refresh, stable_refresh] }
```

- Put the dotted form first. A list that has a dotted candidate after a non-dotted first one fails to load.
- An empty list or a blank candidate fails to load ([`selector.py`](../../../bajutsu/common/scenario/models/selector.py)).
- Ambiguity stays the same: two matching elements still fail.

## `within`

`within` takes a selector. A candidate qualifies when its frame sits inside the frame of an element that selector matches. The tree is flat, so containment is geometric. `within` nests and never takes `css` ([`find_all`](../../../bajutsu/common/drivers/base/_functions.py)).

## `tag`

`tag` takes an HTML element name such as `dialog`, `nav`, or `h2`. Use it for a structural element that carries no id, label, or role. The web backend alone, which has the `tagSelector` capability, runs it ([capabilities](../generated/capabilities.md)).

- It combines with every other field, `index` and `within` included. A `within` selector takes its own `tag`.
- It never stands beside `css`.
- It reads every visible element of the page and its iframes, custom and vector elements included. It does not reach inside a shadow root. It skips an iframe already removed from the page. When an iframe detaches or navigates mid-read, the driver retries. If the frame still fails, the read raises a browser fault. A negated check never passes on a frame the driver did not see.
- A selector without `tag` reads the page query's shorter list. A `tag` elsewhere changes none of its matches.
- Each selector in a `within` chain reads its own list.
- Two matches still fail the step. Add `index` or another field to pick one.
- Visible means not `display: none` and not `visibility: hidden`. It also needs a box that is not zero in both width and height ([`TAGGED_QUERY_JS`](../../../bajutsu/common/drivers/dom.py)).
- A value that is not an element name fails to load.
- A platform without the capability refuses a `tag` before any device work. That covers the scenario, `subject.startWhen`, and `hooks.interrupts`.

## `css`

`css` takes a CSS selector. Use it as the last resort for an element no id or label reaches. The web backend alone, which has the `cssSelector` capability, runs it ([capabilities](../generated/capabilities.md)).

- It stands alone. Any other field beside it fails to load, `index` and `tag` included.
- It takes standard CSS alone. Playwright syntax such as `>>`, `:has-text(`, or a `text=` prefix fails to load ([`element_selector.py`](../../../bajutsu/common/scenario/models/element_selector.py)).
- It resolves against the page, and visible elements alone count.
- `within` and the `visual` `element` field refuse it.

## Web iframes

On the web backend, the tree holds the elements of every iframe, placed on the page. A hidden or zero-size iframe holds nothing to read.

A transform can stop the driver from placing a visible iframe, such as a scale or a rotation. A skew, a 3D transform, or a zoom does the same. Its elements then stay out of the tree. A check that passes on absence fails and says why:

- `exists` with `negate: true`
- `count` with `equals` or `atMost`
- `wait` with `until: gone`, which keeps polling until the timeout

A check that finds its element elsewhere on the page still passes. A `css` selector never looks into an iframe, so this rule skips it. A translation alone keeps an iframe readable.

## Point selectors

`tap`, `doubleTap`, and `longPress` take a point selector: an element selector that may also set `timeout`.

| Field | Type | Default | Meaning |
|---|---|---|---|
| `timeout` | number, `0 < n <= 60` ([`point_selector.py`](../../../bajutsu/common/scenario/models/point_selector.py)) | 10 ([`CSS_TAP_TIMEOUT_DEFAULT_S`](../../../bajutsu/common/drivers/playwright/playwright_driver.py)) | How long a `css` tap waits for exactly one visible, uncovered match. |

`timeout` without `css` fails to load. A selector without `css` does not wait for its element: see the next section.

## Resolution

A step that acts on an element resolves its selector against the current screen once. It does not wait for the element: put a [wait](waits.md) before the step.

| Matches | Result |
|---|---|
| Exactly one | The step acts on it. |
| None | The step fails with `no match: <selector>`. |
| Two or more | The step fails with `N elements matched <selector> — add `within` or `index` to disambiguate`. |
| `index` out of range | The step fails with `index N is out of range for M candidates`. |

An ambiguous selector fails at once ([`resolve_unique`](../../../bajutsu/common/drivers/base/_functions.py)). The runner never acts on the first match.

- **Duplicates collapse.** Candidates that report identical content count as one.
- **`other` ties drop.** Generic `other` elements leave a tie first, unless `traits` names `other`. `index` counts across the survivors.
- **A target must be reachable.** A covered unique match fails with `ElementNotTappable`. A tap scrolls to clear it and retries once ([`gestures.py`](../../../bajutsu/common/orchestrator/actions/handlers/gestures.py)).

Assertions resolve the same way, except that `exists` and `count` accept any number of matches. See [assertions](assertions.md#selector-resolution-by-kind).

## Stability ladder

The determinism audit grades each selector by its strongest field ([`audit`](../../../bajutsu/analysis/audit/_functions.py)).

| Grade | Selector |
|---|---|
| stable | `id` or `idMatches`, with no `index` |
| moderate | `label`, `labelMatches`, `traits`, `value`, `tag`, or `within` alone |
| fragile | `index` in any selector, or any `css` |

The audit counts every `css` selector and lists each as a `css-selector` finding. The finding and the grade differ, because the grading walk skips some positions.

| The `css` selector sits in | Grade |
|---|---|
| A `tap`, `doubleTap`, `longPress`, `type`, `swipe`, `pinch`, `rotate`, `drag`, or `scroll` target | fragile |
| A `wait`, an `extract`, a `forEach`, an `if` or `while` condition, or an assertion | fragile |
| A `select`, `clear`, `delete`, `paste`, `press`, `selectOption`, or `chooseFiles` target, a `visual` element or mask, an `interrupts` condition, or a `web` or `app` block | unchanged |

The graded rows apply in every phase of a scenario and in `expect`.

Prefer `id`. Use `label` to disambiguate and `within` to scope. Use `tag` to narrow an element or to reach one that has no id. Use `index` or `css` when nothing else works. The report lists each `tag` selector as a `tag-selector` finding, so a team can count them.

## Platform mapping

The mapping lives in [`xcuitest`](../../../bajutsu/common/drivers/xcuitest/), [`adb`](../../../bajutsu/common/drivers/adb/), and [`playwright`](../../../bajutsu/common/drivers/playwright/).

| Field | iOS (XCUITest) | Android (adb) | Web (Playwright) |
|---|---|---|---|
| `id` | `accessibilityIdentifier` | `resource-id`, package prefix stripped | First present attribute of the target's `driver.idAttributes`, default `data-testid` |
| `label` | `accessibilityLabel` | `text` | `aria-label`, an associated `<label>`, or the element's text |
| `value` | `accessibilityValue` | `content-desc`; for an editable field its `text` | The form value, or `aria-valuetext` / `aria-valuenow` |

Android view ids cannot hold `.` or `-`, so `stable.refresh` surfaces as `stable_refresh`. The id list covers it ([`adb/_functions.py`](../../../bajutsu/common/drivers/adb/_functions.py)). A clickable Android node with no text takes its label from its descendants.

## Example

```yaml
- tap: { id: login.submit }
- tap: { label: Search, traits: [button] }
- tap: { idMatches: "list.row.*", index: 0 }
- tap: { id: row.delete, within: { id: list.main } }
- tap: { css: ".cal__day[data-day='15']", timeout: 5 }
- tap: { label: Discard, within: { tag: dialog } }
- assert: [{ exists: { tag: h2, label: Confirm, within: { tag: dialog } } }]
```

## References

- [`bajutsu/common/scenario/models/selector.py`](../../../bajutsu/common/scenario/models/selector.py)
- [`bajutsu/common/drivers/base/_functions.py`](../../../bajutsu/common/drivers/base/_functions.py)
- [`element_selector.py`](../../../bajutsu/common/scenario/models/element_selector.py)
- [`point_selector.py`](../../../bajutsu/common/scenario/models/point_selector.py)
- [`audit/_functions.py`](../../../bajutsu/analysis/audit/_functions.py)
