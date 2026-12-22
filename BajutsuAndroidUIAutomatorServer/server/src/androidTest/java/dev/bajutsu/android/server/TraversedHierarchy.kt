package dev.bajutsu.android.server

import android.app.UiAutomation
import android.graphics.Rect
import android.os.Build
import android.util.Log
import android.util.Xml
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityWindowInfo
import androidx.annotation.RequiresApi
import androidx.test.uiautomator.UiDevice
import org.xmlpull.v1.XmlSerializer
import java.io.OutputStream

// Classes the platform dumper never flags as lacking an accessibility label (BE-0537).
private val NAF_EXCLUDED_CLASSES =
    listOf(
        "android.widget.GridView",
        "android.widget.GridLayout",
        "android.widget.ListView",
        "android.widget.TableLayout",
    )

// Prefetch flags for the traversal's child and root fetches (BE-0537, API 33+): up to 50 nodes of
// the subtree per binder call, and the next fetch may not cancel a prefetch in flight.
@RequiresApi(Build.VERSION_CODES.TIRAMISU)
private const val PREFETCH_FLAGS =
    AccessibilityNodeInfo.FLAG_PREFETCH_DESCENDANTS_DEPTH_FIRST or
        AccessibilityNodeInfo.FLAG_PREFETCH_UNINTERRUPTIBLE

/**
 * Write the hierarchy by walking [AccessibilityNodeInfo] directly (BE-0537), producing the XML
 * [UiDevice.dumpWindowHierarchy] writes without that call's two idle waits.
 *
 * The format is the platform dumper's, reproduced from `uiautomator` 2.3.0's
 * `AccessibilityNodeInfoDumper`: the same serializer settings, the same attribute names in the
 * same order, the same set of roots in the same order, the same skipping of invisible children
 * and the same XML-illegal-character replacement. `parse_hierarchy` therefore reads this body
 * unchanged, and the equivalence test compares the elements the host builds from both reads.
 *
 * The walk fetches every child through [childOf] and every window root through [rootOf], the
 * two places the prefetch flags are passed on API 33 and later (BE-0537). [windowRoots] also
 * fetches the active window's root through `rootInActiveWindow`, which takes no flags, and its
 * [HashSet] keeps that instance over [rootOf]'s duplicate; the flags reach that subtree only
 * through [rootOf]'s own call for the same window.
 */
internal fun writeTraversedHierarchy(
    device: UiDevice,
    out: OutputStream,
) {
    val serializer = Xml.newSerializer()
    serializer.setFeature("http://xmlpull.org/v1/doc/features.html#indent-output", true)
    serializer.setOutput(out, "UTF-8")
    serializer.startDocument("UTF-8", true)
    serializer.startTag("", "hierarchy")
    serializer.attribute("", "rotation", device.displayRotation.toString())
    val width = device.displayWidth
    val height = device.displayHeight
    // Drop the node cache before each read on this path (BE-0537), so no node of a read predates
    // the last change. The settle's own drop before every re-read is then redundant here. A
    // no-op below API 34.
    clearAccessibilityCache()
    // Every root is written with index 0, as the platform dumper does; only a child carries its
    // position among its siblings.
    for (root in windowRoots(uiAutomation())) {
        writeNode(root, serializer, 0, width, height)
    }
    serializer.endTag("", "hierarchy")
    serializer.endDocument()
}

// The roots the platform dumper walks: the active window's, then every window's. It collects them
// in a default [HashSet] and iterates that, so the order is the set's, not the window list's;
// the same collection here is what keeps the two bodies' node order equal.
private fun windowRoots(automation: UiAutomation): Array<AccessibilityNodeInfo> {
    val roots = HashSet<AccessibilityNodeInfo>()
    automation.rootInActiveWindow?.let { roots.add(it) }
    for (window in windowsOf(automation)) {
        val root = rootOf(window)
        if (root == null) {
            Log.w(TAG, "Skipping null root node for window: $window")
        } else {
            roots.add(root)
        }
    }
    return roots.toTypedArray()
}

// Every window on every display from API 30, as the platform dumper lists them.
private fun windowsOf(automation: UiAutomation): List<AccessibilityWindowInfo> {
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return automation.windows
    val all = automation.windowsOnAllDisplays
    return (0 until all.size()).flatMap { all.valueAt(it) }
}

private fun childOf(
    node: AccessibilityNodeInfo,
    index: Int,
): AccessibilityNodeInfo? {
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) return node.getChild(index)
    return node.getChild(index, PREFETCH_FLAGS)
}

// The root of `window`, prefetching its subtree from API 33 (BE-0537); plain below.
private fun rootOf(window: AccessibilityWindowInfo): AccessibilityNodeInfo? =
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) window.getRoot(PREFETCH_FLAGS) else window.root

private fun writeNode(
    node: AccessibilityNodeInfo,
    serializer: XmlSerializer,
    index: Int,
    width: Int,
    height: Int,
) {
    serializer.startTag("", "node")
    if (!nafExcludedClass(node) && !nafCheck(node)) serializer.attribute("", "NAF", true.toString())
    serializer.attribute("", "index", index.toString())
    serializer.attribute("", "text", xmlSafe(node.text))
    serializer.attribute("", "resource-id", xmlSafe(node.viewIdResourceName))
    serializer.attribute("", "class", xmlSafe(node.className))
    serializer.attribute("", "package", xmlSafe(node.packageName))
    serializer.attribute("", "content-desc", xmlSafe(node.contentDescription))
    serializer.attribute("", "checkable", node.isCheckable.toString())
    serializer.attribute("", "checked", node.isChecked.toString())
    serializer.attribute("", "clickable", node.isClickable.toString())
    serializer.attribute("", "enabled", node.isEnabled.toString())
    serializer.attribute("", "focusable", node.isFocusable.toString())
    serializer.attribute("", "focused", node.isFocused.toString())
    serializer.attribute("", "scrollable", node.isScrollable.toString())
    serializer.attribute("", "long-clickable", node.isLongClickable.toString())
    serializer.attribute("", "password", node.isPassword.toString())
    serializer.attribute("", "selected", node.isSelected.toString())
    serializer.attribute("", "visible-to-user", node.isVisibleToUser.toString())
    serializer.attribute("", "bounds", visibleBounds(node, width, height).toShortString())
    serializer.attribute("", "drawing-order", node.drawingOrder.toString())
    serializer.attribute("", "hint", xmlSafe(node.hintText))
    if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
        serializer.attribute("", "display-id", (node.window?.displayId ?: 0).toString())
    }
    for (i in 0 until node.childCount) {
        val child = childOf(node, i)
        if (child == null) {
            Log.i(TAG, "Null child $i/${node.childCount}, parent: $node")
        } else if (child.isVisibleToUser) {
            writeNode(child, serializer, i, width, height)
        } else {
            Log.i(TAG, "Skipping invisible child: $child")
        }
    }
    serializer.endTag("", "node")
}

// The node's screen bounds clipped to the display, then to its window: the platform helper's
// `getVisibleBoundsInScreen` with its scrollable-ancestor clipping off, which is how the dumper
// calls it. `Rect.intersect` leaves a rect with no overlap unchanged, as it does there.
private fun visibleBounds(
    node: AccessibilityNodeInfo,
    width: Int,
    height: Int,
): Rect {
    val onDisplay = boundsOf(node).clippedTo(Rect(0, 0, width, height))
    return node.window?.let { onDisplay.clippedTo(boundsOf(it)) } ?: onDisplay
}

// The dumper's text rule: null is empty, and characters XML 1.0 forbids become a dot.
private fun xmlSafe(value: CharSequence?): String {
    if (value == null) return ""
    val clean = StringBuilder(value.length)
    for (c in value) {
        clean.append(if (isXmlIllegal(c)) '.' else c)
    }
    return clean.toString()
}

// The ranges are inclusive, as the 2.3.0 bytecode compares them (`c <= 8` replaces, `c < 1` keeps),
// not strict as its source comment's W3C ranges would suggest.
private fun isXmlIllegal(c: Char): Boolean =
    c.code.let {
        it in 1..8 || it in 11..12 || it in 14..31 || it in 127..132 || it in 134..159 || it in 64_976..64_991
    }

// The dumper's classes whose children routinely carry no text, so a missing label is no defect.
private fun nafExcludedClass(node: AccessibilityNodeInfo): Boolean {
    val name = xmlSafe(node.className)
    return NAF_EXCLUDED_CLASSES.any { name.endsWith(it) }
}

// The dumper's "not accessibility friendly" check: a clickable, enabled node with neither text
// nor description is friendly only when a descendant carries one.
private fun nafCheck(node: AccessibilityNodeInfo): Boolean {
    val unlabelled =
        node.isClickable &&
            node.isEnabled &&
            xmlSafe(node.contentDescription).isEmpty() &&
            xmlSafe(node.text).isEmpty()
    return !unlabelled || childNafCheck(node)
}

private fun childNafCheck(node: AccessibilityNodeInfo): Boolean =
    (0 until node.childCount).any { i ->
        val child = childOf(node, i)
        child != null && (isLabelled(child) || childNafCheck(child))
    }

private fun isLabelled(node: AccessibilityNodeInfo): Boolean =
    xmlSafe(node.contentDescription).isNotEmpty() || xmlSafe(node.text).isNotEmpty()
