# Scenario steps: input

A step sets one action and optional modifiers. This page defines that frame. It also covers the
input actions: taps, text, keys, and gestures. Each action links to its
key table in the [generated step schema](../generated/scenario-steps.md).

## The step frame

A step is one mapping. It holds one action key and any of the modifiers below. Two actions
in one step, or none, fail at load ([`Step`](../../../bajutsu/common/scenario/models/steps/step.py)).

| Modifier | Meaning |
|---|---|
| `name` | The step's label in the report. It must not contain `/` or `\`, and must not be `.` or `..` ([`step.py`](../../../bajutsu/common/scenario/models/steps/step.py)). |
| `capture` | Evidence tokens for this step, such as `screenshot.after`. See [evidence](evidence.md#step-capture). |
| `extract` | Map of variable name to `{ sel, prop }`. `prop` is `value` (default), `label`, or `identifier` ([`extract.py`](../../../bajutsu/common/scenario/models/steps/extract.py)). |
| `from` | The natural-language phrase `record` wrote the step from. `run` ignores it. |
| `target` | The target the step runs on. See [multi-target](multi-target.md). |

- `extract` reads the screen after the step succeeds and stores each value as `${vars.<name>}`.
  A selector that is ambiguous or missing, or a property that is empty, fails the step.
- `capture` and `extract` fail at load on control-flow steps and on `web`, `app`, and `group` ([`step.py`](../../../bajutsu/common/scenario/models/steps/step.py)).
- `use` takes `target` alone. See [control flow](control-flow.md).
- A `steps` list with a `target` is a target group. See [multi-target](multi-target.md).
- [Selectors](selectors.md) define the selector fields. An ambiguous or missing selector fails
  the step at once.
- A tap on a covered element scrolls down by up to 3 steps, then up by up to 6 steps ([`gestures.py`](../../../bajutsu/common/orchestrator/actions/handlers/gestures.py)). Once the
  element is tappable, the tap runs again. If neither direction helps, the step fails and names
  what covers the element. On web, a tap on an element whose center is outside the viewport enters
  the same recovery. When that still fails, the step names the center rather than a cover. A `css`
  selector skips the recovery and takes the driver's own wait under [Taps](#taps) instead.

Other pages define these actions:

- [`wait` and `sleep`](waits.md)
- [`assert`](assertions.md)
- [Control flow](control-flow.md): `use`, `group`, and the branch and loop steps

Every step needs the baseline `query` and `elements` capabilities. Preflight turns down a step that
needs a token the backend lacks. It runs before any device work and names each such step ([`capability_preflight.py`](../../../bajutsu/common/capability/capability_preflight.py)). The
tokens are in [backend capabilities](../generated/capabilities.md).

A live Appium iOS endpoint declares these tokens and no others ([`xcuitest_live`](../../../bajutsu/common/drivers/xcuitest_live/)):

- `query`, `elements`, and `screenshot`
- `semanticTap`
- `conditionWait` and `multiTouch`

## Taps

| Form | Keys |
|---|---|
| `tap: <selector>` | [PointSelector](../generated/scenario-steps.md#pointselector) |
| `doubleTap: <selector>` | [PointSelector](../generated/scenario-steps.md#pointselector) |
| `longPress: { sel, duration }` | [LongPress](../generated/scenario-steps.md#longpress) |
| `tapPoint: { x, y }` | [TapPoint](../generated/scenario-steps.md#tappoint) |

- `tap`, `doubleTap`, and `longPress` resolve one element and act on its center. `duration` is in
  seconds. Zero, a negative value, or a value above 30 fails at load
  ([`long_press.py`](../../../bajutsu/common/scenario/models/actions/long_press.py)).
- A `css` selector adds `timeout` (seconds, above 0 and at most 60). The driver waits that long
  for one visible, uncovered match. `timeout` without `css` fails at load ([`PointSelector`](../../../bajutsu/common/scenario/models/point_selector.py)).
- `tapPoint` takes fractions of the app window, from 0 to 1 with a top-left origin. A value
  outside that range fails at load ([`tap_point.py`](../../../bajutsu/common/scenario/models/actions/tap_point.py)). Use it for a control the accessibility tree does not
  expose.
- Platforms: all backends. `css` needs the `cssSelector` capability, so it runs on web alone ([capabilities](../generated/capabilities.md)).

## Text entry

| Form | Keys |
|---|---|
| `type: { text, into? }` | [TypeText](../generated/scenario-steps.md#typetext) |
| `select: { into }` | [SelectText](../generated/scenario-steps.md#selecttext) |
| `clear: { into }` | [Clear](../generated/scenario-steps.md#clear) |
| `delete: { into, count }` | [Delete](../generated/scenario-steps.md#delete) |
| `copy: {}` | [Copy](../generated/scenario-steps.md#copy) |
| `paste: { into }` | [Paste](../generated/scenario-steps.md#paste) |

- `type` taps `into` to focus it, then types `text`. Without `into` it types into the focused
  element ([`type_text.py`](../../../bajutsu/common/scenario/models/actions/type_text.py)). To
  confirm the input, send a [`press: Enter`](#keys) step.
- `select` selects the whole content of the field (`mode: all` is the sole mode, per [`select_text.py`](../../../bajutsu/common/scenario/models/actions/select_text.py)).
- `copy` copies the active selection. It fails when no `select` step directly precedes it. Any
  action other than `select` or `copy` clears the selection ([`gestures.py`](../../../bajutsu/common/orchestrator/actions/handlers/gestures.py)).
- `paste` focuses the field and pastes the clipboard over any selection. Seed the clipboard with
  [`setClipboard`](steps-app-device.md#clipboard-and-keychain).
- `clear` empties the field. It reads the reported `value` first and skips an empty one. A backend
  that does not mirror text into `value` keeps the text ([`gestures.py`](../../../bajutsu/common/orchestrator/actions/handlers/gestures.py)).
- `delete` removes `count` characters from the end of the field. `count` is at least 1 ([`delete.py`](../../../bajutsu/common/scenario/models/actions/delete.py)).
- Check the outcome of `clear`, `delete`, and `paste` with a `value` assertion.
- Platforms: all backends. `select`, `copy`, and `paste` need `textSelection`, which every
  backend declares. `clear` and `delete` need no token.

## Keys

Form: `press: <key>` or `press: { key, count?, into? }`. Keys: [Press](../generated/scenario-steps.md#press).

| Key | Values |
|---|---|
| `key` | `Enter`, `Escape`, `Tab`, `Space`, `Backspace`, `Delete`, `ArrowUp`, `ArrowDown`, `ArrowLeft`, `ArrowRight`, `Home`, `End`, `PageUp`, `PageDown` ([`PRESS_KEYS`](../../../bajutsu/common/drivers/base/_shared.py)) |
| `count` | 1 to 50, default 1 ([`press.py`](../../../bajutsu/common/scenario/models/actions/press.py)) |
| `into` | A selector tapped first to focus it |

- `press` does not wait for the key's effect. Follow it with an assertion or a condition wait.
- Each key needs its own `pressKey.<Key>` capability. A backend lacking one fails preflight with
  the key named.
- Platforms: web and Android send every key. iOS XCUITest on the Simulator sends `Backspace`,
  `Enter`, and `Space`. A physical iOS device sends none ([`IOS_PRESS_KEYS`](../../../bajutsu/common/drivers/xcuitest/xcuitest_driver.py)).
- A `press` inside a `web:` block is an error. Move it out of the block.

## Pickers and files

| Form | Behavior | Platforms |
|---|---|---|
| [`selectOption: { sel, option }`](../generated/scenario-steps.md#selectoption) | Sets a native `<select>` and sends `input`, then `change`. `option` matches the option's value, not its label. The step fails when the `<select>` or the option is not enabled. | Web |
| [`setPickerValue: { sel, value }`](../generated/scenario-steps.md#setpickervalue) | Moves one wheel to the row whose value is `value`. `sel` must match one wheel. A multi-component picker takes one step per wheel. | iOS XCUITest, Android |
| [`selectPhotos: { indices, timeout }`](../generated/scenario-steps.md#selectphotos) | Taps the grid cells at the zero-based `indices` in an open system photo picker, then confirms. `indices` is non-empty, has no repeats, and has no negatives ([`select_photos.py`](../../../bajutsu/common/scenario/models/actions/select_photos.py)). `timeout` bounds the grid wait and the confirm control. | iOS XCUITest, Android |
| [`chooseFiles: { into, files }`](../generated/scenario-steps.md#choosefiles) | Sets the files of an `<input type=file>` without opening the OS dialog. A hidden input works. | Web |

- `files` is a non-empty list of paths. A path resolves against the scenario file's directory.
  It must stay inside the root that file loads under. The page sees each file by base name ([`choose_files.py`](../../../bajutsu/common/scenario/models/actions/choose_files.py)).
- `selectPhotos` needs the picker already open and photos seeded with the `seedPhotos` setting.
  See [phases](phases.md).

## Gestures

| Form | Behavior |
|---|---|
| [`swipe`](../generated/scenario-steps.md#swipe) | Either `{ on, direction, amount? }` or `{ from: [x, y], to: [x, y] }`, never both. The directional form scrolls from the element's center. The coordinate form is a literal pointer drag in screen coordinates. |
| [`drag`](../generated/scenario-steps.md#drag) | `{ on, direction, amount? }`. A real pointer drag that moves the grabbed element. |
| [`scroll`](../generated/scenario-steps.md#scroll) | `{ to, direction?, within?, amount?, maxScrolls? }`. Scrolls until `to` is on screen. |
| [`pinch: { sel, scale }`](../generated/scenario-steps.md#pinch) | Two-finger magnify. `scale` above 1 zooms in, between 0 and 1 zooms out. |
| [`rotate: { sel, radians }`](../generated/scenario-steps.md#rotate) | Two-finger rotation. A positive `radians` turns clockwise. |

- `amount` is a fraction of the screen, above 0 and at most 1.
  It applies to the directional form.
  Code: [source](../../../bajutsu/common/scenario/models/actions/swipe.py).
- On web, a directional `swipe` is a wheel or touch scroll and does not move a grabbed element.
  Use `drag` for a divider, slider, or handle. On iOS and Android the two coincide.
- On web, touch input needs a Chromium-based browser kind. A device preset on Firefox or WebKit
  uses the mouse and wheel instead, and a mobile WebKit preset has no wheel either, so preflight
  refuses a `scroll` or a directional `swipe` on one.
- `swipe` `direction` is the finger's direction. `scroll` `direction` is the direction the content
  moves, so `down` reveals items below the fold. The default is `down`.
- `scroll` is a condition wait. It stops when the center of `to` is on screen. It fails after
  `maxScrolls` steps (default 15), or when a step stops changing the scrolled region ([`scroll.py`](../../../bajutsu/common/scenario/models/actions/scroll.py), [handler](../../../bajutsu/common/orchestrator/actions/handlers/scroll.py)).
  `within` limits the gesture to one scrollable container.
- Platforms: all backends. `pinch` and `rotate` need `multiTouch`. Every backend declares it, except WebKit
  and Firefox web targets, which preflight refuses.

## Example

```yaml
- name: edit a field, then scroll to a row
  steps:
    - type: { text: "Horse 3", into: { id: search.field } }
      extract:
        typed: { sel: { id: search.field } }
    - select: { into: { id: search.field } }
    - copy: {}
    - press: { key: Backspace, count: 2, into: { id: search.field } }
    - scroll: { to: { id: row.20 }, direction: down, maxScrolls: 20 }
    - drag: { on: { id: divider }, direction: right, amount: 0.3 }
```

## References

- [`bajutsu/common/scenario/models/`](../../../bajutsu/common/scenario/models/)
- [`bajutsu/common/orchestrator/actions/handlers/gestures.py`](../../../bajutsu/common/orchestrator/actions/handlers/gestures.py)
- [`steps/step.py`](../../../bajutsu/common/scenario/models/steps/step.py)
- [`handlers/scroll.py`](../../../bajutsu/common/orchestrator/actions/handlers/scroll.py)
- [`capability_preflight.py`](../../../bajutsu/common/capability/capability_preflight.py)
