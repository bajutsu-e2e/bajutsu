package dev.bajutsu.android.server

import android.graphics.Rect
import android.os.Build
import android.util.Log
import androidx.test.uiautomator.UiDevice
import org.xmlpull.v1.XmlPullParser
import org.xmlpull.v1.XmlPullParserException
import java.io.ByteArrayOutputStream
import java.io.IOException

// The two SystemUI nodes the host reads a heads-up notification from, kept in step with
// `bajutsu/common/drivers/adb/_functions.py` (`_HEADS_UP_STATUS_BAR`, `_NOTIFICATION_ROW`).
private val HEADS_UP_IDS =
    setOf(
        "com.android.systemui:id/heads_up_status_bar_view",
        "com.android.systemui:id/expandableNotificationRow",
    )

// What says which node this is: the settle verdict compares these, its depth, its content
// description, and its bounds alone (BE-0505). A change here changes the tree's shape, so an
// unsettled verdict then names no moved rectangles (BE-0573).
private val IDENTITY_ATTRIBUTES = listOf("package", "class", "resource-id")

/**
 * Dump the hierarchy once it has stopped tearing. `/source` answers an arbitrary host-side
 * selector, so it cannot narrow the comparison to one target the way [settledActBounds] does; it
 * drops only SystemUI's decor, whose clock and icons change on a quiet app screen (BE-0505). The
 * heads-up banner's place stays in, because the host reads the banner off that decor to decide
 * whether a touch would land on it. The returned body still carries every window.
 *
 * The dumps repeat until the compared nodes agree on every attribute. The verdict the host gets
 * is looser: a pair agreeing on which nodes exist and where counts as closed, so a screen whose
 * text never stops changing (a running timer) is not reported as torn.
 *
 * An unsettled verdict also names where its last pair moved, when [UnsettledFrames] can say so
 * completely (BE-0573). A node outside every named rectangle held still across that pair, which is
 * the same proof the settled verdict rests on, narrowed to the part of the screen a gesture reads.
 */
internal fun settledDump(
    device: UiDevice,
    budget: WaitBudget,
    traverse: Boolean,
): HierarchySettle {
    var seen: Dump? = null
    val read = TreeRead(traverse)
    val settled =
        settled(
            budget,
            "hierarchy",
            {
                val xml = dumpHierarchy(device, read)
                // A byte-identical dump can only describe the same nodes, so a quiet screen is parsed once.
                seen?.takeIf { it.xml.contentEquals(xml) } ?: Dump(xml, describe(xml)).also { seen = it }
            },
            sameAs = { a, b -> DumpedNodes.sameAttributes(a.nodes, b.nodes) },
            steady = { a, b -> DumpedNodes.samePlaces(a.nodes, b.nodes) },
        )
    val moved = movedFrames(settled.closed, settled.before?.nodes, settled.value.nodes)
    return HierarchySettle(settled.value.xml, settled.closed, moved)
}

private const val UNPARSED_DUMP = "a dump would not parse; the settle cannot compare it"

// One dump and what [settledDump] compares of it; `nodes` is null when it would not parse.
private data class Dump(
    val xml: ByteArray,
    val nodes: DumpedNodes?,
)

// Describe every node outside SystemUI's windows, plus the heads-up banner's two nodes inside them.
//
// A dump that will not parse describes nothing and so agrees with no other: the reply still goes
// out, unsettled, and the host's own parse handles the body as it always has.
private fun describe(xml: ByteArray): DumpedNodes? {
    val full = mutableListOf<String>()
    val places = mutableListOf<Place>()
    return try {
        forEachNode(xml) { parser, depth, decor ->
            if (!decor || parser.getAttributeValue(null, "resource-id") in HEADS_UP_IDS) {
                val place = placeOf(parser, depth)
                places.add(place)
                // The banner's own text and state are the notification's business, not the app tree's.
                full.add(if (decor) place.toString() else everyAttribute(parser, depth))
            }
        }
        DumpedNodes(full, places)
    } catch (e: XmlPullParserException) {
        Log.w(TAG, UNPARSED_DUMP, e)
        null
    } catch (e: IOException) {
        Log.w(TAG, UNPARSED_DUMP, e)
        null
    }
}

private fun placeOf(
    node: XmlPullParser,
    depth: Int,
): Place {
    fun attr(name: String) = node.getAttributeValue(null, name) ?: ""
    return Place(depth, IDENTITY_ATTRIBUTES.map(::attr), attr("content-desc"), attr("bounds"))
}

private fun everyAttribute(
    node: XmlPullParser,
    depth: Int,
): String =
    (0 until node.attributeCount).joinToString("\u0000", prefix = "$depth\u0000") {
        "${node.getAttributeName(it)}=${node.getAttributeValue(it)}"
    }

/**
 * Like [settledDump], but scoped to the identity `/act` has already resolved: settles once two
 * consecutive reads agree on `want`'s matched bounds, rather than on the whole dumped XML.
 *
 * `/act` already knows: `want` names the one element it is about to inject a touch into.
 * Comparing only its bounds — instead of the whole tree — means an unrelated node still changing
 * elsewhere on screen (the status bar clock every dump carries, a spinner, a blinking cursor) no
 * longer forces every gesture to pay the full settle budget once the target's own bounds have
 * stopped moving.
 *
 * `read` re-parses [matchingBounds] only when the raw dump actually changed since the last read —
 * a byte-identical dump can only re-derive the same bounds, so the cheap [ByteArray.contentEquals]
 * check skips the `XmlPullParser` walk on a screen that has genuinely gone idle, rather than paying
 * it on every settle attempt.
 */
internal fun settledActBounds(
    device: UiDevice,
    want: List<String>,
    budget: WaitBudget,
    traverse: Boolean,
): List<Rect> {
    var seenXml: ByteArray? = null
    var seenBounds = emptyList<Rect>()
    val read = TreeRead(traverse)
    return settled(budget, "act bounds", {
        val xml = dumpHierarchy(device, read)
        if (seenXml?.contentEquals(xml) != true) {
            seenBounds = matchingBounds(xml, want)
            seenXml = xml
        }
        seenBounds
    }, sameAs = { a, b -> a == b }).value
}

/**
 * Drop this connection's accessibility node cache, on API 34 and above (BE-0490).
 *
 * The same helper, in name and contract, as the codegen target's (`bajutsu/codegen/uiautomator.py`):
 * `UiAutomation.clearCache()` arrived in API 34, and the reflection route below that fails from
 * API 33 under hidden-API restrictions, so below the floor this returns at once and the settle
 * runs exactly as it did before. Never throws: a failed drop costs one read its defense, never
 * the read itself. Returns whether the drop ran, so the settle's lap record says so rather than
 * reporting a drop that threw.
 */
internal fun clearAccessibilityCache(): Boolean {
    if (Build.VERSION.SDK_INT < Build.VERSION_CODES.UPSIDE_DOWN_CAKE) return false
    return try {
        uiAutomation().clearCache()
        true
    } catch (e: RuntimeException) {
        Log.w(TAG, "could not clear the accessibility cache", e)
        false
    }
}

/**
 * Which way one settle reads the tree.
 *
 * The platform dumper's filter keeps some characters XML forbids (a lone surrogate from a
 * truncated emoji, say), which its serializer may reject. The traversal writes the same format
 * through [XmlText], so it answers that screen instead of the exception dropping the connection.
 * The fallback is remembered here, so the rest of one settle does not spend its budget on a dump
 * already known to fail.
 */
private class TreeRead(
    traverse: Boolean,
) {
    var traverse = traverse
        private set

    fun fallBack() {
        traverse = true
    }
}

private fun dumpHierarchy(
    device: UiDevice,
    read: TreeRead,
): ByteArray {
    if (!read.traverse) {
        try {
            return ByteArrayOutputStream().also { device.dumpWindowHierarchy(it) }.toByteArray()
        } catch (e: IllegalArgumentException) {
            Log.w(TAG, "the platform dumper could not serialize this screen; traversing instead", e)
            read.fallBack()
        }
    }
    return ByteArrayOutputStream().also { writeTraversedHierarchy(device, it) }.toByteArray()
}
