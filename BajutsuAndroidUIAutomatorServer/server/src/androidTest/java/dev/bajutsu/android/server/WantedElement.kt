package dev.bajutsu.android.server

import android.graphics.Rect

/**
 * The element the host resolved a gesture's target to: its identity in [IDENTITY_FIELDS] order, its
 * ordinal among the nodes sharing that identity, and how many of those the host saw.
 */
internal class WantedElement(
    val identity: List<String>,
    private val index: Int,
    private val count: Int,
) {
    /** The element's own bounds among [matches], refusing with [STALE_STATUS] when they are not the host's. */
    fun boundsIn(matches: List<Rect>): Rect {
        if (matches.size != count || index !in matches.indices) {
            // Loudly stale, never a guess: the screen the host resolved on is not the screen here, so
            // acting on `matches[index]` would be acting on a different element. The host re-resolves.
            refuse(STALE_STATUS, "stale: ${matches.size} of $count\n")
        }
        return matches[index]
    }
}

/** The element a request addresses, refused when any part of it is missing or malformed. */
internal fun wantedElement(request: Request): WantedElement {
    val index = request.requiredInt("index")
    val count = request.requiredInt("count")
    val identity =
        IDENTITY_FIELDS.map { (name, _) -> request.param(name) ?: refuse(BAD_REQUEST, "no $name\n") }
    return WantedElement(identity, index, count)
}
