package dev.bajutsu.android.server

import android.os.SystemClock
import android.util.Log
import android.view.InputDevice
import android.view.KeyCharacterMap
import android.view.KeyEvent
import android.view.accessibility.AccessibilityWindowInfo

// `/keys` found input focus on a node that is not editable and injected nothing; the host types
// that entry with `input text` instead.
private const val NOT_EDITABLE_STATUS = "412 Precondition Failed"

// What `/keys` waits for idle after its last key, before reading the text-change event.
private const val KEYS_IDLE_BUDGET_MS = 1_000L

// How long `/keys` waits for the input method's window before typing without it.
private const val IME_WINDOW_BUDGET_MS = 500L

/**
 * Type text into the focused field as key events, the ones `adb shell input text` would send
 * (BE-0548), then say whether the field published the change.
 *
 * Both routes build the events from the virtual keyboard's character map, so password fields, key
 * listeners and IMEs see what they see today; this one only spares the two processes `input text`
 * starts. A character the map has no key for yields no events, and nothing is injected.
 *
 * The confirmation waits for idle first, because toolkits publish a text change at different times:
 * a View field while it handles the key, a Compose field from a later semantics pass. The reply
 * names the newest `TYPE_VIEW_TEXT_CHANGED` after the last key-down, and carries no header when
 * none came. The value is never compared: filters, formatters and masking all reshape it, and the
 * scenario's own assertion judges it.
 */
internal fun answerKeys(
    session: Session,
    request: Request,
): Answer {
    val text = decodeText(request.body)
    awaitTextScreen("keys", session, request)
    val field = awaitInputFocus() ?: refuse(STALE_STATUS, "no field holds input focus\n")
    // A view can take key events without reporting itself editable. Its publish cannot be awaited
    // here, so say nothing was injected and leave the entry to the host's `input text`.
    if (!field.isEditable) {
        val held = "${field.className} in ${field.packageName}"
        refuse(NOT_EDITABLE_STATUS, "the focused node ($held) is not editable\n")
    }
    if (text.isNotEmpty()) awaitInputMethodWindow()
    val events = keyEventsFor(text)
    val lastKeyDown = injectKeys(events) ?: refuse(INJECT_FAILED_STATUS, "a key was rejected by the platform\n")
    // Idle is judged by the last event delivered, so on a screen quiet until now it would be reported
    // before the keys' own events arrive. Wait for one of those first.
    session.readMark.awaitPostdate(lastKeyDown.toDouble(), ACT_PUBLISH_BUDGET_MS)
    val budget = WaitBudget("keys landed", session.device, KEYS_IDLE_BUDGET_MS, IDLE_WAIT_MS)
    budget.awaitIdle()
    budget.report()
    val changed = session.readMark.lastTextChange(field.windowId)
    // A wait that ran out its budget never saw idle, so the newest change may cover a prefix only.
    val header =
        if (!budget.spent() && events.isNotEmpty() && changed > lastKeyDown) {
            mapOf(ACT_PUBLISH_HEADER to changed.toString())
        } else {
            emptyMap()
        }
    return textAnswer(OK_STATUS, "typed\n", header)
}

// The virtual keyboard's events for `text`, refused when it holds a character with no key.
private fun keyEventsFor(text: String): Array<KeyEvent> {
    if (text.isEmpty()) return emptyArray()
    val events = KeyCharacterMap.load(KeyCharacterMap.VIRTUAL_KEYBOARD).getEvents(text.toCharArray())
    if (events.isNullOrEmpty()) refuse(UNPROCESSABLE_STATUS, "the text holds a character with no key\n")
    return events
}

// Inject `events` as a keyboard would, each stamped with its own time; the last key-down's time,
// or null once the platform rejects one (the keys before it may have landed).
private fun injectKeys(events: Array<KeyEvent>): Long? {
    val automation = uiAutomation()
    val downTimes = HashMap<Int, Long>()
    var lastKeyDown = SystemClock.uptimeMillis()
    for (event in events) {
        val now = SystemClock.uptimeMillis()
        if (event.action == KeyEvent.ACTION_DOWN) {
            downTimes[event.keyCode] = now
            lastKeyDown = now
        }
        val stamped =
            KeyEvent(
                downTimes[event.keyCode] ?: now,
                now,
                event.action,
                event.keyCode,
                event.repeatCount,
                event.metaState,
                event.deviceId,
                event.scanCode,
                event.flags,
                InputDevice.SOURCE_KEYBOARD,
            )
        // Synchronous for the reason `/act`'s taps are: a key must not overtake the one before it.
        if (!automation.injectInputEvent(stamped, true)) return null
    }
    return lastKeyDown
}

// Wait for the input method's window to exist, so the first key does not reach a field whose input
// connection is still binding.
//
// Focus is judged from the application window alone, so it can be answered before the keyboard is
// up; a key sent then may take a different path than the ones after it and be overtaken (CI typed
// `hello` and read back `ehllo`). A mitigation of that unproven cause: a window being present is
// the closest signal this API gives that the connection is bound. When none appears within
// [IME_WINDOW_BUDGET_MS] (a hardware-keyboard setup shows no soft keyboard) typing goes ahead as
// before, so a missing input method never hangs the step.
//
// Known limit: any input-method window satisfies it, so with the keyboard already up (a second
// field on the same screen) it returns at once and does not cover a connection rebinding to a
// new field. Only the cold-keyboard case is addressed.
private fun awaitInputMethodWindow() {
    val automation = uiAutomation()
    val deadline = SystemClock.uptimeMillis() + IME_WINDOW_BUDGET_MS
    while (true) {
        if (automation.windows.any { it.type == AccessibilityWindowInfo.TYPE_INPUT_METHOD }) return
        if (SystemClock.uptimeMillis() >= deadline) {
            Log.w(TAG, "no input method window within ${IME_WINDOW_BUDGET_MS}ms; typing anyway")
            return
        }
        SystemClock.sleep(FOCUS_POLL_MS)
    }
}
