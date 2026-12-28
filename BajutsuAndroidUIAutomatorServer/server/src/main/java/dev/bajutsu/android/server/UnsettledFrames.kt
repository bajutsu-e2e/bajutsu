package dev.bajutsu.android.server

/**
 * One dumped node as the settle verdict compares it: its depth, its identity (package, class,
 * resource-id), its content description, and its raw `bounds` attribute.
 *
 * Lives in the main source set rather than beside the server in `androidTest`, so the JVM unit tests
 * can reach [UnsettledFrames] without a device.
 *
 * @property depth How many `<node>`s enclose it, itself included.
 * @property identity Its package, class and resource-id, in that order.
 * @property contentDesc Its content description, empty when it has none.
 * @property bounds Its `bounds` attribute as dumped, `[l,t][r,b]`.
 */
data class Place(
    val depth: Int,
    val identity: List<String>,
    val contentDesc: String,
    val bounds: String,
)

/**
 * A screen rectangle in device pixels, written the way the `X-Bajutsu-Unsettled-Frames` header carries it.
 *
 * @property left The left edge.
 * @property top The top edge.
 * @property right The right edge.
 * @property bottom The bottom edge.
 */
data class Frame(
    val left: Int,
    val top: Int,
    val right: Int,
    val bottom: Int,
) {
    override fun toString(): String = "$left,$top,$right,$bottom"
}

/**
 * Where an unsettled pair of dumps moved (BE-0573): the rectangles of every node whose content
 * description or bounds differ, both the old and the new one.
 *
 * The host takes the target-scoped settle exit when none of these overlaps its target, so the list
 * must name every change or nothing at all. [between] therefore answers null whenever the pair is not
 * one node-for-node correspondence it can fully describe.
 */
object UnsettledFrames {
    /** Past this many rectangles the screen is changing broadly, and the header stays short. */
    const val MAX_FRAMES = 32

    private val BOUNDS = Regex("""^\[(-?\d+),(-?\d+)]\[(-?\d+),(-?\d+)]$""")
    private const val EDGES = 4

    /**
     * The moved rectangles between two dumps' places, or null when the list could be incomplete: the
     * node count or a node's depth or identity differs (the tree changed shape), a differing node's
     * bounds do not parse, more than [MAX_FRAMES] rectangles differ, or nothing differs at all.
     */
    fun between(
        before: List<Place>,
        after: List<Place>,
    ): List<Frame>? {
        if (before.size != after.size) return null
        val moved = LinkedHashSet<Frame>()
        val complete = before.zip(after).all { (old, new) -> old == new || moved.addMove(old, new) }
        return if (complete && moved.isNotEmpty()) moved.toList() else null
    }

    // Add both rectangles of a node that changed; false when the list can no longer be complete.
    private fun MutableSet<Frame>.addMove(
        old: Place,
        new: Place,
    ): Boolean {
        val from = parse(old.bounds)
        val to = parse(new.bounds)
        val sameNode = old.depth == new.depth && old.identity == new.identity
        if (!sameNode || from == null || to == null) return false
        add(from)
        add(to)
        return size <= MAX_FRAMES
    }

    /** The header value for [frames]: `l,t,r,b` rectangles joined by `;`. */
    fun header(frames: List<Frame>): String = frames.joinToString(";")

    // Null when `raw` is not `[l,t][r,b]`, or when an edge does not fit an Int.
    private fun parse(raw: String): Frame? {
        val edges =
            BOUNDS
                .matchEntire(raw)
                ?.groupValues
                ?.drop(1)
                ?.mapNotNull { it.toIntOrNull() }
                .orEmpty()
        if (edges.size != EDGES) return null
        val (topLeft, bottomRight) = edges.chunked(2)
        return Frame(topLeft[0], topLeft[1], bottomRight[0], bottomRight[1])
    }
}
