**English** · [日本語](BE-0523-web-tap-through-owning-label-ja.md)

# BE-0523 — Treat a tap on a target's own label as a hit on the web backend

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0523](BE-0523-web-tap-through-owning-label.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0523") |
| Implementing PR | [#2677](https://github.com/bajutsu-e2e/bajutsu/pull/2677) |
| Topic | Driver & backend architecture |
| Related | [BE-0349](../BE-0349-tap-target-hittability-check/BE-0349-tap-target-hittability-check.md), [BE-0373](../BE-0373-xcuitest-refused-tap-descendant-redirect/BE-0373-xcuitest-refused-tap-descendant-redirect.md) |
<!-- /BE-METADATA -->

## Introduction

On the web backend, `tap` clicks the center of the resolved element. It first checks that the point
hits that element. A component library can hide a native `input` behind a styled `label`. A user
presses the `label` and the control works, but the check blocks the scenario.

This item makes such an `input` addressable and tappable by role and name. The tree names the
`input` after its `label`, and the check accepts a hit on that `label`. The click still lands
on the `label`, and the browser forwards it to the control. The actuation record names the
substitution. A target that an unrelated element covers still ends in `ElementNotTappable`.

## Motivation

[BE-0349](../BE-0349-tap-target-hittability-check/BE-0349-tap-target-hittability-check.md) added a
check to `tap`, `double_tap`, and `long_press`. They end in `ElementNotTappable` when another
element covers the target's center. The rule keeps a scenario from passing on a button that no user can press. It also
blocks a pattern that component libraries use for checkboxes and radio buttons.

The library keeps the native `input` for semantics and focus. One common build makes the `input`
transparent and draws a styled `label` above it. A user presses the `label`, and the control
toggles.

Today the web tree does not help the author reach that `input`. The tree takes a name from an
element's `aria-label` or its own text. An `input` named by a `label` alone gets no name. Its trait
comes from the tag, so a radio reads as `textField`. A scenario cannot tell two such radios apart by
role and name.

Even with a `data-testid` on the `input`, the tap still stops. The click point lands on the
`label`. The check, `_point_hits` in the Playwright driver, reports a
cover. The step ends in an error. An author has two workarounds, and neither is good:

- Targeting the `label` breaks when it has no accessible name. It also breaks when two `label`
  elements share one text.
- A coordinate tap gives up the selector and the check together.

The block is a false alarm. The browser defines a click on a `label` as a click on its control.
So the `label` is no cover in any sense that matters to a user. The check should say so. The
record should show that the click went through the `label`.

The outcome to look for after this ships is concrete. A scenario taps a component library's styled
radio button by role and name. The step's actuation record carries a `substitution` token that
names the `label`. A button behind a modal backdrop still ends in `ElementNotTappable`. A truly
covered target behaves as before.

## Detailed design

### Scope: the web backend and the `label` alone

The Playwright backend alone has this problem. Its `tap` clicks a computed coordinate. A visual
layer can sit between the point and the control. The XCUITest backend actuates a handle.
[BE-0373](../BE-0373-xcuitest-refused-tap-descendant-redirect/BE-0373-xcuitest-refused-tap-descendant-redirect.md)
already handles a refused container there. The Android backend has no such pattern.

The rule accepts one kind of hit, a `label` element associated with the target. The browser defines
that association precisely. `HTMLLabelElement.control` resolves the `for` attribute and a wrapping
`label` alike. A click on the `label` or on a non-interactive descendant of it activates that control. An interactive descendant
is different. A click on it runs that element's own action, and the browser does not forward it. A link or a button inside the `label` is such a descendant.

The first draft of this idea also accepted a hit on an ancestor of the target. This item does not.
No browser rule forwards a click from an ancestor to a descendant. A click on an ancestor runs the
ancestor's handlers and never reaches the target's. Accepting it would let a scenario pass on a
press that does nothing to the target. That false pass is what [BE-0349](../BE-0349-tap-target-hittability-check/BE-0349-tap-target-hittability-check.md) exists to prevent. Ancestors
stay out until a measured case shows a pattern that needs them.

The item also covers one build of the pattern alone, the transparent `input` under its `label`.
Some libraries instead move the `input` off screen or clip it to one pixel away from the `label`.
There the click point is the `input`'s own center, which is not on the `label`. Today an
off-viewport point even reads as a hit. The click then lands nowhere. The measurement below decides
whether that build needs its own design. One option is aiming at the `label`'s center.

### Naming a labelled control in the tree

The web tree reader is `QUERY_JS` in `bajutsu/common/drivers/dom.py`. It changes in two ways for
a native control:

- **Name.** Precedence becomes `aria-label`, then the text of the control's first associated
  `label`, then the control's own text. Every labelable element lists its associated `label`
  elements as `el.labels`. The rule reaches `<input>`, `<select>`, and `<textarea>` alike.
- **Trait.** An `input` of type `checkbox` or `radio` without a `role` attribute reports its type
  as its role. The existing role map turns both into the `switch` trait. It already does the same
  for an Accessible Rich Internet Applications (ARIA) `role=radio`.

A scenario can then write `tap: { label: "Express shipping", traits: [switch] }`. The trait matters
here. A `label` that owns text also appears in the tree as a text record with the same name. The
name alone would then be ambiguous. Prime directive 2 makes that ambiguity an error, never a guess.

Every web scenario sees this change, not the tap path alone. A checkbox or a radio that
read as `textField` reads as `switch` after the change. Any native control with an associated `label` gains
that `label`'s name. That includes a text field, a `<select>`, and a `<textarea>`. A selector that
matched a `label`'s text record by name alone now matches the control too. It then ends in an
ambiguity error and needs a trait or an identifier added. A
scenario that matched the old trait needs its selector updated. `docs/drivers.md` records the new
naming rule and the trait change.

Two more surfaces share this reader:

- **The Swift copy.** `BajutsuKit` holds a copy of `QUERY_JS` named `queryJS` in its
  `BajutsuWebView.swift` file. The test `tests/test_dom_query_js_sync.py` keeps the two copies
  equal byte for byte in the regular suite. The Swift copy changes in the same pull request, so the
  hybrid WebView bridge maps a page to the same elements as the Playwright backend.
- **The hybrid WebView tree.** The bridge reads its records with the same parser and role map. The trait and name change reaches the iOS hybrid WebView tree as well as web
  scenarios.

### The check

`_point_hits` already walks the ancestor chain of the hit element, looking for the target. It gains
one more way to accept. Suppose the hit element or one of its ancestors is a `label`. If that
`label`'s `control` is the target, the point counts as a hit. The rule leaves out one case. The hit
element, or an element between it and the `label`, can be interactive and not the target.
Such an element is a native control, a link, or an element whose `role` names an interactive control. The
browser does not forward that click. The check then reports the cover as it does today. The check finds the target as it does
today, by `data-testid` or by matching rect and accessible name. The name it compares follows the
new precedence. The check and the tree then give a control the same name. `_hit_result.py` gains a field that records
a hit through the owning `label`.

Four methods reach the check through `_center_checked`. They are `tap`, `double_tap`,
`long_press`, and `select_option`. All four change together. `select_option` needs one more change. After the check,
it calls `closest('select')` on the hit element. A hit on a `label` finds no `<select>` that way. When the
hit goes through an owning `label`, `select_option` takes the `<select>` from `label.control`. `is_tappable` calls `_point_hits` as well, so it agrees with the actuation. A double tap
on the `label` toggles the control twice, as a user's double click does. A control with the `disabled` attribute
ignores the forwarded click. The existing check does not read that state, so it stays out of
scope here.

### The actuation record

The step records `substitution: owningLabel`. This is a new member of the `SUBSTITUTIONS` tuple in
the driver's `actuation` package. The token is a fixed string and never authored
text, so prime directive 3 holds. The report badge and the `trace` timeline marker `↷` already show
any substitution token. `docs/evidence.md` lists the new value beside `soleHittableDescendant`.
Implementation settles whether a new token needs a `schemaVersion` bump. It compares against how
version 7 handled the first token.

### Fixtures and measurement

We have not yet measured how the common component libraries build these controls. The first unit of
work is that measurement. It covers one library each from the Material, Bootstrap, and
headless-component families. It records how each library hides the `input`. It also records what
`elementFromPoint` returns over each hidden `input`.
The result decides whether the `label` rule is enough.

The fixtures from that step become driver conformance cases:

- A positive case: a radio under its `label`.
- A negative case: a button behind a modal backdrop.
- A negative case: an `input` covered by a `label` that belongs to a different control.
- A positive case: a `<select>` under its `label`, driven by `select_option`.
- A negative case: a checkbox whose `label` center lands on a link inside the `label`.

## Alternatives considered

- **A `force` option with a mandatory reason.** A step such as
  `tap: { label: ..., force: { reason: ... } }` would send a Document Object Model (DOM) click and
  skip the hit test. It would also pass on covered buttons, which [BE-0349](../BE-0349-tap-target-hittability-check/BE-0349-tap-target-hittability-check.md) blocks on purpose. It needs
  a visible report marker and an `audit` count to stay honest. We defer it. Suppose the measurement
  finds a library pattern that the `label` rule cannot reach. A separate item can then design
  `force` with that evidence in hand.
- **Accept a hit on any ancestor of the target.** Ruled out above. A click on an ancestor never
  reaches the target, so the pass would be false.
- **Target the `label` in the scenario.** This works when the `label` has a unique accessible name.
  It also moves the scenario away from the role and name that a user relies on.
- **Wait until the cover disappears.** `wait until: { gone }` clears a toast or a tooltip. A
  structural cover never goes away, so a wait cannot clear it.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Measure the hit chain over hidden `input` controls in the common component libraries.
- [x] Name a labelled control after its `label`, and report a checkbox or radio as `switch`.
      Mirror the `QUERY_JS` change into `BajutsuKit`'s `queryJS`, which the sync test pins equal.
- [x] Accept a hit through the owning `label` in `_point_hits`, with the new result field.
- [x] Resolve the `<select>` through `label.control` in `select_option`.
- [x] Add the `owningLabel` substitution token and record it from the web driver.
- [x] Add driver conformance fixtures, two positive and three negative.
- [x] Update `docs/drivers.md`, `docs/evidence.md`, and the `docs/ja/` mirrors.

Log:

- We measured three component libraries on their public demo pages. The libraries came one each
  from the Material, utility-class, and headless-component families. Each probe read what the browser
  hits at a hidden control's own center.
  - The Material-family library draws a transparent `input` over its icon, inside a wrapping
    label. The point hits the control itself, so the check already passed. The gap was the name:
    the tree gave the radio no name and the `textField` trait.
  - The utility-class framework's toggle-button build clips the `input` to nothing. A sibling label
    sits over it. The point hits the `label`, which is not an ancestor of the
    hidden control. This build is the one the `label` rule exists for.
  - The headless-component library renders a `button` with `role=radio`, named by a `label for`.
    The point hits the button itself. The tree now names the button after that label, since a
    button lists its labels the same way.
  - No measured library moved the control off screen, so the label rule is enough. An off-screen
    build needs no design of its own.
- [#2677](https://github.com/bajutsu-e2e/bajutsu/pull/2677): this change ships all seven units.
  - The tree script and its `BajutsuKit` copy name a control after its first label.
  - The tree script reports a checkbox or radio as a switch.
  - `_point_hits` accepts a hit through the target's own label and marks the result as a label hit.
  - `select_option` takes the select element from the label's control.
  - The new `owningLabel` token marks the substitution in the actuation record.
  - The web conformance suite pins two positive and three negative cases.
  - The docs describe the naming rule and the token.
  - A new token value needs no `schemaVersion` bump. Version 7 added the field, and a reader shows
    an unlisted token as opaque text.

## References

- [BE-0349](../BE-0349-tap-target-hittability-check/BE-0349-tap-target-hittability-check.md), the
  tappability check that this item relaxes in one case.
- [BE-0373](../BE-0373-xcuitest-refused-tap-descendant-redirect/BE-0373-xcuitest-refused-tap-descendant-redirect.md),
  which introduced the `substitution` record on the XCUITest backend.
- [HTMLLabelElement.control](https://developer.mozilla.org/en-US/docs/Web/API/HTMLLabelElement/control),
  the browser's definition of the `label`-to-control association.
