package dev.bajutsu.android.server

/**
 * The response header POST /act and /keys stamp when an accessibility event postdated what they
 * injected (BE-0339 Unit 5): the device-clock time of that event. Its *absence* is the answer
 * when none came, which is also what an older server returns. Kept in sync with the host side
 * (`bajutsu/common/backend_cli/adb_resident/_functions.py` `_ACT_PUBLISH_HEADER`).
 */
const val ACT_PUBLISH_HEADER = "X-Bajutsu-Act-Publish"

/** The content type of a reply that carries a hierarchy. */
const val HIERARCHY_CONTENT_TYPE = "application/xml; charset=utf-8"

/**
 * [ACT_PUBLISH_HEADER] naming `published` when it postdates `injectedAt`, or no header when no
 * event did. `injectedAt` is the time just before the injection.
 */
fun publishHeaders(
    published: Long,
    injectedAt: Long,
): Map<String, String> = if (published > injectedAt) mapOf(ACT_PUBLISH_HEADER to published.toString()) else emptyMap()

/**
 * The confirmation a `/keys` reply carries: [publishHeaders] for the newest text change after the
 * last key-down, and none when nothing was typed or the idle wait spent its budget. A wait that
 * ran out never saw idle, so the newest change may cover a prefix only.
 */
fun keysHeaders(
    idleTimedOut: Boolean,
    typed: Boolean,
    changed: Long,
    lastKeyDown: Long,
): Map<String, String> = if (idleTimedOut || !typed) emptyMap() else publishHeaders(changed, lastKeyDown)
