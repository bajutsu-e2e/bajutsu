package dev.bajutsu.android.server

import android.app.UiAutomation
import android.util.Log
import androidx.test.platform.app.InstrumentationRegistry
import androidx.test.uiautomator.UiDevice

internal const val TAG = "BajutsuResidentServer"

// How long GET /source?since= waits for an event to postdate the requested mark before dumping
// the latest tree anyway (BE-0332 Unit 4). A ceiling on the read lag, not a fixed delay: the
// wait releases the instant an event arrives past the mark. Kept well inside the host's
// `fetch_source` 5 s HTTP timeout, and shorter than the host's own read-lag budget
// (`AdbDriver._READ_LAG_S`, 4 s) so the host re-poll stays the outer bound. The read-lag
// investigation saw the post-gesture update land within ~2 s (BE-0332 Motivation).
internal const val POSTDATE_BUDGET_MS = 2_000L

/** The warm session every request is served from: the device, and the event stream it observes. */
internal class Session(
    val device: UiDevice,
    val readMark: ReadMark,
) {
    /**
     * The wait a request opens with: idle, then an event newer than its `since` mark, then idle again.
     *
     * The mark-anchored barrier (BE-0332 Unit 4): block until an accessibility event postdates
     * the mark the host took before its gesture, then drain any it triggered. A genuine
     * condition wait — it releases the instant such an event arrives, and the budget only caps
     * a lag that never comes (never a fixed sleep — Bajutsu determinism). On expiry the request
     * goes ahead with the latest tree anyway; `/source` stamps that tree with its own (still-stale)
     * mark for the host to judge.
     */
    fun awaitCurrentScreen(
        request: Request,
        budget: WaitBudget,
    ) {
        budget.awaitIdle()
        request.since()?.let {
            readMark.awaitPostdate(it, POSTDATE_BUDGET_MS)
            budget.lap("postdate")
            budget.awaitIdle()
        }
    }
}

/** This instrumentation's one `UiAutomation`, the session [UiDevice] reads through as well. */
internal fun uiAutomation(): UiAutomation = InstrumentationRegistry.getInstrumentation().uiAutomation

/**
 * Log at debug level whatever the device's log settings are: the timing records this server leaves
 * are read back by on-device runs, and `Log.isLoggable` would drop them at Android's default level.
 */
internal fun logDebug(message: String) {
    Log.d(TAG, message)
}
