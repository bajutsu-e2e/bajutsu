package dev.bajutsu.android.server

import android.os.Bundle
import android.util.Base64
import android.util.Log
import android.view.accessibility.AccessibilityNodeInfo
import java.nio.charset.StandardCharsets

/**
 * Enter text into the field holding input focus, for what `adb shell input text` cannot carry.
 *
 * `input` maps each character to key events through the virtual keyboard's character map, which
 * has no key for a non-ASCII character. `ACTION_SET_TEXT` hands the field its whole new value, so
 * no key map is involved, and it needs no IME installed or switched — a device-wide setting a test
 * tool should not touch. The action replaces the content where typing inserts, so the new value is
 * built here from the field's current text and selection, then the caret is put back after the
 * inserted text. It reaches the field directly and exercises no IME; that is the accepted limit.
 *
 * A password field is refused rather than attempted: its accessibility text is masked or absent, so
 * nothing here can tell what the action would overwrite. So is a field without the action. Each
 * refusal is a non-200 the host fails the step on, and no reply ever quotes the text.
 */
internal fun answerType(
    session: Session,
    request: Request,
): Answer {
    val text = decodeText(request.body)
    // The new value is built from this read and replaces the whole field, so a read older than the
    // previous step's text would erase that text. The host's `since` mark predates that step, so
    // an event newer than it proves the app has started publishing the text; idle then lets the
    // publishing finish, and the `refresh` in [awaitInputFocus] keeps a cached node from answering.
    awaitTextScreen("type", session, request)
    val field = awaitInputFocus() ?: refuse(STALE_STATUS, "no field holds input focus\n")
    refuseUntypable(field)
    // An empty field can report its hint as its text; that hint must not end up in the value.
    val current = if (field.isShowingHintText) "" else field.text?.toString().orEmpty()
    // -1 is the platform's "no selection known", so such a field appends.
    val anchor = field.textSelectionStart.takeIf { it in 0..current.length } ?: current.length
    val focus = field.textSelectionEnd.takeIf { it in 0..current.length } ?: anchor
    val from = minOf(anchor, focus)
    val updated = current.substring(0, from) + text + current.substring(maxOf(anchor, focus))
    if (!setText(field, updated)) refuse(INJECT_FAILED_STATUS, "ACTION_SET_TEXT was rejected\n")
    val caret = from + text.length
    // The action leaves the caret at the end, so only an insertion before the end needs moving it.
    // The text is in by now, so a refused move is logged rather than reported as a failed entry.
    if (caret != updated.length && !setCaret(field, caret)) {
        Log.w(TAG, "the field refused ACTION_SET_SELECTION; its caret stays at the end")
    }
    return textAnswer(OK_STATUS, "typed\n")
}

private fun refuseUntypable(field: AccessibilityNodeInfo) {
    val refusal =
        when {
            field.isPassword -> {
                "the focused field is a password field\n"
            }

            !field.isEditable -> {
                "the focused node (${field.className} in ${field.packageName}) is not editable\n"
            }

            AccessibilityNodeInfo.AccessibilityAction.ACTION_SET_TEXT !in field.actionList -> {
                "the focused field does not accept ACTION_SET_TEXT\n"
            }

            else -> {
                null
            }
        }
    if (refusal != null) refuse(UNPROCESSABLE_STATUS, refusal)
}

private fun setText(
    field: AccessibilityNodeInfo,
    updated: String,
): Boolean =
    field.performAction(
        AccessibilityNodeInfo.ACTION_SET_TEXT,
        Bundle().apply {
            putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, updated)
        },
    )

private fun setCaret(
    field: AccessibilityNodeInfo,
    caret: Int,
): Boolean =
    field.performAction(
        AccessibilityNodeInfo.ACTION_SET_SELECTION,
        Bundle().apply {
            putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_START_INT, caret)
            putInt(AccessibilityNodeInfo.ACTION_ARGUMENT_SELECTION_END_INT, caret)
        },
    )

/** A text entry's body, refused when it is not base64. The text is never logged. */
internal fun decodeText(encoded: String): String =
    try {
        String(Base64.decode(encoded, Base64.NO_WRAP), StandardCharsets.UTF_8)
    } catch (e: IllegalArgumentException) {
        Log.w(TAG, "a text entry body was not base64", e)
        refuse(BAD_REQUEST, "body is not base64\n")
    }

/** The wait both text endpoints open with: an event newer than `since`, then idle. */
internal fun awaitTextScreen(
    label: String,
    session: Session,
    request: Request,
) {
    val budget = WaitBudget(label, session.device, request.budgetMs(), IDLE_WAIT_MS)
    session.awaitCurrentScreen(request, budget)
    budget.report()
}
