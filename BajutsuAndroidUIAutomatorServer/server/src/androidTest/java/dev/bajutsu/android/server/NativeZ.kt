package dev.bajutsu.android.server

import android.graphics.Rect
import android.os.Bundle
import android.util.Log
import android.view.accessibility.AccessibilityNodeInfo
import androidx.test.uiautomator.UiDevice

// The extra-data key an opted-in view advertises. This server is app-independent by design
// (see settings.gradle.kts), so it names the key rather than depending on the app-side
// library that answers it — kept in sync with `BajutsuAndroid`'s `BajutsuZOrder` and with
// `bajutsu/common/drivers/adb.py`.
private const val NATIVE_Z_KEY = "dev.bajutsu.EXTRA_DATA_NATIVE_Z"

// Past this the reading is dropped rather than truncated (see `nativeZHeader`).
private const val NATIVE_Z_HEADER_MAX = 8_000

/**
 * The `nativeZ` each opted-in view reports, as a header value the XML body stays untouched by.
 *
 * `dumpWindowHierarchy` serializes in one platform call and hands out no per-node
 * [AccessibilityNodeInfo] to refresh, so the values come from a second walk. That walk covers the
 * active window while the body spans every window, so the two disagree on both length and
 * offset — a value keyed by document-order position would land on the wrong node (BE-0355 Unit 0
 * measured the gap at 28 nodes on a plain showcase screen). Each value is therefore keyed by what
 * the host can recompute from the `<node>` it is reading: bounds, class, package, and the
 * occurrence index among nodes agreeing on all three. The bounds half of that key must be the
 * screen-clipped rect `AccessibilityNodeInfoDumper` itself writes to the `bounds` attribute
 * (`AccessibilityNodeInfoHelper.getVisibleBoundsInScreen`'s node-rect-intersected-with-display
 * behavior), not the raw [AccessibilityNodeInfo.getBoundsInScreen] — a node hanging past the
 * display edge would otherwise key on a rect the host never recomputes, silently reporting no
 * position for exactly the clipped/occluded layouts an investigator opens the evidence for. This
 * walk only reproduces the display-edge half of that clipping, not clipping by an ancestor's own
 * bounds (e.g. a node inside a smaller scrollable container that never reaches the screen edge) —
 * a narrower gap than the one this closes, left beside the multi-window limitation already
 * recorded in `_native_z_key`'s docstring on the host.
 *
 * Only nodes whose own [AccessibilityNodeInfo.getAvailableExtraData] already lists the key are
 * asked for a value; the walk itself still runs over every node on every read, so it is not
 * bounded to opted-in apps the way the per-node check alone would suggest.
 */
internal fun nativeZHeader(device: UiDevice): String? =
    try {
        nativeZHeaderOrThrow(device)
    } catch (e: Exception) {
        // A node can go stale mid-walk (the live tree this runs against right after
        // `settledDump` is not guaranteed frozen), and this diagnostic reading rides on
        // `/source`'s own response — a fault here must degrade to the same honest absence a
        // non-cooperating app reports, not cost the caller the hierarchy read it actually
        // depends on.
        Log.w(TAG, "nativeZ walk failed; reporting no positions for this read", e)
        null
    }

private fun nativeZHeaderOrThrow(device: UiDevice): String? {
    val root = uiAutomation().rootInActiveWindow ?: return null
    val walk = NativeZWalk(Rect(0, 0, device.displayWidth, device.displayHeight))
    walk.visit(root)
    if (walk.parts.isEmpty()) return null
    val header = walk.parts.joinToString(";")
    // A header field is not a body: past a few hundred views the value outgrows what an HTTP
    // header should carry, and `nativeZ` is diagnostic — dropping it costs a reading, while
    // truncating it would hand some node another's.
    return if (header.length > NATIVE_Z_HEADER_MAX) null else header
}

// Collects one `<key>|<occurrence>=<z>` part per node that reports a position, depth first.
private class NativeZWalk(
    private val display: Rect,
) {
    val parts = mutableListOf<String>()
    private val seen = mutableMapOf<String, Int>()

    fun visit(node: AccessibilityNodeInfo) {
        // Clipped to the display alone, matching `getVisibleBoundsInScreen`'s own behavior — the dumped
        // body keys a fully off-screen node on its raw rect too, so this stays consistent with it.
        val bounds = boundsOf(node).clippedTo(display)
        val key =
            "${bounds.left},${bounds.top},${bounds.right},${bounds.bottom}" +
                "|${node.className ?: ""}|${node.packageName ?: ""}"
        val occurrence = seen.getOrDefault(key, 0)
        seen[key] = occurrence + 1
        if (node.availableExtraData.orEmpty().contains(NATIVE_Z_KEY)) {
            val z = nativeZOf(node)
            if (!z.isNaN()) parts.add("$key|$occurrence=$z")
        }
        for (i in 0 until node.childCount) node.getChild(i)?.let(::visit)
    }

    // An opted-in view can answer either way: the app-side library sets the value while
    // the node is being built, and a view that instead overrides the platform's
    // on-demand callback answers only when asked. Read the value already here first, so
    // the common case costs no round trip, and ask only when it is absent.
    private fun nativeZOf(node: AccessibilityNodeInfo): Float {
        val z = node.extras.getFloat(NATIVE_Z_KEY, Float.NaN)
        return if (z.isNaN() && node.refreshWithExtraData(NATIVE_Z_KEY, Bundle())) {
            node.extras.getFloat(NATIVE_Z_KEY, Float.NaN)
        } else {
            z
        }
    }
}
