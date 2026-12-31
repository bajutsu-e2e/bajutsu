package dev.bajutsu.android.server

// What one request may wait when the host names no budget. `adb_resident/budgets.py` is where
// these numbers are chosen and why they fit the host's timeouts, and a host test holds this
// file to it (`tests/test_adb_resident_budgets.py`).

/** The wait budget of a request that names none, and the ceiling on one that does. */
const val DEFAULT_WAIT_BUDGET_MS = 3_500L

/**
 * The most any one idle wait may take. A screen that is not idle after a second will not be
 * idle after ten for this request's purposes; the budget is better left for the mark.
 */
const val IDLE_WAIT_MS = 1_000L

private const val DEFAULT_LONG_PRESS_MS = 700

/** An integer parameter the request cannot be served without, never defaulted. */
fun Request.requiredInt(name: String): Int = param(name)?.toIntOrNull() ?: unusable(name)

/**
 * The `since` device-clock mark from a `?since=<mark>` target, or null if absent.
 *
 * Parsed as a Double because the host carries the mark as one (BE-0332 Unit 4); a malformed value
 * yields null, so the read simply does not wait rather than failing.
 */
fun Request.since(): Double? = param("since")?.toDoubleOrNull()

/**
 * How long this request may wait, as the host asked. The host names it because the host's own
 * timeout is what it has to fit inside (`adb_resident/budgets.py`); a target without the parameter
 * gets the default, and a malformed or negative value cannot unbound the wait.
 */
fun Request.budgetMs(): Long =
    param("budgetMs")?.toLongOrNull()?.coerceIn(0L, DEFAULT_WAIT_BUDGET_MS)
        ?: DEFAULT_WAIT_BUDGET_MS

/**
 * The longest any one idle wait of this request may take: [IDLE_WAIT_MS], or 0 when the host sent
 * `idle=0`. A diagnostic for the stage baseline of BE-0537 only: with it the same dump runs with
 * its idle waits cut to nothing, which separates what the waits cost from what the walk costs.
 * Nothing but the exact value `0` changes the cap, so a malformed one cannot lengthen a wait.
 */
fun Request.idleCapMs(): Long = if (param("idle") == "0") 0L else IDLE_WAIT_MS

/**
 * Whether this request asked for the direct tree read (BE-0537): `read=traverse`. Anything else,
 * or no parameter, keeps `UiDevice.dumpWindowHierarchy`, so an older host reads exactly as before.
 */
fun Request.readsByTraversal(): Boolean = param("read") == "traverse"

/** A parameter that must be a positive integer, never defaulted. */
fun Request.positiveInt(name: String): Int = param(name)?.toIntOrNull()?.takeIf { it > 0 } ?: unusable(name)

/** [positiveInt] for a value read as a Long. */
fun Request.positiveLong(name: String): Long = param(name)?.toLongOrNull()?.takeIf { it > 0 } ?: unusable(name)

/** How long a `longPress` holds: `durationMs`, or the default when it is absent or malformed. */
fun Request.longPressMs(): Int = param("durationMs")?.toIntOrNull() ?: DEFAULT_LONG_PRESS_MS

/** Whether a landed gesture's reply may carry the tree: only `tree=0` declines it. */
fun Request.wantsTree(): Boolean = param("tree") != "0"

private fun unusable(name: String): Nothing = refuse(BAD_REQUEST, "no usable $name\n")
