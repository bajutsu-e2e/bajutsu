package dev.bajutsu.android.server

import android.graphics.Rect
import android.os.Build
import android.util.Log
import androidx.test.uiautomator.UiDevice
import org.xmlpull.v1.XmlPullParser
import org.xmlpull.v1.XmlPullParserException
import java.io.ByteArrayOutputStream
import java.io.IOException

// The response header GET /source and a confirmed POST /act stamp on their tree: `true` when
// two consecutive dumps agreed, `false` when [settled] gave up (BE-0505). An older server
// sends none. Kept in sync with the host side (`adb_resident` `_SETTLED_HEADER`).
private const val SETTLED_HEADER = "X-Bajutsu-Settled"

// Beside a `false` [SETTLED_HEADER]: the `l,t,r,b` rectangles, joined by `;`, of every node
// the last pair of dumps moved (BE-0573). Absent whenever that list could be incomplete, which
// the host reads as the whole tree unsettled — the same as an older server. Kept in sync with
// the host side (`adb_resident` `_UNSETTLED_FRAMES_HEADER`).
private const val UNSETTLED_FRAMES_HEADER = "X-Bajutsu-Unsettled-Frames"

// Max reads per `settled` call — shared by `settledDump` (whole hierarchy) and `settledActBounds`
// (one element's bounds) — the tearing barrier layered under the mark gate (BE-0332 Unit 4). A
// settled read matches on the 2nd attempt; the headroom absorbs a republish that lands mid-read
// without letting an animated value spin forever. Same value the retired `stableHierarchy` used,
// now scoped to tearing while the mark decides staleness.
private const val SETTLE_DUMPS = 4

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

// What one [settled] call ended with: the last read, whether two reads agreed on it, and the read
// it was last compared against (null when no pair was ever read).
private data class Settle<T>(
    val value: T,
    val closed: Boolean,
    val before: T? = null,
)

// Re-dump across [UiDevice.waitForIdle] until two consecutive `read()`s agree per `sameAs`, or
// [SETTLE_DUMPS] is reached. [settledDump] and [settledActBounds] both close *tearing* this way —
// the window where Android has republished some node bounds but not the rest, so a lone dump
// captures a half-updated tree — and differ only in what they read and how they compare it.
//
// This does **not** decide *staleness* (whether the read postdates a gesture); that is the mark
// gate's job (BE-0332 Units 3 and 4), which runs in `/source` and `/act` before either calls
// in here. `read`/`sameAs` must stay scoped to wholeness only — folding a freshness/mark check into
// either would blur that split; the mark check belongs in the caller, before `settled` is invoked,
// as both callers already do. `waitForIdle` alone is the mechanism this timing class distrusts (it
// can look idle between two node republishes), which is why the barrier is two agreeing reads, not
// one idle. Bounded and condition-driven (settle, not a fixed sleep — Bajutsu determinism); a read
// that never settles (an animation) costs at most [SETTLE_DUMPS] reads and returns the last one.
// `closed` is whether the pair in hand agreed per `sameAs`, or failing that per `steady`, so the
// host can tell a tree still moving from a settled one (BE-0505).
private fun <T> settled(
    budget: WaitBudget,
    label: String,
    read: () -> T,
    sameAs: (T, T) -> Boolean,
    steady: (T, T) -> Boolean = sameAs,
): Settle<T> {
    budget.capDumpWaits()
    var latest = Settle(read(), closed = false)
    budget.lap("dump")
    var reads = 1
    var agreed = false
    while (!agreed && reads < SETTLE_DUMPS) {
        // The tree in hand is the honest answer once the budget is gone: the host's own condition
        // wait reads again, and its timeout is what a late answer would otherwise lose to.
        if (budget.spent()) {
            logDebug("$label stopped settling when its wait budget ran out")
            return latest
        }
        budget.awaitIdle()
        // Drop the platform's node cache before the re-read (BE-0490), so the pair that closes the
        // settle is a re-fetched tree rather than two serializations of one pinned cache: the cache
        // evicts a node only when an accessibility event names it, and a view whose reported state
        // changes without notifying accessibility leaves its cached node in place. After the idle
        // wait, so the re-fetch reads a tree already declared quiet. Unconditional, even on a spent
        // budget: the read below runs either way, and a re-read the drop did not precede could
        // agree with a pinned first read and certify it.
        budget.lap(if (clearAccessibilityCache()) "drop" else "dropFailed")
        budget.capDumpWaits()
        val previous = latest.value
        val current = read()
        budget.lap("dump")
        reads++
        agreed = sameAs(current, previous)
        latest = Settle(current, closed = agreed || steady(current, previous), before = previous)
    }
    if (!agreed) logDebug("$label did not settle after $SETTLE_DUMPS dumps")
    return latest
}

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
            sameAs = { a, b -> a.nodes != null && (a === b || a.nodes.full == b.nodes?.full) },
            steady = { a, b -> a.nodes != null && a.nodes.places == b.nodes?.places },
        )
    val before = settled.before?.nodes?.places
    val after = settled.value.nodes?.places
    val comparable = !settled.closed && before != null && after != null
    val moved = if (comparable) UnsettledFrames.between(before, after) else null
    return HierarchySettle(settled.value.xml, settled.closed, moved)
}

/** What [settledDump] answers: the body, its verdict, and where an unsettled pair moved, if known. */
internal class HierarchySettle(
    val xml: ByteArray,
    val closed: Boolean,
    val moved: List<Frame>?,
) {
    /** The verdict headers: [SETTLED_HEADER], plus [UNSETTLED_FRAMES_HEADER] when `moved` is known. */
    fun headers(): Map<String, String> =
        mapOf(SETTLED_HEADER to closed.toString()) +
            (moved?.let { mapOf(UNSETTLED_FRAMES_HEADER to UnsettledFrames.header(it)) } ?: emptyMap())
}

private const val UNPARSED_DUMP = "a dump would not parse; the settle cannot compare it"

// One dump and what [settledDump] compares of it; `nodes` is null when it would not parse.
private data class Dump(
    val xml: ByteArray,
    val nodes: Nodes?,
)

// The compared nodes: `full` with every attribute, `places` with identity and bounds alone.
private data class Nodes(
    val full: List<String>,
    val places: List<Place>,
)

// Describe every node outside SystemUI's windows, plus the heads-up banner's two nodes inside them.
//
// A dump that will not parse describes nothing and so agrees with no other: the reply still goes
// out, unsettled, and the host's own parse handles the body as it always has.
private fun describe(xml: ByteArray): Nodes? {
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
        Nodes(full, places)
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
