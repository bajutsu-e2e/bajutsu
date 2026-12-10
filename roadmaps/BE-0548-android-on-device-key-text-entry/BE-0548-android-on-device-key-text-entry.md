**English** · [日本語](BE-0548-android-on-device-key-text-entry-ja.md)

# BE-0548 — Type 7-bit text on Android with key events injected by the resident server

<!-- BE-METADATA -->
| Field | Value |
|---|---|
| Proposal | [BE-0548](BE-0548-android-on-device-key-text-entry.md) |
| Author | [@0x0c](https://github.com/0x0c) |
| Status | **Implemented** |
| Tracking issue | [Search](https://github.com/bajutsu-e2e/bajutsu/issues?q=is%3Aissue+label%3Aroadmap-tracking+in%3Atitle+"BE-0548") |
| Implementing PR | [#2695](https://github.com/bajutsu-e2e/bajutsu/pull/2695) (units 1–4, 7), [#2712](https://github.com/bajutsu-e2e/bajutsu/pull/2712) (units 5–6) |
| Topic | Platform support |
| Related | [BE-0476](../BE-0476-android-non-ascii-text-entry/BE-0476-android-non-ascii-text-entry.md), [BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md), [BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol.md), [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md), [BE-0233](../BE-0233-adb-clipboard-fidelity/BE-0233-adb-clipboard-fidelity.md), [BE-0489](../BE-0489-paste-step/BE-0489-paste-step.md) |
<!-- /BE-METADATA -->

## Introduction

A `type` step on the Android backend enters 7-bit text through `adb shell input text`. That text is
the character range `str.isascii()` accepts. Each call starts two processes before the first key
reaches the app. One is the `adb shell` client on the computer that runs Bajutsu. The other is the
Java virtual machine of the `input` command on the device.

This item moves the same key events into the resident UI Automator server. That server is the
instrumentation process Bajutsu keeps running on the device. It already reads the hierarchy, taps,
and enters all text outside the 7-bit range. The server builds the events from the
virtual-keyboard character map that `input text` uses. It injects them with `UiAutomation.injectInputEvent`. It then confirms the entry
from the accessibility event stream.

The field still receives real key events, so password fields and key listeners keep working. The
process start-up on every `type` step goes away. The doubt about whether the text arrived goes away
too.

## Motivation

The step-latency investigation behind
[BE-0407](../BE-0407-step-latency-driver-internal-tuning/BE-0407-step-latency-driver-internal-tuning.md)
prices the two process starts. Its
[Android report](../BE-0407-step-latency-driver-internal-tuning/misc/step-performance/reports/android.md)
counts a whole `adb shell input` call at about 70 milliseconds.
[BE-0234](../BE-0234-adb-run-performance/BE-0234-adb-run-performance.md) measured that figure for a
tap. That
figure covers both process starts. A 7-bit `type` step thus spends some 70 milliseconds before any
key event exists.

Text with a literal `%s` pays the `input` start twice. The `input` command reads `%s` as a space
and offers no way to escape that escape. The driver works around the gap with two separate calls
([BE-0476](../BE-0476-android-non-ascii-text-entry/BE-0476-android-non-ascii-text-entry.md)).

The driver also learns nothing about the result. The command exits as soon as it queues the
events. No barrier follows the text either. A lagging field and a field that never got the
text look the same to the next read. Taps already have that answer. The
resident server reports the device-clock mark of the event that published the tap. The next read
waits for that mark and nothing else.

The device-side step executor needs this change too.
[BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol.md)
defines its protocol. A bundled `type` step there reuses the `/type` request shape,
and it types into the focused field. On Android, `/type` is the one way the server enters text
today. That endpoint sets the whole value with `ACTION_SET_TEXT`, and it refuses a password field. A
bundled 7-bit `type` into a password field would stop working, while the same step works today. The
Android executor
([BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md))
cannot call `adb shell` in the middle of a bundled call either.

A later reader can check the outcome in three places:

| Where to look | Expected result |
|---|---|
| The step-latency benchmark, proposed as `step-latency-benchmark` | A 7-bit `type` step on Android runs faster by about the start-up cost above |
| `demos/showcase/scenarios/text_entry_android.yaml` | The scenario still passes on the Compose and Views showcase apps |
| A password field, and text holding `%s` | 7-bit text lands at the caret, and ` 100%sure` arrives intact in one call |

## Detailed design

### A new endpoint, not a mode of `/type`

The server gains `POST /keys`. The body carries the text in base64, the encoding `/type` uses. The
text thus stays out of the request target and out of every log. The query carries the `since` mark,
as it does for `/type`.

We add a path instead of a `/type` query flag, because of how an older server behaves. A server
built before this item would ignore an unknown flag and set the text with `ACTION_SET_TEXT`. That
outcome refuses password fields and skips key listeners, and neither raises an error. An unknown
path answers 404 instead. The driver can then fall back to `input text` with the reason in hand.

### Server steps

1. Wait for the screen the way `/type` does: an accessibility event newer than `since`, then idle.
2. Wait up to the existing focus budget for an editable node to hold input focus. A password field
   qualifies. Key events need neither `ACTION_SET_TEXT` nor a read of the field's text.
3. Turn the text into key events with
   `KeyCharacterMap.load(KeyCharacterMap.VIRTUAL_KEYBOARD).getEvents(chars)`. A character with no
   mapping yields no events, and the server answers 422. The 7-bit range still holds such a
   character: `input_text_can_type` admits every `str.isascii()` character, and the map has no key
   for a control character such as `\x1b`. Such text fails the step today too. The
   `input` command stops with an error on the same unmapped character.
4. Inject each event with `UiAutomation.injectInputEvent(event, true)`. The server already injects
   taps through that call. Each event gets a fresh event time, as a key pressed on a keyboard would.
   When the platform refuses an injection, the loop stops. The reply then carries the server's
   existing inject-error status.
5. After the last injection returns, wait for the app to go idle, within a bounded budget. Then
   take the newest text-change event that postdates the last key-down. The platform names that
   event `TYPE_VIEW_TEXT_CHANGED`. The reply carries the event's device-clock mark. A confirmed tap
   uses the same reply field for its mark. With no such event, the reply marks the entry as unconfirmed.

Step 5 waits for idle because toolkits publish a text change at different times. A View-based field
sends the event while it handles the key. A Compose field sends it from a later pass over its
semantics tree. Either event can arrive before the app handles the last key. The field then holds a prefix of
the text. Idle means no accessibility event arrives for the platform's quiet window. That window
covers the pass a Compose field still owes. The newest event after idle then reflects the whole
text. The on-device check in *Progress* confirms this on both showcase apps.

### Confirmation without comparing the value

Step 5 confirms that the field changed. It does not compare the value with the text. Such a
check would call correct input wrong in each case below, where an app reshapes the input.

| What reshapes the input | What the value shows |
|---|---|
| An input filter, such as a length limit | Characters dropped or rewritten |
| A formatter, such as a phone-number field | Separators inserted |
| A password field | Masked text, or no text |

The scenario's own assertion stays the judge of the value. Prime directive 1 keeps that judgment
machine-checkable, outside the device. The change event decides one question alone. That question
asks whether the next read must wait for the device to publish the text.

### Route in the driver

`AdbDriver.type_text` picks the route from the text and from the lease:

| Text | Resident server | Route |
|---|---|---|
| 7-bit | Running, and answers `/keys` | `POST /keys` |
| 7-bit | Not running after a revive attempt, or answered 404 once on this lease | `adb shell input text`, as today |
| Beyond 7 bits | Any state | `POST /type`, as today |

The text and the server's version decide the route, so every run repeats it (prime directive 2). The
driver remembers a 404 for the rest of the lease. An older server thus costs one extra request.

A server lost in the middle of a lease is the one case that timing can reach. The driver first calls
`_revive_channel_for_text` to bring the server back. Text outside the 7-bit range takes that same
step today. A revived server keeps the text on `/keys`, with its barrier. The fallback to `input text` takes
over when the revive does not bring the server back. That fallback arms no barrier, as every 7-bit
entry does today. We accept that loss on a lease that has lost its server. The dump path that
replaces the server's reads offers no barrier either.

Any other refusal fails the step and never falls back to `input text`. Step 4 returns the inject-error
status after some keys may already have landed. A fallback would then enter those keys twice. A 422
and a missing focus both precede every injection, so nothing has landed yet. They still fail the
step, because the fallback would meet the same state and enter nothing useful.

A request that never left the computer is not a refusal. The server saw nothing, so no key can
arrive twice. The driver types such an entry with `input text`.

A focused node that is not editable is not a missing focus. A custom key pad can take key events
that way, and `input text` types into it today. The server answers 412 before it injects anything,
and the driver types the entry with `input text`.

A confirmed reply sets the read barrier from the returned mark, as a confirmed tap does. An
unconfirmed reply arms the catch-up barrier that pans and `delete_text` already arm.
Today's 7-bit entry arms no barrier at all.

A lost reply follows the rule that `/type` and taps already use. The driver logs a warning and does
not resend, because a resend could enter the text twice. Text that never arrived then trips the
scenario's own assertion.

### What stays the same

The new route enters the characters that `input text` can enter. Both routes use the
virtual-keyboard character map. An Input Method Editor (IME) sees the same kind of injected key
events on both routes. The literal `%s` split stays in `adb.text_script` for the fallback route.
The new route never needs that split.

The endpoint does not check that the focused field is the `into` target. `input text` does not check
it either, and the `into` tap has already moved focus there.

## Alternatives considered

| Alternative | Why we did not choose it |
|---|---|
| `ACTION_SET_TEXT` for every string | It refuses password fields and skips key listeners and IME actions. [BE-0476](../BE-0476-android-non-ascii-text-entry/BE-0476-android-non-ascii-text-entry.md) kept 7-bit text on key events for those reasons. |
| Clipboard plus `KEYCODE_PASTE` | Since Android 10, the focused app and the default IME alone may read the clipboard. The server is neither, so it cannot restore the previous clip. |
| The same paste with the preview hidden | The extra that hides the clipboard preview is internal to the system UI and absent from the public reference. The platform honors it on emulators, or for clips from the shell package. |
| `Instrumentation.sendStringSync` | It uses the same character map in the same process. We prefer the call that the server's taps already exercise. |
| A long-lived `adb shell` connection for `input text` | It saves the spawn of the `adb` client alone. Each call still starts `input`, and the driver still gets no confirmation. |
| Waiting for the [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) executor | [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) waits on the iOS executor. This change lands on its own, and the executor's bundled `type` can reuse `/keys`. |

The clipboard route has two more costs. First, a paste overwrites what a `clipboard` assertion
([BE-0233](../BE-0233-adb-clipboard-fidelity/BE-0233-adb-clipboard-fidelity.md)) and the `paste`
step ([BE-0489](../BE-0489-paste-step/BE-0489-paste-step.md)) read. Second, Android 12 and later show
a notice whenever an app pastes what another app copied. That notice can land in the step's
screenshot. [BE-0476](../BE-0476-android-non-ascii-text-entry/BE-0476-android-non-ascii-text-entry.md) turned down the clipboard route for the first cost. It also noted that the clip
would leave a typed secret on the device.

## Progress

> Keep this current as work proceeds. The checklist mirrors the MECE work breakdown in
> *Detailed design* (one box per unit of work); the log records what changed and when
> (oldest first), linking the PRs.

- [x] Add `POST /keys` to the resident server, with the screen and focus waits and synchronous
  injection.
- [x] Confirm the entry with the newest `TYPE_VIEW_TEXT_CHANGED` event after idle.
- [x] Route 7-bit text to the new endpoint in the driver, with the 404 fallback and the barrier.
- [x] Add unit tests for the route table, the fallback, and the lost-reply warning.
- [x] Run `text_entry_android` and a 7-bit password-field entry on both showcase apps.
- [x] ~~Measure a 7-bit `type` step with the step-latency benchmark before and after the change.~~
  - Carried to [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md).
    [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md) is the benchmark this unit names, and it does not exist yet. A hand-timed run would repeat
    the noise [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md) sets out to remove. [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md) now names this measurement as one it owes.
- [x] Update the driver documentation and the server README in both languages.

Log:

- 2026-12-01: [#2695](https://github.com/bajutsu-e2e/bajutsu/pull/2695) added `/keys` and routed 7-bit text to it, with unit tests and docs. A request that
  never left the computer now falls back to `input text`. The on-device run is still open. So is the
  measurement, because the benchmark it names does not exist yet.
- 2026-12-01: On an Android 14 emulator, `text_entry_android` passed on both showcase apps. A password
  entry on the Compose app showed one dot per typed character. The Views app has no password field,
  which keeps the run box open. The server now waits for an event from the keys before it judges idle.
- 2026-12-01: A focused node that is not editable now falls back to `input text`. The step no longer
  stops on it.
- 2026-12-01: The confirming event now comes from the field's own window. The Views app confirmed its
  entries on the emulator. The Compose app published no text-change event. Its entries stay
  unconfirmed and arm the barrier.
- 2026-12-02: [#2712](https://github.com/bajutsu-e2e/bajutsu/pull/2712) gave both Android showcase apps the sign-in screen
  (`SHOWCASE_SIGNIN`). A new scenario, `text_entry_password_android`, types 7-bit text with `%s`
  into both of its fields. On an Android 15 emulator, that scenario and `text_entry_android` passed
  on both apps. Under heavy load, one Views run lost the `/keys` reply after the first key
  landed. The driver did not resend. The scenario's own assertion caught the short text, as
  designed. The benchmark measurement moved to [BE-0538](../BE-0538-step-latency-benchmark/BE-0538-step-latency-benchmark.md), which closes the item.

## References

| Reference | Role in this item |
|---|---|
| [BE-0476](../BE-0476-android-non-ascii-text-entry/BE-0476-android-non-ascii-text-entry.md) | The `/type` endpoint, and the 7-bit route this item replaces |
| [BE-0407 Android report](../BE-0407-step-latency-driver-internal-tuning/misc/step-performance/reports/android.md) | The cost of one `adb shell input` call |
| [BE-0408](../BE-0408-step-latency-device-executor-protocol/BE-0408-step-latency-device-executor-protocol.md), [BE-0410](../BE-0410-step-latency-android-device-executor/BE-0410-step-latency-android-device-executor.md) | The device-side executor that bundles `type` steps |
| [`UiAutomation.injectInputEvent`](https://developer.android.com/reference/android/app/UiAutomation#injectInputEvent(android.view.InputEvent,%20boolean)) | The injection call |
| [`KeyCharacterMap.getEvents`](https://developer.android.com/reference/android/view/KeyCharacterMap#getEvents(char[])) | The character-to-key-event mapping |
| [`AccessibilityEvent.TYPE_VIEW_TEXT_CHANGED`](https://developer.android.com/reference/android/view/accessibility/AccessibilityEvent#TYPE_VIEW_TEXT_CHANGED) | The confirming event |
| [`ClipboardManager`](https://developer.android.com/reference/android/content/ClipboardManager) | The background read limit behind the clipboard route we set aside |
