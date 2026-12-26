package dev.bajutsu.android.server

import android.app.UiAutomation
import android.os.SystemClock
import android.util.Log
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityWindowInfo

// How long `/type` and `/keys` wait for input focus to arrive after the tap that asked for it.
private const val FOCUS_BUDGET_MS = 2_000L

// How often a wait on input focus, or on the input method that follows it, asks again.
internal const val FOCUS_POLL_MS = 20L

// How many nodes the cache-free focus walk, and the picker wheel search, read before giving up; an
// app screen holds far fewer, so the bound only stops a pathological tree from eating the budget.
internal const val NODE_WALK_LIMIT = 2_000

/**
 * The freshly read node holding input focus, once [InputFocus.holdsTextEntry] accepts it; at the
 * deadline, a non-editable holder for the caller to refuse by name, or null.
 *
 * Waiting for such a node rather than any node: a tap's focus arrives after the tap, so until then
 * the cache can still name the node from before it, which is often the previous text field. That
 * field is editable too, so only its focus state tells the two apart, and it is never returned:
 * `/type` would overwrite it, since `ACTION_SET_TEXT` needs no focus.
 */
internal fun awaitInputFocus(): AccessibilityNodeInfo? {
    val automation = uiAutomation()
    val deadline = SystemClock.uptimeMillis() + FOCUS_BUDGET_MS
    while (true) {
        val node = automation.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)
        val accepted =
            node?.takeIf { it.refresh() && InputFocus.holdsTextEntry(it.isEditable, it.isFocused) }
                ?: focusInTopApplicationWindow(automation)
        if (accepted != null) return accepted
        if (SystemClock.uptimeMillis() >= deadline) {
            logNoFocus(automation, node)
            return node?.takeUnless { it.isEditable }
        }
        SystemClock.sleep(FOCUS_POLL_MS)
    }
}

private fun logNoFocus(
    automation: UiAutomation,
    node: AccessibilityNodeInfo?,
) {
    val windows =
        automation.windows.joinToString {
            "${it.root?.packageName}(type=${it.type} active=${it.isActive} focused=${it.isFocused})"
        }
    val named =
        node?.let {
            "${it.className} in ${it.packageName} (editable=${it.isEditable} focused=${it.isFocused})"
        } ?: "nothing"
    Log.w(
        TAG,
        "no focused editable node held input focus; the cache named $named; windows, front to back: $windows",
    )
}

// The editable, focused node in the frontmost application window.
//
// `UiAutomation.findFocus` searches the *active* window, and while the soft keyboard comes up that
// can be the keyboard's own: CI saw a `FrameLayout` in `com.google.android.inputmethod.latin`
// answer for seconds after the keyboard had opened on the field. Asking the frontmost application
// window skips the keyboard, and a dialog is an application window too, so a field left focused
// beneath one is never typed into.
private fun focusInTopApplicationWindow(automation: UiAutomation): AccessibilityNodeInfo? {
    val window =
        automation.windows.firstOrNull {
            it.type == AccessibilityWindowInfo.TYPE_APPLICATION
        } ?: return null
    val root = window.root ?: return null
    root.findFocus(AccessibilityNodeInfo.FOCUS_INPUT)?.let { node ->
        if (node.refresh() && InputFocus.holdsTextEntry(node.isEditable, node.isFocused)) return node
    }
    return focusedEditableIn(root)
}

// The editable node under `root` that reports itself focused, read fresh from the app.
//
// `findFocus` answers from the accessibility cache, which keeps one input-focus position for all
// windows and moves it only on a focus event. CI saw that position stay on a node that was not the
// field for the whole focus budget, while the field held focus and the keyboard was open on it
// (#2385), so every retry got the same stale answer. `refresh` fetches each node's state from the
// app's own process, so this walk sees the field's focus whatever the cache holds.
private fun focusedEditableIn(root: AccessibilityNodeInfo): AccessibilityNodeInfo? {
    val pending = ArrayDeque<AccessibilityNodeInfo>().apply { add(root) }
    var visited = 0
    while (pending.isNotEmpty() && visited < NODE_WALK_LIMIT) {
        val node = pending.removeFirst()
        visited++
        if (!node.refresh()) continue
        if (InputFocus.holdsTextEntry(node.isEditable, node.isFocused)) return node
        for (i in 0 until node.childCount) node.getChild(i)?.let(pending::addLast)
    }
    return null
}
