**English** · [日本語](BE-0527-press-key-step-ja.md)

# BE-0527 — Add a press step that sends a fixed vocabulary of keys to the focused element

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0527](BE-0527-press-key-step.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0527") |
| Implementing PR | [#2679](https://github.com/bajutsu-e2e/bajutsu/pull/2679) (units 1–6) |
| Topic | Scenario authoring features |
| Related | [BE-0464](../BE-0464-web-navigate-step/BE-0464-web-navigate-step.md), [BE-0265](../BE-0265-text-editing-steps/BE-0265-text-editing-steps.md), [BE-0489](../BE-0489-paste-step/BE-0489-paste-step.md), [BE-0128](../BE-0128-device-step-capability-preflight/BE-0128-device-step-capability-preflight.md), [BE-0212](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities.md), [BE-0062](../BE-0062-playwright-codegen/BE-0062-playwright-codegen.md) |
<!-- /BE-METADATA -->

## Introduction

A [scenario](../../docs/reference/glossary.md) can type text but cannot press one key. The
`type` step takes `text`, `into`, and `submit`. The steps of
[BE-0265](../BE-0265-text-editing-steps/BE-0265-text-editing-steps.md) select, clear, delete, and copy.
No step presses Enter to confirm a suggestion. None presses Escape to close a dialog, Tab to move
focus, or an arrow key to move through a list.

This item adds a `press` step. It sends one key from a fixed vocabulary to the focused element. An
optional count repeats the key. Each backend declares the keys it can send. Preflight blocks a
scenario that asks for a key the backend lacks, before the run starts.

## Motivation

Keyboard-driven interfaces are common, and a test cannot reach them today. An autocomplete often
selects a suggestion with the down arrow and confirms it with Enter. Tapping the suggestion does not
always confirm. A dialog may close on Escape and offer no close button. A date field may commit its
value when Tab leaves it. An accessibility rule may demand that a flow work from the keyboard alone.
No scenario can check that.

The workarounds fail in different ways. A control character in `type` text hides the intent. Each
backend delivers that character differently. Tapping a button with the same effect needs a button,
and some interfaces have none. Neither workaround tests the keyboard path itself.

A free-form key string would close the gap but weaken determinism. Each backend names and delivers
keys differently. A fixed vocabulary keeps the step deterministic. The same key and count produce
the same input on a given backend. A key the backend cannot send fails before the run.

After this item ships, a web scenario can run `press: Escape` and assert that the dialog disappears.
The run's action log records what the driver did, and it shows the key and the count. On a backend
without the key, the same scenario fails in preflight. The error names the key and the backend.

## Detailed design

### Step shape

```yaml
- tap: { id: city-search }
- type: { text: "Kyo" }
- press: ArrowDown                        # shorthand for { key: ArrowDown }
- press: { key: Enter }
- press: { key: Tab, count: 2 }
- press: { key: Escape, into: { id: city-search } }
```

| Field | Meaning |
|---|---|
| `key` | One name from the vocabulary below. Required. |
| `count` | How many times to press the key. Defaults to 1. A fixed upper bound caps it. |
| `into` | An optional selector naming a focusable element. The step taps it first to focus it, as `type` does. |

A tap on a non-focusable container leaves focus elsewhere, so the key would not reach it. Preflight cannot see that. The author names a field, not a container.

Without `into`, the key goes to the element that holds focus at that moment. A bare string is the
shorthand for `{ key: <string> }`.

### The vocabulary

The vocabulary has fourteen keys:

- `Enter`, `Escape`, `Tab`, `Space`
- `Backspace`, `Delete`
- `ArrowUp`, `ArrowDown`, `ArrowLeft`, `ArrowRight`
- `Home`, `End`, `PageUp`, `PageDown`

The names follow Playwright's key names. The scenario model validates them as an enumeration. A name
outside the list fails at load time, before the run picks a backend.

This item leaves modifier keys out. A combination such as Cmd+A means Meta on macOS and Control
elsewhere. Each backend reaches it differently. The common combinations already have steps:
`select`, `copy`, and `paste`. The one real loss is Shift+Tab, which moves focus backward. A later
item can add a `modifiers` field once a concrete need and a per-backend mapping exist.

### Preflight and capabilities

Each backend declares the keys it can send as capability tokens, one per key. The style follows the
per-operation tokens of
[BE-0212](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities.md).
Preflight maps each `press` step to its key's token. It reuses the mechanism that
[BE-0128](../BE-0128-device-step-capability-preflight/BE-0128-device-step-capability-preflight.md)
built for device-control steps.

A backend declares its tokens in the same unit that adds its mapping. It declares a key's token once
it can send that key. The guarantee below then holds after every merged unit.

Until a backend's unit lands, no backend declares the tokens that unit 1 adds. Preflight blocks
every `press` in the meantime.

A scenario that asks for an undeclared key fails before the run. The error names the key and the
backend. A backend sends no key outside its declaration. The step cannot fail midway on a missing
key.

Preflight skips the steps inside `web:` and `app:` blocks by default. A `press` inside either block
would then pass preflight and could fail midway. To close that gap, preflight walks into both
blocks for `press`, as it does for `navigate`
([BE-0464](../BE-0464-web-navigate-step/BE-0464-web-navigate-step.md)).

Inside `web:`, preflight blocks a `press` by its location, whatever key tokens the backend declares.
The web-view context driver sends no keys. This location rule is new. The `navigate` walk gates by
token alone. Every backend that runs a `web:` block will declare key tokens. A token check alone
would let the step through.

An `app:` block runs its steps on the same native driver, so a `press` there can send keys. Preflight
gates a `press` found inside `app:` by the backend's key tokens. No location rule applies there.

### Actuation per backend

The driver gains one method, `press_key(key, count)`. Each backend maps the vocabulary onto its own
input path.

| Backend | Mapping |
|---|---|
| Web (Playwright) | `page.keyboard.press` with the key name, `count` times. |
| Android (adb) | `input keyevent` with the matching key code. |
| iOS (XCUITest) | A runner endpoint that types the matching `XCUIKeyboardKey`. |

On the web, the implementation confirms that Playwright accepts `Space` by name.

On Android, the keys map to these key codes:

| Keys | Key codes |
|---|---|
| Enter, Escape | `KEYCODE_ENTER`, `KEYCODE_ESCAPE` |
| Tab, Space | `KEYCODE_TAB`, `KEYCODE_SPACE` |
| Backspace, Delete | `KEYCODE_DEL`, `KEYCODE_FORWARD_DEL` |
| The four arrows | `KEYCODE_DPAD_UP`, `_DOWN`, `_LEFT`, `_RIGHT` |
| Home, End | `KEYCODE_MOVE_HOME`, `KEYCODE_MOVE_END` |
| PageUp, PageDown | `KEYCODE_PAGE_UP`, `KEYCODE_PAGE_DOWN` |

On iOS, the endpoint follows the style of the existing `/deleteText`. Some keys need an explicit
mapping, because the constants do not match the vocabulary by name. `Enter` maps to
`XCUIKeyboardKey.return`, not `XCUIKeyboardKey.enter`, which is the numeric-keypad Enter. The arrows
map to `upArrow`, `downArrow`, `leftArrow`, and `rightArrow`.

`XCUIKeyboardKey.delete` is backspace, and the `delete` step of [BE-0265](../BE-0265-text-editing-steps/BE-0265-text-editing-steps.md) types a run of it. `Backspace`
maps to `XCUIKeyboardKey.delete`, and `Delete` maps to `XCUIKeyboardKey.forwardDelete`.

The iOS mapping needs a measurement during implementation. [BE-0265](../BE-0265-text-editing-steps/BE-0265-text-editing-steps.md) and [BE-0489](../BE-0489-paste-step/BE-0489-paste-step.md) measured their own
methods the same way. Whether a key event reaches the app may depend on the Simulator's
hardware-keyboard setting. A key that the app does not observe may arrive and change nothing. The
implementation records which keys it can show working on the Simulator. The iOS backend declares
those keys. The other keys stay undeclared, and preflight blocks them with a clear error.

The real-device route (`runsOn.ios.kind: device`) leaves out the key tokens. It already leaves out
the simctl-backed families the same way. A measurement on a physical device can add the tokens
later. The live WebDriver route declares none.

Bajutsu leaves the Simulator's hardware-keyboard setting as it finds it. Connecting the hardware
keyboard hides the on-screen keyboard for the whole device. That change would alter `type` and
screenshots in other scenarios on the same device. The measurement uses the default setting.

The setting belongs to the Simulator on each machine, so it can differ from one run to the next. If the
measurement shows that delivery depends on it, a static declaration cannot hold. The iOS route then
reads the setting and narrows its key tokens in `capabilities_for_run`. That function already
narrows the static set for the real-device route. A machine whose setting differs then fails in
preflight, instead of sending a key that does nothing.

If iOS proves too narrow, a first release on web and Android is a fallback. The capability
declaration makes a smaller set of backends cost nothing extra.

The web-view context driver raises `UnsupportedAction`, as it does for the text-editing steps.

### Determinism and recording

A key press is a fixed input, so the step stays inside the determinism model.

- The step adds no `sleep`, no retry on its own result, and no Large Language Model (LLM) call.
- The step does not wait for the effect of the key. A later assertion or condition wait observes the
  effect, as it does after a `tap`.
- The step has no state of its own to assert. Verification targets what the key changes. Examples
  are an element that disappears, a `value` that changes, and a focus that moves.

The driver records one `pressKey` actuation per `press` step. An `into` first records its own `tap`
actuation, as it does for `type`. The `pressKey` record holds the key name and the count. `Actuation`
gains `key` and `count` fields for that purpose. The `key` field holds a vocabulary name and never
authored text. `type` leaves its text out of the record because the text can be a secret. A key from
the fixed vocabulary carries no secret. The record shows a reader what ran, at no cost.

### Relation to existing steps

`press: Backspace` sends a raw key. `delete` from [BE-0265](../BE-0265-text-editing-steps/BE-0265-text-editing-steps.md) removes a given number of characters from a
field it focuses. `press: { key: Backspace, count: N }` sends the same key with no field in mind.
Use `delete` to edit a field's text, and `press` when the test is about the key itself. `type` declares a `submit` flag, but no handler or driver acts on it today. The `press: Enter` step is how a scenario presses Enter. `back` stays the system-back step.

### Codegen

Each emitter maps the step to a native call. Codegen emits real code and no `// TODO` stub.
Playwright gets `keyboard.press`. UI Automator gets `pressKeyCode`. XCUITest gets a typed
`XCUIKeyboardKey`.

For iOS, the emitter works from the backend's static declaration, which the driver advertises. A key
missing from that set raises `CodegenError` ([BE-0297](../BE-0297-codegen-xcuitest-dsl-coverage/BE-0297-codegen-xcuitest-dsl-coverage.md)). Suppose the measurement makes
`capabilities_for_run` narrow the set per machine. Codegen cannot follow that, because it has no
Simulator attached. On a machine whose keyboard setting narrows the run's set, an emitted call may
then do nothing. The run's preflight would have blocked that call.

### Work breakdown (MECE)

1. Scenario model and load-time validation: the vocabulary, the shorthand, `count`, and `into`.
   Preflight work lands in the same unit. It adds the key tokens, which no backend declares yet. It
   adds the walk into `web:` and `app:`, and the `web:` location rule. Preflight then blocks every
   `press` until a backend's own unit declares its tokens.
2. Driver method and the web backend. The unit adds the web backend's key tokens, the `pressKey`
   gesture, and its `key` and `count` fields.
3. Android backend mapping, with its key tokens.
4. iOS runner endpoint and driver mapping, with its key tokens. The key measurement taken during
   implementation belongs here too.
5. Codegen for the three emitters.
6. Bilingual docs and a showcase scenario that closes a dialog with Escape.

## Alternatives considered

- **Control characters in `type` text.** Not adopted. The intent is hard to read. Each backend
  delivers a control character differently.
- **Tapping an on-screen button with the same effect.** Not adopted as a substitute. Some interfaces
  have no such button, and a tap never tests the keyboard path itself.
- **A free-form key string.** Not adopted. Backends name keys differently. A typo or an unsupported
  name would fail late or go unnoticed. The enumeration fails at load.
- **One step per key, such as `enter` and `escape`.** Not adopted. Fourteen near-identical steps
  would grow the schema. One step with an enumerated `key` gains the same reach.
- **Modifier combinations in this item.** Deferred. The modifier differs between macOS and other
  systems. The common combinations already have steps.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Scenario model, load-time validation, and the preflight check
- [x] Driver method, the web backend, its key tokens, and the actuation fields
- [x] Android backend mapping and key tokens
- [x] iOS runner endpoint, driver mapping, and key tokens
- [x] Codegen for the three emitters
- [x] Bilingual docs and a showcase scenario

Log:

- Proposed.
- [#2679](https://github.com/bajutsu-e2e/bajutsu/pull/2679): units 1 and 2.
  - The `press` step loads with its fourteen-key vocabulary and an optional `into`. A cap of 50
    bounds its `count`.
  - Preflight gates each key on its own `pressKey.<Key>` token. It follows `app:` blocks and
    interrupts, and stops a `press` inside `web:` by location.
  - Every driver gains `press_key`. The web backend and the fake driver declare all fourteen tokens.
  - The action log records a `pressKey` gesture with its `key` and `count`.
  - Playwright's keyboard layout lists every vocabulary name, `Space` included.
- [#2679](https://github.com/bajutsu-e2e/bajutsu/pull/2679): unit 3.
  - The adb backend sends each key's code `count` times in one `input keyevent` call. It declares
    all fourteen tokens.
  - It arms the read barrier when the device clock answers, as `select_all` does. A key may change
    nothing on screen, and the dump path could then wait out its whole budget.
  - Every backend now records a `pressKey` on the `key` channel.
- [#2679](https://github.com/bajutsu-e2e/bajutsu/pull/2679): units 4 to 6, which complete the item.
  - Unit 4 adds `POST /pressKey` to the iOS runner, on both transports. It types the key's
    `XCUIKeyboardKey` on the app.
  - The Simulator measurement ran a generated XCUITest on iOS 27.0. The keyboard setting stayed at
    its default. `Enter`, `Space`, and `Backspace` reached the app.
  - The caret keys, `Delete`, and `Tab` arrived and changed nothing. `Escape` over a sheet found no
    keyboard focus to type into.
  - The iOS Simulator route declares the three keys that worked. A real device and the live
    WebDriver route declare none.
  - The measurement covered the default setting alone. So `capabilities_for_run` does not read the
    setting. A measurement with the hardware keyboard connected could widen the set later.
  - Unit 5: the Playwright, UI Automator, and XCUITest emitters emit native key presses. The
    XCUITest emitter refuses a key the iOS backend does not declare with a `CodegenError`.
  - Unit 6 documents the step in both doc languages. The web demo gains a native `<dialog>` and
    `press.yaml`. The scenario edits a field with arrow and delete keys, then closes the dialog with
    `Escape`. It passes against Chromium.

## References

- [BE-0265](../BE-0265-text-editing-steps/BE-0265-text-editing-steps.md): the text-editing steps whose
  shape and per-backend triage this item follows.
- [BE-0489](../BE-0489-paste-step/BE-0489-paste-step.md): the paste step, a precedent for measuring an
  iOS keyboard behavior before promising it.
- [BE-0128](../BE-0128-device-step-capability-preflight/BE-0128-device-step-capability-preflight.md)
  and [BE-0212](../BE-0212-granular-device-control-capabilities/BE-0212-granular-device-control-capabilities.md):
  the preflight mechanism and per-operation tokens this item reuses.
- [BE-0062](../BE-0062-playwright-codegen/BE-0062-playwright-codegen.md): the Playwright emitter that
  this item extends to map `press` to `keyboard.press`.
