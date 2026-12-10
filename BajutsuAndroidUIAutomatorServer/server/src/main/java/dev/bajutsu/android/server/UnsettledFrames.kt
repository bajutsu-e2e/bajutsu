package dev.bajutsu.android.server

/**
 * One dumped node as the settle verdict compares it: its depth, its identity (package, class,
 * resource-id), its content description, and its raw `bounds` attribute.
 *
 * Lives in the main source set rather than beside the server in `androidTest`, so the JVM unit tests
 * can reach [UnsettledFrames] without a device.
 */
data class Place(val depth: Int, val identity: List<String>, val contentDesc: String, val bounds: String)

/** A screen rectangle in device pixels, written the way the `X-Bajutsu-Unsettled-Frames` header carries it. */
data class Frame(val left: Int, val top: Int, val right: Int, val bottom: Int) {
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

    /**
     * The moved rectangles between two dumps' places, or null when the list could be incomplete: the
     * node count or a node's depth or identity differs (the tree changed shape), a differing node's
     * bounds do not parse, more than [MAX_FRAMES] rectangles differ, or nothing differs at all.
     */
    fun between(before: List<Place>, after: List<Place>): List<Frame>? {
        if (before.size != after.size) return null
        val moved = LinkedHashSet<Frame>()
        for ((old, new) in before.zip(after)) {
            if (old == new) continue
            if (old.depth != new.depth || old.identity != new.identity) return null
            moved.add(parse(old.bounds) ?: return null)
            moved.add(parse(new.bounds) ?: return null)
            if (moved.size > MAX_FRAMES) return null
        }
        return moved.toList().ifEmpty { null }
    }

    /** The header value for [frames]: `l,t,r,b` rectangles joined by `;`. */
    fun header(frames: List<Frame>): String = frames.joinToString(";")

    private val BOUNDS = Regex("""^\[(-?\d+),(-?\d+)]\[(-?\d+),(-?\d+)]$""")

    private fun parse(raw: String): Frame? {
        val nums = BOUNDS.matchEntire(raw)?.groupValues?.drop(1)?.map { it.toIntOrNull() ?: return null }
        return nums?.let { (l, t, r, b) -> Frame(l, t, r, b) }
    }
}
