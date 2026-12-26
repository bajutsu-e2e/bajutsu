package dev.bajutsu.android.server

import android.os.SystemClock
import android.util.Log
import androidx.test.uiautomator.Configurator
import androidx.test.uiautomator.UiDevice

// What one request may wait when the host names no budget. `adb_resident/budgets.py` is where
// these numbers are chosen and why they fit the host's timeouts, and a host test holds this
// file to it (`tests/test_adb_resident_budgets.py`).
internal const val DEFAULT_WAIT_BUDGET_MS = 3_500L

// The most any one idle wait may take. A screen that is not idle after a second will not be
// idle after ten for this request's purposes; the budget is better left for the mark.
internal const val IDLE_WAIT_MS = 1_000L

// `dumpWindowHierarchy` waits for idle this many times inside itself (measured: see
// [WaitBudget]), so a dump's share of what is left is divided by it.
private const val WAITS_PER_DUMP = 2L

/**
 * One request's allowance for waiting on the device, and the record of where it went.
 *
 * `UiDevice.waitForIdle()` waits up to 10 s by default, and on a screen that keeps publishing
 * accessibility events it waits all of it. `dumpWindowHierarchy` runs the same wait twice inside
 * itself, where no argument can reach it, so the bound goes through [Configurator]: the one
 * setting both read. Measured on a 10 Hz stopwatch screen on an API 34 emulator before this bound
 * existed: 120.9 s for one `GET /source`, twelve 10 s waits, against the host's 5 s timeout. Only
 * the wait is cut short, never replaced by a sleep: a screen that goes idle still releases it at
 * once.
 *
 * Safe as a process-wide setting because the accept loop serves one request at a time.
 */
internal class WaitBudget(
    private val label: String,
    private val device: UiDevice,
    private val budgetMs: Long,
    private val idleCapMs: Long,
) {
    private val startedAt = SystemClock.uptimeMillis()
    private val deadline = startedAt + budgetMs
    private var lapStart = startedAt
    private val laps = StringBuilder()

    private fun remaining(): Long = (deadline - SystemClock.uptimeMillis()).coerceAtLeast(0L)

    fun spent(): Boolean = remaining() == 0L

    /** One bounded idle wait. A cap per wait keeps the first from spending the whole budget. */
    fun awaitIdle() {
        Configurator.getInstance().waitForIdleTimeout = minOf(idleCapMs, remaining())
        device.waitForIdle()
        lap("idle")
    }

    /** Bound the waits inside the next dump, sharing what is left between them. */
    fun capDumpWaits() {
        Configurator.getInstance().waitForIdleTimeout =
            minOf(idleCapMs, remaining() / WAITS_PER_DUMP)
    }

    fun lap(stage: String) {
        val now = SystemClock.uptimeMillis()
        laps
            .append(stage)
            .append('=')
            .append(now - lapStart)
            .append("ms ")
        lapStart = now
    }

    /**
     * Say where this request's time went. Logged before the reply goes out, so a request the host
     * has already given up on still leaves its record, loudest when it used the whole budget.
     */
    fun report() {
        val total = SystemClock.uptimeMillis() - startedAt
        val line = "$label waits: ${laps}total=${total}ms budget=${budgetMs}ms"
        if (total >= budgetMs) Log.w(TAG, line) else Log.d(TAG, line)
    }
}
