package dev.bajutsu.android.server

import android.os.SystemClock
import android.view.accessibility.AccessibilityNodeInfo

// The child of the wheel `/setPickerValue` drives that shows its selected row (BE-0480).
private const val NUMBER_PICKER_INPUT_ID = "android:id/numberpicker_input"

// The most rows one `/setPickerValue` steps across both passes. A spinner `DatePicker`'s year
// wheel spans about 200 rows, so a walk to its far edge and back still fits.
internal const val MAX_PICKER_ROWS = 400

// How long one row's wait gives the wheel to show its next row. `NumberPicker` animates each
// step for 300ms, and an API 34 arm64 emulator took 142ms to 1469ms per row (median 625ms,
// 38 rows, read from the `picker row` log line), so the budget sits just above that maximum.
// A row that outlasts it twice in a row ends the walk as `picker-walk-exhausted`; it never
// reads as an edge. With the row cap it sets the walk deadline, which `adb_resident/budgets.py`
// sizes the host timeout by (`tests/test_adb_resident_budgets.py` holds the two ends together).
internal const val PICKER_ROW_BUDGET_MS = 1_500L

// How often a row's wait re-reads the wheel: a poll cadence, not a delay.
private const val PICKER_POLL_MS = 20L

// How long a landed row must hold before the walk reports it. Longer than `NumberPicker`'s
// 300ms one-row animation, so a step still in flight shows before the reply goes out.
private const val PICKER_LANDING_HOLD_MS = 400L

internal const val WALK_DEADLINE_MS = MAX_PICKER_ROWS * PICKER_ROW_BUDGET_MS

/** How a [WheelWalk] ended. */
internal enum class WalkEnd { LANDED, ABSENT, IMMOVABLE, STALLED, ROW_CAP, DEADLINE, UNSETTLED, LOST }

/**
 * Steps `wheel` one row at a time from `start` until it shows `value`, and says how the walk ended.
 *
 * The first pass goes toward the value when both read as integers, so a non-wrapping year wheel
 * takes the short way; otherwise it goes forward. A pass ends at an edge, which `NumberPicker`
 * signals by refusing the scroll action, and the second pass walks back the other way. That
 * also covers rows whose numeric order is not monotonic. A wrapping wheel never refuses, and
 * coming back to where it started is what ends its walk. A wheel that refuses its very first step
 * both ways (a disabled one) ends as [WalkEnd.IMMOVABLE], so the host does not report a missing
 * row.
 *
 * A row that does not change across two row budgets ends the walk as [WalkEnd.STALLED] rather
 * than as an edge. Turning back there would be unsafe: the next action first completes the step
 * still in flight, so a read could show the target row an instant before the wheel moves on.
 * For the same reason a landing must hold for [PICKER_LANDING_HOLD_MS] before it counts.
 */
internal class WheelWalk(
    private val wheel: AccessibilityNodeInfo,
    private val start: String,
    private val value: String,
) {
    /** How many rows the wheel has been stepped so far. */
    var rows = 0
        private set
    private var current = start
    private val deadline = SystemClock.uptimeMillis() + WALK_DEADLINE_MS

    fun run(): WalkEnd {
        if (start == value) return WalkEnd.LANDED
        val forward = AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_FORWARD.id
        val backward = AccessibilityNodeInfo.AccessibilityAction.ACTION_SCROLL_BACKWARD.id
        val from = start.trim().toLongOrNull()
        val to = value.trim().toLongOrNull()
        val first = if (from != null && to != null && to < from) backward else forward
        val second = if (first == forward) backward else forward
        return walkPass(first, endsAtStart = true)
            ?: walkPass(second, endsAtStart = false)
            ?: if (rows > 0) WalkEnd.ABSENT else WalkEnd.IMMOVABLE
    }

    // Step by `action` until the walk ends; null when the wheel refuses the action, which is its edge.
    private fun walkPass(
        action: Int,
        endsAtStart: Boolean,
    ): WalkEnd? {
        var end = blocked()
        while (end == null) {
            val stepStarted = SystemClock.uptimeMillis()
            if (!wheel.performAction(action)) return null
            rows++
            end = afterStep(stepStarted, endsAtStart) ?: blocked()
        }
        return end
    }

    // Why the walk cannot take another step, or null when it can.
    private fun blocked(): WalkEnd? =
        when {
            rows >= MAX_PICKER_ROWS -> WalkEnd.ROW_CAP
            SystemClock.uptimeMillis() >= deadline -> WalkEnd.DEADLINE
            !wheel.refresh() -> WalkEnd.LOST
            else -> null
        }

    // Read the row an accepted step led to; null when the walk goes on.
    private fun afterStep(
        stepStarted: Long,
        endsAtStart: Boolean,
    ): WalkEnd? {
        val before = current
        var now = rowChanged(before)
        if (now == before) now = rowChanged(before)
        if (now == null) return WalkEnd.LOST
        current = now
        // The row labels stay out of the log, as the typed text does in `/type`.
        logDebug("picker row $rows took ${SystemClock.uptimeMillis() - stepStarted}ms")
        return when {
            now == before -> WalkEnd.STALLED
            now == value -> landing()
            endsAtStart && now == start -> WalkEnd.ABSENT
            else -> null
        }
    }

    // The wheel's value once it differs from `before`, or `before` itself when one row's budget runs
    // out first; null when the wheel is gone. A condition wait polled at [PICKER_POLL_MS]: the row
    // changes when `NumberPicker`'s own one-row animation ends, which no idle wait tracks (an idle
    // wait needs a quiet spell longer than the whole animation).
    private fun rowChanged(before: String): String? {
        val deadline = SystemClock.uptimeMillis() + PICKER_ROW_BUDGET_MS
        var now = freshValue()
        while (now == before && SystemClock.uptimeMillis() < deadline) {
            SystemClock.sleep(PICKER_POLL_MS)
            now = freshValue()
        }
        return now
    }

    // How the walk ends on reaching `value`: it must stay shown throughout [PICKER_LANDING_HOLD_MS].
    private fun landing(): WalkEnd {
        val until = SystemClock.uptimeMillis() + PICKER_LANDING_HOLD_MS
        var now = freshValue()
        while (now == value && SystemClock.uptimeMillis() < until) {
            SystemClock.sleep(PICKER_POLL_MS)
            now = freshValue()
        }
        return when (now) {
            null -> WalkEnd.LOST
            value -> WalkEnd.LANDED
            else -> WalkEnd.UNSETTLED
        }
    }

    // The row the wheel shows now, or null when it is gone.
    private fun freshValue(): String? = if (wheel.refresh()) wheelValue(wheel) else null
}

/**
 * The row a wheel shows as selected: the text of its `numberpicker_input` child. Null when the
 * child is missing, gone, or carries no text, so an unreadable row never reads as an empty label.
 */
internal fun wheelValue(wheel: AccessibilityNodeInfo): String? =
    (0 until wheel.childCount)
        .asSequence()
        .mapNotNull { wheel.getChild(it) }
        .firstOrNull { it.viewIdResourceName == NUMBER_PICKER_INPUT_ID }
        // The child can come from the connection's node cache, whose text may predate the step.
        ?.takeIf { it.refresh() }
        ?.text
        ?.toString()
