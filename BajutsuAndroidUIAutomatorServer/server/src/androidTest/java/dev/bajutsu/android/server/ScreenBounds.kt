package dev.bajutsu.android.server

import android.graphics.Rect
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityWindowInfo

internal fun boundsOf(node: AccessibilityNodeInfo): Rect = Rect().also(node::getBoundsInScreen)

internal fun boundsOf(window: AccessibilityWindowInfo): Rect = Rect().also(window::getBoundsInScreen)

/**
 * This rect clipped to [area], or unchanged where the two do not overlap.
 *
 * That is [Rect.intersect]'s own rule, which leaves a fully off-screen rect as it was rather than
 * collapsing it to empty, and the platform dumper writes `bounds` by it.
 */
internal fun Rect.clippedTo(area: Rect): Rect {
    val clipped = Rect(this)
    return if (clipped.intersect(area)) clipped else this
}
