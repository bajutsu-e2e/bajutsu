package dev.bajutsu.android.server

// The response header GET /source and a confirmed POST /act stamp on their tree: `true` when
// two consecutive dumps agreed, `false` when [settled] gave up (BE-0505). An older server
// sends none. Kept in sync with the host side (`adb_resident` `_SETTLED_HEADER`).
private const val SETTLED_HEADER = "X-Bajutsu-Settled"

// Beside a `false` [SETTLED_HEADER]: the `l,t,r,b` rectangles, joined by `;`, of every node
// the last pair of dumps moved (BE-0573). Absent whenever that list could be incomplete, which
// the host reads as the whole tree unsettled, the same as an older server. Kept in sync with
// the host side (`adb_resident` `_UNSETTLED_FRAMES_HEADER`).
private const val UNSETTLED_FRAMES_HEADER = "X-Bajutsu-Unsettled-Frames"

/**
 * The compared nodes of one dump.
 *
 * @property full Each node with every attribute.
 * @property places Each node's identity and bounds alone.
 */
data class DumpedNodes(
    val full: List<String>,
    val places: List<Place>,
) {
    /** The two comparisons a settle makes. Null nodes (an unparsed dump) agree with nothing. */
    companion object {
        /** Whether the pair agrees on every attribute, which ends the re-dumping. */
        fun sameAttributes(
            a: DumpedNodes?,
            b: DumpedNodes?,
        ): Boolean = a != null && a.full == b?.full

        /** Whether the pair agrees on which nodes exist and where, which is enough to count as closed. */
        fun samePlaces(
            a: DumpedNodes?,
            b: DumpedNodes?,
        ): Boolean = a != null && a.places == b?.places
    }
}

/**
 * Where an unsettled pair moved, or null when the verdict is closed, either dump is missing or
 * unparsed, or [UnsettledFrames] cannot name every change.
 */
fun movedFrames(
    closed: Boolean,
    before: DumpedNodes?,
    after: DumpedNodes?,
): List<Frame>? =
    if (closed ||
        before == null ||
        after == null
    ) {
        null
    } else {
        UnsettledFrames.between(before.places, after.places)
    }

/** What `settledDump` answers: the body, its verdict, and where an unsettled pair moved, if known. */
class HierarchySettle(
    /** The last dump. */
    val xml: ByteArray,
    /** Whether the last pair of dumps agreed. */
    val closed: Boolean,
    /** The moved rectangles of an unsettled pair, null when they could not all be named. */
    val moved: List<Frame>?,
) {
    /** The verdict headers: the settled flag, plus the unsettled rectangles when [moved] is known. */
    fun headers(): Map<String, String> =
        mapOf(SETTLED_HEADER to closed.toString()) +
            (moved?.let { mapOf(UNSETTLED_FRAMES_HEADER to UnsettledFrames.header(it)) } ?: emptyMap())
}
