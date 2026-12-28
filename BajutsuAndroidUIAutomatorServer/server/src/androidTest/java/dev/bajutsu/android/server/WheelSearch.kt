package dev.bajutsu.android.server

import android.graphics.Rect
import android.view.accessibility.AccessibilityNodeInfo

// The wheel `/setPickerValue` drives (BE-0480).
// Kept in step with the host's `_NUMBER_PICKER_CLASS` (`bajutsu/common/drivers/adb/_functions.py`).
private const val NUMBER_PICKER_CLASS = "android.widget.NumberPicker"

/** What looking for the wheel the host addressed ended with. */
internal sealed interface WheelSearch {
    data class Found(
        val node: AccessibilityNodeInfo,
    ) : WheelSearch

    data class Ambiguous(
        val count: Int,
    ) : WheelSearch

    object Absent : WheelSearch

    object TooLarge : WheelSearch
}

/**
 * The one `NumberPicker` node whose on-screen bounds are `bounds` and whose identity is `want`,
 * searching every window but SystemUI's, as [matchingBounds] does. The dump reports bounds
 * clipped to the window, so a node matches on its window-clipped bounds as well as its raw ones.
 * Two such nodes (a dialog's wheel over the screen's own) answer [WheelSearch.Ambiguous] rather
 * than a guess, the same refusal the host gives an ambiguous selector.
 */
internal fun pickerWheelAt(
    bounds: Rect,
    want: List<String>,
): WheelSearch {
    val walk = WheelNodeWalk(bounds, want)
    for (window in uiAutomation().windows) {
        val root = window.root
        val searched = root != null && !isSystemDecor(root.packageName?.toString())
        if (searched && !walk.visit(root, boundsOf(window))) return WheelSearch.TooLarge
    }
    val found = walk.found
    return when {
        found.size > 1 -> WheelSearch.Ambiguous(found.size)
        found.isEmpty() || found[0].className?.toString() != NUMBER_PICKER_CLASS -> WheelSearch.Absent
        else -> WheelSearch.Found(found[0])
    }
}

private class WheelNodeWalk(
    private val bounds: Rect,
    private val want: List<String>,
) {
    val found = mutableListOf<AccessibilityNodeInfo>()

    // Counted across every window, so the limit bounds the whole search.
    private var visited = 0

    // Search the tree under `root`; false when the node limit stopped the search first.
    fun visit(
        root: AccessibilityNodeInfo,
        windowBounds: Rect,
    ): Boolean {
        val pending = ArrayDeque(listOf(root))
        while (pending.isNotEmpty()) {
            if (visited++ >= NODE_WALK_LIMIT) return false
            val node = pending.removeFirst()
            if (isWanted(node, windowBounds)) found.add(node)
            for (i in 0 until node.childCount) node.getChild(i)?.let(pending::addLast)
        }
        return true
    }

    private fun isWanted(
        node: AccessibilityNodeInfo,
        windowBounds: Rect,
    ): Boolean {
        val raw = boundsOf(node)
        return (raw == bounds || raw.clippedTo(windowBounds) == bounds) && XmlText.sameText(identityOf(node), want)
    }

    // A node's four identity fields, in [IDENTITY_FIELDS] order, as the dump would report them.
    private fun identityOf(node: AccessibilityNodeInfo): List<String> =
        listOf(
            node.viewIdResourceName.orEmpty(),
            node.contentDescription?.toString().orEmpty(),
            node.text?.toString().orEmpty(),
            node.className?.toString().orEmpty(),
        )
}
