package dev.bajutsu.android.server

/**
 * The element identity the host addresses a gesture by, as (query parameter, XML attribute).
 * Four fields, none of them a coordinate: the host picks the element, and this names it again
 * against a dump taken here.
 */
val IDENTITY_FIELDS: List<Pair<String, String>> =
    listOf(
        "rid" to "resource-id",
        "desc" to "content-desc",
        "text" to "text",
        "cls" to "class",
    )

/**
 * The element the host resolved a gesture's target to: its identity in [IDENTITY_FIELDS] order, its
 * ordinal among the nodes sharing that identity, and how many of those the host saw.
 */
class WantedElement(
    /** The four identity values, in [IDENTITY_FIELDS] order. */
    val identity: List<String>,
    private val index: Int,
    private val count: Int,
) {
    /** The element's own bounds among [matches], refusing with [STALE_STATUS] when they are not the host's. */
    fun <T> boundsIn(matches: List<T>): T {
        if (matches.size != count || index !in matches.indices) {
            // Loudly stale, never a guess: the screen the host resolved on is not the screen here, so
            // acting on `matches[index]` would be acting on a different element. The host re-resolves.
            refuse(STALE_STATUS, "stale: ${matches.size} of $count\n")
        }
        return matches[index]
    }
}

/** The element a request addresses, refused when any part of it is missing or malformed. */
fun wantedElement(request: Request): WantedElement {
    val index = request.requiredInt("index")
    val count = request.requiredInt("count")
    val identity =
        IDENTITY_FIELDS.map { (name, _) -> request.param(name) ?: refuse(BAD_REQUEST, "no $name\n") }
    return WantedElement(identity, index, count)
}
