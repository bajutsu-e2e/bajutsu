package dev.bajutsu.android.server

/**
 * Max reads per [settled] call, shared by `settledDump` (whole hierarchy) and `settledActBounds`
 * (one element's bounds): the tearing barrier layered under the mark gate (BE-0332 Unit 4). A
 * settled read matches on the 2nd attempt; the headroom absorbs a republish that lands mid-read
 * without letting an animated value spin forever. Same value the retired `stableHierarchy` used,
 * now scoped to tearing while the mark decides staleness.
 */
const val SETTLE_DUMPS = 4

/** What [settled] asks of the request it runs in. `WaitBudget` is the on-device one. */
interface SettleBudget {
    /** Whether the request has no waiting time left. */
    fun spent(): Boolean

    /** One bounded idle wait. */
    fun awaitIdle()

    /** Bound the waits inside the next read. */
    fun capDumpWaits()

    /** Drop whatever the device cached, so the next read is re-fetched; whether the drop ran. */
    fun dropCache(): Boolean

    /** Record that `stage` has just ended. */
    fun lap(stage: String)

    /** Leave a debug record. */
    fun note(message: String)
}

/**
 * What one [settled] call ended with.
 *
 * @param T What one read yields.
 * @property value The last read.
 * @property closed Whether two reads agreed on it.
 * @property before The read it was last compared against, null when no pair was ever read.
 */
data class Settle<T>(
    val value: T,
    val closed: Boolean,
    val before: T? = null,
)

/**
 * Re-read across [SettleBudget.awaitIdle] until two consecutive `read()`s agree per `sameAs`, or
 * [SETTLE_DUMPS] is reached. `settledDump` and `settledActBounds` both close *tearing* this way
 * (the window where Android has republished some node bounds but not the rest, so a lone dump
 * captures a half-updated tree) and differ only in what they read and how they compare it.
 *
 * This does **not** decide *staleness* (whether the read postdates a gesture); that is the mark
 * gate's job (BE-0332 Units 3 and 4), which runs in `/source` and `/act` before either calls
 * in here. `read`/`sameAs` must stay scoped to wholeness only: folding a freshness/mark check into
 * either would blur that split; the mark check belongs in the caller, before [settled] is invoked,
 * as both callers already do. `waitForIdle` alone is the mechanism this timing class distrusts (it
 * can look idle between two node republishes), which is why the barrier is two agreeing reads, not
 * one idle. Bounded and condition-driven (settle, not a fixed sleep: Bajutsu determinism); a read
 * that never settles (an animation) costs at most [SETTLE_DUMPS] reads and returns the last one.
 * [Settle.closed] is whether the pair in hand agreed per `sameAs`, or failing that per `steady`, so
 * the host can tell a tree still moving from a settled one (BE-0505).
 */
fun <T> settled(
    budget: SettleBudget,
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
            budget.note("$label stopped settling when its wait budget ran out")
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
        budget.lap(if (budget.dropCache()) "drop" else "dropFailed")
        budget.capDumpWaits()
        val previous = latest.value
        val current = read()
        budget.lap("dump")
        reads++
        agreed = sameAs(current, previous)
        latest = Settle(current, closed = agreed || steady(current, previous), before = previous)
    }
    if (!agreed) budget.note("$label did not settle after $SETTLE_DUMPS dumps")
    return latest
}
