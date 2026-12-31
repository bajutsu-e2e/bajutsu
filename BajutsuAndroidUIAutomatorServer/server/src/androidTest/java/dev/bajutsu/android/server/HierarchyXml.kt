package dev.bajutsu.android.server

import android.graphics.Rect
import android.util.Xml
import org.xmlpull.v1.XmlPullParser

// The element identity the host addresses a gesture by, as (query parameter, XML attribute).
// Four fields, none of them a coordinate: the host picks the element, and this names it again
// against a dump taken here.
internal val IDENTITY_FIELDS =
    listOf(
        "rid" to "resource-id",
        "desc" to "content-desc",
        "text" to "text",
        "cls" to "class",
    )

// SystemUI owns the status/navigation-bar windows that dumpWindowHierarchy's full tree carries
// and the platform `uiautomator dump` (active window only) omits. The host drops these before
// it counts matches (`bajutsu/common/backend_cli/adb_resident/_functions.py` narrowed_root, keyed off this same
// package name) — [matchingBounds] must drop them too, or a count taken over the full dump
// disagrees with one taken over the host's narrowed copy.
private val SYSTEM_DECOR_PACKAGES = setOf("com.android.systemui")

/** Whether a window whose root belongs to [pkg] is SystemUI's own, which nothing here counts or reads. */
internal fun isSystemDecor(pkg: String?): Boolean = pkg != null && pkg in SYSTEM_DECOR_PACKAGES

/**
 * Every app-window node in `xml` whose four identity fields equal `want`, in document order, as
 * `[left, top, right, bottom]`.
 *
 * Bounds come from this dump, not from the host's, so the gesture lands where the element is now.
 * `dumpWindowHierarchy` emits one top-level `<node>` per window; a SystemUI window (and everything
 * under it) is skipped, the same filter the host applies before it counts matches
 * (`narrowed_root`) — without it, an unlabeled Compose node whose identity happens to
 * collide with an equally bare SystemUI container (empty `resource-id`/`content-desc`/`text`, a
 * generic `class`) would count nodes here that the host's narrowed copy never saw, so `count`
 * never agrees and every such gesture answers stale on every attempt.
 */
internal fun matchingBounds(
    xml: ByteArray,
    want: List<String>,
): List<Rect> {
    val found = mutableListOf<Rect>()
    forEachNode(xml) { parser, _, decor ->
        val matches =
            !decor &&
                XmlText.sameText(IDENTITY_FIELDS.map { parser.getAttributeValue(null, it.second) ?: "" }, want)
        if (matches) parseBounds(parser.getAttributeValue(null, "bounds"))?.let(found::add)
    }
    return found
}

/** Call `visit` on each `<node>` of `xml`, with its depth and whether SystemUI's windows hold it. */
internal fun forEachNode(
    xml: ByteArray,
    visit: (XmlPullParser, Int, Boolean) -> Unit,
) {
    val parser = Xml.newPullParser()
    parser.setInput(xml.inputStream(), "UTF-8")
    var nodeDepth = 0
    var decor = false
    while (parser.next() != XmlPullParser.END_DOCUMENT) {
        val isNode = parser.name == "node"
        if (isNode && parser.eventType == XmlPullParser.START_TAG) {
            nodeDepth++
            // A window's root decides for everything under it.
            if (nodeDepth == 1) decor = isSystemDecor(parser.getAttributeValue(null, "package"))
            visit(parser, nodeDepth, decor)
        } else if (isNode && parser.eventType == XmlPullParser.END_TAG) {
            nodeDepth--
        }
    }
}

// `[l,t][r,b]` as a [Rect], or null when the attribute is missing or malformed.
private fun parseBounds(raw: String?): Rect? {
    val nums = Regex("-?\\d+").findAll(raw ?: "").map { it.value.toInt() }.toList()
    return if (nums.size == 4) Rect(nums[0], nums[1], nums[2], nums[3]) else null
}
