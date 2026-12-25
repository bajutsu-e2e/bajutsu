package dev.bajutsu.android.server

/** An integer parameter the request cannot be served without, never defaulted. */
internal fun Request.requiredInt(name: String): Int =
    param(name)?.toIntOrNull() ?: refuse(BAD_REQUEST, "no usable $name\n")

/**
 * The `since` device-clock mark from a `?since=<mark>` target, or null if absent.
 *
 * Parsed as a Double because the host carries the mark as one (BE-0332 Unit 4); a malformed value
 * yields null, so the read simply does not wait rather than failing.
 */
internal fun Request.since(): Double? = param("since")?.toDoubleOrNull()

/**
 * How long this request may wait, as the host asked. The host names it because the host's own
 * timeout is what it has to fit inside (`adb_resident/budgets.py`); a target without the parameter
 * gets the default, and a malformed or negative value cannot unbound the wait.
 */
internal fun Request.budgetMs(): Long =
    param("budgetMs")?.toLongOrNull()?.coerceIn(0L, DEFAULT_WAIT_BUDGET_MS)
        ?: DEFAULT_WAIT_BUDGET_MS

/**
 * The longest any one idle wait of this request may take: [IDLE_WAIT_MS], or 0 when the host sent
 * `idle=0`. A diagnostic for the stage baseline of BE-0537 only: with it the same dump runs with
 * its idle waits cut to nothing, which separates what the waits cost from what the walk costs.
 * Nothing but the exact value `0` changes the cap, so a malformed one cannot lengthen a wait.
 */
internal fun Request.idleCapMs(): Long = if (param("idle") == "0") 0L else IDLE_WAIT_MS

/**
 * Whether this request asked for the direct tree read (BE-0537): `read=traverse`. Anything else,
 * or no parameter, keeps `UiDevice.dumpWindowHierarchy`, so an older host reads exactly as before.
 */
internal fun Request.readsByTraversal(): Boolean = param("read") == "traverse"
